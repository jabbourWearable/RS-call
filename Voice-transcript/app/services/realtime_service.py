"""Realtime service — pub/sub for live call events (feature 020-redis-integration, Phase 1).

Publishes one of five typed events per call lifecycle transition on a per-org
channel ``org:{org_id}:call-events``. The SSE endpoint subscribes and forwards
each message to connected browsers.

Failure mode: if Redis is unavailable, :func:`publish_event` logs at WARNING
and returns ``False``. The database write that produced the event is the
authoritative source of truth; a missed publish degrades to a page-reload or
to the existing polling backstop. Never raises to the caller.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Literal, Optional, Union

from pydantic import BaseModel, Field

from app.integrations import redis_client

logger = logging.getLogger(__name__)


def _now_iso() -> str:
    """UTC ISO-8601 with millisecond precision and Z suffix.

    Matches the contract in ``specs/020-redis-integration/contracts/live-event-payloads.md``.
    """
    now = datetime.now(timezone.utc)
    return now.strftime("%Y-%m-%dT%H:%M:%S.") + f"{now.microsecond // 1000:03d}Z"


def channel_name(org_id: str) -> str:
    """Return the canonical pub/sub channel for an organization."""
    return f"org:{org_id}:call-events"


# ── Payload models ─────────────────────────────────────────────────


class _Envelope(BaseModel):
    org_id: str
    emitted_at: str = Field(default_factory=_now_iso)
    lead_id: Optional[str] = None


class CallTranscriptionStarted(_Envelope):
    type: Literal["call.transcription.started"] = "call.transcription.started"
    call_id: str


class CallTranscriptionCompleted(_Envelope):
    type: Literal["call.transcription.completed"] = "call.transcription.completed"
    call_id: str


class CallSummaryStarted(_Envelope):
    type: Literal["call.summary.started"] = "call.summary.started"
    call_id: str


class CallSummaryCompleted(_Envelope):
    type: Literal["call.summary.completed"] = "call.summary.completed"
    call_id: str
    summary_status: Literal["available", "empty", "failed", "skipped"]


class InboundCallNotification(_Envelope):
    type: Literal["inbound.call.notification"] = "inbound.call.notification"
    notification_id: str
    call_id: Optional[str] = None
    unknown_id: Optional[str] = None


LiveCallEvent = Union[
    CallTranscriptionStarted,
    CallTranscriptionCompleted,
    CallSummaryStarted,
    CallSummaryCompleted,
    InboundCallNotification,
]


# ── Publish ────────────────────────────────────────────────────────


async def publish_event(event: LiveCallEvent) -> bool:
    """Publish ``event`` on its org channel. Never raises.

    Returns ``True`` on a successful publish, ``False`` on validation failure
    or on any Redis-side error (logged at WARNING). Callers MUST NOT treat the
    return value as load-bearing — the database is the authoritative state and
    the polling backstops cover any missed event.
    """
    redis = redis_client.redis
    if redis is None:
        logger.warning(
            "publish_event_skipped reason=redis_unavailable event_type=%s org_id=%s",
            event.type,
            event.org_id,
        )
        return False

    try:
        payload = event.model_dump_json()
        await redis.publish(channel_name(event.org_id), payload)
        logger.info(
            "event_published event_type=%s org_id=%s",
            event.type,
            event.org_id,
        )
        return True
    except Exception as exc:  # noqa: BLE001 — fallback is the goal
        logger.warning(
            "publish_event_failed event_type=%s org_id=%s error=%s",
            event.type,
            event.org_id,
            exc,
        )
        return False
