"""arq worker — durable post-call processing (feature 020-redis-integration, Phase 1).

Run with::

    arq app.worker.WorkerSettings

Three jobs:
  * ``transcribe_call`` — polls AWS Transcribe, writes the transcript columns
    on ``CallAnalysis``, then enqueues ``summarize_call``. Publishes
    ``call.transcription.started`` / ``call.transcription.completed``.
  * ``summarize_call`` — calls Groq via :class:`LLMService.analyze_call`, writes
    the summary columns. Idempotent: skips if ``summary_status`` is already a
    terminal value. Publishes ``call.summary.started`` / ``call.summary.completed``.
  * ``process_inbound_call`` — runs :func:`process_inbound_background` in the
    worker process, then publishes ``inbound.call.notification`` per created row.

All three jobs open their own async DB session (jobs run in a separate
process from the API; sessions never cross the process boundary).

A failed publish never aborts a job — the database write is authoritative and
the polling backstops cover any missed live event.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime
from typing import Any, Optional
from uuid import UUID

from sqlalchemy.future import select

from app.core.config import settings
from app.database import async_session_maker
from app.integrations.aws_transcribe import TranscribeClient
from app.integrations.redis_client import (
    _arq_redis_settings_from_url,
    close_redis_clients,
    init_redis_clients,
)
from app.models.base import (
    Call,
    CallAnalysis,
    Campaign,
    CampaignSettings,
    InboundCallNotification,
    Lead,
    UnknownInbound,
    User,
)
from app.services import realtime_service
from app.services.dashboard_service import invalidate_lm_for_lead
from app.services.realtime_service import (
    CallSummaryCompleted,
    CallSummaryStarted,
    CallTranscriptionCompleted,
    CallTranscriptionStarted,
    InboundCallNotification as InboundCallNotificationEvent,
)

logger = logging.getLogger(__name__)

# Limit concurrent Groq API calls across all orgs to avoid hitting the shared
# API-key rate limit when many calls end simultaneously.
_groq_sem = asyncio.Semaphore(5)


def _is_transient_error(exc: BaseException) -> bool:
    """Return True for errors where an arq retry is likely to succeed.

    Covers: network timeouts, connection failures, HTTP 429 (rate-limit), 5xx.
    """
    import httpx  # lazy import — not always installed in test envs
    if isinstance(exc, (httpx.TimeoutException, httpx.ConnectError, httpx.NetworkError)):
        return True
    response = getattr(exc, "response", None)
    if response is not None:
        status = getattr(response, "status_code", 0)
        return status == 429 or status >= 500
    return False


# ── Helpers ────────────────────────────────────────────────────────


async def _get_call_org_id(db, call_id: UUID) -> Optional[str]:
    row = (await db.execute(select(Call).where(Call.call_id == call_id))).scalars().first()
    if row is None:
        return None
    return str(row.org_id)


# ── Job: transcribe_call ───────────────────────────────────────────


async def transcribe_call(ctx: dict, call_id: str, job_name: str) -> None:
    """Poll AWS Transcribe, persist the transcript, then enqueue summarize.

    Idempotent: if ``transcription_status`` is already ``completed`` on entry,
    skips the AWS poll and proceeds straight to enqueueing the summarize job
    (in case a prior summarize never ran). If both are terminal, this is a
    no-op.
    """
    call_uuid = UUID(call_id)
    transcribe_client = TranscribeClient()
    max_attempts = 24
    poll_interval = 5

    # Fetch org_id + lead_id + current status under a short-lived session.
    call_lead_id: Optional[str] = None
    async with async_session_maker() as db:
        analysis = (
            await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call_uuid))
        ).scalars().first()
        if analysis is None:
            logger.warning("transcribe_call_missing_analysis call_id=%s", call_id)
            return

        org_id = await _get_call_org_id(db, call_uuid)
        if org_id is None:
            logger.warning("transcribe_call_missing_call_row call_id=%s", call_id)
            return

        call_row_init = (
            await db.execute(select(Call).where(Call.call_id == call_uuid))
        ).scalars().first()
        if call_row_init and call_row_init.lead_id:
            call_lead_id = str(call_row_init.lead_id)

        already_done = analysis.transcription_status == "completed"
        already_failed = analysis.transcription_status == "failed"

    if already_done:
        logger.info("transcribe_call_skip_done call_id=%s", call_id)
        # Still try to enqueue summarize in case it was missed previously.
        await _enqueue_summarize(ctx, call_id)
        return
    if already_failed:
        logger.info("transcribe_call_skip_failed call_id=%s", call_id)
        return

    await realtime_service.publish_event(
        CallTranscriptionStarted(org_id=org_id, call_id=call_id, lead_id=call_lead_id)
    )

    transcript_data = None
    for attempt in range(1, max_attempts + 1):
        # Check first, sleep after — avoids wasting poll_interval seconds before
        # the very first status check (AWS Transcribe for short calls completes
        # in ~15-20s; sleeping first guaranteed a 10s dead-wait on every call).
        try:
            job_info = transcribe_client.get_job_result(job_name)
            aws_status = job_info.get("status")
            logger.info(
                "transcribe_poll attempt=%d/%d call_id=%s aws_status=%s",
                attempt, max_attempts, call_id, aws_status,
            )
            if aws_status == "COMPLETED":
                transcript_data = await transcribe_client.download_transcript_with_speakers(
                    job_info["url"]
                )
                if not transcript_data:
                    logger.warning("transcribe_poll_empty_payload call_id=%s — retrying", call_id)
                else:
                    break
            elif aws_status == "FAILED":
                await _set_analysis_status(
                    call_uuid,
                    transcription_status="failed",
                    summary_status="failed",
                )
                await _invalidate_timeline_for_call(call_uuid)
                if org_id:
                    await realtime_service.publish_event(
                        CallSummaryCompleted(
                            org_id=org_id,
                            call_id=call_id,
                            lead_id=call_lead_id,
                            summary_status="failed",
                        )
                    )
                return
        except Exception as exc:  # noqa: BLE001
            logger.warning(
                "transcribe_poll_error attempt=%d call_id=%s error=%s",
                attempt, call_id, exc,
            )
        await asyncio.sleep(poll_interval)

    if not transcript_data:
        logger.warning("transcribe_call_timeout call_id=%s job=%s", call_id, job_name)
        await _set_analysis_status(
            call_uuid, transcription_status="failed", summary_status="failed"
        )
        await _invalidate_timeline_for_call(call_uuid)
        if org_id:
            await realtime_service.publish_event(
                CallSummaryCompleted(
                    org_id=org_id,
                    call_id=call_id,
                    lead_id=call_lead_id,
                    summary_status="failed",
                )
            )
        return

    # Persist transcript columns under a fresh session.
    async with async_session_maker() as db:
        analysis = (
            await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call_uuid))
        ).scalars().first()
        if analysis is None:
            return
        analysis.transcript = transcript_data.get("plain_text")
        analysis.transcript_json = transcript_data.get("segments")
        analysis.transcription_status = "completed"
        analysis.updated_at = datetime.utcnow()
        await db.commit()

    await _invalidate_timeline_for_call(call_uuid)

    await realtime_service.publish_event(
        CallTranscriptionCompleted(org_id=org_id, call_id=call_id, lead_id=call_lead_id)
    )

    # Only enqueue summarize if the transcript has segments.
    has_segments = bool(transcript_data.get("segments"))
    if has_segments:
        await _enqueue_summarize(ctx, call_id)
    else:
        async with async_session_maker() as db:
            analysis = (
                await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call_uuid))
            ).scalars().first()
            if analysis is not None:
                analysis.summary_status = "empty"
                analysis.updated_at = datetime.utcnow()
                await db.commit()
        await _invalidate_timeline_for_call(call_uuid)
        await realtime_service.publish_event(
            CallSummaryCompleted(
                org_id=org_id,
                call_id=call_id,
                lead_id=call_lead_id,
                summary_status="empty",
            )
        )


async def _enqueue_summarize(ctx: dict, call_id: str) -> None:
    """Enqueue ``summarize_call(call_id)`` on the same arq pool."""
    arq = ctx.get("redis")  # arq exposes its enqueue pool here
    if arq is None:
        logger.warning("enqueue_summarize_skipped reason=no_pool call_id=%s", call_id)
        return
    try:
        await arq.enqueue_job(
            "summarize_call",
            call_id,
            _job_id=f"summarize_call:{call_id}",
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("enqueue_summarize_failed call_id=%s error=%s", call_id, exc)


async def _set_analysis_status(call_uuid: UUID, **fields: Any) -> None:
    async with async_session_maker() as db:
        analysis = (
            await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call_uuid))
        ).scalars().first()
        if analysis is None:
            return
        for key, value in fields.items():
            setattr(analysis, key, value)
        analysis.updated_at = datetime.utcnow()
        await db.commit()


async def _invalidate_timeline_for_call(call_id: UUID) -> None:
    """Bust the full-timeline cache for this call's lead. No-op when lead_id is None."""
    async with async_session_maker() as db:
        call_row = (
            await db.execute(select(Call).where(Call.call_id == call_id))
        ).scalars().first()
        if call_row is None or call_row.lead_id is None:
            return
        await invalidate_lm_for_lead(str(call_row.org_id), str(call_row.lead_id))


