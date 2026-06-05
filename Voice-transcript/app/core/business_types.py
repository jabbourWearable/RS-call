"""Organization business types — the single source of truth for the value space.

Feature 036-realestate-market-briefing. An organization's `bus_type` is exactly
one of three canonical types. Only ``real_estate`` triggers the market-aware
lead-briefing flow; ``agency`` and ``other`` keep the legacy fields-only
briefing unchanged (spec FR-001/FR-005/FR-006).

`bus_type` is stored as a plain nullable string column on ``Organization`` (no
DB enum). This module constrains the value space at the API/registration layer
and via :func:`normalize`, which also powers the one-time data migration that
folds legacy free-text values onto the canonical set (spec FR-003). Mirrors the
shape of ``app/core/plans.py``.
"""
from enum import Enum


class BusinessType(str, Enum):
    AGENCY = "agency"
    REAL_ESTATE = "real_estate"
    OTHER = "other"


# Legacy / alternate spellings (lower-cased, trimmed) that map to a canonical
# type. Anything not listed here — including None/empty — normalizes to OTHER,
# the safe default that preserves today's briefing behavior (spec FR-003).
_REAL_ESTATE_ALIASES = {
    "real_estate",
    "real estate",
    "realestate",
    "realstate",
    "real-estate",
    "נדל\"ן",
    "נדל״ן",
    "נדלן",
}
_AGENCY_ALIASES = {
    "agency",
    "סוכנות",
}


def normalize(value) -> BusinessType:
    """Coerce any stored/incoming value to a canonical :class:`BusinessType`.

    Unknown, empty, or ``None`` values map to ``OTHER`` so an organization is
    never left with an unrecognized type that would break briefing routing
    (spec FR-003 / SC-007).
    """
    if isinstance(value, BusinessType):
        return value
    key = (value or "").strip().lower()
    if not key:
        return BusinessType.OTHER
    # Exact canonical match first.
    try:
        return BusinessType(key)
    except ValueError:
        pass
    if key in _REAL_ESTATE_ALIASES:
        return BusinessType.REAL_ESTATE
    if key in _AGENCY_ALIASES:
        return BusinessType.AGENCY
    return BusinessType.OTHER


def is_real_estate(value) -> bool:
    """Whether this org gets the new market-aware briefing flow (spec FR-005)."""
    return normalize(value) is BusinessType.REAL_ESTATE
