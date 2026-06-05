from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, field_validator
from typing import Optional
from uuid import UUID
from datetime import datetime
import re

from app.database import get_session
from app.core.dependencies import get_current_user, require_admin, require_owner
from app.models.base import User, Organization
from app.services.org_phone_number_service import OrgPhoneNumberService
from app.services import timezone_service
from app.services import plan_service
from sqlalchemy.future import select

router = APIRouter(prefix="/organizations", tags=["Organization Phone Numbers"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class PhoneNumberCreateRequest(BaseModel):
    phone_number: str
    label: Optional[str] = None

    @field_validator("phone_number")
    @classmethod
    def validate_e164(cls, v: str) -> str:
        if not re.match(r"^\+[1-9]\d{1,14}$", v):
            raise ValueError("Phone number must be in E.164 format (e.g., +972501234567).")
        return v


class PhoneNumberUpdateRequest(BaseModel):
    label: Optional[str] = None
    is_active: Optional[bool] = None
    monthly_cost_agorot: Optional[float] = None


class PhoneNumberResponse(BaseModel):
    phone_id: UUID
    org_id: UUID
    phone_number: str
    label: Optional[str]
    is_active: bool
    monthly_cost_agorot: float = 0.0
    created_at: datetime
    warning: Optional[str] = None
    model_config = {"from_attributes": True}


class OrgSettingsUpdateRequest(BaseModel):
    org_name: Optional[str] = None
    bus_type: Optional[str] = None
    max_phone_numbers: Optional[int] = None
    timezone: Optional[str] = None

    @field_validator("org_name")
    @classmethod
    def validate_org_name(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        v = v.strip()
        if len(v) < 2 or len(v) > 255:
            raise ValueError("org_name must be between 2 and 255 characters.")
        return v

    @field_validator("max_phone_numbers")
    @classmethod
    def validate_max_phone_numbers(cls, v: Optional[int]) -> Optional[int]:
        if v is None:
            return v
        if v < 1:
            raise ValueError("max_phone_numbers must be >= 1.")
        return v


class OrgSettingsResponse(BaseModel):
    org_id: UUID
    org_name: str
    plan: str
    bus_type: Optional[str] = None
    max_phone_numbers: int
    num_agents: int
    timezone: str
    timezone_is_default: bool
    # Subscription plans (feature 032). Free usage is null for paid plans.
    free_call_minutes_allowance: Optional[int] = None
    free_minutes_used: Optional[int] = None
    free_minutes_remaining: Optional[int] = None
    model_config = {"from_attributes": True}
    # NOTE: the org-level default AI prompts are intentionally NOT exposed here.
    # The /settings endpoint is admin-readable, but prompts are owner-only and are
    # served separately by /settings/prompts (feature 035).


def _validate_prompt_default(field: str, v: Optional[str]) -> Optional[str]:
    """Shared 20–4000 char validation for the org-level default prompts."""
    if v is None:
        return v
    stripped = v.strip()
    if not stripped:
        raise ValueError(f"{field} must not be empty.")
    if len(stripped) < 20:
        raise ValueError(f"{field} must be at least 20 characters.")
    if len(stripped) > 4000:
        raise ValueError(f"{field} must be at most 4000 characters.")
    return stripped


class OrgPromptsUpdateRequest(BaseModel):
    """Owner-only org-level default AI prompts (feature 035 — customizable output).

    A `revert_*` flag clears the default back to NULL (system default) and wins
    over a same-request value, mirroring CampaignPromptsUpdateRequest.
    """
    summary_prompt_default: Optional[str] = None
    revert_summary_prompt: Optional[bool] = False
    briefing_prompt_default: Optional[str] = None
    revert_briefing_prompt: Optional[bool] = False

    @field_validator("summary_prompt_default")
    @classmethod
    def _validate_summary(cls, v: Optional[str]) -> Optional[str]:
        return _validate_prompt_default("summary_prompt_default", v)

    @field_validator("briefing_prompt_default")
    @classmethod
    def _validate_briefing(cls, v: Optional[str]) -> Optional[str]:
        return _validate_prompt_default("briefing_prompt_default", v)


class OrgPromptsResponse(BaseModel):
    summary_prompt_default: Optional[str] = None
    briefing_prompt_default: Optional[str] = None
    model_config = {"from_attributes": True}


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/phone-numbers", response_model=PhoneNumberResponse, status_code=201)
async def add_phone_number(
    payload: PhoneNumberCreateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_admin),
):
    phone = await OrgPhoneNumberService.add_phone_number(
        db=db,
        org_id=current_user.org_id,
        phone_number=payload.phone_number,
        label=payload.label,
    )
    return phone


@router.get("/phone-numbers", response_model=list[PhoneNumberResponse])
async def list_phone_numbers(
    include_inactive: bool = Query(False),
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return await OrgPhoneNumberService.list_phone_numbers(
        db=db,
        org_id=current_user.org_id,
        include_inactive=include_inactive,
    )


@router.patch("/phone-numbers/{phone_id}", response_model=PhoneNumberResponse)
async def update_phone_number(
    phone_id: UUID,
    payload: PhoneNumberUpdateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_admin),
):
    return await OrgPhoneNumberService.update_phone_number(
        db=db,
        phone_id=phone_id,
        org_id=current_user.org_id,
        label=payload.label,
        is_active=payload.is_active,
        monthly_cost_agorot=payload.monthly_cost_agorot,
    )


@router.delete("/phone-numbers/{phone_id}", response_model=PhoneNumberResponse)
async def delete_phone_number(
    phone_id: UUID,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_admin),
):
    result = await OrgPhoneNumberService.delete_phone_number(
        db=db,
        phone_id=phone_id,
        org_id=current_user.org_id,
    )
    phone = result["phone"]
    return PhoneNumberResponse(
        phone_id=phone.phone_id,
        org_id=phone.org_id,
        phone_number=phone.phone_number,
        label=phone.label,
        is_active=phone.is_active,
        created_at=phone.created_at,
        warning=result["warning"],
    )


@router.get("/settings", response_model=OrgSettingsResponse)
async def get_org_settings(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    result = await db.execute(
        select(Organization).where(Organization.org_id == current_user.org_id)
    )
    org = result.scalars().first()
    if not org:
        from fastapi import HTTPException, status
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found.")
    # Surface Free-plan trial usage (null for paid plans) so the UI can show
    # "X of 50 trial minutes used" (feature 032).
    usage = await plan_service.free_usage(db, org)
    return OrgSettingsResponse(
        org_id=org.org_id,
        org_name=org.org_name,
        plan=org.plan,
        bus_type=org.bus_type,
        max_phone_numbers=org.max_phone_numbers,
        num_agents=org.num_agents,
        timezone=org.timezone,
        timezone_is_default=org.timezone_is_default,
        free_call_minutes_allowance=usage["allowance"],
        free_minutes_used=usage["used"],
        free_minutes_remaining=usage["remaining"],
    )


@router.patch("/settings", response_model=OrgSettingsResponse)
async def update_org_settings(
    payload: OrgSettingsUpdateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_admin),
):
    result = await db.execute(
        select(Organization).where(Organization.org_id == current_user.org_id)
    )
    org = result.scalars().first()
    if not org:
        from fastapi import HTTPException, status
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found.")

    if payload.org_name is not None:
        org.org_name = payload.org_name
    if payload.bus_type is not None:
        org.bus_type = payload.bus_type
    if payload.max_phone_numbers is not None:
        org.max_phone_numbers = payload.max_phone_numbers
    if payload.timezone is not None:
        if not timezone_service.is_valid_iana(payload.timezone):
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail={"detail": "INVALID_TIMEZONE", "value": payload.timezone},
            )
        org.timezone = payload.timezone
        # Saving the timezone field — even when its value equals the default —
        # is treated as an explicit confirmation and flips the default marker
        # off permanently (FR-010, US3-AC2).
        org.timezone_is_default = False

    await db.commit()
    await db.refresh(org)
    return org


