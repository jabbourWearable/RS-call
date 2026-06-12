from datetime import datetime, timedelta
from uuid import UUID
import asyncio
import re
import httpx
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from typing import Optional, List, Dict

from app.models.base import Call, Lead, Campaign, CampaignSettings, User, CallAnalysis, OrgPhoneNumber, LeadStatusHistory, Organization
from app.services import dashboard_service
from app.services import plan_service
from app.core import plans
from app.services.transcibe_service import TranscribeService
from app.services.llm_service import LLMService
from app.integrations.twilio_client import TwilioClient
from app.integrations.aws_transcribe import TranscribeClient
from app.core.config import settings
from app.core.twilio_signature import verify_twilio_account
from app.integrations import redis_client as _redis_client


# Terminal call states. Once a call reaches one of these, a status callback
# (a legitimate retry, or a replayed/forged one) must not rewrite its status or
# re-drive roll auto-advance — both are at-most-once per call, and Call.duration
# is what billing sums. See CallService.handle_webhook for the idempotency gate.
_FINALIZED_STATUSES = {"completed", "no_answer", "failed"}

# CR-3 — recording-webhook hardening.
#
# The recording download below authenticates with the *master* Twilio credential,
# and `RecordingUrl` / `RecordingSid` arrive from a callback whose contents an
# attacker can forge or replay. Two allow-lists gate that untrusted input before
# it is used:
#
# Only ever hand the master credential to Twilio's own API host. Requiring this
# exact prefix rejects http://, a bare metadata IP like 169.254.169.254 (SSRF),
# "https://api.twilio.com@evil.host/" (credentials in userinfo), and look-alikes
# such as "api.twilio.com.evil.host" — in all of those the character right after
# "api.twilio.com" is not "/", so the prefix does not match.
_TWILIO_RECORDING_URL_PREFIX = "https://api.twilio.com/"

# A Twilio Recording SID is an immutable, well-known shape: the literal prefix
# "RE" followed by exactly 32 hex characters. Accepting only this shape before
# the SID is used as a /tmp filename (or persisted) means it can never smuggle a
# "/", a ".." segment, or an absolute path into the file write (path traversal).
_RECORDING_SID_RE = re.compile(r"^RE[0-9a-fA-F]{32}$")


def _write_file(path: str, content: bytes) -> None:
    """Blocking file write, isolated so callers can run it via
    ``asyncio.to_thread`` and keep the event loop unblocked."""
    with open(path, "wb") as f:
        f.write(content)


# =========================
# Utility: Phone Formatter
# =========================

def to_international(phone: str, country_code: str = "+972") -> str:
    """
    Ensures phone numbers are in E.164 format for Twilio.
    Example: 0501234567 -> +972501234567
    """
    if not phone:
        raise ValueError("Phone number is empty.")

    cleaned = re.sub(r"[\s\-\.\(\)\/]", "", phone.strip())

    if cleaned.startswith("+"):
        return cleaned
    if cleaned.startswith("972"):
        return "+" + cleaned
    if cleaned.startswith("0"):
        return country_code + cleaned[1:]

    return country_code + cleaned


# =========================
# CallService
# =========================

