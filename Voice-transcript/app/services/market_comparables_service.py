"""Market comparables service (feature 036).

Bridges a lead to recent nearby real-estate transactions for the Real-Estate
briefing flow:

  * :func:`extract_property_location` — derive a resolvable free-text location
    from a lead's fields + free-form ``extra_data`` (spec FR-007). Any resolvable
    location triggers the lookup; property attributes only inform relevance.
  * :func:`get_comparables` — cache-aside fetch (Redis, ~24 h, public/non-org
    key) wrapping the bounded govmap client (spec FR-011/FR-023). Fail-open: any
    miss-error returns ``[]`` so the briefing degrades (spec FR-016).
  * :func:`build_comparables_block` — render a compact Hebrew block for the LLM
    prompt; handles the empty/degraded case explicitly (spec FR-015).
"""
from __future__ import annotations

import hashlib
import logging
import re
from datetime import datetime, timezone
from typing import Any, Optional

from app.core import cache
from app.integrations import realestate_deals
from app.models.base import Lead

logger = logging.getLogger(__name__)

# Comparable lookups are public market data keyed by LOCATION (not org) — many
# leads/orgs share a neighbourhood, so a non-org key maximizes reuse and stores
# no org-owned data (plan Constitution Check, Principle III). ~24 h freshness.
COMPARABLES_TTL_SECONDS = 86400
_CACHE_PREFIX = "market:comparables"

# Max deals included in the prompt block (the client already caps the fetch).
_MAX_BLOCK_DEALS = 25

# Bilingual key heuristics over a lead's free-form extra_data (data-model.md §3).
# Keys are matched case-insensitively after stripping.
_CITY_KEYS = {"city", "town", "settlement", "region", "עיר", "יישוב", "ישוב", "אזור"}
_STREET_KEYS = {"street", "st", "road", "רחוב", "רח'", "רח"}
_HOUSE_KEYS = {"house", "house_number", "house_no", "houseno", "house number",
               "number", "no", "מספר", "מספר בית", "מס'", "מס"}
_NEIGHBORHOOD_KEYS = {"neighborhood", "neighbourhood", "area", "שכונה", "אזור.1"}
_ADDRESS_KEYS = {"address", "full_address", "addr", "location", "כתובת", "מיקום"}


def _first_value(extra: dict[str, Any], keys: set[str]) -> Optional[str]:
    """First non-empty value in `extra` whose (normalized) key is in `keys`."""
    for raw_key, value in extra.items():
        if value in (None, "", []):
            continue
        norm = str(raw_key).strip().lower()
        if norm in keys:
            text = str(value).strip()
            if text:
                return text
    return None


def extract_property_location(lead: Lead) -> Optional[str]:
    """Assemble the most specific resolvable location query for a lead, or None.

    Reads only the lead's free-form ``extra_data`` (the Lead table has no
    address columns). Returns ``None`` when no location signal is present, which
    routes the briefing to the no-property path (spec FR-009).
    """
    extra = lead.extra_data if isinstance(lead.extra_data, dict) else None
    if not extra:
        return None

    address = _first_value(extra, _ADDRESS_KEYS)
    city = _first_value(extra, _CITY_KEYS)
    street = _first_value(extra, _STREET_KEYS)
    house = _first_value(extra, _HOUSE_KEYS)
    neighborhood = _first_value(extra, _NEIGHBORHOOD_KEYS)

    # Prefer an explicit address; otherwise build the most specific query we can.
    if address:
        parts = [address]
        if city and city not in address:
            parts.append(city)
        query = ", ".join(parts)
    elif street:
        street_part = f"{street} {house}".strip() if house else street
        query = ", ".join(p for p in (street_part, city) if p)
    elif neighborhood:
        query = ", ".join(p for p in (neighborhood, city) if p)
    elif city:
        query = city
    else:
        return None

    query = re.sub(r"\s+", " ", query).strip(" ,")
    return query or None


def _location_hash(location: str) -> str:
    norm = re.sub(r"\s+", " ", location.strip().lower())
    return hashlib.sha1(norm.encode("utf-8")).hexdigest()[:16]


async def get_comparables(location: str) -> list[dict[str, Any]]:
    """Return recent comparable deals near `location` (cache-aside).

    Public, location-keyed cache reused across orgs. On any failure the loader
    returns an empty-deals envelope so the request still completes and degrades
    to a non-market briefing (spec FR-015/FR-016).
    """
    loc = (location or "").strip()
    if not loc:
        return []

    key = f"{_CACHE_PREFIX}:{_location_hash(loc)}"

    async def _loader() -> dict[str, Any]:
        deals = await realestate_deals.fetch_comparable_deals(loc)
        return {
            "location": loc,
            "deals": deals,
            "fetched_at": datetime.now(timezone.utc).isoformat(),
        }

    envelope = await cache.get_or_set(key, COMPARABLES_TTL_SECONDS, _loader)
    if isinstance(envelope, dict):
        deals = envelope.get("deals")
        return deals if isinstance(deals, list) else []
    return []


def _fmt_date(value: Any) -> str:
    """Render a govmap ISO date string as DD/MM/YYYY (Israeli), best-effort."""
    s = str(value or "").strip()
    if len(s) >= 10 and s[4] == "-" and s[7] == "-":
        y, m, d = s[0:4], s[5:7], s[8:10]
        return f"{d}/{m}/{y}"
    return s


def _fmt_deal(deal: dict[str, Any]) -> str:
    bits: list[str] = []
    if deal.get("Type"):
        bits.append(str(deal["Type"]))
    if deal.get("Rooms") not in (None, ""):
        bits.append(f"{deal['Rooms']} חד׳")
    if deal.get("Sqm") not in (None, ""):
        bits.append(f"{deal['Sqm']} מ״ר")
    if deal.get("Floor") not in (None, ""):
        bits.append(f"קומה {deal['Floor']}")
    if deal.get("Price (ILS)") not in (None, ""):
        bits.append(f"{deal['Price (ILS)']} ₪")
    where = " ".join(
        str(deal[k]) for k in ("Street", "House #", "City")
        if deal.get(k) not in (None, "")
    ).strip()
    if where:
        bits.append(where)
    if deal.get("Date"):
        bits.append(_fmt_date(deal["Date"]))
    return " | ".join(bits)


def build_comparables_block(location: str, deals: list[dict[str, Any]], org_tz: str) -> str:
    """Hebrew market-context block for the LLM prompt.

    `org_tz` is accepted for signature consistency with the briefing payload;
    deal dates are historical record dates and rendered as plain DD/MM/YYYY.
    Returns an explicit "unavailable" note when there are no deals (spec FR-015).
    """
    if not deals:
        return (
            f"נתוני שוק: לא נמצאו עסקאות נדל\"ן משוות זמינות בסביבת המיקום "
            f"«{location}». יש להפיק תקציר כללי על סמך נתוני הליד בלבד, ולציין "
            f"שלא נמצאו עסקאות שוק להשוואה."
        )

    lines = [
        f"עסקאות נדל\"ן אחרונות בסביבת המיקום «{location}» (נתוני אמת להשוואה, "
        f"בחר את הרלוונטיות ביותר לנכס של הליד):"
    ]
    for deal in deals[:_MAX_BLOCK_DEALS]:
        rendered = _fmt_deal(deal)
        if rendered:
            lines.append(f"- {rendered}")
    return "\n".join(lines)
