"""Sync unit tests for app.services.timezone_service.

Per the user's testing preference: basic synchronous tests, no end-to-end.
"""
from datetime import datetime
from zoneinfo import ZoneInfo

from app.services import timezone_service as tz


def test_curated_zones_first_entry_is_default():
    assert tz.CURATED_ZONES[0] == "Asia/Jerusalem"
    # Sanity: curated list members must all be valid IANA ids.
    for zone in tz.CURATED_ZONES:
        assert tz.is_valid_iana(zone), f"curated zone {zone!r} is not a valid IANA id"


def test_is_valid_iana_accepts_known_zones():
    assert tz.is_valid_iana("Asia/Jerusalem")
    assert tz.is_valid_iana("UTC")
    assert tz.is_valid_iana("Europe/London")


def test_is_valid_iana_rejects_garbage():
    assert not tz.is_valid_iana("Mars/Olympus_Mons")
    assert not tz.is_valid_iana("")
    assert not tz.is_valid_iana(None)
    assert not tz.is_valid_iana("not a zone")


def test_safe_zone_falls_back_to_utc(caplog):
    with caplog.at_level("WARNING"):
        zone = tz.safe_zone("Mars/Olympus_Mons")
    assert zone == ZoneInfo("UTC")
    assert any("invalid_org_timezone" in rec.message for rec in caplog.records)


def test_safe_zone_returns_requested_zone():
    assert tz.safe_zone("Asia/Jerusalem") == ZoneInfo("Asia/Jerusalem")


def test_format_iso_returns_none_when_input_is_none():
    assert tz.format_iso(None, "Asia/Jerusalem") is None


def test_format_iso_uses_org_timezone_summer():
    # 2026-07-01T09:00:00Z is during Israeli DST (IDT, UTC+3).
    instant = datetime(2026, 7, 1, 9, 0, 0)  # naive, treated as UTC
    iso = tz.format_iso(instant, "Asia/Jerusalem")
    assert iso is not None
    # Hour should be 12 in Israel during DST.
    assert "T12:00:00" in iso
    assert "+03:00" in iso


def test_format_iso_uses_org_timezone_winter():
    # 2026-12-15T09:00:00Z is in Israel Standard Time (IST, UTC+2).
    instant = datetime(2026, 12, 15, 9, 0, 0)
    iso = tz.format_iso(instant, "Asia/Jerusalem")
    assert iso is not None
    assert "T11:00:00" in iso
    assert "+02:00" in iso


def test_format_iso_uses_utc():
    instant = datetime(2026, 7, 1, 9, 0, 0)
    iso = tz.format_iso(instant, "UTC")
    assert iso is not None
    assert "T09:00:00" in iso


def test_format_label_short_form():
    instant = datetime(2026, 7, 1, 9, 0, 0)
    label = tz.format_label(instant, "Asia/Jerusalem")
    assert label == "2026-07-01 12:00"


def test_zone_offset_label_summer():
    # Frozen reference date during IDT.
    summer = datetime(2026, 7, 1, 9, 0, 0)
    assert tz.zone_offset_label("Asia/Jerusalem", at=summer) == "UTC+3"


def test_zone_offset_label_winter():
    winter = datetime(2026, 12, 15, 9, 0, 0)
    assert tz.zone_offset_label("Asia/Jerusalem", at=winter) == "UTC+2"


def test_zone_offset_label_utc():
    moment = datetime(2026, 7, 1, 9, 0, 0)
    assert tz.zone_offset_label("UTC", at=moment) == "UTC+0"
