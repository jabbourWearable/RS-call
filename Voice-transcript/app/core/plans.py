"""Subscription plan tiers — the single source of truth for plan limits.

Feature 032-subscription-plan-tiers. Every enforcement site (seat limit, Free
call-minute allowance, AI gating) reads its limits from here so the three plans
can never drift apart (spec FR-015).

Limits:
    plan   seats   free_minutes   summary   briefing
    free   2       30             yes*      yes*
    pro    10      None (∞)       yes       yes

* Free orgs get full AI (summaries + briefings) while they still have free
  calling minutes; once the 30-minute allowance is exhausted, AI features are
  paused. That cap is enforced at the call/AI boundary (see
  ``plan_service.assert_ai_allowed`` / ``free_minutes_exhausted``), NOT via the
  capability flags below — both plans are AI-capable
  (feature 036-realestate-market-briefing).
"""
from enum import Enum
from typing import Optional


class PlanTier(str, Enum):
    FREE = "free"
    PRO = "pro"


# The hard maximum the Free plan may ever be granted (spec FR-004a).
FREE_MINUTE_CAP = 30


# Per-plan limits. The ONLY place these values are declared.
PLAN_LIMITS = {
    PlanTier.FREE: {
        "seat_limit": 2,  # admin/owner + one user
        "free_minutes": FREE_MINUTE_CAP,  # 30, capped
        "summary": True,
        # Feature 036: Free is AI-capable; the 30-minute cap (not this flag)
        # pauses AI once exhausted. See plan_service.assert_ai_allowed.
        "briefing": True,
    },
    PlanTier.PRO: {
        "seat_limit": 10,
        "free_minutes": None,  # unlimited
        "summary": True,
        "briefing": True,
    },
}


def normalize(value) -> PlanTier:
    """Coerce any stored/incoming value to a known PlanTier.

    Unknown or empty values map to FREE — the most restrictive plan — so an org
    is never accidentally left unlimited (spec FR-012).
    """
    if isinstance(value, PlanTier):
        return value
    try:
        return PlanTier((value or "").strip().lower())
    except ValueError:
        return PlanTier.FREE


def seat_limit(plan) -> int:
    """Max active members allowed for this plan (1 / 3 / 10)."""
    return PLAN_LIMITS[normalize(plan)]["seat_limit"]


def free_minute_allowance(plan) -> Optional[int]:
    """50 for Free, None (unlimited) for paid plans."""
    return PLAN_LIMITS[normalize(plan)]["free_minutes"]


def allows_summary(plan) -> bool:
    """Whether AI call summaries are produced for this plan (Free + Pro)."""
    return PLAN_LIMITS[normalize(plan)]["summary"]


def allows_briefing(plan) -> bool:
    """Whether AI lead briefings are produced for this plan (Pro only)."""
    return PLAN_LIMITS[normalize(plan)]["briefing"]


def is_free(plan) -> bool:
    return normalize(plan) is PlanTier.FREE
