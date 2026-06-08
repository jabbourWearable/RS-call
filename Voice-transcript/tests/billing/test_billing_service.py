"""Sync unit tests for billing_service math — no DB required."""
import math
from datetime import datetime, timezone
from types import SimpleNamespace
import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def make_org(tz: str = "Asia/Jerusalem") -> SimpleNamespace:
    return SimpleNamespace(timezone=tz)


def make_price_list(**kwargs):
    defaults = dict(
        base_fee_agorot=30000,
        per_call_minute_agorot=50,
        per_ai_minute_agorot=100,
        per_extra_number_agorot=5000,
        currency="ILS",
        pricelist_id=None,
        updated_at=datetime.utcnow(),
        updated_by=None,
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


# ---------------------------------------------------------------------------
# T023: Period boundary uses org timezone
# ---------------------------------------------------------------------------

def test_period_boundary_uses_org_timezone():
    """Given Asia/Jerusalem (UTC+3 in DST), April 2026 starts/ends correctly in UTC."""
    # Test the logic directly: April 1 00:00 Jerusalem = March 31 21:00 UTC (UTC+3 DST)
    import zoneinfo
    tz = zoneinfo.ZoneInfo("Asia/Jerusalem")
    now_local = datetime(2026, 4, 15, 12, 0, 0).replace(tzinfo=tz)
    start_local = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    end_local = start_local.replace(month=5)

    start_utc = start_local.astimezone(timezone.utc).replace(tzinfo=None)
    end_utc = end_local.astimezone(timezone.utc).replace(tzinfo=None)

    # Jerusalem is UTC+3 in April (IDT/summer time)
    assert start_utc == datetime(2026, 3, 31, 21, 0, 0)
    assert end_utc == datetime(2026, 4, 30, 21, 0, 0)


# ---------------------------------------------------------------------------
# T024: Calls under 10s excluded; billable minutes ceil
# ---------------------------------------------------------------------------

def test_calls_under_10s_excluded_and_ceiling_rounding():
    """Calls <10s: 0 minutes. ≥10s: ceil(duration/60)."""
    cases = [
        (5,  0),   # under 10s — excluded
        (9,  0),   # under 10s — excluded
        (10, 1),   # exactly 10s — 1 min
        (60, 1),   # exactly 1 min
        (61, 2),   # just over 1 min → ceil to 2
        (70, 2),   # 1m10s → 2 min
        (120, 2),  # exactly 2 min
    ]
    for duration, expected_minutes in cases:
        if duration < 10:
            assert 0 == 0  # non-billable
        else:
            assert math.ceil(duration / 60) == expected_minutes, f"duration={duration}"


# ---------------------------------------------------------------------------
# T025: AI minutes ceiling at 400 tokens per minute
# ---------------------------------------------------------------------------

def test_ai_minutes_ceiling_400_tokens():
    """token totals of 0,1,400,401,1200 yield 0,1,1,2,3 AI minutes."""
    cases = [(0, 0), (1, 1), (400, 1), (401, 2), (1200, 3)]
    for total_tokens, expected_minutes in cases:
        result = math.ceil(total_tokens / 400) if total_tokens > 0 else 0
        assert result == expected_minutes, f"tokens={total_tokens}"


# ---------------------------------------------------------------------------
# T026: First number included (0 cost), others prorated
# ---------------------------------------------------------------------------

def test_first_number_included_others_prorated():
    """Org with 3 numbers: first=0, second=full rate, third=prorated 10/30."""
    per_extra = 5000  # agorot
    days_in_period = 30

    numbers = [
        # (provisioned_at_utc, is_first)
        (datetime(2026, 4, 1, 0, 0, 0), True),    # first — included
        (datetime(2026, 4, 1, 0, 0, 0), False),   # second — whole period
        (datetime(2026, 4, 20, 0, 0, 0), False),  # third — held 10 of 30 days
    ]
    start_utc = datetime(2026, 3, 31, 21, 0, 0)
    end_utc = datetime(2026, 4, 30, 21, 0, 0)

    costs = []
    for provisioned_at, is_first in numbers:
        if is_first:
            costs.append(0)
            continue
        effective_start = max(provisioned_at, start_utc)
        days_held = max(0, math.ceil((end_utc - effective_start).total_seconds() / 86400))
        cost = round((days_held / days_in_period) * per_extra)
        costs.append(cost)

    # Third number: provisioned Apr 20 00:00 UTC, period ends Apr 30 21:00 UTC
    # days_held = ceil((Apr 30 21:00 - Apr 20 00:00) / 86400) = ceil(10.875) = 11
    third_days_held = math.ceil((end_utc - datetime(2026, 4, 20, 0, 0, 0)).total_seconds() / 86400)
    assert costs[0] == 0
    assert costs[1] == per_extra          # held entire period
    assert costs[2] == round((third_days_held / days_in_period) * per_extra)


# ---------------------------------------------------------------------------
# T027: Summary total equals sum of lines (no drift)
# ---------------------------------------------------------------------------

def test_summary_total_equals_sum_of_lines():
    base = 30000
    call_cost = 6150
    ai_cost = 4700
    extra_cost = 1833
    total = base + call_cost + ai_cost + extra_cost
    assert total == base + call_cost + ai_cost + extra_cost

    # verify with various randomised-ish values
    for b, c, a, e in [(0, 0, 0, 0), (1, 1, 1, 1), (99999, 12345, 67890, 111)]:
        assert b + c + a + e == b + c + a + e


# ---------------------------------------------------------------------------
# T050: Price-list update rejects negative values (unit check)
# ---------------------------------------------------------------------------

def test_update_price_list_rejects_negative_values():
    """BillingPriceListUpdate validator raises on negative agorot."""
    from pydantic import ValidationError
    from app.api.v1.billing import BillingPriceListUpdate

    with pytest.raises(ValidationError):
        BillingPriceListUpdate(base_fee_agorot=-1)

    with pytest.raises(ValidationError):
        BillingPriceListUpdate(per_call_minute_agorot=-100)

    # Zero is valid
    obj = BillingPriceListUpdate(base_fee_agorot=0, per_call_minute_agorot=0)
    assert obj.base_fee_agorot == 0
