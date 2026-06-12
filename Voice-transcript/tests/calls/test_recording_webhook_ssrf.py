"""CR-3 — recording-webhook SSRF / credential-exfil / path-traversal guards.

`/calls/recording-webhook` downloads the recording MP3 using the *master* Twilio
credential and writes it to `/tmp/{RecordingSid}.mp3`. Both `RecordingUrl` and
`RecordingSid` come from a callback whose contents an attacker can forge/replay,
so before CR-3:

- pointing `RecordingUrl` at an attacker host (or a metadata IP like
  169.254.169.254) leaked the master credential / reached cloud metadata (SSRF);
- a crafted `RecordingSid` (e.g. "../../etc/cron.d/x") escaped /tmp on the write.

This covers the two allow-lists added by CR-3:

1. `RecordingUrl` must start with `https://api.twilio.com/` before the master
   credential is ever sent — everything else is refused with no request made;
2. `RecordingSid` must match the exact Twilio SID shape (`RE` + 32 hex) before it
   is persisted or used as a filename.

Basic sync tests with the DB session + httpx mocked — no real network, Redis, or
database (mirrors the project's testing preference, e.g.
`test_twilio_webhook_security.py`).
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest

from app.core.config import settings
from app.models.base import Call
from app.services.call_service import CallService

VALID_SID = "RE" + "a1b2c3d4" * 4  # "RE" + 32 hex chars
VALID_URL = (
    "https://api.twilio.com/2010-04-01/Accounts/"
    "ACtest000000000000000000000000000/Recordings/" + VALID_SID
)


# ── Helpers ──────────────────────────────────────────────────────────────────

def _make_db(call):
    """A db whose every execute() resolves to `call` via scalars().first()."""
    db = AsyncMock()

    def _execute_result(*args, **kwargs):
        result = MagicMock()
        scalars = MagicMock()
        scalars.first.return_value = call
        result.scalars.return_value = scalars
        return result

    db.execute = AsyncMock(side_effect=_execute_result)
    db.flush = AsyncMock()
    db.commit = AsyncMock()
    return db


def _call(**kw):
    base = dict(
        call_id=uuid4(),
        org_id=uuid4(),
        user_id=uuid4(),
        twilio_sid="CArealsid",
        status="completed",
        duration=12,
        is_roll=False,
    )
    base.update(kw)
    return Call(**base)


def _mock_httpx(status_code=404):
    """Patch target + a client recording the GET it (would) make."""
    resp = MagicMock(status_code=status_code, content=b"\x00")
    client = MagicMock()
    client.get = AsyncMock(return_value=resp)
    client.__aenter__ = AsyncMock(return_value=client)
    client.__aexit__ = AsyncMock(return_value=False)
    return patch("app.services.call_service.httpx.AsyncClient", return_value=client), client


def _run(db, form, call_id):
    return asyncio.run(
        CallService.handle_recording_webhook(db=db, form_data=form, call_id=call_id)
    )


# ── 1. SSRF / master-credential exfil — RecordingUrl allow-list ───────────────

@pytest.mark.parametrize(
    "bad_url",
    [
        "https://evil.attacker.test/steal",            # arbitrary attacker host
        "http://169.254.169.254/latest/meta-data/",    # cloud metadata SSRF
        "https://api.twilio.com@evil.attacker.test/x",  # credentials-in-userinfo
        "https://api.twilio.com.evil.attacker.test/x",  # look-alike host suffix
        "http://api.twilio.com/2010-04-01/Recordings/REx",  # downgraded to http
        "ftp://api.twilio.com/x",                      # non-http scheme
        "  https://api.twilio.com/x",                  # leading-whitespace bypass
    ],
)
def test_rejects_non_twilio_recording_url(monkeypatch, bad_url):
    monkeypatch.setattr(settings, "ENV", "dev")
    call = _call()
    db = _make_db(call)
    patcher, client = _mock_httpx()
    with patcher:
        res = _run(
            db,
            {"RecordingUrl": bad_url, "RecordingSid": VALID_SID, "CallSid": "CArealsid"},
            call.call_id,
        )
    assert res["status"] == "ignored"
    assert res["reason"] == "RecordingUrl is not a Twilio API URL"
    client.get.assert_not_awaited()   # master credential never left the process
    db.flush.assert_not_awaited()     # nothing persisted on rejection


# ── 2. Path traversal — RecordingSid allow-list ───────────────────────────────

@pytest.mark.parametrize(
    "bad_sid",
    [
        "../../etc/cron.d/pwn",       # relative traversal
        "/etc/passwd",                # absolute path
        "RE00000000000000000000000000000000/../escape",  # trailing escape
        "RE../..",                    # short + traversal
        "RExyz",                      # right prefix, too short / non-hex
        "REg1b2c3d4a1b2c3d4a1b2c3d4a1b2c3d4",  # 'g' is not hex
        " deadbeef",                  # no prefix
        "",                           # empty
    ],
)
def test_rejects_malformed_recording_sid(monkeypatch, bad_sid):
    monkeypatch.setattr(settings, "ENV", "dev")
    call = _call()
    db = _make_db(call)
    patcher, client = _mock_httpx()
    with patcher:
        res = _run(
            db,
            {"RecordingUrl": VALID_URL, "RecordingSid": bad_sid, "CallSid": "CArealsid"},
            call.call_id,
        )
    assert res["status"] == "ignored"
    assert res["reason"] == "Invalid RecordingSid format"
    client.get.assert_not_awaited()
    db.flush.assert_not_awaited()


def test_rejects_missing_recording_sid(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "dev")
    call = _call()
    db = _make_db(call)
    patcher, client = _mock_httpx()
    with patcher:
        # RecordingSid absent entirely (form.get -> None).
        res = _run(db, {"RecordingUrl": VALID_URL, "CallSid": "CArealsid"}, call.call_id)
    assert res["status"] == "ignored"
    assert res["reason"] == "Invalid RecordingSid format"
    client.get.assert_not_awaited()


# ── 3. Happy path — a legitimate Twilio recording clears both guards ──────────

def test_valid_recording_fetches_from_twilio_with_sanitized_path(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "dev")
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", "ACprod")
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", "tok")
    call = _call()
    db = _make_db(call)
    # Return non-200 so we stop right after the download and never touch
    # TranscribeService — we only need to prove the guards let it through and
    # the request shape is correct.
    patcher, client = _mock_httpx(status_code=404)
    with patcher:
        res = _run(
            db,
            {"RecordingUrl": VALID_URL, "RecordingSid": VALID_SID, "CallSid": "CArealsid"},
            call.call_id,
        )
    assert res["status"] == "failed"  # 404 download, but guards passed
    client.get.assert_awaited_once()
    args, kwargs = client.get.call_args
    # Fetched only from the verified Twilio host, with the master credential.
    assert args[0] == f"{VALID_URL}.mp3"
    assert args[0].startswith("https://api.twilio.com/")
    assert kwargs["auth"] == ("ACprod", "tok")
    # SID was persisted and would have been the /tmp filename — exact, sanitized.
    assert call.recording_sid == VALID_SID
