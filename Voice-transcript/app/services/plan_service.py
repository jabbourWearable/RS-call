"""Subscription plan service — applies plan limits and enforces the Free gate.

Feature 032-subscription-plan-tiers. Thin layer over `app.core.plans` (the
limit source of truth) that touches the DB: assigning a plan to an org,
computing Free-minute usage, and the call-start gate.
"""
from datetime import datetime
from typing import Optional
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.future import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core import plans
from app.models.base import Organization
from app.services import billing_service


def apply_plan_to_org(
    org: Organization,
    plan,
    allowance: Optional[int] = None,
) -> None:
    """Mutate `org` in place to reflect `plan` (caller commits).

    - `num_agents` is set to the plan's seat limit — the plan owns the seat
      limit (spec FR-003).
    - Free: provision a fresh allowance (default 50, capped at 50) and reset the
      period start to now, so the 50-minute trial restarts (FR-004 / FR-004a).
    - Paid: clear the Free columns (unlimited).
    """
    tier = plans.normalize(plan)
    org.plan = tier.value
    org.num_agents = plans.seat_limit(tier)

    if tier is plans.PlanTier.FREE:
        requested = plans.FREE_MINUTE_CAP if allowance is None else int(allowance)
        if requested > plans.FREE_MINUTE_CAP or requested < 0:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=(
                    f"Free plan allowance must be between 0 and "
                    f"{plans.FREE_MINUTE_CAP} minutes."
                ),
            )
        org.free_call_minutes_allowance = requested
        org.free_minutes_started_at = datetime.utcnow()
    else:
        org.free_call_minutes_allowance = None
        org.free_minutes_started_at = None


async def assign_plan(
    db: AsyncSession,
    org_id: UUID,
    plan,
    allowance: Optional[int] = None,
) -> Organization:
    """Load an org, apply the plan side effects, and commit. Non-destructive:
    never removes users or past AI content (FR-011)."""
    result = await db.execute(select(Organization).where(Organization.org_id == org_id))
    org = result.scalars().first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Organization not found.",
        )
    apply_plan_to_org(org, plan, allowance)
    await db.commit()
    await db.refresh(org)
    return org


async def free_usage(db: AsyncSession, org: Organization) -> dict:
    """Return {allowance, used, remaining} for a Free org; all None for paid.

    NULL-safe: a Free org whose allowance column is NULL (legacy/edge) defaults
    to the 50-minute cap, and a NULL period start counts all of the org's calls
    — the most restrictive interpretation, so nothing is left unlimited (SC-007).
    """
    if not plans.is_free(org.plan):
        return {"allowance": None, "used": None, "remaining": None}
    allowance = org.free_call_minutes_allowance
    if allowance is None:
        allowance = plans.FREE_MINUTE_CAP
    used = await billing_service.sum_billable_minutes(
        db, org.org_id, since=org.free_minutes_started_at
    )
    return {
        "allowance": allowance,
        "used": used,
        "remaining": max(0, allowance - used),
    }


async def assert_can_start_call(db: AsyncSession, org: Organization) -> None:
    """Raise 403 FREE_PLAN_LIMIT_REACHED when a Free org has used its allowance.

    No-op for Basic/Pro (FR-007). The check runs only at call start, so a call
    already in progress is never interrupted (FR-006)."""
    if not plans.is_free(org.plan):
        return
    usage = await free_usage(db, org)
    if usage["used"] >= usage["allowance"]:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "FREE_PLAN_LIMIT_REACHED",
                "message": "Free plan 50-minute allowance reached.",
                "free_call_minutes_allowance": usage["allowance"],
                "free_minutes_used": usage["used"],
            },
        )


async def free_minutes_exhausted(db: AsyncSession, org: Organization) -> bool:
    """True when a Free org has used its full calling allowance.

    Past the cap, AI features (lead briefings AND call summaries) are paused
    (feature 036-realestate-market-briefing). Always False for paid plans
    (unlimited minutes)."""
    if not plans.is_free(org.plan):
        return False
    usage = await free_usage(db, org)
    return usage["used"] >= usage["allowance"]


async def assert_ai_allowed(db: AsyncSession, org: Organization) -> None:
    """Raise 403 FREE_PLAN_LIMIT_REACHED when a Free org has exhausted its free
    minutes. AI is available to Free orgs until the 30-minute cap, then paused
    until they upgrade or the period resets. No-op for paid plans (feature 036).
    Mirrors ``assert_can_start_call`` so AI and calls share one cap."""
    if not await free_minutes_exhausted(db, org):
        return
    usage = await free_usage(db, org)
    raise HTTPException(
        status_code=status.HTTP_403_FORBIDDEN,
        detail={
            "code": "FREE_PLAN_LIMIT_REACHED",
            "message": (
                f"Free plan {usage['allowance']}-minute allowance reached; "
                f"AI features are paused. Upgrade to continue."
            ),
            "free_call_minutes_allowance": usage["allowance"],
            "free_minutes_used": usage["used"],
        },
    )


async def ai_blocked_for_org_id(db: AsyncSession, org_id: UUID) -> bool:
    """Boolean variant for background/post-call paths that hold only an org_id
    (e.g. AI call-summary generation). Loads the org and returns whether AI is
    currently paused for it (feature 036). False if the org can't be found."""
    org = (
        await db.execute(select(Organization).where(Organization.org_id == org_id))
    ).scalars().first()
    if org is None:
        return False
    return await free_minutes_exhausted(db, org)


async def get_org_plan(db: AsyncSession, org_id: UUID) -> str:
    """Return the normalized plan string for an org (unknown/missing → free)."""
    result = await db.execute(
        select(Organization.plan).where(Organization.org_id == org_id)
    )
    return plans.normalize(result.scalar()).value


async def org_allows_summary(db: AsyncSession, org_id: UUID) -> bool:
    return plans.allows_summary(await get_org_plan(db, org_id))


async def org_allows_briefing(db: AsyncSession, org_id: UUID) -> bool:
    return plans.allows_briefing(await get_org_plan(db, org_id))