async def _get_org_or_404(db: AsyncSession, org_id: UUID) -> Organization:
    org = (await db.execute(
        select(Organization).where(Organization.org_id == org_id)
    )).scalars().first()
    if not org:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Organization not found."
        )
    return org


@router.get("/settings/prompts", response_model=OrgPromptsResponse)
async def get_org_prompts(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_owner),     # 🔒 owner only
):
    """Return the org-level default AI prompts. Owner-only (feature 035)."""
    org = await _get_org_or_404(db, current_user.org_id)
    return OrgPromptsResponse(
        summary_prompt_default=org.summary_prompt_default,
        briefing_prompt_default=org.briefing_prompt_default,
    )


@router.patch("/settings/prompts", response_model=OrgPromptsResponse)
async def update_org_prompts(
    payload: OrgPromptsUpdateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_owner),     # 🔒 owner only
):
    """Set/clear the org-level default AI prompts. Owner-only (feature 035).

    A campaign override still wins over these; clearing one (revert flag) falls
    back to the built-in system default.
    """
    org = await _get_org_or_404(db, current_user.org_id)

    if payload.revert_summary_prompt:
        org.summary_prompt_default = None
    elif payload.summary_prompt_default is not None:
        org.summary_prompt_default = payload.summary_prompt_default

    if payload.revert_briefing_prompt:
        org.briefing_prompt_default = None
    elif payload.briefing_prompt_default is not None:
        org.briefing_prompt_default = payload.briefing_prompt_default

    await db.commit()
    await db.refresh(org)
    return OrgPromptsResponse(
        summary_prompt_default=org.summary_prompt_default,
        briefing_prompt_default=org.briefing_prompt_default,
    )
