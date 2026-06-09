"""Basic sync tests for feature 037 — post-call AI summary cache invalidation.

Verifies:
  * summarize_call calls invalidate_lm_for_lead(org_id, lead_id) after the
    terminal DB write when a lead_id is linked to the call.
  * summarize_call does NOT call invalidate_lm_for_lead when lead_id is None.
  * The transcription-failure path sets a terminal summary_status and
    publishes a call.summary.completed event.
  * summarize_call with no transcript segments sets summary_status="empty"
    and publishes the completion event.

No real Redis or DB required.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, call, patch

from app import worker


ORG_ID   = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CALL_ID  = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
LEAD_ID  = "cccccccc-cccc-cccc-cccc-cccccccccccc"
CALL_UUID_STR = CALL_ID  # same value, alias for clarity


def _make_analysis(summary_status: str = "queued", transcript_json=None,
                   transcription_status: str = "processing"):
    return SimpleNamespace(
        summary_status=summary_status,
        transcription_status=transcription_status,
        transcript_json=transcript_json,
        summary=None,
        summary_sections=None,
        sentiment=None,
        key_points=None,
        next_action=None,
        prompt_version_used=None,
        input_tokens=None,
        output_tokens=None,
        updated_at=None,
    )


def _make_call_row(lead_id=LEAD_ID):
    return SimpleNamespace(
        org_id=ORG_ID,
        call_id=CALL_ID,
        lead_id=lead_id,
        campaign_id=None,
        user_id=None,
        destination=None,
        duration=None,
    )


def _make_session(rows: list):
    """Return an async_session_maker that serves *rows* in order per .execute() call."""

    @asynccontextmanager
    async def _maker():
        remaining = list(rows)
        session = MagicMock()

        async def _exec(_q):
            obj = remaining.pop(0) if remaining else None
            result = MagicMock()
            result.scalars.return_value.first.return_value = obj
            return result

        session.execute = AsyncMock(side_effect=_exec)
        session.commit = AsyncMock()
        session.flush = AsyncMock()
        session.rollback = AsyncMock()
        yield session

    return _maker


def _good_insights() -> dict:
    return {
        "summary_status": "available",
        "summary_sections": {"purpose": "test"},
        "summary": "Summary text",
        "sentiment": "positive",
        "key_points": [],
        "next_action": None,
        "prompt_version_used": "default",
        "input_tokens": 100,
        "output_tokens": 50,
    }


# ── T013-A: invalidate_lm_for_lead called when lead_id is set ──────────────


def test_summarize_call_invalidates_cache_when_lead_linked():
    """Terminal write → invalidate_lm_for_lead(org_id, lead_id) called once."""
    analysis = _make_analysis(summary_status="queued", transcript_json=[{"w": "hello"}])
    call_row = _make_call_row(lead_id=LEAD_ID)

    # Queue: idempotency check reads analysis, then various metadata reads.
    rows = [analysis, call_row, call_row, None, None, analysis]

    publish_mock = AsyncMock(return_value=True)
    invalidate_mock = AsyncMock()
    invalidate_timeline_mock = AsyncMock()

    insights = _good_insights()
    llm_mock = MagicMock()
    llm_mock.return_value.analyze_call = AsyncMock(return_value=insights)

    with patch.object(worker, "async_session_maker", _make_session(rows)), \
         patch.object(worker, "invalidate_lm_for_lead", invalidate_mock), \
         patch.object(worker, "_invalidate_timeline_for_call", invalidate_timeline_mock), \
         patch("app.services.realtime_service.publish_event", publish_mock), \
         patch("app.services.llm_service.LLMService", llm_mock):
        asyncio.run(worker.summarize_call({}, CALL_ID))

    # invalidate_lm_for_lead must have been called with the org + lead IDs.
    invalidate_mock.assert_awaited()
    call_args = invalidate_mock.await_args_list
    assert any(
        c.args == (ORG_ID, LEAD_ID) or c.kwargs.get("lead_id") == LEAD_ID
        for c in call_args
    ), f"Expected invalidate_lm_for_lead({ORG_ID!r}, {LEAD_ID!r}), got: {call_args}"


# ── T013-B: invalidation skipped when lead_id is None ──────────────────────


def test_summarize_call_skips_invalidation_when_no_lead():
    """When call has no lead_id, invalidate_lm_for_lead must NOT be called."""
    analysis = _make_analysis(summary_status="queued", transcript_json=[{"w": "hi"}])
    call_row = _make_call_row(lead_id=None)

    rows = [analysis, call_row, call_row, None, None, analysis]

    publish_mock = AsyncMock(return_value=True)
    invalidate_mock = AsyncMock()
    invalidate_timeline_mock = AsyncMock()

    insights = _good_insights()
    llm_mock = MagicMock()
    llm_mock.return_value.analyze_call = AsyncMock(return_value=insights)

    with patch.object(worker, "async_session_maker", _make_session(rows)), \
         patch.object(worker, "invalidate_lm_for_lead", invalidate_mock), \
         patch.object(worker, "_invalidate_timeline_for_call", invalidate_timeline_mock), \
         patch("app.services.realtime_service.publish_event", publish_mock), \
         patch("app.services.llm_service.LLMService", llm_mock):
        asyncio.run(worker.summarize_call({}, CALL_ID))

    invalidate_mock.assert_not_awaited()


# ── T013-C: transcription failure → terminal status + completion event ──────


def test_transcription_failure_sets_terminal_status_and_publishes():
    """AWS FAILED status → summary_status='failed' written + completion event published."""
    analysis = _make_analysis(summary_status="queued")
    call_row = _make_call_row(lead_id=LEAD_ID)

    # _get_call_org_id and the lead_id init query inside the initial session block.
    rows = [analysis, call_row, call_row]

    set_status_mock = AsyncMock()
    invalidate_timeline_mock = AsyncMock()
    publish_mock = AsyncMock(return_value=True)

    transcribe_client = MagicMock()
    transcribe_client.get_job_result = MagicMock(return_value={"status": "FAILED"})

    with patch.object(worker, "async_session_maker", _make_session(rows)), \
         patch.object(worker, "_set_analysis_status", set_status_mock), \
         patch.object(worker, "_invalidate_timeline_for_call", invalidate_timeline_mock), \
         patch("app.services.realtime_service.publish_event", publish_mock), \
         patch.object(worker, "TranscribeClient", lambda: transcribe_client), \
         patch("asyncio.sleep", AsyncMock()):
        asyncio.run(worker.transcribe_call({}, CALL_ID, "job_test"))

    # _set_analysis_status must include summary_status="failed".
    set_status_mock.assert_awaited()
    status_calls = set_status_mock.await_args_list
    terminal_call = next(
        (c for c in status_calls if c.kwargs.get("summary_status") == "failed"), None
    )
    assert terminal_call is not None, (
        f"Expected _set_analysis_status(summary_status='failed'), got: {status_calls}"
    )

    # publish_event must emit call.summary.completed with summary_status='failed'.
    publish_mock.assert_awaited()
    published_events = [c.args[0] for c in publish_mock.await_args_list]
    completed_events = [e for e in published_events if e.type == "call.summary.completed"]
    assert completed_events, "Expected a call.summary.completed event to be published"
    assert completed_events[0].summary_status == "failed"


# ── T013-D: no-segments path → empty status + completion event ─────────────


def test_summarize_call_empty_when_no_segments():
    """Transcript with no segments → summary_status='empty', completion event published."""
    analysis = _make_analysis(summary_status="queued", transcript_json=[])
    call_row = _make_call_row(lead_id=LEAD_ID)

    # Reads: analysis (idempotency), call_row for org_id, call_row for lead_id.
    rows = [analysis, call_row, call_row]

    publish_mock = AsyncMock(return_value=True)
    invalidate_timeline_mock = AsyncMock()

    with patch.object(worker, "async_session_maker", _make_session(rows)), \
         patch.object(worker, "_invalidate_timeline_for_call", invalidate_timeline_mock), \
         patch("app.services.realtime_service.publish_event", publish_mock):
        asyncio.run(worker.summarize_call({}, CALL_ID))

    # publish_event must emit call.summary.completed with summary_status='empty'.
    publish_mock.assert_awaited()
    published_events = [c.args[0] for c in publish_mock.await_args_list]
    completed_events = [e for e in published_events if e.type == "call.summary.completed"]
    assert completed_events, "Expected a call.summary.completed event to be published"
    assert completed_events[0].summary_status == "empty"