# ── Job: summarize_call ────────────────────────────────────────────


async def summarize_call(ctx: dict, call_id: str) -> None:
    """Call Groq for AI summary; persist; publish lifecycle events.

    Idempotent: returns early if ``summary_status`` is already in a terminal
    state (``completed``, ``failed``, ``empty``). This protects against arq
    retries and against double-enqueue from a transcribe job that already
    succeeded.
    """
    from app.services.llm_service import LLMService  # avoid worker startup cost

    call_uuid = UUID(call_id)

    # Idempotency check + load segments + load anchoring metadata.
    async with async_session_maker() as db:
        analysis = (
            await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call_uuid))
        ).scalars().first()
        if analysis is None:
            logger.warning("summarize_call_missing_analysis call_id=%s", call_id)
            return
        if analysis.summary_status in {"available", "empty", "failed", "skipped"}:
            logger.info(
                "summarize_call_skip_terminal call_id=%s status=%s",
                call_id, analysis.summary_status,
            )
            return

        segments = analysis.transcript_json or []
        if not segments:
            analysis.summary_status = "empty"
            analysis.updated_at = datetime.utcnow()
            await db.commit()
            org_id = await _get_call_org_id(db, call_uuid)
            await _invalidate_timeline_for_call(call_uuid)
            if org_id:
                _call_lead_id_empty: Optional[str] = None
                _call_row_empty = (
                    await db.execute(select(Call).where(Call.call_id == call_uuid))
                ).scalars().first()
                if _call_row_empty and _call_row_empty.lead_id:
                    _call_lead_id_empty = str(_call_row_empty.lead_id)
                await realtime_service.publish_event(
                    CallSummaryCompleted(
                        org_id=org_id,
                        call_id=call_id,
                        lead_id=_call_lead_id_empty,
                        summary_status="empty",
                    )
                )
            return

        # Mark generating and emit summary.started under the same session.
        analysis.summary_status = "generating"
        await db.commit()

        org_id = await _get_call_org_id(db, call_uuid)
        await _invalidate_timeline_for_call(call_uuid)

        # Gather anchoring metadata (campaign prompt override, agent name, lead name…).
        prompt_override: Optional[str] = None
        agent_name = ""
        customer_name = ""
        campaign_name = ""
        call_duration_str = ""
        call_lead_id: Optional[str] = None

        call_row = (
            await db.execute(select(Call).where(Call.call_id == call_uuid))
        ).scalars().first()
        if call_row:
            call_lead_id = str(call_row.lead_id) if call_row.lead_id else None
            if call_row.campaign_id:
                cs = (
                    await db.execute(
                        select(CampaignSettings).where(
                            CampaignSettings.campaign_id == call_row.campaign_id
                        )
                    )
                ).scalars().first()
                if cs and cs.summary_prompt_override:
                    prompt_override = cs.summary_prompt_override
                camp = (
                    await db.execute(
                        select(Campaign).where(Campaign.campaign_id == call_row.campaign_id)
                    )
                ).scalars().first()
                if camp:
                    campaign_name = camp.name or ""
            user_row = (
                await db.execute(select(User).where(User.user_id == call_row.user_id))
            ).scalars().first()
            if user_row:
                agent_name = user_row.full_name or ""
            if call_row.lead_id:
                lead_row = (
                    await db.execute(select(Lead).where(Lead.lead_id == call_row.lead_id))
                ).scalars().first()
                if lead_row and lead_row.name:
                    customer_name = lead_row.name
            if not customer_name and call_row.destination:
                customer_name = call_row.destination
            if call_row.duration:
                call_duration_str = (
                    f"{call_row.duration // 60:02d}:{call_row.duration % 60:02d}"
                )

    if org_id:
        await realtime_service.publish_event(
            CallSummaryStarted(org_id=org_id, call_id=call_id, lead_id=call_lead_id)
        )

    # Call Groq outside the DB session so we don't hold a connection during the
    # network round-trip. The semaphore caps concurrent requests across all orgs.
    try:
        llm = LLMService(model="fast")
        async with _groq_sem:
            insights = await llm.analyze_call(
                segments,
                prompt_override=prompt_override,
                agent_name=agent_name,
                customer_name=customer_name,
                campaign_name=campaign_name,
                call_duration=call_duration_str,
            )
    except Exception as exc:  # noqa: BLE001
        if _is_transient_error(exc) and ctx.get("job_try", 1) < WorkerSettings.max_tries:
            logger.warning(
                "summarize_call_transient_error call_id=%s try=%d error=%s — will retry",
                call_id, ctx.get("job_try", 1), exc,
            )
            raise  # arq will retry; summary_status stays "generating"
        logger.exception("summarize_call_llm_error call_id=%s error=%s", call_id, exc)
        insights = None

    # Persist results + publish completion.
    async with async_session_maker() as db:
        analysis = (
            await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call_uuid))
        ).scalars().first()
        if analysis is None:
            return

        if not isinstance(insights, dict):
            analysis.summary_status = "failed"
        else:
            analysis.summary_sections = insights.get("summary_sections")
            analysis.summary_status = insights.get("summary_status", "failed")
            analysis.prompt_version_used = insights.get("prompt_version_used")
            analysis.summary = insights.get("summary")
            analysis.sentiment = insights.get("sentiment")
            analysis.key_points = insights.get("key_points")
            analysis.next_action = insights.get("next_action")
            analysis.input_tokens = insights.get("input_tokens")
            analysis.output_tokens = insights.get("output_tokens")
        analysis.updated_at = datetime.utcnow()
        await db.commit()
        final_status = analysis.summary_status

    if org_id and call_lead_id:
        await invalidate_lm_for_lead(org_id, call_lead_id)

    if org_id:
        _publishable = {"available", "empty", "failed", "skipped"}
        await realtime_service.publish_event(
            CallSummaryCompleted(
                org_id=org_id,
                call_id=call_id,
                lead_id=call_lead_id,
                summary_status=final_status if final_status in _publishable else "failed",
            )
        )


