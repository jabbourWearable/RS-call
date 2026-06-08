"""Unit tests for TranscribeClient.download_transcript_with_speakers.

Covers the AWS Transcribe JSON shapes that have crashed the worker in the
past (feature 020-redis-integration):

  * speaker_labels = null  → previously raised AttributeError
  * speaker_labels = {} (no segments) → returns plain_text only
  * full diarized payload → returns segments with Agent / Client labels
  * empty transcripts list → returns empty strings, no crash
  * missing items list while speakers exist → no crash
"""

from __future__ import annotations

import asyncio
import json
from unittest.mock import AsyncMock, patch

import pytest

from app.integrations.aws_transcribe import TranscribeClient


def _run(coro):
    # asyncio.run (not get_event_loop) so this stays correct after the session
    # TestClient has closed its event loop in a full-suite run.
    return asyncio.run(coro)


def _patch_httpx_response(payload: dict):
    """Patch httpx.AsyncClient so .get(url).json() returns *payload*."""
    class _Resp:
        def __init__(self, data): self._data = data
        def json(self): return self._data

    class _Client:
        def __init__(self, *a, **kw): self._resp = _Resp(payload)
        async def __aenter__(self): return self
        async def __aexit__(self, *a): return False
        async def get(self, url): return self._resp

    return patch("app.integrations.aws_transcribe.httpx.AsyncClient", _Client)


def _client():
    """TranscribeClient without hitting boto3."""
    with patch("app.integrations.aws_transcribe.boto3.client"):
        return TranscribeClient()


def test_speaker_labels_null_does_not_crash():
    payload = {
        "results": {
            "transcripts": [{"transcript": "הלו? כן שלום"}],
            "speaker_labels": None,  # the AWS shape that triggered the bug
            "items": [],
        }
    }
    with _patch_httpx_response(payload):
        out = _run(_client().download_transcript_with_speakers("http://x"))
    assert out["plain_text"] == "הלו? כן שלום"
    assert out["formatted_text"] == "הלו? כן שלום"
    assert out["segments"] == []


def test_speaker_labels_empty_returns_plain_only():
    payload = {
        "results": {
            "transcripts": [{"transcript": "abc"}],
            "speaker_labels": {"segments": []},
            "items": [],
        }
    }
    with _patch_httpx_response(payload):
        out = _run(_client().download_transcript_with_speakers("http://x"))
    assert out["plain_text"] == "abc"
    assert out["segments"] == []


def test_full_diarization_builds_segments():
    payload = {
        "results": {
            "transcripts": [{"transcript": "שלום עולם"}],
            "speaker_labels": {
                "segments": [
                    {"speaker_label": "spk_0",
                     "items": [{"start_time": "0.0"}, {"start_time": "0.5"}]},
                ]
            },
            "items": [
                {"type": "pronunciation", "start_time": "0.0",
                 "alternatives": [{"content": "שלום"}]},
                {"type": "pronunciation", "start_time": "0.5",
                 "alternatives": [{"content": "עולם"}]},
            ],
        }
    }
    with _patch_httpx_response(payload):
        out = _run(_client().download_transcript_with_speakers("http://x"))
    assert out["plain_text"] == "שלום עולם"
    assert out["segments"] == [{"speaker": "Agent", "text": "שלום עולם"}]
    assert out["formatted_text"] == "Agent: שלום עולם"


def test_empty_transcripts_list_does_not_crash():
    payload = {"results": {"transcripts": [], "speaker_labels": None, "items": []}}
    with _patch_httpx_response(payload):
        out = _run(_client().download_transcript_with_speakers("http://x"))
    assert out["plain_text"] == ""
    assert out["segments"] == []


def test_missing_items_list_with_speakers():
    payload = {
        "results": {
            "transcripts": [{"transcript": "x"}],
            "speaker_labels": {"segments": [{"speaker_label": "spk_0", "items": None}]},
            # no "items" key at all
        }
    }
    with _patch_httpx_response(payload):
        out = _run(_client().download_transcript_with_speakers("http://x"))
    assert out["plain_text"] == "x"
    assert out["segments"] == []


def test_malformed_payload_returns_empty_struct():
    """Top-level JSON missing 'results' altogether — outer except path."""
    with _patch_httpx_response({}):
        out = _run(_client().download_transcript_with_speakers("http://x"))
    assert out == {"plain_text": "", "formatted_text": "", "segments": []}
