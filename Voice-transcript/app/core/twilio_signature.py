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


async def verify_twilio_signature(request: Request) -> None:
    signature = request.headers.get("X-Twilio-Signature", "")
    # Twilio signs the full public URL + sorted POST params.
    url = str(request.url)
    form = await request.form()
    params = {k: v for k, v in form.multi_items()}

    validator = RequestValidator(settings.TWILIO_AUTH_TOKEN)
    valid = validator.validate(url, params, signature)

    if valid:
        return

    if settings.is_dev:
        logger.warning(
            "Twilio signature mismatch — skipping in ENV=%s (url=%s, has_sig=%s)",
            settings.ENV, url, bool(signature),
        )
        return

    raise HTTPException(status_code=403, detail="Invalid Twilio signature")
