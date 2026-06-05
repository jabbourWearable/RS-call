from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from pydantic import BaseModel, Field, field_validator, model_validator
from typing import Optional, Dict, Any, Literal
from uuid import UUID
from datetime import datetime

#services
from app.services.campaign_service import CampaignService
from app.services.prompt_test_service import run_prompt_test

from app.database import get_session
from app.core.dependencies import get_current_user, require_admin, require_owner, prompt_test_principal
from app.models.base import Campaign, CampaignSettings, User, OrgPhoneNumber

router = APIRouter(prefix="/campaigns", tags=["Campaigns"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class CampaignCreateRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    description: Optional[str] = None
    status: Optional[str] = "active"


class CampaignSettingsResponse(BaseModel):
    settings_id: UUID
    campaign_id: UUID
    primary_phone_id: Optional[UUID]
    secondary_phone_id: Optional[UUID]
    primary_phone_number: Optional[str] = None
    secondary_phone_number: Optional[str] = None
    change_number_after: Optional[int]
    max_calls_to_unanswered_lead: int
    calling_algorithm: str
    cooldown_minutes: int
    campaign_status: Optional[Dict[str, Any]]
    summary_prompt_override: Optional[str] = None
    briefing_prompt_override: Optional[str] = None
    created_at: datetime
    updated_at: datetime
    model_config = {"from_attributes": True}


class CampaignResponse(BaseModel):
    campaign_id: UUID
    org_id: UUID
    created_by: UUID
    name: str
    description: Optional[str]
    status: str
    created_at: datetime
    updated_at: datetime
    settings: Optional[CampaignSettingsResponse]
    model_config = {"from_attributes": True}


class CampaignSettingsUpdateRequest(BaseModel):
    # Reject unknown fields so the open (any-role) settings endpoint cannot be
    # used to slip in the owner-only AI prompts (feature 035 T009 / contract §3).
    model_config = {"extra": "forbid"}

    primary_phone_id: Optional[UUID] = None
    secondary_phone_id: Optional[UUID] = None
    change_number_after: Optional[int] = Field(default=None, ge=1)
    max_calls_to_unanswered_lead: Optional[int] = Field(default=None, ge=1)
    calling_algorithm: Optional[str] = None
    cooldown_minutes: Optional[int] = Field(default=None, ge=0)
    ring_timeout_seconds: Optional[int] = Field(default=None, ge=5)
    campaign_status: Optional[Dict[str, Any]] = None


class CampaignPromptsUpdateRequest(BaseModel):
    summary_prompt_override: Optional[str] = None
    revert_summary_prompt: Optional[bool] = False
    briefing_prompt_override: Optional[str] = None
    revert_briefing_prompt: Optional[bool] = False

    @field_validator("summary_prompt_override")
    @classmethod
    def validate_summary_prompt(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        stripped = v.strip()
        if not stripped:
            raise ValueError("summary_prompt_override must not be empty.")
        if len(stripped) < 20:
            raise ValueError("summary_prompt_override must be at least 20 characters.")
        if len(stripped) > 4000:
            raise ValueError("summary_prompt_override must be at most 4000 characters.")
        return stripped

    @field_validator("briefing_prompt_override")
    @classmethod
    def validate_briefing_prompt(cls, v: Optional[str]) -> Optional[str]:
        if v is None:
            return v
        stripped = v.strip()
        if not stripped:
            raise ValueError("briefing_prompt_override must not be empty.")
        if len(stripped) < 20:
            raise ValueError("briefing_prompt_override must be at least 20 characters.")
        if len(stripped) > 4000:
            raise ValueError("briefing_prompt_override must be at most 4000 characters.")
        return stripped


class PromptTestRequest(BaseModel):
    """Stateless prompt-test input (feature 035 US3, contract §2)."""
    prompt_type: Literal["summary", "briefing"]
    prompt_text: str
    sample_input: str
    campaign_id: Optional[UUID] = None       # optional context only; not read

    @field_validator("prompt_text")
    @classmethod
    def validate_prompt_text(cls, v: str) -> str:
        stripped = (v or "").strip()
        if not stripped:
            raise ValueError("prompt_text must not be empty.")
        if len(stripped) < 20:
            raise ValueError("prompt_text must be at least 20 characters.")
        if len(stripped) > 4000:
            raise ValueError("prompt_text must be at most 4000 characters.")
        return stripped

    @field_validator("sample_input")
    @classmethod
    def validate_sample_input(cls, v: str) -> str:
        if not (v or "").strip():
            raise ValueError("sample_input must not be empty.")
        return v


class PromptTestResponse(BaseModel):
    prompt_type: str
    status: str                                      # "success" | "error"
    sections: Optional[list] = None                  # generic envelope (customizable output)
    summary_sections: Optional[Dict[str, Any]] = None  # legacy 6-key shape (back-compat)
    output_text: Optional[str] = None
    input_tokens: Optional[int] = None
    output_tokens: Optional[int] = None
    error: Optional[str] = None


class CampaignUpdateRequest(BaseModel):
    name: Optional[str] = Field(None, min_length=2, max_length=255)
    description: Optional[str] = None
    status: Optional[str] = None

    @classmethod
    def __get_validators__(cls):
        yield cls.validate

    model_config = {"from_attributes": True}


class CampaignStatsResponse(BaseModel):
    total_leads: int
    pending: int
    answered: int
    not_relevant: int
    closed_deals: int
    follow_up: int
    do_not_call: int
    total_calls: int
    answered_calls: int
    calls_today: int


class CampaignOverviewResponse(BaseModel):
    campaign_id: UUID
    name: str
    description: Optional[str]
    status: str
    created_at: datetime
    updated_at: datetime
    settings: Optional[CampaignSettingsResponse]
    stats: CampaignStatsResponse
    model_config = {"from_attributes": True}


# ── Helpers ───────────────────────────────────────────────────────────────────

async def _enrich_settings_response(
    db: AsyncSession,
    settings: CampaignSettings,
    current_user: Optional[User] = None,
) -> CampaignSettingsResponse:
    primary_number = None
    secondary_number = None
    if settings.primary_phone_id:
        result = await db.execute(select(OrgPhoneNumber).where(OrgPhoneNumber.phone_id == settings.primary_phone_id))
        phone = result.scalars().first()
        if phone:
            primary_number = phone.phone_number
    if settings.secondary_phone_id:
        result = await db.execute(select(OrgPhoneNumber).where(OrgPhoneNumber.phone_id == settings.secondary_phone_id))
        phone = result.scalars().first()
        if phone:
            secondary_number = phone.phone_number

    # Redact prompt overrides for non-owners (feature 035-campaign-prompt-studio D2).
    is_owner = current_user is not None and current_user.role == "owner"
    return CampaignSettingsResponse(
        settings_id=settings.settings_id,
        campaign_id=settings.campaign_id,
        primary_phone_id=settings.primary_phone_id,
        secondary_phone_id=settings.secondary_phone_id,
        primary_phone_number=primary_number,
        secondary_phone_number=secondary_number,
        change_number_after=settings.change_number_after,
        max_calls_to_unanswered_lead=settings.max_calls_to_unanswered_lead,
        calling_algorithm=settings.calling_algorithm,
        cooldown_minutes=settings.cooldown_minutes,
        campaign_status=settings.campaign_status,
        summary_prompt_override=settings.summary_prompt_override if is_owner else None,
        briefing_prompt_override=settings.briefing_prompt_override if is_owner else None,
        created_at=settings.created_at,
        updated_at=settings.updated_at,
    )


def _redact_overview_prompts(overview: Any, current_user: User) -> Any:
    """Null the two AI prompt overrides for non-owners (feature 035 D2).

    The overview endpoints are Redis-cached *without* a Pydantic model, so a
    cache HIT round-trips through ``json.loads`` and the ``settings`` payload
    comes back as a plain ``dict``; a cache MISS returns the live SQLModel
    object. This handles BOTH shapes — handling only the object form would
    silently leak prompts to non-owners on every cache hit.
    """
    if current_user.role == "owner" or not isinstance(overview, dict):
        return overview
    settings_obj = overview.get("settings")
    if settings_obj is None:
        return overview
    if isinstance(settings_obj, dict):
        if "summary_prompt_override" in settings_obj:
            settings_obj["summary_prompt_override"] = None
        if "briefing_prompt_override" in settings_obj:
            settings_obj["briefing_prompt_override"] = None
    else:
        if hasattr(settings_obj, "summary_prompt_override"):
            settings_obj.summary_prompt_override = None
        if hasattr(settings_obj, "briefing_prompt_override"):
            settings_obj.briefing_prompt_override = None
    return overview


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post("/", response_model=CampaignResponse, status_code=201)
async def create_campaign(
    payload: CampaignCreateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),    # 🔒 any logged in user
):
    return await CampaignService.create_campaign(db=db, payload=payload, current_user=current_user)


@router.get("/", response_model=list[CampaignResponse])
async def list_campaigns(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),  # 🔒 any logged in user
):
    return await CampaignService.list_campaigns(db=db, current_user=current_user)


@router.get("/all-overviews", response_model=list[CampaignOverviewResponse])
async def list_all_campaign_overviews(
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),    # 🔒 any logged in user
):
    """Returns settings + full stats for every campaign in the org — one request, no loops needed."""
    overviews = await CampaignService.list_all_overviews(db=db, current_user=current_user)
    # Redact prompt fields for non-owners (feature 035 D2) — handles cached
    # dict + live-object shapes.
    return [_redact_overview_prompts(ov, current_user) for ov in overviews]


