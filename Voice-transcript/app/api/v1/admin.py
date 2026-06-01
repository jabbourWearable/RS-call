"""Platform-admin endpoints (feature 032-subscription-plan-tiers).

A single protected action to assign/change an organization's plan. Restricted
to the configured platform owner (PLATFORM_ADMIN_EMAIL) — not a per-org role
(spec FR-014). There is intentionally no general plan-management UI.
"""
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.core.dependencies import require_platform_admin
from app.core import plans
from app.models.base import User
from app.services import plan_service

router = APIRouter(prefix="/admin", tags=["Platform Admin"])


class SetPlanRequest(BaseModel):
    plan: str
    # Free only; defaults to 50 server-side, capped at 50 (FR-004a).
    free_call_minutes_allowance: Optional[int] = None

    @field_validator("plan")
    @classmethod
    def validate_plan(cls, v: str) -> str:
        try:
            return plans.PlanTier((v or "").strip().lower()).value
        except ValueError:
            raise ValueError("plan must be one of: free, pro.")


class OrgPlanResponse(BaseModel):
    org_id: UUID
    org_name: str
    plan: str
    num_agents: int
    free_call_minutes_allowance: Optional[int] = None
    free_minutes_used: Optional[int] = None
    free_minutes_remaining: Optional[int] = None


@router.patch("/organizations/{org_id}/plan", response_model=OrgPlanResponse)
async def set_org_plan(
    org_id: UUID,
    payload: SetPlanRequest,
    db: AsyncSession = Depends(get_session),
    _admin: User = Depends(require_platform_admin),
):
    """Assign/change an org's plan and apply seat-limit + Free-allowance side
    effects immediately (FR-003, FR-004, FR-010). Non-destructive."""
    org = await plan_service.assign_plan(
        db, org_id, payload.plan, payload.free_call_minutes_allowance
    )
    usage = await plan_service.free_usage(db, org)
    return OrgPlanResponse(
        org_id=org.org_id,
        org_name=org.org_name,
        plan=org.plan,
        num_agents=org.num_agents,
        free_call_minutes_allowance=usage["allowance"],
        free_minutes_used=usage["used"],
        free_minutes_remaining=usage["remaining"],
    )
