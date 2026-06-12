"""Regression: Twilio signature verification behind a TLS-terminating proxy.

Production runs `uvicorn ... --host 0.0.0.0` (no `--proxy-headers`) behind AWS
App Runner, which terminates TLS and forwards to the container over plain HTTP.
`str(request.url)` then reports `scheme=http` while Twilio signed the public
`https://api.kolligent.com/...` URL — so once `ENV=prod` was set (KOL-24), every
legitimate webhook signature failed and Twilio got HTTP 403 (the regression
reported on this issue).

`verify_twilio_signature` must reconstruct the public URL (via `X-Forwarded-Proto`
and/or the canonical `BASE_URL`) so a genuine callback validates, while a
forged/invalid signature still fails closed in prod.

Basic sync tests (asyncio.run) — no DB, no network — mirroring the project style.
"""

from __future__ import annotations

import asyncio
from urllib.parse import urlencode

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from twilio.request_validator import RequestValidator

from app.core import twilio_signature
from app.core.config import settings

AUTH_TOKEN = "test_auth_token_abc123"
PUBLIC_HOST = "api.kolligent.com"
PUBLIC_BASE = f"https://{PUBLIC_HOST}"
PATH = "/api/v1/calls/webhook"
QUERY = "call_id=4dbf3779-57ad-4a6a-86dd-108f4f946233"
FORM = {
    "AccountSid": "ACtestaccount000000000000000000000",
    "CallSid": "CA00000000000000000000000000000001",
    "CallStatus": "completed",
    "CallDuration": "42",
}


def _sign(url: str) -> str:
    return RequestValidator(AUTH_TOKEN).compute_signature(url, FORM)


def _proxied_request(headers_extra, host: str = PUBLIC_HOST) -> Request:
    """A request as the app sees it behind App Runner: scheme=http (TLS
    terminated upstream), with the supplied headers added."""
    body = urlencode(FORM).encode()
    headers = [
        (b"host", host.encode()),
        (b"content-type", b"application/x-www-form-urlencoded"),
    ] + list(headers_extra)
    scope = {
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",  # TLS terminated at the proxy → app sees http
        "path": PATH,
        "raw_path": PATH.encode(),
        "query_string": QUERY.encode(),
        "headers": headers,
        "client": ("10.0.0.5", 12345),
        "server": (host, 80),
    }

    async def receive():
        return {"type": "http.request", "body": body, "more_body": False}

    return Request(scope, receive)


@pytest.fixture(autouse=True)
def _prod_settings(monkeypatch):
    monkeypatch.setattr(settings, "ENV", "prod")           # is_dev → False (enforce)
    monkeypatch.setattr(settings, "TWILIO_AUTH_TOKEN", AUTH_TOKEN)
    monkeypatch.setattr(settings, "BASE_URL", PUBLIC_BASE)


def test_valid_signature_passes_with_forwarded_proto():
    sig = _sign(f"{PUBLIC_BASE}{PATH}?{QUERY}")
    req = _proxied_request([
        (b"x-forwarded-proto", b"https"),
        (b"x-twilio-signature", sig.encode()),
    ])
    # No raise == pass. (Before the fix, str(request.url) was http:// and this 403'd.)
    asyncio.run(twilio_signature.verify_twilio_signature(req))


def test_valid_signature_passes_via_base_url_when_proxy_strips_headers():
    # Proxy strips X-Forwarded-Proto AND rewrites Host to an internal name —
    # the canonical BASE_URL candidate must still reproduce the signed URL.
    sig = _sign(f"{PUBLIC_BASE}{PATH}?{QUERY}")
    req = _proxied_request(
        [(b"x-twilio-signature", sig.encode())],
        host="internal.apprunner.local",
    )
    asyncio.run(twilio_signature.verify_twilio_signature(req))


def test_forged_signature_rejected_in_prod():
    req = _proxied_request([
        (b"x-forwarded-proto", b"https"),
        (b"x-twilio-signature", b"definitely-not-a-valid-signature"),
    ])
    with pytest.raises(HTTPException) as exc:
        asyncio.run(twilio_signature.verify_twilio_signature(req))
    assert exc.value.status_code == 403


def test_signature_for_other_origin_cannot_bypass():
    # An attacker who controls X-Forwarded-Proto but not the auth token cannot
    # pass: a signature valid only for some other origin matches no candidate.
    sig = _sign(f"https://evil.example{PATH}?{QUERY}")
    req = _proxied_request([
        (b"x-forwarded-proto", b"https"),
        (b"x-twilio-signature", sig.encode()),
    ])
    with pytest.raises(HTTPException) as exc:
        asyncio.run(twilio_signature.verify_twilio_signature(req))
    assert exc.value.status_code == 403


def test_dev_env_falls_open_on_bad_signature():
    # Local/dev leniency is preserved: a bad signature logs and passes.
    import app.core.config as cfg
    object.__setattr__(cfg.settings, "ENV", "dev")
    try:
        req = _proxied_request([(b"x-twilio-signature", b"nope")])
        asyncio.run(twilio_signature.verify_twilio_signature(req))
    finally:
        object.__setattr__(cfg.settings, "ENV", "prod")