@router.get("/{campaign_id}", response_model=CampaignResponse)
async def get_campaign(
    campaign_id: UUID,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    return await CampaignService.get_campaign(db=db, campaign_id=campaign_id, current_user=current_user)


@router.get("/{campaign_id}/overview", response_model=CampaignOverviewResponse)
async def get_campaign_overview(
    campaign_id: UUID,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),    # 🔒 any logged in user
):
    """Returns campaign settings + full lead & call statistics in a single request."""
    overview = await CampaignService.get_campaign_overview(db=db, campaign_id=campaign_id, current_user=current_user)
    # Redact prompt fields for non-owners (feature 035 D2) — handles cached
    # dict + live-object shapes.
    return _redact_overview_prompts(overview, current_user)


@router.patch("/{campaign_id}", response_model=CampaignResponse)
async def update_campaign(
    campaign_id: UUID,
    payload: CampaignUpdateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),    # 🔒 any logged in user
):
    return await CampaignService.update_campaign(db=db, campaign_id=campaign_id, payload=payload, current_user=current_user)


@router.patch("/{campaign_id}/settings", response_model=CampaignSettingsResponse)
async def update_campaign_settings(
    campaign_id: UUID,
    payload: CampaignSettingsUpdateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),    # 🔒 any logged in user
):
    settings = await CampaignService.update_settings(db=db, campaign_id=campaign_id, payload=payload, current_user=current_user)
    return await _enrich_settings_response(db, settings, current_user)


