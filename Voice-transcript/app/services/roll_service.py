import asyncio
import logging
import time
from datetime import datetime, timedelta
from uuid import UUID, uuid4
from typing import Optional

from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func

from app.models.base import Call, Lead, Campaign, CampaignSettings, User, OrgPhoneNumber, Organization
from app.core.config import settings
from app.integrations.twilio_client import TwilioClient
from app.services import lock_service
from app.services import plan_service

logger = logging.getLogger(__name__)

# Hard minimum cooldown between consecutive dials of the same lead, regardless
# of campaign cooldown_minutes. Prevents immediate re-dial loops when a call
# ends quickly (e.g. no-answer auto-advance). Must be larger than Twilio's
# no-answer timeout (~30s) or the boundary check won't catch it.
MIN_SAME_LEAD_COOLDOWN_SECONDS = 90

# Feature 021-redis-cache-and-lock Phase 3:
# Per-lead-pick distributed lock lease (seconds). Short enough that a crashed
# holder is reclaimable within a single user-perceived tick of the roll; long
# enough to outlive a slow single iteration of _advance_roll.
ROLL_LOCK_LEASE_SECONDS = 10

# CR-4 availability fix: a full _advance_roll (conference teardown + lead pick
# + two Twilio REST round-trips) can exceed the 10 s lease, which would let the
# lock expire mid-advance and open a double-dial window under WORKERS>1. Instead
# of widening the lease (which would also slow crash recovery), a heartbeat
# renews it on this cadence for as long as the advance is in flight. Must be
# comfortably below ROLL_LOCK_LEASE_SECONDS so a single missed beat (transient
# RedisError) still leaves margin before the lease lapses.
ROLL_LOCK_RENEW_SECONDS = 4


async def _renew_roll_lock(lock_key: str, token: str) -> None:
    """Heartbeat that keeps a held roll lock alive across a slow advance.

    Runs as a background task for the lifetime of one ``_advance_roll`` body and
    is cancelled in the caller's ``finally``. Every ``ROLL_LOCK_RENEW_SECONDS``
    it compare-and-extends the lease back to ``ROLL_LOCK_LEASE_SECONDS`` — but
    only while we still own the token, so it can never resurrect a lock another
    process has taken over. Renewal failures are logged and the loop continues
    (a transient RedisError should not permanently stop the heartbeat); a clean
    cancellation just unwinds.
    """
    try:
        while True:
            await asyncio.sleep(ROLL_LOCK_RENEW_SECONDS)
            extended = await lock_service.extend(
                lock_key, token, lease_seconds=ROLL_LOCK_LEASE_SECONDS
            )
            if not extended:
                logger.warning("roll_lock_renew_failed key=%s", lock_key)
    except asyncio.CancelledError:
        raise


# In-memory map of (org_id, campaign_id) → monotonic timestamp of the most
# recent lock-acquire failure that was attributable to RedisError (NOT to
# normal contention). Used by get_roll_status to derive pause_reason. Best
# effort: scoped to this API process; cleared on restart.
_RECENT_LOCK_FAILURES: dict[tuple[UUID, UUID], float] = {}
_LOCK_FAILURE_WINDOW_SECONDS = 30


def _roll_lock_key(org_id, campaign_id) -> str:
    return f"roll:lock:{org_id}:{campaign_id}"


def _roll_status_key(org_id, campaign_id) -> str:
    return f"roll:status:{org_id}:{campaign_id}"


async def invalidate_roll_status(org_id, campaign_id) -> None:
    """Drop the cached roll-status so the next poll reads fresh DB state.

    Must be called AFTER the commit that changes roll state (advance, pause,
    start, stop) — otherwise the frontend's immediate call-end poll keeps
    reading the stale 2s-TTL entry and the on-screen lead lags behind the
    audio. Best-effort; a failed DEL just falls back to TTL expiry.
    """
    from app.core import cache as cache_helper
    await cache_helper.invalidate(_roll_status_key(org_id, campaign_id))


def _record_lock_failure(org_id: UUID, campaign_id: UUID) -> None:
    _RECENT_LOCK_FAILURES[(org_id, campaign_id)] = time.monotonic()


def _evict_stale_lock_failures() -> None:
    """Lazy eviction of entries older than the failure window."""
    cutoff = time.monotonic() - _LOCK_FAILURE_WINDOW_SECONDS
    stale = [k for k, ts in _RECENT_LOCK_FAILURES.items() if ts < cutoff]
    for k in stale:
        _RECENT_LOCK_FAILURES.pop(k, None)


