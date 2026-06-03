from fastapi import APIRouter, Depends, Query, UploadFile, File, Form, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import BaseModel, Field
from typing import Optional, List, Dict, Any
from uuid import UUID
from datetime import datetime

from app.database import get_session
from app.core.dependencies import get_current_user, require_admin
from app.models.base import User
from app.services.lead_service import LeadService
from app.services import lead_briefing_service
from app.services.lead_briefing_service import BriefingGenerationError
from app.core import cache as cache_helper
from app.services.dashboard_service import _lm_leads_key

router = APIRouter(prefix="/leads", tags=["Leads"])

class UpdateLeadStatusRequest(BaseModel):
    status: str
    follow_up_date: Optional[datetime] = None


# ── Schemas ───────────────────────────────────────────────────────────────────

class UploadSummary(BaseModel):
    total_rows: int
    imported: int
    skipped_duplicates: int
    failed_invalid: int
    errors: List[str]

class UpdateLeadStatusRequest(BaseModel):
    status: str
    follow_up_date: Optional[datetime] = None  # required only when status = פולו אפ

class LeadCreateRequest(BaseModel):
    phone_number: str                           # required — normalized to Israeli format
    name: Optional[str] = None
    email: Optional[str] = None
    extra_data: Optional[Dict[str, Any]] = None

class LeadUpdateRequest(BaseModel):
    phone_number: Optional[str] = None          # will be normalized to Israeli format
    name: Optional[str] = None
    email: Optional[str] = None
    status: Optional[str] = None
    follow_up_date: Optional[datetime] = None
    extra_data: Optional[Dict[str, Any]] = None

class LeadResponse(BaseModel):
    lead_id: UUID
    campaign_id: UUID
    org_id: UUID
    phone_number: str
    name: Optional[str]
    email: Optional[str]
    status: Optional[Dict[str, Any]]
    extra_data: Optional[Dict[str, Any]]
    tried_to_reach: int
    sum_calls_performed: int
    last_call_at: Optional[datetime]
    follow_up_date: Optional[datetime]
    meeting_at: Optional[datetime] = None
    meeting_end_at: Optional[datetime] = None
    meeting_location_type: Optional[str] = None
    meeting_location_text: Optional[str] = None
    created_at: datetime

class LeadBriefingResponse(BaseModel):
    briefing_id: UUID
    lead_id: UUID
    briefing_text: str
    prompt_version: str
    generated_at: datetime
    generated_by: UUID
    model_config = {"from_attributes": True}


# ── Paginated list envelope (feature 023) ─────────────────────────────────────

class PaginatedLeadsResponse(BaseModel):
    items: List[LeadResponse]
    total: int = Field(..., ge=0, description="True count of matching rows in scope, ignoring page/cap.")
    page: int = Field(..., ge=1)
    page_size: int = Field(..., ge=0, description="Rows actually returned in items (<= 1000).")
    truncated: bool = Field(..., description="True iff client asked all=true AND total > 1000.")


def _build_paginated_leads(
    items: List[Any],
    total: int,
    truncated: bool,
    *,
    page: int,
    all_mode: bool,
) -> PaginatedLeadsResponse:
    """Convert (items, total, truncated) from the service into the response envelope."""
    return PaginatedLeadsResponse(
        items=[LeadResponse.model_validate(lead, from_attributes=True) for lead in items],
        total=total,
        page=1 if all_mode else page,
        page_size=len(items),
        truncated=truncated,
    )



# ── PREVIEW COLUMNS ───────────────────────────────────────────────────────────

@router.post("/{campaign_id}/preview-columns")
async def preview_columns(
    campaign_id: UUID,
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),     # 🔒 any logged in user
):
    """
    Step 1 — Upload file to see available columns before the real upload.
    Frontend uses this to show a column-picker UI.
    """
    contents = await file.read()
    return await LeadService.preview_columns(
        contents=contents,
        filename=file.filename.lower()
    )


# ── UPLOAD LEADS ──────────────────────────────────────────────────────────────