@router.patch("/{campaign_id}/settings/prompts", response_model=CampaignSettingsResponse)
async def update_campaign_prompts(
    campaign_id: UUID,
    payload: CampaignPromptsUpdateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_owner),     # 🔒 owner only
):
    """Update AI prompt overrides for a campaign. Requires owner role."""
    settings = await CampaignService.update_prompts(
        db=db, campaign_id=campaign_id, payload=payload, current_user=current_user
    )
    return await _enrich_settings_response(db, settings, current_user)


@router.post("/prompt-test", response_model=PromptTestResponse)
async def prompt_test(
    payload: PromptTestRequest,
    _principal: Optional[User] = Depends(prompt_test_principal),   # 🔒 owner in prod; anon in dev
):
    """Run a sandbox prompt against sample input and return the AI output.

    Stateless — reads no stored data. Owner-only in production; anonymous in
    non-production (feature 035 FR-021/022, D3).
    """
    result = await run_prompt_test(
        prompt_type=payload.prompt_type,
        prompt_text=payload.prompt_text,
        sample_input=payload.sample_input,
    )
    return PromptTestResponse(**result)


@router.get("/summary-prompt/default")
async def get_default_summary_prompt(
    current_user: User = Depends(get_current_user),
):
    from app.services.llm_service import LLMService
    return JSONResponse(
        content={"default_prompt": LLMService.DEFAULT_SUMMARY_PROMPT},
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.get("/briefing-prompt/default")
async def get_default_briefing_prompt(
    current_user: User = Depends(get_current_user),
):
    from app.services.lead_briefing_service import DEFAULT_BRIEFING_PROMPT
    return JSONResponse(
        content={"default_prompt": DEFAULT_BRIEFING_PROMPT},
        headers={"Cache-Control": "private, max-age=3600"},
    )


@router.delete("/{campaign_id}", status_code=204)
async def delete_campaign(
    campaign_id: UUID,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),    # 🔒 any logged in user
):
    return await CampaignService.delete_campaign(db=db, campaign_id=campaign_id, current_user=current_user)