# ── Job: summary_watchdog ──────────────────────────────────────────


async def summary_watchdog(ctx: dict, call_id: str) -> None:
    """Hard-fail any call still in a non-terminal summary state after 8 minutes.

    Enqueued at row creation with ``_defer_by=timedelta(minutes=8)`` and a
    deterministic ``_job_id`` so it is idempotent (duplicate enqueues no-op).
    If ``summary_status`` is already terminal, this is a clean no-op.
    """
    call_uuid = UUID(call_id)

    async with async_session_maker() as db:
        analysis = (
            await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call_uuid))
        ).scalars().first()
        if analysis is None:
            return
        if analysis.summary_status in {"available", "empty", "failed", "skipped"}:
            # Already resolved — nothing to do.
            return

        # Still stuck in a non-terminal state — force-fail it.
        call_row = (
            await db.execute(select(Call).where(Call.call_id == call_uuid))
        ).scalars().first()
        watchdog_lead_id: Optional[str] = None
        watchdog_org_id: Optional[str] = None
        if call_row:
            watchdog_lead_id = str(call_row.lead_id) if call_row.lead_id else None
            watchdog_org_id = str(call_row.org_id) if call_row.org_id else None

        analysis.summary_status = "failed"
        analysis.updated_at = datetime.utcnow()
        await db.commit()

    logger.warning(
        "summary_watchdog_forced_fail call_id=%s lead_id=%s",
        call_id, watchdog_lead_id,
    )

    await _invalidate_timeline_for_call(call_uuid)

    if watchdog_org_id:
        await realtime_service.publish_event(
            CallSummaryCompleted(
                org_id=watchdog_org_id,
                call_id=call_id,
                lead_id=watchdog_lead_id,
                summary_status="failed",
            )
        )


