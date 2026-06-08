"""Unit tests for app.services.market_comparables_service (feature 036, T013).

Pure unit tests — no DB, no network. govmap is mocked; the cache helper falls
through to the loader because Redis is not initialized in this context (its
client is None), so `get_comparables` exercises the real cache-aside code path
without a live Redis.
"""
import asyncio
from types import SimpleNamespace

import pytest

from app.integrations import realestate_deals
from app.services import market_comparables_service as mcs


def _lead(extra):
    """Lightweight stand-in — extract_property_location only reads .extra_data."""
    return SimpleNamespace(extra_data=extra)


# ── extract_property_location ────────────────────────────────────────────────

@pytest.mark.parametrize(
    "extra,expected",
    [
        ({"עיר": "חיפה", "רחוב": "ארלוזורוב", "חדרים": 4}, "ארלוזורוב, חיפה"),
        ({"city": "Haifa", "street": "Arlozorov", "house_number": "5"}, "Arlozorov 5, Haifa"),
        ({"שכונה": "הדר", "עיר": "חיפה"}, "הדר, חיפה"),
        ({"city": "Tel Aviv"}, "Tel Aviv"),
        ({"address": "דיזנגוף 100, תל אביב"}, "דיזנגוף 100, תל אביב"),
        # real lead shape (spreadsheet import): city lives under "אזור"
        ({"אזור": "חיפה", "אזור.1": "קרית חיים מערבית", "רחוב": "איציק מנגר 54",
          "חדרים": 3.5, "מטרים": 90}, "איציק מנגר 54, חיפה"),
        # attributes only → no location → None (no lookup triggered)
        ({"חדרים": 3, "מחיר": 6500}, None),
        ({}, None),
        (None, None),
    ],
)
def test_extract_property_location(extra, expected):
    assert mcs.extract_property_location(_lead(extra)) == expected


# ── get_comparables (cache-aside; Redis absent → loader runs) ─────────────────

_SAMPLE_DEALS = [
    {"City": "חיפה", "Street": "ארלוזורוב", "House #": "5", "Price (ILS)": 1850000,
     "Rooms": 4, "Floor": 3, "Sqm": 95, "Type": "דירה", "Date": "2025-11-02"},
]


def test_get_comparables_returns_fetched_deals(monkeypatch):
    async def _fake_fetch(query, **kwargs):
        assert query == "ארלוזורוב, חיפה"
        return _SAMPLE_DEALS

    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _fake_fetch)
    deals = asyncio.run(mcs.get_comparables("ארלוזורוב, חיפה"))
    assert deals == _SAMPLE_DEALS


def test_get_comparables_degrades_to_empty(monkeypatch):
    async def _fake_fetch(query, **kwargs):
        return []  # the client already swallows errors → []

    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _fake_fetch)
    assert asyncio.run(mcs.get_comparables("nowhere")) == []


def test_get_comparables_blank_location_skips_fetch(monkeypatch):
    called = {"n": 0}

    async def _fake_fetch(query, **kwargs):
        called["n"] += 1
        return _SAMPLE_DEALS

    monkeypatch.setattr(realestate_deals, "fetch_comparable_deals", _fake_fetch)
    assert asyncio.run(mcs.get_comparables("   ")) == []
    assert called["n"] == 0


# ── build_comparables_block ──────────────────────────────────────────────────

def test_build_block_with_deals():
    block = mcs.build_comparables_block("ארלוזורוב, חיפה", _SAMPLE_DEALS, "Asia/Jerusalem")
    assert "ארלוזורוב, חיפה" in block
    assert "1850000" in block
    assert "02/11/2025" in block  # date reformatted to DD/MM/YYYY


def test_build_block_empty_notes_unavailable():
    block = mcs.build_comparables_block("ראשון לציון", [], "Asia/Jerusalem")
    assert "לא נמצאו" in block
    assert "ראשון לציון" in block
