"""Basic sync tests for feature 037 — watchdog, transient retry, and repair job.

Verifies:
  * summary_watchdog: non-terminal status → sets "failed", invalidates cache, publishes event.
  * summary_watchdog: terminal status → no-op (idempotent).
  * _is_transient_error: httpx timeout → True; generic ValueError → False.
  * summarize_call: transient exception with remaining retries → re-raises for arq.
  * summarize_call: transient exception with exhausted retries → "failed" (no re-raise).
  * repair_stuck_summaries: processes only non-terminal rows; skips already-terminal rows.

No real Redis or DB required.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import httpx

from app import worker


ORG_ID   = "aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa"
CALL_ID  = "bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb"
LEAD_ID  = "cccccccc-cccc-cccc-cccc-cccccccccccc"


def _make_analysis(summary_status: str = "queued", transcription_status: str = "processing",
                   transcript_json=None):
    return SimpleNamespace(
        call_id=CALL_ID,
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
        created_at=None,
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
    @asynccontextmanager
    async def _maker():
        remaining = list(rows)
        session = MagicMock()

        async def _exec(_q):
            obj = remaining.pop(0) if remaining else None
            result = MagicMock()
            result.scalars.return_value.first.return_value = obj
            return result

        async def _exec_all(_q):
            objs = list(remaining)
            remaining.clear()
            result = MagicMock()
            result.scalars.return_value.all.return_value = objs
            return result

        session.execute = AsyncMock(side_effect=_exec)
        session.commit = AsyncMock()
        session.flush = AsyncMock()
        session.rollback = AsyncMock()
        yield session

    return _maker


# ── Watchdog: non-terminal → failed ───────────────────────────────────────────


def test_watchdog_forces_failed_for_non_terminal():
    """summary_watchdog sets status='failed', invalidates cache, publishes event."""
    analysis = _make_analysis(summary_status="queued")
    call_row = _make_call_row()

    # Session reads: analysis (status check), call_row (for org/lead)
    rows = [analysis, call_row]

    publish_mock = AsyncMock(return_value=True)
    invalidate_mock = AsyncMock()

    with patch.object(worker, "async_session_maker", _make_session(rows)), \
         patch.object(worker, "_invalidate_timeline_for_call", invalidate_mock), \
         patch("app.services.realtime_service.publish_event", publish_mock):
        asyncio.run(worker.summary_watchdog({}, CALL_ID))

    assert analysis.summary_status == "failed"
    invalidate_mock.assert_awaited_once()
    publish_mock.assert_awaited_once()
    event = publish_mock.await_args_list[0].args[0]
    assert event.type == "call.summary.completed"
    assert event.summary_status == "failed"
    assert event.lead_id == LEAD_ID


# ── Watchdog: terminal → no-op ────────────────────────────────────────────────


def test_watchdog_noop_for_terminal_status():
    """summary_watchdog does nothing when status is already terminal."""
    for terminal in ("available", "empty", "failed", "skipped"):
        analysis = _make_analysis(summary_status=terminal)
        rows = [analysis]

        publish_mock = AsyncMock(return_value=True)
        invalidate_mock = AsyncMock()

        with patch.object(worker, "async_session_maker", _make_session(rows)), \
             patch.object(worker, "_invalidate_timeline_for_call", invalidate_mock), \
             patch("app.services.realtime_service.publish_event", publish_mock):
            asyncio.run(worker.summary_watchdog({}, CALL_ID))

        invalidate_mock.assert_not_awaited()
        publish_mock.assert_not_awaited()


# ── Transient error classifier ─────────────────────────────────────────────────


def test_is_transient_error_timeout():
    assert worker._is_transient_error(httpx.TimeoutException("timed out"))


def test_is_transient_error_connect_error():
    assert worker._is_transient_error(httpx.ConnectError("refused"))


def test_is_transient_error_rate_limit():
    response = MagicMock()
    response.status_code = 429
    exc = httpx.HTTPStatusError("rate limited", request=MagicMock(), response=response)
    exc.response = response
    assert worker._is_transient_error(exc)


def test_is_transient_error_5xx():
    response = MagicMock()
    response.status_code = 503
    exc = httpx.HTTPStatusError("service unavailable", request=MagicMock(), response=response)
    exc.response = response
    assert worker._is_transient_error(exc)


def test_is_not_transient_error_value_error():
    assert not worker._is_transient_error(ValueError("permanent"))


# ── summarize_call: transient error + retries left → re-raise ─────────────────


def test_summarize_call_reraises_transient_with_retries_left():
    """Transient LLM error with job_try < max_tries must re-raise (let arq retry)."""
    analysis = _make_analysis(summary_status="queued", transcript_json=[{"w": "hi"}])
    call_row = _make_call_row()

    rows = [analysis, call_row, call_row, None, None]

    invalidate_mock = AsyncMock()
    transient_exc = httpx.TimeoutException("timeout")

    llm_mock = MagicMock()
    llm_mock.return_value.analyze_call = AsyncMock(side_effect=transient_exc)

    with patch.object(worker, "async_session_maker", _make_session(rows)), \
         patch.object(worker, "_invalidate_timeline_for_call", invalidate_mock), \
         patch("app.services.realtime_service.publish_event", AsyncMock()), \
         patch("app.services.llm_service.LLMService", llm_mock):
        with pytest.raises(httpx.TimeoutException):
            # job_try=1, max_tries=3 → should re-raise
            asyncio.run(worker.summarize_call({"job_try": 1}, CALL_ID))


# ── summarize_call: transient error + retries exhausted → failed ──────────────


def test_summarize_call_fails_permanently_when_retries_exhausted():
    """Transient error at max_tries must persist 'failed' rather than re-raising."""
    # Both sessions (metadata load + terminal write) share the same row list via
    # _make_session, so each session starts from the beginning of rows.
    analysis = _make_analysis(summary_status="queued", transcript_json=[{"w": "hi"}])
    call_row = _make_call_row()

    rows = [analysis, call_row, call_row, None, None]

    invalidate_mock = AsyncMock()
    publish_mock = AsyncMock(return_value=True)
    transient_exc = httpx.TimeoutException("timeout")

    llm_mock = MagicMock()
    llm_mock.return_value.analyze_call = AsyncMock(side_effect=transient_exc)

    with patch.object(worker, "async_session_maker", _make_session(rows)), \
         patch.object(worker, "_invalidate_timeline_for_call", invalidate_mock), \
         patch("app.services.realtime_service.publish_event", publish_mock), \
         patch("app.services.llm_service.LLMService", llm_mock):
        # job_try == max_tries → should NOT re-raise, should set failed
        asyncio.run(worker.summarize_call({"job_try": worker.WorkerSettings.max_tries}, CALL_ID))

    # The second session re-fetches the same mocked analysis object and mutates it.
    assert analysis.summary_status == "failed"
    publish_mock.assert_awaited()


# ── repair_stuck_summaries: only processes non-terminal ≤7-day rows ───────────


def test_repair_skips_already_terminal_rows():
    """repair_stuck_summaries skips rows that became terminal between the bulk scan and
    the per-row re-check (idempotency guarantee)."""
    # The bulk scan returns one row that appears non-terminal…
    stuck = _make_analysis(summary_status="queued", transcription_status="processing")

    # …but the per-row re-check session returns it as already terminal.
    terminal = _make_analysis(summary_status="available")

    bulk_session_rows = [stuck]   # simulate the bulk select
    recheck_session_rows = [terminal]  # per-row re-check session

    call_count = 0

    @asynccontextmanager
    async def _session_factory():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            # Bulk select session
            session = MagicMock()
            result = MagicMock()
            result.scalars.return_value.all.return_value = bulk_session_rows
            session.execute = AsyncMock(return_value=result)
            session.commit = AsyncMock()
        else:
            # Per-row re-check session
            session = MagicMock()
            remaining = list(recheck_session_rows)

            async def _exec(_q):
                obj = remaining.pop(0) if remaining else None
                result = MagicMock()
                result.scalars.return_value.first.return_value = obj
                return result

            session.execute = AsyncMock(side_effect=_exec)
            session.commit = AsyncMock()
        yield session

    invalidate_mock = AsyncMock()
    publish_mock = AsyncMock(return_value=True)

    with patch.object(worker, "async_session_maker", _session_factory), \
         patch.object(worker, "_invalidate_timeline_for_call", invalidate_mock), \
         patch("app.services.realtime_service.publish_event", publish_mock):
        asyncio.run(worker.repair_stuck_summaries({}, max_age_days=7))

    # Terminal row must not have been modified or had events published.
    assert terminal.summary_status == "available"
    invalidate_mock.assert_not_awaited()
    publish_mock.assert_not_awaited()