# ── Job: repair_stuck_summaries ────────────────────────────────────


async def repair_stuck_summaries(ctx: dict, max_age_days: int = 7) -> None:
    """One-time repair job: resolve all non-terminal AI summary rows ≤ max_age_days old.

    For each stuck row:
    - If a transcript exists (``transcription_status == "completed"``): re-enqueue
      ``summarize_call`` so it gets a fresh LLM run.
    - Otherwise: force ``summary_status = "failed"`` (no transcript → cannot summarize).

    Idempotent: skips rows that have reached a terminal state since last check.
    Org-scoped: logs a count per org for observability.
    """
    from datetime import timedelta

    cutoff = datetime.utcnow() - timedelta(days=max_age_days)
    non_terminal = {"queued", "generating"}

    async with async_session_maker() as db:
        stuck_rows = (
            await db.execute(
                select(CallAnalysis)
                .where(
                    CallAnalysis.summary_status.in_(non_terminal),
                    CallAnalysis.created_at >= cutoff,
                )
            )
        ).scalars().all()

    if not stuck_rows:
        logger.info("repair_stuck_summaries no stuck rows found")
        return

    logger.info("repair_stuck_summaries found=%d rows", len(stuck_rows))

    redis = ctx.get("redis")
    repaired = 0
    failed = 0

    for analysis in stuck_rows:
        call_uuid = analysis.call_id

        # Re-check inside a fresh session to avoid acting on stale state.
        async with async_session_maker() as db:
            fresh = (
                await db.execute(
                    select(CallAnalysis).where(CallAnalysis.call_id == call_uuid)
                )
            ).scalars().first()
            if fresh is None or fresh.summary_status not in non_terminal:
                continue  # already resolved

            call_row = (
                await db.execute(select(Call).where(Call.call_id == call_uuid))
            ).scalars().first()
            repair_lead_id: Optional[str] = None
            repair_org_id: Optional[str] = None
            if call_row:
                repair_lead_id = str(call_row.lead_id) if call_row.lead_id else None
                repair_org_id = str(call_row.org_id) if call_row.org_id else None

            has_transcript = fresh.transcription_status == "completed"

            if has_transcript:
                # Re-enqueue for a fresh LLM run.
                fresh.summary_status = "queued"
                fresh.updated_at = datetime.utcnow()
                await db.commit()
                if redis:
                    await redis.enqueue_job(
                        "summarize_call",
                        str(call_uuid),
                        _job_id=f"repair_summarize:{call_uuid}",
                    )
                repaired += 1
            else:
                fresh.summary_status = "failed"
                fresh.updated_at = datetime.utcnow()
                await db.commit()
                failed += 1

            await _invalidate_timeline_for_call(call_uuid)
            if repair_org_id and not has_transcript:
                await realtime_service.publish_event(
                    CallSummaryCompleted(
                        org_id=repair_org_id,
                        call_id=str(call_uuid),
                        lead_id=repair_lead_id,
                        summary_status="failed",
                    )
                )

    logger.info(
        "repair_stuck_summaries done re_enqueued=%d force_failed=%d",
        repaired, failed,
    )