@router.post("/{campaign_id}/upload", response_model=UploadSummary, status_code=201)
async def upload_leads(
    campaign_id: UUID,
    file: UploadFile = File(...),
    phone_column: str = Form(...),                          # required
    name_column: Optional[str] = Form(None),                # optional
    email_column: Optional[str] = Form(None),               # optional
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(require_admin),            # 🔒 owner or admin
):
    """
    Step 2 — Upload leads with column mapping.

    Form fields:
    - phone_column  (required) ← must match a column in the file
    - name_column   (optional) ← maps to lead.name
    - email_column  (optional) ← maps to lead.email

    All other columns go into extra_data JSON automatically.
    """
    
    # ── Treat empty string as None ────────────────────────────────
    name_column = name_column if name_column and name_column.strip() else None
    email_column = email_column if email_column and email_column.strip() else None

    contents = await file.read()
    return await LeadService.upload_leads(
        db=db,
        contents=contents,
        filename=file.filename.lower(),
        campaign_id=campaign_id,
        phone_column=phone_column,
        name_column=name_column,
        email_column=email_column,
        current_user=current_user,
    )


# ── CREATE LEAD MANUALLY ─────────────────────────────────────────────────────

@router.post("/{campaign_id}/create", response_model=LeadResponse, status_code=201, summary="Manually add a single lead to a campaign")
async def create_lead_manual(
    campaign_id: UUID,
    payload: LeadCreateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),     # 🔒 any logged in user
):
    """
    Add a single lead without a file upload.
    - phone_number is required and automatically normalized to Israeli format.
    - Returns 400 if the phone number is invalid.
    - Returns 409 if a lead with the same phone already exists in this campaign.
    """
    return await LeadService.create_lead_manual(
        db=db,
        campaign_id=campaign_id,
        phone_number=payload.phone_number,
        current_user=current_user,
        name=payload.name,
        email=payload.email,
        extra_data=payload.extra_data,
    )


# ── LIST LEADS (paginated, feature 023) ──────────────────────────────────────

@router.get(
    "/",
    response_model=PaginatedLeadsResponse,
    summary="List all leads across the caller's org (paginated, newest first)",
)
async def list_leads_for_org(
    page: int = Query(1, ge=1, description="1-indexed page number. Ignored when all=true."),
    page_size: int = Query(50, ge=1, le=1000, description="Rows per page (hard-capped at 1000)."),
    all: bool = Query(False, description="Return up to 1000 rows in canonical order (cap)."),
    q: Optional[str] = Query(None, description="Optional case-insensitive substring over name/email/phone."),
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """List leads across all campaigns in the caller's organization, paginated.

    Canonical order: created_at DESC, lead_id ASC. When `all=true`, returns up
    to 1000 rows and sets `truncated=true` iff the true total exceeded the cap.
    """
    items, total, truncated = await LeadService.list_leads_for_org(
        db=db,
        current_user=current_user,
        page=page,
        page_size=page_size,
        all_mode=all,
        q=q,
    )
    return _build_paginated_leads(items, total, truncated, page=page, all_mode=all)


@router.get(
    "/{campaign_id}",
    response_model=PaginatedLeadsResponse,
    summary="List leads in one campaign (paginated, newest first)",
)
async def list_leads(
    campaign_id: UUID,
    page: int = Query(1, ge=1),
    page_size: int = Query(50, ge=1, le=1000),
    all: bool = Query(False),
    q: Optional[str] = Query(None),
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),         # 🔒 any logged in user
):
    """List leads in a single campaign, paginated.

    Returns 404 if the campaign does not belong to the caller's org.
    Same wire shape as `GET /leads/`.
    """
    # Cache-aside: only the "all leads, no filter" call is hot enough to cache.
    # Filtered/paginated calls have high key cardinality so they always hit DB.
    if all and not q:
        cache_key = _lm_leads_key(current_user.org_id, campaign_id)

        async def _load() -> dict:
            items, total, truncated = await LeadService.list_leads(
                db=db,
                campaign_id=campaign_id,
                current_user=current_user,
                page=page,
                page_size=page_size,
                all_mode=all,
                q=q,
            )
            return _build_paginated_leads(
                items, total, truncated, page=page, all_mode=all,
            ).model_dump()

        return await cache_helper.get_or_set(cache_key, ttl_seconds=900, loader=_load)

    items, total, truncated = await LeadService.list_leads(
        db=db,
        campaign_id=campaign_id,
        current_user=current_user,
        page=page,
        page_size=page_size,
        all_mode=all,
        q=q,
    )
    return _build_paginated_leads(items, total, truncated, page=page, all_mode=all)


