from typing import Literal, Optional

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.dependencies import require_admin
from app.database import get_session
from app.models.base import User
from app.services import billing_service

router = APIRouter(prefix="/billing", tags=["billing"])


# ── Response schemas ──────────────────────────────────────────────────────────

class BillingSummaryResponse(BaseModel):
    period_start_utc: str
    period_end_utc: str
    org_timezone: str
    currency: str
    base_fee_agorot: float
    call_minutes: int
    call_cost_agorot: float
    ai_minutes: int
    ai_cost_agorot: float
    extra_numbers_cost_agorot: float
    total_agorot: float
    included_number_id: Optional[str]


class CallUsageLine(BaseModel):
    call_id: str
    created_at_utc: str
    duration_seconds: int
    billable_minutes: int
    cost_agorot: float
    non_billable: bool


class AIUsageLine(BaseModel):
    call_id: str
    analysis_id: str
    input_tokens: Optional[int]
    output_tokens: Optional[int]
    total_tokens: int
    ai_minutes: int


class PhoneNumberLine(BaseModel):
    org_phone_number_id: str
    phone_number: str
    provisioned_at_utc: str
    included: bool
    days_held_in_period: int
    cost_agorot: float


class LineItemsResponse(BaseModel):
    type: str
    page: int
    size: int
    total: int
    items: list


class BillingPriceListResponse(BaseModel):
    pricelist_id: str
    currency: str
    base_fee_agorot: float
    per_call_minute_agorot: float
    ai_fee_agorot: float
    updated_at: str
    updated_by: Optional[str]


class BillingPriceListUpdate(BaseModel):
    base_fee_agorot: Optional[float] = None
    per_call_minute_agorot: Optional[float] = None
    ai_fee_agorot: Optional[float] = None

    @field_validator("base_fee_agorot", "per_call_minute_agorot",
                     "ai_fee_agorot", mode="before")
    @classmethod
    def non_negative(cls, v):
        if v is not None and float(v) < 0:
            raise ValueError("Amount must be >= 0")
        return v


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.get("/summary", response_model=BillingSummaryResponse)
async def get_billing_summary(
    current_user: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    summary = await billing_service.build_summary(session, current_user)
    return summary


@router.get("/line-items", response_model=LineItemsResponse)
async def get_line_items(
    type: Literal["calls", "ai", "numbers"] = Query(...),
    page: int = Query(1, ge=1),
    size: int = Query(50, ge=1, le=200),
    current_user: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    from sqlalchemy import select
    from app.models.base import Organization

    org_result = await session.execute(
        select(Organization).where(Organization.org_id == current_user.org_id)
    )
    org = org_result.scalar_one()
    start_utc, end_utc, days_in_period = billing_service.get_current_period(org)
    pl = await billing_service.get_or_create_price_list(session, org.org_id)

    if type == "calls":
        items, total = await billing_service.list_call_lines(
            session, org.org_id, start_utc, end_utc, pl, page, size
        )
    elif type == "ai":
        items, total = await billing_service.list_ai_lines(
            session, org.org_id, start_utc, end_utc, page, size
        )
    else:
        items, total = await billing_service.list_number_lines(
            session, org.org_id, start_utc, end_utc, days_in_period, page, size
        )

    return {"type": type, "page": page, "size": size, "total": total, "items": items}


@router.get("/price-list", response_model=BillingPriceListResponse)
async def get_price_list(
    current_user: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    pl = await billing_service.get_price_list(session, current_user.org_id)
    return {
        "pricelist_id": str(pl.pricelist_id),
        "currency": pl.currency,
        "base_fee_agorot": pl.base_fee_agorot,
        "per_call_minute_agorot": pl.per_call_minute_agorot,
        "ai_fee_agorot": pl.ai_fee_agorot,
        "updated_at": pl.updated_at.isoformat() + "+00:00",
        "updated_by": str(pl.updated_by) if pl.updated_by else None,
    }


@router.put("/price-list", response_model=BillingPriceListResponse)
async def update_price_list(
    payload: BillingPriceListUpdate,
    current_user: User = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
):
    pl = await billing_service.update_price_list(
        session, current_user.org_id, payload.model_dump(exclude_none=True), current_user.user_id
    )
    await session.commit()
    return {
        "pricelist_id": str(pl.pricelist_id),
        "currency": pl.currency,
        "base_fee_agorot": pl.base_fee_agorot,
        "per_call_minute_agorot": pl.per_call_minute_agorot,
        "ai_fee_agorot": pl.ai_fee_agorot,
        "updated_at": pl.updated_at.isoformat() + "+00:00",
        "updated_by": str(pl.updated_by) if pl.updated_by else None,
    }