# ── Job: process_inbound_call ──────────────────────────────────────


async def process_inbound_call(
    ctx: dict,
    call_sid: str,
    to_phone: str,
    from_phone: str,
    started_at_iso: str,
) -> None:
    """Run the inbound-call pipeline durably, then publish one event per
    InboundCallNotification row created.

    Idempotency comes for free: :func:`process_inbound_background` already
    checks for an existing Call / UnknownInbound row keyed on ``call_sid`` and
    returns early if one is present.
    """
    from app.services.inbound_call_service import process_inbound_background

    try:
        started_at = datetime.fromisoformat(started_at_iso)
    except ValueError:
        started_at = datetime.utcnow()

    await process_inbound_background(
        call_sid=call_sid,
        to_phone=to_phone,
        from_phone=from_phone,
        started_at=started_at,
    )

    # After the row has been committed, query the just-created notifications
    # and publish one event per row. The org channel delivers them to every
    # connected session; the frontend filters by which notification_ids it
    # already renders for the current user.
    async with async_session_maker() as db:
        call_row = (
            await db.execute(select(Call).where(Call.twilio_sid == call_sid))
        ).scalars().first()
        unk_row = None
        if call_row is None:
            unk_row = (
                await db.execute(
                    select(UnknownInbound).where(UnknownInbound.twilio_call_sid == call_sid)
                )
            ).scalars().first()

        if call_row is None and unk_row is None:
            logger.warning("process_inbound_no_record_found call_sid=%s", call_sid)
            return

        if call_row is not None:
            notif_q = select(InboundCallNotification).where(
                InboundCallNotification.call_id == call_row.call_id
            )
            org_id = str(call_row.org_id)
            ref_call_id = str(call_row.call_id)
            ref_unknown_id = None
        else:
            notif_q = select(InboundCallNotification).where(
                InboundCallNotification.unknown_id == unk_row.unknown_id
            )
            org_id = str(unk_row.org_id)
            ref_call_id = None
            ref_unknown_id = str(unk_row.unknown_id)

        notif_rows = (await db.execute(notif_q)).scalars().all()

    for row in notif_rows:
        await realtime_service.publish_event(
            InboundCallNotificationEvent(
                org_id=org_id,
                notification_id=str(row.notification_id),
                call_id=ref_call_id,
                unknown_id=ref_unknown_id,
            )
        )


