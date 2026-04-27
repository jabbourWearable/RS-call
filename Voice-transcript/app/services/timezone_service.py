"""Per-organization timezone helpers.

Centralises:
  - The curated picker list surfaced by the frontend (FR-001a).
  - IANA validation (FR-013).
  - Localisation helpers used by lead_briefing_service, dashboard_service,
    and any outbound channel (WhatsApp, notifications) so backend-emitted
    text always reflects the org timezone.

All callers MUST pass `org_tz` explicitly — there is no module-level
`Asia/Jerusalem` constant on purpose. Defaults live on the `Organization`
row, not in code.
"""
from __future__ import annotations

import logging
from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError, available_timezones

logger = logging.getLogger(__name__)

# Curated picker list (matches FR-001a; ordering is the user-facing order).
CURATED_ZONES: tuple[str, ...] = (
    "Asia/Jerusalem",
    "UTC",
    "Europe/London",
    "Europe/Berlin",
    "America/New_York",
    "America/Los_Angeles",
)

DEFAULT_ZONE = "Asia/Jerusalem"
FALLBACK_ZONE = "UTC"


def is_valid_iana(value: str | None) -> bool:
    """Return True iff `value` is a recognised IANA timezone identifier."""
    if not value or not isinstance(value, str):
        return False
    return value in available_timezones()


def safe_zone(value: str | None) -> ZoneInfo:
    """Resolve `value` to a `ZoneInfo`, falling back to UTC on invalid input.

    Logs a structured warning when the fallback fires so admins can
    investigate stale or corrupted org timezone settings (FR-013).
    """
    if value:
        try:
            return ZoneInfo(value)
        except ZoneInfoNotFoundError:
            logger.warning(
                "invalid_org_timezone",
                extra={"event": "invalid_org_timezone", "value": value},
            )
    return ZoneInfo(FALLBACK_ZONE)


def to_zone(dt: datetime, org_tz: str) -> datetime:
    """Convert a UTC-naive or aware datetime to the org timezone."""
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=ZoneInfo("UTC"))
    return dt.astimezone(safe_zone(org_tz))


def format_iso(dt: datetime | None, org_tz: str) -> str | None:
    """Format a datetime as an ISO-8601 string in the org timezone.

    Used by LLM prompts, WhatsApp messages, and any outbound text that
    embeds a timestamp. Returns None when `dt` is None so callers can
    pass `lead.last_call_at` directly without a guard.
    """
    if dt is None:
        return None
    return to_zone(dt, org_tz).isoformat()


def format_label(
    dt: datetime | None,
    org_tz: str,
    *,
    fmt: str = "%Y-%m-%d %H:%M",
) -> str | None:
    """Format a datetime as a short human-readable label in the org timezone."""
    if dt is None:
        return None
    return to_zone(dt, org_tz).strftime(fmt)


def zone_offset_label(org_tz: str, *, at: datetime | None = None) -> str:
    """Return the current UTC offset suffix for `org_tz`, e.g. `UTC+3`.

    Useful for prompt strings ("השעות בהודעה זו לפי {label}") and for
    debug surfaces. Resolved live so DST is reflected.
    """
    moment = (at or datetime.utcnow()).replace(tzinfo=ZoneInfo("UTC"))
    offset = moment.astimezone(safe_zone(org_tz)).utcoffset()
    if offset is None:
        return "UTC"
    total_minutes = int(offset.total_seconds() // 60)
    sign = "+" if total_minutes >= 0 else "-"
    hours, minutes = divmod(abs(total_minutes), 60)
    if minutes == 0:
        return f"UTC{sign}{hours}"
    return f"UTC{sign}{hours}:{minutes:02d}"