def _was_recent_lock_failure(org_id: UUID, campaign_id: UUID) -> bool:
    ts = _RECENT_LOCK_FAILURES.get((org_id, campaign_id))
    if ts is None:
        return False
    return (time.monotonic() - ts) < _LOCK_FAILURE_WINDOW_SECONDS


# =========================
# RollService
# =========================

class RollService:

    # ── START ROLL ────────────────────────────────────────────────────────────

    @staticmethod
    async def start_roll(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
    ) -> dict:

        campaign = await RollService._get_campaign(db, campaign_id, current_user)
        settings_obj = await RollService._get_settings(db, campaign_id)

        # Plan gate: a Free org that has exhausted its 50-minute allowance cannot
        # start a roll (feature 032, FR-005). The check runs once at start; in
        # the low-volume Free tier (1 agent) that is sufficient.
        org_result = await db.execute(
            select(Organization).where(Organization.org_id == current_user.org_id)
        )
        org = org_result.scalars().first()
        if org:
            await plan_service.assert_can_start_call(db, org)

        if settings_obj.roll_active:
            raise HTTPException(
                status_code=400,
                detail="Roll is already active for this campaign. Stop it first."
            )

        settings_obj.roll_active = True
        settings_obj.roll_paused = False
        settings_obj.roll_paused_at = None
        await db.flush()

        next_lead = await RollService._get_next_lead(db, campaign_id, current_user, settings_obj)

        if not next_lead:
            settings_obj.roll_active = False
            await db.commit()
            return {
                "status": "stopped",
                "reason": "No leads available to call",
                "campaign_id": str(campaign_id),
            }

        call = await RollService._fire_call(
            db=db,
            lead=next_lead,
            campaign_id=campaign_id,
            current_user=current_user,
            settings_obj=settings_obj,
            agent_identity=str(current_user.user_id),
        )

        await db.commit()
        await invalidate_roll_status(current_user.org_id, campaign_id)

        print(f"🎯 Roll started for campaign {campaign_id}")
        print(f"📞 First call: {next_lead.name} ({next_lead.phone_number})")

        return {
            "status": "started",
            "campaign_id": str(campaign_id),
            "call_id": str(call.call_id),
            "current_lead": {
                "lead_id": str(next_lead.lead_id),
                "name": next_lead.name,
                "phone_number": next_lead.phone_number,
            },
        }

    # ── STOP ROLL ─────────────────────────────────────────────────────────────

    @staticmethod
    async def stop_roll(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
    ) -> dict:

        await RollService._get_campaign(db, campaign_id, current_user)
        settings_obj = await RollService._get_settings(db, campaign_id)

        if not settings_obj.roll_active:
            return {
                "status": "already_stopped",
                "campaign_id": str(campaign_id),
                "message": "Roll was not active.",
            }

        settings_obj.roll_active = False
        settings_obj.roll_paused = False
        settings_obj.roll_paused_at = None
        await db.commit()
        await invalidate_roll_status(current_user.org_id, campaign_id)

        print(f"🛑 Roll stopped for campaign {campaign_id}")

        return {
            "status": "stopped",
            "campaign_id": str(campaign_id),
            "message": "Roll stopped. Current call will finish naturally.",
        }

    # ── GET ROLL STATUS ───────────────────────────────────────────────────────

    @staticmethod
    async def get_roll_status(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
    ) -> dict:
        # Cache-aside (feature 021-redis-cache-and-lock, FR-002):
        # 2-second staleness window — shorter than the 9-second poll cadence.
        from app.core import cache as cache_helper

        cache_key = _roll_status_key(current_user.org_id, campaign_id)

        async def _load() -> dict:
            return await RollService._get_roll_status_uncached(db, campaign_id, current_user)

        return await cache_helper.get_or_set(
            cache_key,
            ttl_seconds=2,
            loader=_load,
            expected_org_id=str(current_user.org_id),
        )

    @staticmethod
    async def _get_roll_status_uncached(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
    ) -> dict:
        await RollService._get_campaign(db, campaign_id, current_user)
        settings_obj = await RollService._get_settings(db, campaign_id)

        counts_result = await db.execute(
            select(
                func.count(Call.call_id),
                func.count(Call.call_id).filter(Call.status == "completed"),
                func.count(Call.call_id).filter(Call.status == "no_answer"),
            ).where(
                Call.campaign_id == campaign_id,
                Call.org_id == current_user.org_id,
                Call.is_roll == True,
            )
        )
        calls_made, calls_answered, calls_no_answer = counts_result.one()
        calls_made = calls_made or 0
        calls_answered = calls_answered or 0
        calls_no_answer = calls_no_answer or 0

        # ── Forced status: a paused roll stays paused indefinitely ───────────
        # (feature 026-force-status-update, FR-002a). There is intentionally no
        # time-based auto-proceed: the roll only advances when the agent records
        # a status (proceed_roll) or stops the roll. roll_paused_at is retained
        # for display/telemetry but no longer drives any advance.

        # ── Current call query (active if not paused, most recent if paused) ─
        if settings_obj.roll_paused:
            current_call_result = await db.execute(
                select(Call).where(
                    Call.campaign_id == campaign_id,
                    Call.org_id == current_user.org_id,
                    Call.is_roll == True,
                ).order_by(Call.created_at.desc()).limit(1)
            )
        else:
            current_call_result = await db.execute(
                select(Call).where(
                    Call.campaign_id == campaign_id,
                    Call.org_id == current_user.org_id,
                    Call.is_roll == True,
                    Call.status.in_(["initiated", "ringing", "in_progress"]),
                ).order_by(Call.created_at.desc()).limit(1)
            )
        current_call = current_call_result.scalars().first()

        current_lead_info = None
        if current_call and current_call.lead_id:
            lead_result = await db.execute(
                select(Lead).where(Lead.lead_id == current_call.lead_id)
            )
            lead = lead_result.scalars().first()
            if lead:
                current_lead_info = {
                    "lead_id": str(lead.lead_id),
                    "name": lead.name,
                    "phone_number": lead.phone_number,
                    "call_status": current_call.status,
                }

        EXCLUDED_STATUSES = {"לא רלוונטי", "עסקה נסגרה", "פגישה", "אל תתקשר"}
        leads_result = await db.execute(
            select(Lead).where(
                Lead.campaign_id == campaign_id,
                Lead.org_id == current_user.org_id,
            )
        )
        all_leads = leads_result.scalars().all()

        now = datetime.utcnow()
        today = now.date()
        cooldown_cutoff = now - timedelta(minutes=settings_obj.cooldown_minutes)

        leads_remaining = 0
        for lead in all_leads:
            current_status = lead.status.get("current", "ממתין") if lead.status else "ממתין"
            if current_status in EXCLUDED_STATUSES:
                continue
            if lead.tried_to_reach >= settings_obj.max_calls_to_unanswered_lead:
                continue
            if lead.last_call_at and lead.last_call_at > cooldown_cutoff:
                continue
            if current_status in ("ממתין", "לא ענה"):
                leads_remaining += 1
            elif current_status == "פולו אפ":
                if lead.follow_up_date and lead.follow_up_date.date() <= today:
                    leads_remaining += 1

        # Feature 021-redis-cache-and-lock Phase 3 (FR-015b / L8):
        # Derive pause_reason from the in-memory recent-lock-failure map.
        # null when not paused; "coordinator_unavailable" when paused AND a
        # lock-acquire RedisError happened within the last 30 s on this
        # process; otherwise "manual" (the human-initiated pause case).
        _evict_stale_lock_failures()
        pause_reason: Optional[str] = None
        if settings_obj.roll_paused:
            pause_reason = (
                "coordinator_unavailable"
                if _was_recent_lock_failure(current_user.org_id, campaign_id)
                else "manual"
            )

        return {
            "roll_active": settings_obj.roll_active,
            "roll_paused": settings_obj.roll_paused,
            "pause_reason": pause_reason,
            "campaign_id": str(campaign_id),
            "calls_made": calls_made,
            "calls_answered": calls_answered,
            "calls_no_answer": calls_no_answer,
            "current_call_id": str(current_call.call_id) if current_call else None,
            "current_lead": current_lead_info,
            "leads_remaining": leads_remaining,
        }

    # ── CONTINUE ROLL (called from webhook after call ends) ──────────────────

    @staticmethod
    async def continue_roll(
        db: AsyncSession,
        call: Call,
        current_user: User,
    ) -> None:
        if not call.campaign_id:
            print("⚠️ Roll: no campaign_id on call — stopping")
            return

        campaign_id = call.campaign_id
        settings_obj = await RollService._get_settings(db, campaign_id)

        if not settings_obj.roll_active:
            print(f"🛑 Roll stopped for campaign {campaign_id}")
            return

        await RollService.pause_roll(db=db, campaign_id=campaign_id, org_id=call.org_id)

    # ── PAUSE ROLL (set paused flag, wait for agent to proceed) ──────────────

    @staticmethod
    async def pause_roll(
        db: AsyncSession,
        campaign_id: UUID,
        org_id: Optional[UUID] = None,
    ) -> None:
        settings_obj = await RollService._get_settings(db, campaign_id)
        settings_obj.roll_paused = True
        settings_obj.roll_paused_at = datetime.utcnow()
        await db.commit()
        # Drop the cached roll-status so the answered-call status gate appears
        # on the very next poll instead of up to 2s later (org_id is known at
        # every caller — webhook / continue_roll both carry call.org_id).
        if org_id is not None:
            await invalidate_roll_status(org_id, campaign_id)
        print(f"⏸ Roll paused for campaign {campaign_id} — awaiting agent status update")

    # ── PROCEED ROLL (agent confirmed status; fire next call) ─────────────────

    @staticmethod
    async def proceed_roll(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
    ) -> dict:
        await RollService._get_campaign(db, campaign_id, current_user)
        settings_obj = await RollService._get_settings(db, campaign_id)

        if not settings_obj.roll_active:
            raise HTTPException(status_code=400, detail="Roll is not active.")

        settings_obj.roll_paused = False
        settings_obj.roll_paused_at = None
        await db.commit()
        await invalidate_roll_status(current_user.org_id, campaign_id)

        await RollService._advance_roll(db=db, campaign_id=campaign_id, current_user=current_user)

        return await RollService.get_roll_status(db=db, campaign_id=campaign_id, current_user=current_user)

    # ── ADVANCE ROLL (pick next lead and fire call) ───────────────────────────

    @staticmethod
    async def _advance_roll(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
        exclude_lead_id: Optional[UUID] = None,
        previous_call_id: Optional[UUID] = None,
    ) -> None:
        # Feature 021-redis-cache-and-lock Phase 3 (FR-011, FR-012):
        # Per-lead-pick distributed lock. In multi-process operation only one
        # process per campaign may decide to dial the next lead at any moment.
        # Cross-process pause signal (Q4): if roll_paused was flipped to True
        # by another process, exit early without acquiring the lock — the
        # operator's stop/pause click takes effect within one iteration.
        org_id = current_user.org_id
        settings_obj = await RollService._get_settings(db, campaign_id)
        if settings_obj.roll_paused:
            return

        lock_key = _roll_lock_key(org_id, campaign_id)
        token = await lock_service.acquire(lock_key, lease_seconds=ROLL_LOCK_LEASE_SECONDS)

        if token is None:
            if settings.WORKERS > 1:
                # FR-015b runtime auto-pause: cannot guarantee single-writer
                # safety across N>1 processes without the lock. Pause the roll
                # with a derivable pause_reason so the UI surfaces it.
                _record_lock_failure(org_id, campaign_id)
                settings_obj.roll_paused = True
                settings_obj.roll_paused_at = datetime.utcnow()
                await db.commit()
                logger.warning(
                    "roll_auto_paused=coordinator_unavailable org_id=%s campaign_id=%s workers=%d",
                    org_id, campaign_id, settings.WORKERS,
                )
                return
            # WORKERS == 1: tolerate Redis being down — single-writer
            # assumption already holds in single-process operation. The lock
            # is belt-and-suspenders here. Fall through and proceed.
            logger.info(
                "roll_lock_unavailable_falling_through=true org_id=%s campaign_id=%s workers=1",
                org_id, campaign_id,
            )

        # Keep the lease alive for the whole advance. Without this, a slow body
        # (several Twilio round-trips) could outlive the 10 s lease and let a
        # second worker pick the same lead → double dial. The heartbeat only
        # runs when we actually hold the lock (token is not None).
        heartbeat = None
        if token is not None:
            heartbeat = asyncio.create_task(_renew_roll_lock(lock_key, token))
        try:
            await RollService._advance_roll_body(
                db=db,
                campaign_id=campaign_id,
                current_user=current_user,
                exclude_lead_id=exclude_lead_id,
                previous_call_id=previous_call_id,
                settings_obj=settings_obj,
            )
        finally:
            if heartbeat is not None:
                heartbeat.cancel()
                try:
                    await heartbeat
                except asyncio.CancelledError:
                    pass
            if token is not None:
                await lock_service.release(lock_key, token)

    @staticmethod
    async def _advance_roll_body(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
        exclude_lead_id: Optional[UUID],
        previous_call_id: Optional[UUID],
        settings_obj: CampaignSettings,
    ) -> None:
        # Tear down the specific previous conference (if given) so the agent
        # browser isn't stuck in an empty room. We accept an EXPLICIT call_id
        # rather than looking up "most recent" — on a webhook retry, the most
        # recent call is the brand-new one we just fired, and terminating it
        # causes the "2-second second call" bug.
        if previous_call_id:
            await RollService._terminate_roll_conference(previous_call_id)

        next_lead = await RollService._get_next_lead(
            db=db,
            campaign_id=campaign_id,
            current_user=current_user,
            settings_obj=settings_obj,
            exclude_lead_id=exclude_lead_id,
        )

        if not next_lead:
            print(f"✅ Roll completed for campaign {campaign_id} — no more leads")
            settings_obj.roll_active = False
            await db.commit()
            # Roll just went inactive — drop the cached status so the frontend
            # sees roll_active=false on its next poll and tears down promptly.
            await invalidate_roll_status(current_user.org_id, campaign_id)
            return

        await RollService._fire_call(
            db=db,
            lead=next_lead,
            campaign_id=campaign_id,
            current_user=current_user,
            settings_obj=settings_obj,
            agent_identity=str(current_user.user_id),
        )

        await db.commit()
        # New Call row + lead state mutation (last_call_at, tried_to_reach) →
        # dashboard total_calls/total_calls_today and per-campaign overview must invalidate.
        from app.services import dashboard_service
        from app.services.dashboard_service import invalidate_lm_for_campaign
        await dashboard_service.invalidate_for_org_data(current_user.org_id, campaign_id)
        await invalidate_lm_for_campaign(current_user.org_id, campaign_id)
        # Drop the cached roll-status LAST (after commit) so the frontend's
        # immediate call-end poll reads the just-fired next lead instead of the
        # stale 2s-TTL entry — this is the primary fix for the UI lagging behind
        # the audio on auto-advance.
        await invalidate_roll_status(current_user.org_id, campaign_id)
        print(f"📞 Roll next call: {next_lead.name} ({next_lead.phone_number})")

    # ── HANDLE NO-ANSWER (auto-advance without agent confirmation) ────────────

    @staticmethod
    async def handle_no_answer(
        db: AsyncSession,
        call: Call,
    ) -> None:
        """
        Called from the webhook when a roll call ends with no_answer/failed.
        Skips the pause-for-status-confirm step and advances immediately.
        """
        if not call.campaign_id:
            return

        settings_obj = await RollService._get_settings(db, call.campaign_id)
        if not settings_obj.roll_active:
            return

        # Idempotency: if a newer roll call already exists for this campaign,
        # we've already advanced past this failed call. Webhook retries from
        # Twilio (when our handler exceeds the 15s timeout) would otherwise
        # trigger a second advance that kills the just-fired new call and
        # manifests as the "2-second second call" bug.
        newer_result = await db.execute(
            select(Call).where(
                Call.campaign_id == call.campaign_id,
                Call.org_id == call.org_id,
                Call.is_roll == True,
                Call.created_at > call.created_at,
            ).limit(1)
        )
        if newer_result.scalars().first():
            print(f"⏭ Roll already advanced past call {call.call_id} — skipping")
            return

        # Clear any previously paused state — we're taking ownership of the
        # advance directly from the webhook.
        settings_obj.roll_paused = False
        settings_obj.roll_paused_at = None
        await db.commit()

        # Look up the agent user who owns this call so _advance_roll's
        # tenant-scoped queries work correctly.
        user_res = await db.execute(select(User).where(User.user_id == call.user_id))
        current_user = user_res.scalars().first()
        if not current_user:
            print(f"⚠️ Roll no-answer auto-advance: user {call.user_id} not found")
            return

        try:
            # Explicitly exclude the lead we just no-answered so it can never
            # be picked again on this same advance — belt-and-suspenders on
            # top of the MIN_SAME_LEAD_COOLDOWN_SECONDS check.
            await RollService._advance_roll(
                db=db,
                campaign_id=call.campaign_id,
                current_user=current_user,
                exclude_lead_id=call.lead_id,
                previous_call_id=call.call_id,
            )
        except Exception as e:
            print(f"⚠️ Roll no-answer auto-advance error: {e}")

    # ── TERMINATE A SPECIFIC ROLL CONFERENCE ──────────────────────────────────

    @staticmethod
    async def _terminate_roll_conference(call_id: UUID) -> None:
        """
        Kill any still-active conference legs belonging to this specific call.
        Takes an EXPLICIT call_id so webhook retries can't accidentally
        terminate a brand-new conference by picking it up as "most recent".
        """
        conf_name = f"roll_{str(call_id).replace('-', '')}"

        # Twilio's REST client is synchronous; offload the whole teardown
        # (list + per-participant delete) to a worker thread so conference
        # cleanup never blocks the event loop on network round-trips.
        def _drop_conference_participants() -> None:
            twilio = TwilioClient()
            conferences = twilio.client.conferences.list(
                friendly_name=conf_name, status="in-progress"
            )
            for conf in conferences:
                for participant in twilio.client.conferences(conf.sid).participants.list():
                    try:
                        twilio.client.conferences(conf.sid).participants(
                            participant.call_sid
                        ).delete()
                    except Exception as e:
                        print(f"⚠️ Could not drop participant {participant.call_sid}: {e}")

        try:
            await asyncio.to_thread(_drop_conference_participants)
        except Exception as e:
            print(f"⚠️ Conference cleanup error for {conf_name}: {e}")

    # ── HELPERS ───────────────────────────────────────────────────────────────

    @staticmethod
    async def _get_campaign(db, campaign_id, current_user):
        result = await db.execute(
            select(Campaign).where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id,
            )
        )
        campaign = result.scalars().first()
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found.")
        return campaign

    @staticmethod
    async def _get_settings(db, campaign_id):
        result = await db.execute(
            select(CampaignSettings).where(CampaignSettings.campaign_id == campaign_id)
        )
        settings_obj = result.scalars().first()
        if not settings_obj:
            raise HTTPException(status_code=404, detail="Campaign settings not found.")
        return settings_obj

    @staticmethod
    async def _get_next_lead(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
        settings_obj: CampaignSettings,
        exclude_lead_id: Optional[UUID] = None,
    ) -> Optional[Lead]:

        EXCLUDED_STATUSES = {"לא רלוונטי", "עסקה נסגרה", "פגישה", "אל תתקשר"}

        result = await db.execute(
            select(Lead).where(
                Lead.campaign_id == campaign_id,
                Lead.org_id == current_user.org_id,
            )
        )
        all_leads = result.scalars().all()

        now = datetime.utcnow()
        today = now.date()
        cooldown_cutoff = now - timedelta(minutes=settings_obj.cooldown_minutes)
        min_safety_cutoff = now - timedelta(seconds=MIN_SAME_LEAD_COOLDOWN_SECONDS)

        eligible = []
        for lead in all_leads:
            # Hard-exclude the lead that was just dialed (e.g. the one that
            # just no-answered) — regardless of cooldown settings.
            if exclude_lead_id and lead.lead_id == exclude_lead_id:
                continue
            current_status = lead.status.get("current", "ממתין") if lead.status else "ממתין"
            if current_status in EXCLUDED_STATUSES:
                continue
            if lead.tried_to_reach >= settings_obj.max_calls_to_unanswered_lead:
                continue
            if lead.last_call_at and lead.last_call_at > cooldown_cutoff:
                continue
            # Hard safety: never redial the same lead within MIN_SAME_LEAD_COOLDOWN_SECONDS,
            # even if the campaign cooldown is 0. Use >= so the boundary case
            # (last_call_at exactly equal to cutoff) still blocks the redial.
            if lead.last_call_at and lead.last_call_at >= min_safety_cutoff:
                continue
            if current_status in ("ממתין", "לא ענה"):
                eligible.append(lead)
            elif current_status == "פולו אפ":
                if lead.follow_up_date and lead.follow_up_date.date() <= today:
                    eligible.append(lead)

        if not eligible:
            return None

        algorithm = settings_obj.calling_algorithm or "priority"

        if algorithm == "random":
            eligible.sort(key=lambda l: l.created_at)
        elif algorithm == "sequential":
            eligible.sort(key=lambda l: (l.tried_to_reach, l.created_at))
        else:
            def priority_key(lead):
                cs = lead.status.get("current", "ממתין") if lead.status else "ממתין"
                is_followup = (
                    cs == "פולו אפ"
                    and lead.follow_up_date
                    and lead.follow_up_date.date() <= today
                )
                return (
                    0 if is_followup else 1,
                    0 if lead.tried_to_reach == 0 else 1,
                    lead.tried_to_reach,
                    lead.created_at,
                )
            eligible.sort(key=priority_key)

        return eligible[0]

    @staticmethod
    async def _pick_phone_number(settings_obj: CampaignSettings, db: AsyncSession = None) -> str:
        if settings_obj.primary_phone_id and db:
            result = await db.execute(
                select(OrgPhoneNumber).where(
                    OrgPhoneNumber.phone_id == settings_obj.primary_phone_id,
                    OrgPhoneNumber.is_active == True,
                )
            )
            phone = result.scalars().first()
            if phone:
                return phone.phone_number
        return settings.FROM_NUMBER

    @staticmethod
    async def _fire_call(
        db: AsyncSession,
        lead: Lead,
        campaign_id: UUID,
        current_user: User,
        settings_obj: CampaignSettings,
        agent_identity: Optional[str] = None,
    ) -> Call:
        import re

        def to_international(phone: str) -> str:
            cleaned = re.sub(r"[\s\-\.\(\)\/]", "", phone.strip())
            if cleaned.startswith("+972"):
                return cleaned
            if cleaned.startswith("972"):
                return "+" + cleaned
            if cleaned.startswith("0"):
                return "+972" + cleaned[1:]
            return "+972" + cleaned

        from_number = await RollService._pick_phone_number(settings_obj, db=db)
        to_number = to_international(lead.phone_number)

        # ── Create Call record ────────────────────────────────────
        call = Call(
            org_id=current_user.org_id,
            user_id=current_user.user_id,
            campaign_id=campaign_id,
            lead_id=lead.lead_id,
            destination=lead.phone_number,
            direction="outbound",
            status="initiated",
            is_roll=True,
        )
        db.add(call)
        await db.flush()

        # ── Generate unique conference room name ──────────────────
        conf_name = f"roll_{str(call.call_id).replace('-', '')}"

        twilio_client = TwilioClient()

        # Twilio's REST client is synchronous; each calls.create() is a network
        # round-trip that must not block the event loop — offload to a thread.
        if agent_identity:
            # ── Leg 1: Call agent browser ─────────────────────────
            print(f"📲 Calling agent browser: {agent_identity}")
            await asyncio.to_thread(
                twilio_client.client.calls.create,
                to=f"client:{agent_identity}",
                from_=from_number,
                url=f"{settings.BASE_URL}/api/v1/calls/conference-agent?conf={conf_name}&call_id={str(call.call_id)}",
            )

            # ── Leg 2: Call lead phone ────────────────────────────
            print(f"📞 Calling lead: {to_number}")
            twilio_call = await asyncio.to_thread(
                twilio_client.client.calls.create,
                to=to_number,
                from_=from_number,
                url=f"{settings.BASE_URL}/api/v1/calls/conference-lead?conf={conf_name}&call_id={str(call.call_id)}",
                status_callback=f"{settings.BASE_URL}/api/v1/calls/webhook?call_id={str(call.call_id)}",
                status_callback_method="POST",
                status_callback_event=["initiated", "ringing", "answered", "completed"],
                timeout=max(5, settings_obj.ring_timeout_seconds),
            )
        else:
            # ── Fallback: no browser — just record ────────────────
            twilio_call = await asyncio.to_thread(
                twilio_client.client.calls.create,
                to=to_number,
                from_=from_number,
                url=f"{settings.BASE_URL}/api/v1/calls/voice?call_id={str(call.call_id)}",
                status_callback=f"{settings.BASE_URL}/api/v1/calls/webhook?call_id={str(call.call_id)}",
                status_callback_method="POST",
                status_callback_event=["initiated", "ringing", "answered", "completed"],
            )

        call.twilio_sid = twilio_call.sid
        call.status = "ringing"

        lead.tried_to_reach += 1
        lead.sum_calls_performed += 1
        lead.last_call_at = datetime.utcnow()
        lead.number_called_from = from_number
        lead.called_by = current_user.user_id

        print(f"✅ Conference room: {conf_name}")
        return call