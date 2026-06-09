"""Basic unit tests for arq job idempotency (spec 020-redis-integration task T023).

Covers:
  * summarize_call returns early (no Groq call, no second event) when
    CallAnalysis.summary_status is already a terminal value on entry.
  * transcribe_call returns early when transcription_status is already
    "completed" and only re-enqueues the summarize follow-up (no double
    publish of transcription.completed).

These tests stub the DB session and the Groq client. No real Redis or DB.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app import worker


ORG_ID = "11111111-1111-1111-1111-111111111111"
CALL_ID = "22222222-2222-2222-2222-222222222222"


def _stub_analysis_with_status(transcription_status: str = "", summary_status: str = ""):
    return SimpleNamespace(
        transcription_status=transcription_status,
        summary_status=summary_status,
        transcript=None,
        transcript_json=None,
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


def _patch_session(analysis, call_row=None):
    """Return a context manager that yields a stub AsyncSession.

    The stub responds to .execute(...).scalars().first() with the supplied
    object, in a single-call sequence. Real DB sessions return different rows
    per query; the tests below only need one or two reads.
    """

    @asynccontextmanager
    async def _maker():
        session = MagicMock()
        scalars = MagicMock()
        rows = [analysis, call_row, call_row, call_row]  # analysis(idempotency), call×3

        async def _exec(_q):
            r = rows.pop(0) if rows else None
            scalars.first = MagicMock(return_value=r)
            result_obj = MagicMock()
            result_obj.scalars = MagicMock(return_value=scalars)
            return result_obj

        session.execute = AsyncMock(side_effect=_exec)
        session.commit = AsyncMock()
        session.flush = AsyncMock()
        session.rollback = AsyncMock()
        yield session

    return _maker


def test_summarize_call_skips_when_status_completed():
    """If summary_status is already 'available' (the canonical success value since T004),
    summarize_call must not call Groq and must not publish another summary.completed event.
    """
    analysis = _stub_analysis_with_status(summary_status="available")

    publish_mock = AsyncMock(return_value=True)
    llm_class = MagicMock()
    llm_class.return_value.analyze_call = AsyncMock()

    with patch.object(worker, "async_session_maker", _patch_session(analysis)), \
         patch("app.services.realtime_service.publish_event", publish_mock), \
         patch("app.services.llm_service.LLMService", llm_class):
        asyncio.run(worker.summarize_call({}, CALL_ID))

    publish_mock.assert_not_called()
    llm_class.return_value.analyze_call.assert_not_called()


def test_summarize_call_skips_when_status_failed():
    analysis = _stub_analysis_with_status(summary_status="failed")
    publish_mock = AsyncMock(return_value=True)
    llm_class = MagicMock()
    llm_class.return_value.analyze_call = AsyncMock()

    with patch.object(worker, "async_session_maker", _patch_session(analysis)), \
         patch("app.services.realtime_service.publish_event", publish_mock), \
         patch("app.services.llm_service.LLMService", llm_class):
        asyncio.run(worker.summarize_call({}, CALL_ID))

    publish_mock.assert_not_called()
    llm_class.return_value.analyze_call.assert_not_called()


def test_transcribe_call_skips_aws_poll_when_already_completed():
    """If transcription_status is already 'completed' on entry, transcribe_call
    must NOT start the AWS poll and must NOT publish transcription.started a
    second time. It SHOULD still re-enqueue summarize_call.
    """
    analysis = _stub_analysis_with_status(transcription_status="completed")
    call_row = SimpleNamespace(org_id=ORG_ID, call_id=CALL_ID, lead_id=None)

    publish_mock = AsyncMock(return_value=True)
    transcribe_client = MagicMock()  # must remain untouched

    arq_pool = AsyncMock()
    arq_pool.enqueue_job = AsyncMock()
    ctx = {"redis": arq_pool}

    with patch.object(worker, "async_session_maker", _patch_session(analysis, call_row)), \
         patch("app.services.realtime_service.publish_event", publish_mock), \
         patch.object(worker, "TranscribeClient", lambda: transcribe_client):
        asyncio.run(worker.transcribe_call(ctx, CALL_ID, "job_xyz"))

    publish_mock.assert_not_called()  # no transcription.started re-publish
    transcribe_client.get_job_result.assert_not_called()
    arq_pool.enqueue_job.assert_awaited_once()
    enqueue_args = arq_pool.enqueue_job.call_args
    assert enqueue_args.args[0] == "summarize_call"
    assert enqueue_args.args[1] == CALL_ID