# ── WorkerSettings ─────────────────────────────────────────────────


async def _on_startup(ctx: dict) -> None:
    """Open the pub/sub Redis client inside the worker process.

    arq's own pool (ctx['redis']) is on logical DB 1; we need a separate
    client on DB 0 for publishing events. The FastAPI process opens this in
    its lifespan, but the worker is a separate process and must do it itself.
    """
    await init_redis_clients()


async def _on_shutdown(ctx: dict) -> None:
    await close_redis_clients()


class WorkerSettings:
    redis_settings = _arq_redis_settings_from_url(settings.ARQ_REDIS_URL)
    functions = [transcribe_call, summarize_call, process_inbound_call, summary_watchdog, repair_stuck_summaries]
    on_startup = _on_startup
    on_shutdown = _on_shutdown
    max_tries = 3
    keep_result = 60
    job_timeout = 300  # 5 minutes — enough for AWS Transcribe poll loop
    # Seconds between queue polls. Reduced to 1s so post-call jobs start quickly.
    # At ~100 calls/day this adds ~1.2 M Redis commands/day (vs 17k at 5s) —
    # acceptable on Upstash at this scale; revisit if billing becomes a concern.
    poll_delay = 1
    # Cap concurrent tasks so the asyncpg pool (10 connections) and boto3 clients
    # are never overwhelmed by a burst of simultaneous calls across orgs.
    # Excess jobs queue in Redis and start as slots free — nothing is dropped.
    max_jobs = 10
