"""Basic synchronous tests for subscription plan tiers (feature 032).

Covers the limit source of truth (`app.core.plans`) and the in-place plan
side effects (`plan_service.apply_plan_to_org`) — the seat limit, the Free
50-minute allowance + cap + reset, and AI gating flags. DB-bound paths
(the call-start gate, the admin auth dependency) are exercised via the
quickstart manual checklist.
"""
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core import plans
from app.services import plan_service


def _blank_org():
    return SimpleNamespace(
        plan=None,
        num_agents=None,
        free_call_minutes_allowance=None,
        free_minutes_started_at=None,
    )


# ── plans.py: source of truth ──────────────────────────────────────────────

@pytest.mark.parametrize("plan,seats", [("free", 2), ("pro", 10)])
def test_seat_limits(plan, seats):
    assert plans.seat_limit(plan) == seats


@pytest.mark.parametrize("plan,allowance", [("free", 30), ("pro", None)])
def test_free_minute_allowance(plan, allowance):
    assert plans.free_minute_allowance(plan) == allowance


def test_summary_gating():
    # Both remaining tiers get AI summaries; only briefings differ.
    assert plans.allows_summary("free") is True
    assert plans.allows_summary("pro") is True


def test_briefing_gating():
    # Feature 036: both tiers are AI-capable for briefings. Free's usage is
    # bounded by the 30-minute allowance (enforced at the AI boundary), NOT by
    # this capability flag — see app/core/plans.py.
    assert plans.allows_briefing("free") is True
    assert plans.allows_briefing("pro") is True


@pytest.mark.parametrize("value", [None, "", "  ", "basic", "enterprise", "FREE", "Pro"])
def test_normalize_unknown_maps_to_free_or_known(value):
    # Unknown/empty/removed-tier → free (FR-012); known values normalize cleanly.
    result = plans.normalize(value)
    if (value or "").strip().lower() in {"free", "pro"}:
        assert result.value == (value or "").strip().lower()
    else:
        assert result is plans.PlanTier.FREE


def test_free_minute_cap_constant():
    assert plans.FREE_MINUTE_CAP == 30


# ── plan_service.apply_plan_to_org: side effects ───────────────────────────

def test_apply_free_provisions_allowance_and_period():
    org = _blank_org()
    plan_service.apply_plan_to_org(org, "free")
    assert org.plan == "free"
    assert org.num_agents == 2
    assert org.free_call_minutes_allowance == 30
    assert org.free_minutes_started_at is not None


def test_apply_pro_clears_free_columns():
    org = _blank_org()
    plan_service.apply_plan_to_org(org, "pro")
    assert org.num_agents == 10
    assert org.free_call_minutes_allowance is None
    assert org.free_minutes_started_at is None


def test_apply_free_custom_allowance_below_cap():
    org = _blank_org()
    plan_service.apply_plan_to_org(org, "free", allowance=20)
    assert org.free_call_minutes_allowance == 20


def test_apply_free_allowance_above_cap_rejected():
    org = _blank_org()
    with pytest.raises(HTTPException) as exc:
        plan_service.apply_plan_to_org(org, "free", allowance=60)
    assert exc.value.status_code == 422


def test_apply_free_negative_allowance_rejected():
    org = _blank_org()
    with pytest.raises(HTTPException) as exc:
        plan_service.apply_plan_to_org(org, "free", allowance=-1)
    assert exc.value.status_code == 422


def test_reassign_to_free_resets_allowance():
    # free → pro → free starts a fresh 50-minute period (Q3 = C).
    org = _blank_org()
    plan_service.apply_plan_to_org(org, "pro")
    assert org.free_call_minutes_allowance is None
    plan_service.apply_plan_to_org(org, "free")
    assert org.free_call_minutes_allowance == 30
    assert org.free_minutes_started_at is not None


def test_unknown_plan_applies_free_limits():
    org = _blank_org()
    plan_service.apply_plan_to_org(org, "enterprise")
    assert org.plan == "free"
    assert org.num_agents == 2
    assert org.free_call_minutes_allowance == 30
