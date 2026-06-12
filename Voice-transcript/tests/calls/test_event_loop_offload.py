"""CR-4 — synchronous SDK calls must not run on the async event loop.

The Twilio REST client, boto3 (S3 / Transcribe) and the Groq SDK are all
synchronous. Called directly inside an ``async def`` they block the *entire*
event loop for the duration of the network round-trip — in the arq worker
(single loop, ``max_jobs=10``) one such call freezes the other nine jobs and
defeats the ``_groq_sem`` concurrency cap.

The fix wraps each call in ``asyncio.to_thread``. ``asyncio.to_thread`` runs the
target in the default ``ThreadPoolExecutor``, i.e. on a *different* OS thread
than the one running the event loop. So the precise, non-flaky way to assert
"this call was offloaded" is:

    record threading.get_ident() inside the sync callable, and assert it differs
    from the event-loop thread's ident.

If the call were still made directly (blocking the loop), the two idents would
be equal. No timing/sleep heuristics required.

Drives async code via ``asyncio.run`` + ``unittest.mock`` — same convention as
the rest of the suite (see TESTING.md; we do NOT use pytest-asyncio).
"""

from __future__ import annotations

import asyncio
import threading
from unittest.mock import AsyncMock, patch
from uuid import uuid4

from app.services.llm_service import LLMService
from app.services.transcibe_service import TranscribeService
from app.services import roll_service
import app.services.call_service as call_service


# ── Groq (LLMService.analyze_call → complete_with_usage) ─────────────────────


def test_analyze_call_offloads_groq_to_a_worker_thread():
    loop_thread: dict = {}
    sdk_thread: dict = {}

    class _FakeGroqClient:
        def complete_with_usage(self, *, system_prompt, user_prompt, temperature, max_tokens):
            sdk_thread["id"] = threading.get_ident()
            return ('{"purpose": "מטרה", "main_topics": [{"title": "א", "detail": "ב"}]}', 12, 7)

    async def _run():
        loop_thread["id"] = threading.get_ident()
        svc = LLMService.__new__(LLMService)  # skip __init__ → no real Groq client
        svc.client = _FakeGroqClient()
        return await svc.analyze_call("agent: hi\nclient: hello")

    result = asyncio.run(_run())

    assert sdk_thread["id"] is not None
    assert sdk_thread["id"] != loop_thread["id"]  # ran off the event-loop thread
    # The result still flows through normally after the offload.
    assert result["summary_status"] == "available"
    assert result["input_tokens"] == 12
    assert result["output_tokens"] == 7


# ── boto3 S3 + Transcribe (TranscribeService) ────────────────────────────────


def test_transcribe_audio_file_offloads_s3_upload_and_start_job():
    loop_thread: dict = {}
    threads: dict = {}

    class _FakeS3:
        def upload_local_file(self, local_path, s3_key):
            threads["upload"] = threading.get_ident()
            return f"s3://bucket/{s3_key}"

    class _FakeTranscribe:
        def start_job(self, job_name, s3_uri):
            threads["start_job"] = threading.get_ident()
            return {"ok": True}

    async def _run():
        loop_thread["id"] = threading.get_ident()
        svc = TranscribeService.__new__(TranscribeService)
        svc.s3 = _FakeS3()
        svc.transcribe = _FakeTranscribe()
        return await svc.transcribe_audio_file("/tmp/whatever.mp3")

    result = asyncio.run(_run())

    assert result["status"] == "success"
    assert threads["upload"] != loop_thread["id"]
    assert threads["start_job"] != loop_thread["id"]


def test_get_transcript_result_offloads_get_job_result():
    loop_thread: dict = {}
    threads: dict = {}

    class _FakeTranscribe:
        def get_job_result(self, job_name):
            threads["get"] = threading.get_ident()
            return {"status": "IN_PROGRESS", "url": None}

    async def _run():
        loop_thread["id"] = threading.get_ident()
        svc = TranscribeService.__new__(TranscribeService)
        svc.transcribe = _FakeTranscribe()
        return await svc.get_transcript_result("job_x")

    result = asyncio.run(_run())

    assert result["status"] == "IN_PROGRESS"
    assert threads["get"] != loop_thread["id"]


def test_background_poll_loop_offloads_get_job_result():
    """The worker's poll loop (process_transcript_background) is the hottest
    blocking site — it polls boto3 every few seconds. Offloading keeps the loop
    free between polls."""
    loop_thread: dict = {}
    threads: dict = {}

    class _FakeTranscribe:
        def get_job_result(self, job_name):
            threads["get"] = threading.get_ident()
            return {"status": "IN_PROGRESS", "url": None}

    async def _run():
        loop_thread["id"] = threading.get_ident()
        with patch.object(call_service.TranscribeService, "_update_analysis_status",
                          new=AsyncMock(return_value=None)), \
             patch("app.services.transcibe_service.TranscribeClient", _FakeTranscribe), \
             patch.object(TranscribeService, "_update_analysis_status",
                          new=AsyncMock(return_value=None)):
            # One attempt, zero back-off — never completes, then bails out via the
            # (mocked) status update without touching the DB.
            await TranscribeService.process_transcript_background(
                call_id=str(uuid4()), job_name="job_x", max_attempts=1, poll_interval=0,
            )

    asyncio.run(_run())

    assert threads["get"] != loop_thread["id"]


# ── Blocking MP3 write (call_service._write_file) ────────────────────────────


def test_write_file_helper_writes_bytes(tmp_path):
    target = tmp_path / "rec.mp3"
    call_service._write_file(str(target), b"\x00\x01binary-mp3")
    assert target.read_bytes() == b"\x00\x01binary-mp3"


def test_write_file_is_offloadable_and_runs_off_loop(tmp_path):
    loop_thread: dict = {}
    write_thread: dict = {}
    target = tmp_path / "rec.mp3"

    real_write = call_service._write_file

    def _spy(path, content):
        write_thread["id"] = threading.get_ident()
        return real_write(path, content)

    async def _run():
        loop_thread["id"] = threading.get_ident()
        await asyncio.to_thread(_spy, str(target), b"payload")

    asyncio.run(_run())

    assert target.read_bytes() == b"payload"
    assert write_thread["id"] != loop_thread["id"]


# ── Twilio REST (roll_service._terminate_roll_conference) ────────────────────


def test_terminate_roll_conference_offloads_twilio_rest():
    loop_thread: dict = {}
    sdk_thread: dict = {}

    class _FakeConferences:
        def list(self, friendly_name, status):
            sdk_thread["id"] = threading.get_ident()
            return []  # no active conferences → nothing to drop

    class _FakeTwilioClient:
        def __init__(self):
            self.client = type("C", (), {"conferences": _FakeConferences()})()

    async def _run():
        loop_thread["id"] = threading.get_ident()
        with patch.object(roll_service, "TwilioClient", _FakeTwilioClient):
            await roll_service.RollService._terminate_roll_conference(uuid4())

    asyncio.run(_run())

    assert sdk_thread["id"] is not None
    assert sdk_thread["id"] != loop_thread["id"]
