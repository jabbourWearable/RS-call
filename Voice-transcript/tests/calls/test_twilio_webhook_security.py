"""CR-2 — Twilio webhook hardening: signature verification + org/SID scoping.

These webhooks (`/calls/voice`, `/calls/webhook`, `/calls/recording-webhook`,
`/calls/conference-agent`, `/calls/conference-lead`) carry no authenticated
user, so a forged callback referencing an attacker-known `call_id` / `CallSid`
could previously rewrite a victim org's call status + duration (which billing
sums) and drive roll auto-advance. This guards the three layers of the fix:

1. every one of the five endpoints declares `verify_twilio_signature`;
2. `verify_twilio_account` rejects a foreign/blank `AccountSid` in prod;
3. `handle_webhook` refuses cross-call writes (call_id/CallSid mismatch) and is
   idempotent once a call is finalized (no status/duration rewrite, no replayed
   roll advance), while still backfilling the billed duration exactly once.

Basic sync tests with the DB session mocked — no real Redis or database
(mirrors the project's testing preference, e.g. `test_roll_no_auto_advance.py`).
"""

from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app.core import twilio_signature
from app.core.config import settings
from app.core.twilio_signature import verify_twilio_account
from app.models.base import Call
from app.services.call_service import CallService

OUR_ACCOUNT = "ACtestaccount000000000000000000000"


# ── Helpers ──────────────────────────────────────────────────────────────────

def _make_db(call):
    """A db whose every execute() resolves to `call` via scalars().first()."""
    db = AsyncMock()

    def _execute_result(*args, **kwargs):
        result = MagicMock()
        scalars = MagicMock()
        scalars.first.return_value = call
        scalars.all.return_value = [call] if call is not None else []
        result.scalars.return_value = scalars
        return result

    db.execute = AsyncMock(side_effect=_execute_result)
    db.commit = AsyncMock()
    return db


def _call(**kw):
    base = dict(
        call_id=uuid4(),
        org_id=uuid4(),
        user_id=uuid4(),
        twilio_sid="CArealsid",
        status="ringing",
        duration=0,
        is_roll=False,
    )
    base.update(kw)
    return Call(**base)


# ── 1. verify_twilio_account (AccountSid defense-in-depth) ────────────────────

def test_account_match_passes(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", OUR_ACCOUNT)
    # No raise == pass.
    verify_twilio_account({"AccountSid": OUR_ACCOUNT})


def test_foreign_account_rejected_in_prod(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", OUR_ACCOUNT)
    with pytest.raises(HTTPException) as exc:
        verify_twilio_account({"AccountSid": "ACattacker999999999999999999999999"})
    assert exc.value.status_code == 403


def test_missing_account_rejected_in_prod(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", OUR_ACCOUNT)
    with pytest.raises(HTTPException) as exc:
        verify_twilio_account({})
    assert exc.value.status_code == 403


def test_foreign_account_passes_in_dev(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "dev")
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", OUR_ACCOUNT)
    # Dev leniency keeps local replays (which often omit AccountSid) unblocked.
    verify_twilio_account({"AccountSid": "whatever"})


# ── 2. Route wiring — all five webhooks require the signature dependency ──────

def _flatten_dependency_calls(dependant):
    calls = []
    for sub in dependant.dependencies:
        if sub.call is not None:
            calls.append(sub.call)
        calls.extend(_flatten_dependency_calls(sub))
    return calls


@pytest.mark.parametrize(
    "suffix",
    [
        "/calls/voice",
        "/calls/webhook",
        "/calls/recording-webhook",
        "/calls/conference-agent",
        "/calls/conference-lead",
    ],
)
def test_webhook_requires_twilio_signature(suffix):
    from app.main import app

    matches = [
        r for r in app.routes
        if getattr(r, "path", "").endswith(suffix) and "POST" in getattr(r, "methods", set())
    ]
    assert matches, f"route {suffix} (POST) not found"
    deps = _flatten_dependency_calls(matches[0].dependant)
    assert twilio_signature.verify_twilio_signature in deps, (
        f"{suffix} is missing Depends(verify_twilio_signature)"
    )


# ── 3. handle_webhook — AccountSid, cross-call scoping, idempotency ───────────

def test_handle_webhook_rejects_foreign_account_in_prod(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, "TWILIO_ACCOUNT_SID", OUR_ACCOUNT)
    call = _call()
    db = _make_db(call)
    with pytest.raises(HTTPException) as exc:
        asyncio.run(CallService.handle_webhook(db=db, form_data={
            "AccountSid": "ACattacker999999999999999999999999",
            "CallSid": "CArealsid",
            "CallStatus": "completed",
            "CallDuration": "120",
            "internal_call_id": str(call.call_id),
        }))
    assert exc.value.status_code == 403
    db.commit.assert_not_awaited()


def test_handle_webhook_rejects_callsid_mismatch(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "dev")
    call = _call(twilio_sid="CArealsid", status="ringing")
    db = _make_db(call)
    res = asyncio.run(CallService.handle_webhook(db=db, form_data={
        "CallSid": "CAforged_other_call",        # belongs to a different call
        "CallStatus": "completed",
        "CallDuration": "9999",
        "internal_call_id": str(call.call_id),   # attacker-known internal id
    }))
    assert res["status"] == "ignored"
    assert call.status == "ringing"              # untouched
    assert call.duration == 0
    db.commit.assert_not_awaited()


def test_handle_webhook_idempotent_on_finalized_call(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "dev")
    # Already completed with a real duration — a replay must not rewrite it,
    # and must not re-drive roll auto-advance.
    call = _call(status="completed", duration=90, is_roll=True, campaign_id=uuid4())
    db = _make_db(call)
    with patch("app.services.roll_service.RollService.handle_no_answer", new=AsyncMock()) as adv:
        res = asyncio.run(CallService.handle_webhook(db=db, form_data={
            "CallSid": "CArealsid",
            "CallStatus": "no-answer",           # would normally flip + advance
            "CallDuration": "5",                 # would normally overwrite 90
            "internal_call_id": str(call.call_id),
        }))
    assert res["status"] == "ignored"
    assert call.status == "completed"            # status frozen
    assert call.duration == 90                   # duration not overwritten
    adv.assert_not_awaited()                     # roll advance not replayed


def test_handle_webhook_backfills_duration_once_on_finalized_call(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "dev")
    # Hangup marks a call completed before Twilio reports the final duration:
    # the terminal callback should backfill duration exactly once.
    call = _call(status="completed", duration=0)
    db = _make_db(call)
    res = asyncio.run(CallService.handle_webhook(db=db, form_data={
        "CallSid": "CArealsid",
        "CallStatus": "completed",
        "CallDuration": "137",
        "internal_call_id": str(call.call_id),
    }))
    assert res["status"] == "ignored"
    assert call.status == "completed"
    assert call.duration == 137                  # backfilled from 0
    db.commit.assert_awaited()


def test_handle_webhook_happy_path_updates_status_and_duration(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "dev")
    call = _call(status="ringing", duration=0)
    db = _make_db(call)
    res = asyncio.run(CallService.handle_webhook(db=db, form_data={
        "CallSid": "CArealsid",
        "CallStatus": "in-progress",
        "CallDuration": "42",
        "internal_call_id": str(call.call_id),
    }))
    assert res["status"] == "updated"
    assert call.status == "in_progress"
    assert call.duration == 42