# ── UPDATE LEAD ───────────────────────────────────────────────────────────────

@router.patch("/{campaign_id}/{lead_id}", response_model=LeadResponse, status_code=200, summary="Partially update a lead's fields")
async def update_lead(
    campaign_id: UUID,
    lead_id: UUID,
    payload: LeadUpdateRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),     # 🔒 any logged in user
):
    """
    Partially update a lead's fields (phone, name, email, extra_data).
    - Only the fields you provide will be changed.
    - If phone_number is provided, it will be normalized to Israeli format.
    - Returns 400 if the new phone number is invalid.
    - Returns 409 if the new phone number already exists in this campaign.
    - Returns 404 if the lead is not found.
    """
    return await LeadService.update_lead(
        db=db,
        campaign_id=campaign_id,
        lead_id=lead_id,
        current_user=current_user,
        phone_number=payload.phone_number,
        name=payload.name,
        email=payload.email,
        status=payload.status,
        follow_up_date=payload.follow_up_date,
        extra_data=payload.extra_data,
    )


# ── DELETE LEAD ───────────────────────────────────────────────────────────────

@router.delete("/{campaign_id}/{lead_id}", status_code=200, summary="Delete a lead from a campaign")
async def delete_lead(
    campaign_id: UUID,
    lead_id: UUID,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),     # 🔒 any logged in user
):
    """
    Permanently delete a lead from a campaign.
    - Returns 404 if the lead is not found.
    """
    return await LeadService.delete_lead(
        db=db,
        campaign_id=campaign_id,
        lead_id=lead_id,
        current_user=current_user,
    )


# ── LEAD BRIEFING (AI summary of lead fields for the call timeline) ──────────

@router.get(
    "/{lead_id}/briefing",
    response_model=LeadBriefingResponse,
    summary="Get the current AI briefing for a lead",
)
async def get_lead_briefing(
    lead_id: UUID,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Return the current `LeadBriefing` for the given lead (tenant-scoped),
    or 404 if the lead has no briefing yet (the agent must click Create brief).
    """
    briefing = await lead_briefing_service.get_briefing(
        session=db,
        org_id=current_user.org_id,
        lead_id=lead_id,
    )
    if briefing is None:
        raise HTTPException(
            status_code=404,
            detail="No briefing exists for this lead. Use POST to create one.",
        )
    return LeadBriefingResponse(
        briefing_id=briefing.briefing_id,
        lead_id=briefing.lead_id,
        briefing_text=briefing.briefing_text,
        prompt_version=briefing.prompt_version,
        generated_at=briefing.generated_at,
        generated_by=briefing.generated_by,
    )


@router.post(
    "/{lead_id}/briefing",
    response_model=LeadBriefingResponse,
    summary="Create or regenerate the AI briefing for a lead",
)
async def create_or_regenerate_lead_briefing(
    lead_id: UUID,
    response: Response,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """Generate a fresh AI briefing for the lead and upsert the `leadbriefing`
    row. Returns 201 on first-time create, 200 on regenerate.
    """
    try:
        briefing, created = await lead_briefing_service.create_or_regenerate_briefing(
            session=db,
            current_user=current_user,
            lead_id=lead_id,
        )
    except BriefingGenerationError as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Briefing generation failed: {exc}",
        )

    response.status_code = 201 if created else 200
    return LeadBriefingResponse(
        briefing_id=briefing.briefing_id,
        lead_id=briefing.lead_id,
        briefing_text=briefing.briefing_text,
        prompt_version=briefing.prompt_version,
        generated_at=briefing.generated_at,
        generated_by=briefing.generated_by,
    )
