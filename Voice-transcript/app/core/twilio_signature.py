"""Twilio request signature validation — FastAPI dependency.

In production (`ENV=prod`), an invalid / missing `X-Twilio-Signature` header
returns 403. In development (`ENV=dev`), the check logs and passes so that
local testing via Swagger, curl, or an ngrok URL whose hostname differs from
what Twilio signed (e.g., proxied through localtunnel) is not blocked.
"""
import logging
from typing import Any, Mapping

from fastapi import HTTPException, Request
from twilio.request_validator import RequestValidator

from app.core.config import settings

logger = logging.getLogger(__name__)


def verify_twilio_account(form: Mapping[str, Any]) -> None:
    """Defense-in-depth check that a webhook's `AccountSid` is *our* account.

    `verify_twilio_signature` is the primary control — it cryptographically
    proves the request came from Twilio. This secondary check rejects a callback
    whose `AccountSid` is foreign or blank, and makes the single-Twilio-account
    tenancy assumption explicit: every webhook this app serves belongs to
    `settings.TWILIO_ACCOUNT_SID`, so a callback claiming any other account is
    not legitimate even if the signature gate is relaxed for local testing.

    Raises 403 on mismatch unless `ENV=dev`, where it logs and passes so local
    replays (which often omit `AccountSid`) stay unblocked. Only `dev` relaxes:
    `prod` and `test` both enforce, and ENV defaults to prod, so an unset or
    misconfigured deploy enforces.
    """
    account_sid = (form.get("AccountSid") or "").strip()
    if account_sid and account_sid == settings.TWILIO_ACCOUNT_SID:
        return

    if settings.is_dev:
        logger.warning(
            "Twilio AccountSid mismatch — skipping in ENV=%s (got=%r)",
            settings.ENV, account_sid,
        )
        return

    raise HTTPException(status_code=403, detail="Invalid Twilio account")


def _candidate_urls(request: Request) -> list[str]:
    """The set of public URLs Twilio may have signed, most-likely first.

    Twilio computes its signature over the EXACT public URL it called
    (`https://api.kolligent.com/api/v1/calls/webhook?call_id=…`). Behind App
    Runner / an ALB, TLS is terminated at the proxy and the request reaches the
    app over plain HTTP, so `str(request.url)` reports `scheme=http` (and may
    carry an internal host) — it no longer matches what Twilio signed, and every
    signature fails closed (the prod 403 regression). uvicorn here runs without
    `--proxy-headers`, so the ASGI scheme is not corrected upstream either.

    We therefore validate against a few reconstructed candidates and accept if
    ANY matches. This does NOT weaken the check: each candidate must still
    produce a valid HMAC under our auth token, so a forged request cannot pass
    by spoofing `X-Forwarded-Proto` or the host.
    """
    raw = str(request.url)
    candidates = []

    # 1. Honor the proxy's forwarded scheme (App Runner sets X-Forwarded-Proto:
    #    https) while keeping the original Host + path + query.
    forwarded_proto = request.headers.get("X-Forwarded-Proto", "").split(",")[0].strip()
    if forwarded_proto and forwarded_proto != request.url.scheme:
        candidates.append(str(request.url.replace(scheme=forwarded_proto)))

    # 2. Pin to the canonical public origin we configured Twilio to call. Our
    #    outbound callbacks are built as f"{BASE_URL}{path}?{query}", so this
    #    reproduces the signed URL byte-for-byte even if the proxy rewrote the
    #    scheme AND the Host header.
    base = (settings.BASE_URL or "").rstrip("/")
    if base:
        canonical = base + request.url.path
        if request.url.query:
            canonical += "?" + request.url.query
        candidates.append(canonical)

    # 3. The raw URL as the app saw it — covers direct (non-proxied) access and
    #    local/dev.
    candidates.append(raw)

    # De-dupe, preserving order.
    seen: set[str] = set()
    return [u for u in candidates if not (u in seen or seen.add(u))]


async def verify_twilio_signature(request: Request) -> None:
    signature = request.headers.get("X-Twilio-Signature", "")
    form = await request.form()
    params = {k: v for k, v in form.multi_items()}

    validator = RequestValidator(settings.TWILIO_AUTH_TOKEN)
    candidates = _candidate_urls(request)
    if any(validator.validate(url, params, signature) for url in candidates):
        return

    if settings.is_dev:
        logger.warning(
            "Twilio signature mismatch — skipping in ENV=%s (urls=%s, has_sig=%s)",
            settings.ENV, candidates, bool(signature),
        )
        return

    raise HTTPException(status_code=403, detail="Invalid Twilio signature")