class CallService:

    # ── 1. START OUTBOUND CALL ───────────────────────────────────────────────

    @staticmethod
    async def start_call(
        db: AsyncSession,
        lead_id: UUID,
        campaign_id: UUID,
        current_user: User,
    ) -> dict:
        # Fetch Lead & Campaign with Organization Guard
        lead_result = await db.execute(
            select(Lead).where(
                Lead.lead_id == lead_id, 
                Lead.campaign_id == campaign_id,
                Lead.org_id == current_user.org_id
            )
        )
        lead = lead_result.scalars().first()
        
        camp_result = await db.execute(
            select(Campaign).where(
                Campaign.campaign_id == campaign_id, 
                Campaign.org_id == current_user.org_id
            )
        )
        campaign = camp_result.scalars().first()

        if not lead or not campaign:
            raise HTTPException(status_code=404, detail="Lead or Campaign not found.")

        # Plan gate: a Free org that has used its 50-minute allowance is blocked
        # from starting new outbound calls (feature 032, FR-005). No-op for paid.
        org_result = await db.execute(
            select(Organization).where(Organization.org_id == current_user.org_id)
        )
        org = org_result.scalars().first()
        if org:
            await plan_service.assert_can_start_call(db, org)

        # Get Caller ID from Settings
        settings_result = await db.execute(
            select(CampaignSettings).where(CampaignSettings.campaign_id == campaign_id)
        )
        camp_settings = settings_result.scalars().first()

        # Initialize Call Record
        call = Call(
            org_id=current_user.org_id,
            user_id=current_user.user_id,
            campaign_id=campaign_id,
            lead_id=lead_id,
            destination=lead.phone_number,
            status="initiated",
        )
        db.add(call)
        await db.flush()

        try:
            twilio = TwilioClient()
            from_number = settings.FROM_NUMBER
            if camp_settings and camp_settings.primary_phone_id:
                phone_result = await db.execute(
                    select(OrgPhoneNumber).where(
                        OrgPhoneNumber.phone_id == camp_settings.primary_phone_id,
                        OrgPhoneNumber.is_active == True,
                    )
                )
                org_phone = phone_result.scalars().first()
                if org_phone:
                    from_number = org_phone.phone_number
            to_number = to_international(lead.phone_number)

            # ── Conference bridge — same pattern as roll ──────────
            conf_name = f"manual_{str(call.call_id).replace('-', '')}"
            agent_identity = str(current_user.user_id)

            # Leg 1: Call the agent's browser into the conference.
            # Twilio's REST client is synchronous — offload to a worker thread
            # so the network round-trip never blocks the event loop.
            print(f"📲 Calling agent browser: {agent_identity}")
            await asyncio.to_thread(
                twilio.client.calls.create,
                to=f"client:{agent_identity}",
                from_=from_number,
                url=f"{settings.BASE_URL}/api/v1/calls/conference-agent?conf={conf_name}&call_id={str(call.call_id)}",
            )

            # Leg 2: Call the lead's phone into the same conference
            print(f"📞 Calling lead: {to_number}")
            twilio_call = await asyncio.to_thread(
                twilio.client.calls.create,
                to=to_number,
                from_=from_number,
                url=f"{settings.BASE_URL}/api/v1/calls/conference-lead?conf={conf_name}&call_id={str(call.call_id)}",
                status_callback=f"{settings.BASE_URL}/api/v1/calls/webhook?call_id={str(call.call_id)}",
                status_callback_method="POST",
                status_callback_event=["initiated", "ringing", "answered", "completed"],
            )

            print(f"✅ Conference room: {conf_name}")

            call.twilio_sid = twilio_call.sid
            call.status = "ringing"

            # Manual single-lead call — only track who/when
            # (tried_to_reach & sum_calls_performed are only incremented by roll calls)
            lead.last_call_at = datetime.utcnow()
            lead.called_by = current_user.user_id

            await db.commit()
            # New Call row → dashboard total_calls and total_calls_today tick.
            await dashboard_service.invalidate_for_org_data(current_user.org_id, campaign_id)

            return {
                "call_id": str(call.call_id),
                "status": "ringing",
                "to": to_number,
                "lead_name": lead.name
            }

        except HTTPException:
            await db.rollback()
            raise
        except Exception as e:
            await db.rollback()
            import traceback
            traceback.print_exc()
            print(f"❌ start_call failed: {e!r}")
            # TODO(debug): surface the real cause in the response while we
            # diagnose the prod 500. Revert `detail` to a generic message
            # once the root cause is fixed.
            raise HTTPException(
                status_code=500,
                detail=f"Failed to initiate call: {type(e).__name__}: {e}",
            )

    # ── 2. HANDLE STATUS WEBHOOK ─────────────────────────────────────────────

    @staticmethod
    async def handle_webhook(
        db: AsyncSession,
        form_data: dict
    ) -> dict:
        # Defense-in-depth: confirm the callback is from our Twilio account
        # (signature verification at the route is the primary gate).
        verify_twilio_account(form_data)

        call_sid = form_data.get("CallSid")
        call_status = form_data.get("CallStatus")
        call_duration = form_data.get("CallDuration", 0)
        internal_call_id = form_data.get("internal_call_id")

        call = None
        if internal_call_id:
            result = await db.execute(select(Call).where(Call.call_id == UUID(internal_call_id)))
            call = result.scalars().first()
            # The status_callback URL embeds our internal call_id, but the
            # CallSid is set on the row at call creation. Reject a callback that
            # pairs a known (attacker-guessable) call_id with a CallSid that
            # belongs to a different call — no cross-call/cross-org writes.
            if call is not None and call.twilio_sid and call_sid and call.twilio_sid != call_sid:
                print(
                    f"⚠️ webhook call_id/CallSid mismatch internal={internal_call_id} "
                    f"sid={call_sid} expected={call.twilio_sid}"
                )
                return {"status": "ignored", "reason": "CallSid does not match call"}

        if not call and call_sid:
            result = await db.execute(select(Call).where(Call.twilio_sid == call_sid))
            call = result.scalars().first()

        if not call:
            return {"status": "ignored", "reason": "Call not found"}

        # Idempotency / replay guard: once a call is finalized its status is
        # locked and roll auto-advance has already fired. A replayed or forged
        # callback must not rewrite that. We still backfill the billed duration
        # exactly once (e.g. an agent-initiated hangup marks the call completed
        # before Twilio reports the final CallDuration), but never overwrite a
        # duration we already have — that closes the inflate/zero-billing vector.
        if call.status in _FINALIZED_STATUSES:
            if call_duration and not call.duration:
                call.duration = int(call_duration)
                await db.commit()
            return {"status": "ignored", "reason": "Call already finalized", "call_id": str(call.call_id)}

        status_map = {
            "initiated":   "initiated",
            "ringing":     "ringing",
            "in-progress": "in_progress",
            "completed":   "completed",
            "failed":      "failed",
            "busy":        "no_answer",
            "no-answer":   "no_answer",
            "canceled":    "failed",
        }

        new_status = status_map.get(call_status, call_status)
        call.status = new_status

        if call_duration:
            call.duration = int(call_duration)

        await db.commit()

        is_ended = new_status in ["completed", "no_answer", "failed"]
        if getattr(call, "is_roll", False) and is_ended:
            try:
                from app.services.roll_service import RollService

                # Auto-set "לא ענה" for unanswered roll calls
                if new_status in ("no_answer", "failed") and call.lead_id:
                    lead_res = await db.execute(select(Lead).where(Lead.lead_id == call.lead_id))
                    lead = lead_res.scalars().first()
                    if lead:
                        current_status = lead.status.get("current", "ממתין") if lead.status else "ממתין"
                        if current_status in ("ממתין", "לא ענה"):
                            options = lead.status.get("options", []) if lead.status else []
                            lead.status = {"current": "לא ענה", "options": options}
                            db.add(LeadStatusHistory(
                                lead_id=lead.lead_id,
                                org_id=lead.org_id,
                                user_id=call.user_id,
                                old_status=current_status,
                                new_status="לא ענה",
                            ))
                            await db.commit()

                if call.campaign_id:
                    # No-answer / failed: auto-advance immediately so the agent
                    # doesn't have to click "continue". Answered calls still
                    # pause so the agent can confirm the outcome status.
                    if new_status in ("no_answer", "failed"):
                        await RollService.handle_no_answer(db=db, call=call)
                    else:
                        await RollService.pause_roll(db=db, campaign_id=call.campaign_id, org_id=call.org_id)

            except Exception as e:
                print(f"⚠️ Roll Error: {e}")

        return {"status": "updated", "call_id": str(call.call_id)}

    # ── 3. HANDLE RECORDING WEBHOOK (FIXED) ──────────────────────────────────

    @staticmethod
    async def handle_recording_webhook(
        db: AsyncSession, 
        form_data: dict, 
        call_id: Optional[UUID] = None  # Receives UUID from router
    ) -> dict:
        print(f'--- Processing recording for call_id: {call_id}')

        # Defense-in-depth: confirm the callback is from our Twilio account
        # (signature verification at the route is the primary gate).
        verify_twilio_account(form_data)

        recording_url = form_data.get("RecordingUrl")
        recording_sid = form_data.get("RecordingSid")
        call_sid = form_data.get("CallSid")

        if not recording_url:
            return {"status": "error", "message": "No recording URL"}

        # ─── SSRF / master-credential-exfil guard (CR-3) ──────────────────────
        # `recording_url` is attacker-controllable on a forged/replayed callback,
        # and the download below sends the master Twilio credential. Only hand
        # that credential to Twilio's API host — anything else (an attacker host,
        # http://, or a metadata IP such as 169.254.169.254) is refused here,
        # before any request is made.
        if not recording_url.startswith(_TWILIO_RECORDING_URL_PREFIX):
            print(f"⚠️ recording-webhook rejected non-Twilio RecordingUrl: {recording_url!r}")
            return {"status": "ignored", "reason": "RecordingUrl is not a Twilio API URL"}

        # ─── Path-traversal guard (CR-3) ──────────────────────────────────────
        # `recording_sid` is persisted and used to build the /tmp filename below.
        # Accept only the exact Twilio SID shape so it can never carry "/", "..",
        # or an absolute path into the file write.
        if not recording_sid or not _RECORDING_SID_RE.match(recording_sid):
            print(f"⚠️ recording-webhook rejected malformed RecordingSid: {recording_sid!r}")
            return {"status": "ignored", "reason": "Invalid RecordingSid format"}

        if not call_id:
            print("⚠️ Webhook received without call_id parameter.")
            return {"status": "ignored", "reason": "No call_id provided"}

        # ─── 1. STRICT INTERNAL LOOKUP ────────────────────────────────────────
        # We only look up by our primary key (UUID)
        result = await db.execute(select(Call).where(Call.call_id == call_id))
        call = result.scalars().first()

        if not call:
            print(f"⚠️ Call record not found in DB for UUID: {call_id}")
            return {"status": "ignored", "reason": "Call not found"}

        # Reject a known (attacker-guessable) call_id paired with a CallSid that
        # belongs to a different call — no cross-call/cross-org attribution of a
        # recording/transcription.
        if call.twilio_sid and call_sid and call.twilio_sid != call_sid:
            print(
                f"⚠️ recording-webhook call_id/CallSid mismatch call_id={call_id} "
                f"sid={call_sid} expected={call.twilio_sid}"
            )
            return {"status": "ignored", "reason": "CallSid does not match call"}
        # ──────────────────────────────────────────────────────────────────────

        # Save the Twilio Recording SID to our record
        call.recording_sid = recording_sid
        await db.flush()

        # Download MP3 from Twilio
        temp_path = f"/tmp/{recording_sid}.mp3"
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.get(
                f"{recording_url}.mp3", 
                auth=(settings.TWILIO_ACCOUNT_SID, settings.TWILIO_AUTH_TOKEN)
            )
            if resp.status_code == 200:
                # Blocking disk write — offload so the event loop stays free
                # while the (potentially large) MP3 is flushed to /tmp.
                await asyncio.to_thread(_write_file, temp_path, resp.content)
            else:
                return {"status": "failed", "reason": "MP3 download failed"}

        # Start Transcription Job
        try:
            transcribe_service = TranscribeService()
            aws_res = await transcribe_service.transcribe_audio_file(temp_path)
            
            # Upsert CallAnalysis record
            analysis_res = await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call.call_id))
            analysis = analysis_res.scalars().first()

            if not analysis:
                analysis = CallAnalysis(call_id=call.call_id)
                db.add(analysis)

            analysis.job_name = aws_res.get("job_name")
            analysis.s3_uri = aws_res.get("s3_uri")
            analysis.transcription_status = "processing"
            if analysis.summary_status not in {"available", "empty", "failed", "skipped"}:
                analysis.summary_status = "queued"

            await db.commit()

            # Invalidate the timeline cache so the loading entry is visible immediately.
            if call.lead_id is not None:
                await dashboard_service.invalidate_lm_for_lead(
                    str(call.org_id), str(call.lead_id)
                )

            # Enqueue the 8-minute watchdog. Deterministic _job_id makes it idempotent.
            if _redis_client.arq_pool is not None:
                try:
                    await _redis_client.arq_pool.enqueue_job(
                        "summary_watchdog",
                        str(call.call_id),
                        _defer_by=timedelta(minutes=8),
                        _job_id=f"summary_watchdog:{call.call_id}",
                    )
                except Exception:  # noqa: BLE001
                    pass  # watchdog is best-effort; do not fail the webhook

            # RETURN FOR ROUTER: These keys trigger the background_tasks.add_task
            return {
                "status": "processing",
                "transcription_job": analysis.job_name,
                "call_id": str(call.call_id)
            }
        except Exception as e:
            print(f"❌ Transcription Start Error: {e}")
            await db.rollback()
            return {"status": "error"}
    # ── 4. GET CALL STATUS & SYNC ANALYSIS ──────────────────────────────────

    @staticmethod
    async def get_call_status(db: AsyncSession, call_id: UUID, current_user: User) -> dict:
        result = await db.execute(
            select(Call).where(Call.call_id == call_id, Call.org_id == current_user.org_id)
        )
        call = result.scalars().first()
        if not call:
            raise HTTPException(status_code=404, detail="Call not found.")

        analysis_result = await db.execute(select(CallAnalysis).where(CallAnalysis.call_id == call_id))
        analysis = analysis_result.scalars().first()

        if analysis and analysis.transcription_status in ["queued", "processing"] and analysis.job_name:
            try:
                t_client = TranscribeClient()
                # boto3 get_transcription_job is synchronous — offload it.
                job_info = await asyncio.to_thread(t_client.get_job_result, analysis.job_name)

                if job_info.get("status") == "COMPLETED":
                    data = await t_client.download_transcript_with_speakers(job_info["url"])
                    
                    analysis.transcript = data["plain_text"]
                    analysis.transcript_json = data["segments"]
                    analysis.transcription_status = "completed"

                    if data["segments"]:
                        prompt_override = None
                        campaign_name = ""
                        if call.campaign_id:
                            cs_result = await db.execute(
                                select(CampaignSettings).where(
                                    CampaignSettings.campaign_id == call.campaign_id
                                )
                            )
                            cs = cs_result.scalars().first()
                            if cs and cs.summary_prompt_override:
                                prompt_override = cs.summary_prompt_override

                            camp_result = await db.execute(
                                select(Campaign).where(Campaign.campaign_id == call.campaign_id)
                            )
                            camp = camp_result.scalars().first()
                            if camp:
                                campaign_name = camp.name or ""

                        agent_name = ""
                        user_result = await db.execute(select(User).where(User.user_id == call.user_id))
                        user_row = user_result.scalars().first()
                        if user_row:
                            agent_name = user_row.full_name or ""

                        customer_name = ""
                        if call.lead_id:
                            lead_result = await db.execute(select(Lead).where(Lead.lead_id == call.lead_id))
                            lead_row = lead_result.scalars().first()
                            if lead_row and lead_row.name:
                                customer_name = lead_row.name
                        if not customer_name and call.destination:
                            customer_name = call.destination

                        call_duration_str = (
                            f"{call.duration // 60:02d}:{call.duration % 60:02d}"
                            if call.duration else ""
                        )

                        # Plan gate (feature 032) + Free-minute cap (feature 036):
                        # skip the AI summary when the plan disallows it OR when a
                        # Free org has exhausted its 30 free minutes (AI paused).
                        _plan = (await db.execute(
                            select(Organization.plan).where(Organization.org_id == call.org_id)
                        )).scalar()
                        _summary_blocked = not plans.allows_summary(_plan)
                        if not _summary_blocked:
                            _summary_blocked = await plan_service.ai_blocked_for_org_id(db, call.org_id)
                        if _summary_blocked:
                            analysis.summary_status = "skipped"
                        else:
                            analysis.summary_status = "generating"
                            llm = LLMService(model="quality")
                            insights = await llm.analyze_call(
                                data["segments"],
                                prompt_override=prompt_override,
                                agent_name=agent_name,
                                customer_name=customer_name,
                                campaign_name=campaign_name,
                                call_duration=call_duration_str,
                            )

                            analysis.summary_sections    = insights.get("summary_sections")
                            analysis.summary_status      = insights.get("summary_status", "failed")
                            analysis.prompt_version_used = insights.get("prompt_version_used")
                            analysis.summary             = insights.get("summary")
                            analysis.sentiment           = insights.get("sentiment")
                            analysis.key_points          = insights.get("key_points")
                            analysis.next_action         = insights.get("next_action")
                            analysis.input_tokens        = insights.get("input_tokens")
                            analysis.output_tokens       = insights.get("output_tokens")

                    analysis.updated_at = datetime.utcnow()
                    await db.commit()

                elif job_info.get("status") == "FAILED":
                    analysis.transcription_status = "failed"
                    await db.commit()

            except Exception as e:
                print(f"⚠️ Sync/Analysis Error: {e}")

        return {
            "call_id": str(call.call_id),
            "twilio_sid": call.twilio_sid,
            "status": call.status,
            "duration": call.duration,
            "destination": call.destination,
            "recording_url": (
                f"https://api.twilio.com/2010-04-01/Accounts/{settings.TWILIO_ACCOUNT_SID}/Recordings/{call.recording_sid}.mp3"
                if call.recording_sid else None
            ),
            "analysis": {
                "status": analysis.transcription_status,
                "transcript": analysis.transcript,
                "transcript_json": analysis.transcript_json,
                "summary_sections": analysis.summary_sections,
                "summary_status": analysis.summary_status,
                "prompt_version_used": analysis.prompt_version_used,
                "insights": {
                    "summary": analysis.summary,
                    "sentiment": analysis.sentiment,
                    "key_points": analysis.key_points,
                    "next_action": analysis.next_action,
                }
            } if analysis else None
        }