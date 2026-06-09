"""Basic unit tests for app.services.realtime_service.

Covers (per spec 020-redis-integration task T022):
  * Each of the five LiveCallEvent Pydantic models accepts a valid payload
    and rejects a missing required field.
  * publish_event returns False when the Redis client is None.
  * channel_name returns the canonical per-org channel string.

No real Redis required.
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, patch

import pytest
from pydantic import ValidationError

from app.services.realtime_service import (
    CallSummaryCompleted,
    CallSummaryStarted,
    CallTranscriptionCompleted,
    CallTranscriptionStarted,
    InboundCallNotification,
    channel_name,
    publish_event,
)


ORG_ID = "11111111-1111-1111-1111-111111111111"
CALL_ID = "22222222-2222-2222-2222-222222222222"
NOTIF_ID = "33333333-3333-3333-3333-333333333333"


def test_channel_name_format():
    assert channel_name(ORG_ID) == f"org:{ORG_ID}:call-events"


def test_transcription_started_valid_and_missing_call_id():
    ok = CallTranscriptionStarted(org_id=ORG_ID, call_id=CALL_ID)
    assert ok.type == "call.transcription.started"
    assert ok.org_id == ORG_ID
    assert ok.call_id == CALL_ID
    assert ok.emitted_at.endswith("Z")

    with pytest.raises(ValidationError):
        CallTranscriptionStarted(org_id=ORG_ID)  # missing call_id


def test_transcription_completed_valid_and_missing_org_id():
    ok = CallTranscriptionCompleted(org_id=ORG_ID, call_id=CALL_ID)
    assert ok.type == "call.transcription.completed"

    with pytest.raises(ValidationError):
        CallTranscriptionCompleted(call_id=CALL_ID)  # missing org_id


def test_summary_started_valid_and_missing_call_id():
    ok = CallSummaryStarted(org_id=ORG_ID, call_id=CALL_ID)
    assert ok.type == "call.summary.started"

    with pytest.raises(ValidationError):
        CallSummaryStarted(org_id=ORG_ID)


def test_summary_completed_valid_and_invalid_status():
    # Since feature 037 (T004) the canonical success value is "available", not "completed".
    for valid in ("available", "empty", "failed", "skipped"):
        ok = CallSummaryCompleted(org_id=ORG_ID, call_id=CALL_ID, summary_status=valid)
        assert ok.type == "call.summary.completed"
        assert ok.summary_status == valid

    # "completed" and other unknown literals must be rejected.
    for invalid in ("completed", "bogus"):
        with pytest.raises(ValidationError):
            CallSummaryCompleted(org_id=ORG_ID, call_id=CALL_ID, summary_status=invalid)


def test_inbound_notification_accepts_call_id_or_unknown_id():
    a = InboundCallNotification(
        org_id=ORG_ID, notification_id=NOTIF_ID, call_id=CALL_ID
    )
    assert a.type == "inbound.call.notification"
    assert a.call_id == CALL_ID
    assert a.unknown_id is None

    b = InboundCallNotification(
        org_id=ORG_ID, notification_id=NOTIF_ID, unknown_id=NOTIF_ID
    )
    assert b.call_id is None
    assert b.unknown_id == NOTIF_ID

    with pytest.raises(ValidationError):
        InboundCallNotification(org_id=ORG_ID)  # missing notification_id


def test_publish_event_returns_false_when_redis_unavailable():
    """publish_event must never raise; must return False when Redis is None."""
    from app.integrations import redis_client

    event = CallTranscriptionStarted(org_id=ORG_ID, call_id=CALL_ID)
    with patch.object(redis_client, "redis", None):
        result = asyncio.run(publish_event(event))
    assert result is False


def test_publish_event_returns_true_on_success():
    """publish_event must call Redis.publish on the canonical channel."""
    from app.integrations import redis_client

    event = CallSummaryCompleted(
        org_id=ORG_ID, call_id=CALL_ID, summary_status="available"
    )
    fake_redis = AsyncMock()
    fake_redis.publish = AsyncMock(return_value=1)

    with patch.object(redis_client, "redis", fake_redis):
        result = asyncio.run(publish_event(event))

    assert result is True
    fake_redis.publish.assert_awaited_once()
    args, _ = fake_redis.publish.call_args
    assert args[0] == channel_name(ORG_ID)
    # Second arg is the JSON payload — must include the type and org_id.
    payload = args[1]
    assert "call.summary.completed" in payload
    assert ORG_ID in payload
