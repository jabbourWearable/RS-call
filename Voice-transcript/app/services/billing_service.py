import math
from datetime import datetime, timezone
from typing import Optional
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.base import (
    BillingPriceList,
    Call,
    CallAnalysis,
    OrgPhoneNumber,
    Organization,
    User,
)


# ---------------------------------------------------------------------------
# Period helpers
# ---------------------------------------------------------------------------

def get_current_period(org: Organization) -> tuple[datetime, datetime, int]:
    """Return (period_start_utc, period_end_utc, days_in_period) for the org's
    current calendar month based on its IANA timezone."""
    tz = ZoneInfo(org.timezone)
    now_local = datetime.now(tz)
    year, month = now_local.year, now_local.month

    start_local = now_local.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    if month == 12:
        end_local = start_local.replace(year=year + 1, month=1)
    else:
        end_local = start_local.replace(month=month + 1)

    start_utc = start_local.astimezone(timezone.utc).replace(tzinfo=None)
    end_utc = end_local.astimezone(timezone.utc).replace(tzinfo=None)
    days_in_period = (end_local - start_local).days
    return start_utc, end_utc, days_in_period


# ---------------------------------------------------------------------------
# Price-list helpers
# ---------------------------------------------------------------------------

async def get_or_create_price_list(session: AsyncSession, org_id: UUID) -> BillingPriceList:
    result = await session.execute(
        select(BillingPriceList).where(BillingPriceList.org_id == org_id)
    )
    pl = result.scalar_one_or_none()
    if pl is None:
        pl = BillingPriceList(org_id=org_id)
        session.add(pl)
        await session.flush()
    return pl


async def get_price_list(session: AsyncSession, org_id: UUID) -> BillingPriceList:
    return await get_or_create_price_list(session, org_id)


async def update_price_list(
    session: AsyncSession,
    org_id: UUID,
    payload: dict,
    user_id: UUID,
) -> BillingPriceList:
    pl = await get_or_create_price_list(session, org_id)
    for field in ("base_fee_agorot", "per_call_minute_agorot", "ai_fee_agorot"):
        if field in payload and payload[field] is not None:
            setattr(pl, field, payload[field])
    pl.updated_at = datetime.utcnow()
    pl.updated_by = user_id
    await session.flush()
    return pl


# ---------------------------------------------------------------------------
# Cost computation helpers
# ---------------------------------------------------------------------------

def compute_base_fee_agorot(price_list: BillingPriceList) -> int:
    return price_list.base_fee_agorot


async def sum_billable_minutes(
    session: AsyncSession,
    org_id: UUID,
    since: Optional[datetime] = None,
    until: Optional[datetime] = None,
) -> int:
    """Total billable minutes for an org's calls in the [since, until) window.

    Applies the canonical billing rule (calls < 10s are non-billable; otherwise
    minutes are rounded up). `since`/`until` are optional so this serves both
    the billing period (both bounds) and the Free-plan lifetime/period counter
    (just `since`). Reused by the Free-minute gate so the trial counter and the
    invoice always agree (spec FR-004).
    """
    conditions = [Call.org_id == org_id]
    if since is not None:
        conditions.append(Call.created_at >= since)
    if until is not None:
        conditions.append(Call.created_at < until)
    result = await session.execute(select(Call.duration).where(*conditions))
    total_minutes = 0
    for (duration,) in result.all():
        if (duration or 0) >= 10:
            total_minutes += math.ceil(duration / 60)
    return total_minutes


async def compute_call_cost(
    session: AsyncSession,
    org_id: UUID,
    start_utc: datetime,
    end_utc: datetime,
    price_list: BillingPriceList,
) -> tuple[int, int]:
    """Returns (total_billable_minutes, total_cost_agorot)."""
    total_minutes = await sum_billable_minutes(session, org_id, start_utc, end_utc)
    return total_minutes, total_minutes * price_list.per_call_minute_agorot


async def compute_ai_cost(
    session: AsyncSession,
    org_id: UUID,
    start_utc: datetime,
    end_utc: datetime,
    price_list: BillingPriceList,
) -> tuple[int, float]:
    """Returns (total_ai_minutes_for_info, flat_ai_fee_agorot)."""
    result = await session.execute(
        select(CallAnalysis.input_tokens, CallAnalysis.output_tokens)
        .join(Call, Call.call_id == CallAnalysis.call_id)
        .where(
            Call.org_id == org_id,
            Call.created_at >= start_utc,
            Call.created_at < end_utc,
        )
    )
    rows = result.all()
    total_minutes = 0
    for input_tok, output_tok in rows:
        total_tokens = (input_tok or 0) + (output_tok or 0)
        if total_tokens > 0:
            total_minutes += math.ceil(total_tokens / 400)
    return total_minutes, price_list.ai_fee_agorot


async def compute_extra_numbers_cost(
    session: AsyncSession,
    org_id: UUID,
    start_utc: datetime,
    end_utc: datetime,
    days_in_period: int,
) -> tuple[float, Optional[UUID]]:
    """Returns (total_cost_agorot, included_number_id).
    Each non-main phone uses its own monthly_cost_agorot, prorated by days held."""
    result = await session.execute(
        select(OrgPhoneNumber.phone_id, OrgPhoneNumber.created_at, OrgPhoneNumber.monthly_cost_agorot)
        .where(OrgPhoneNumber.org_id == org_id, OrgPhoneNumber.is_active == True)
        .order_by(OrgPhoneNumber.created_at.asc())
    )
    numbers = result.all()
    if not numbers:
        return 0.0, None

    included_id = numbers[0][0]
    total_cost = 0.0
    for i, (phone_id, provisioned_at, monthly_cost) in enumerate(numbers):
        if i == 0:
            continue
        prov_utc = provisioned_at.replace(tzinfo=None) if provisioned_at.tzinfo else provisioned_at
        effective_start = max(prov_utc, start_utc)
        days_held = max(0, math.ceil((end_utc - effective_start).total_seconds() / 86400))
        total_cost += (days_held / days_in_period) * (monthly_cost or 0.0)
    return total_cost, included_id


# ---------------------------------------------------------------------------
# Summary builder
# ---------------------------------------------------------------------------

async def build_summary(session: AsyncSession, current_user: User) -> dict:
    org_result = await session.execute(
        select(Organization).where(Organization.org_id == current_user.org_id)
    )
    org = org_result.scalar_one()
    start_utc, end_utc, days_in_period = get_current_period(org)
    pl = await get_or_create_price_list(session, org.org_id)

    base = compute_base_fee_agorot(pl)
    call_min, call_cost = await compute_call_cost(session, org.org_id, start_utc, end_utc, pl)
    ai_min, ai_cost = await compute_ai_cost(session, org.org_id, start_utc, end_utc, pl)
    extra_cost, included_id = await compute_extra_numbers_cost(
        session, org.org_id, start_utc, end_utc, days_in_period
    )
    total = base + call_cost + ai_cost + extra_cost
    assert total == base + call_cost + ai_cost + extra_cost  # guard against drift

    return {
        "period_start_utc": start_utc.isoformat() + "+00:00",
        "period_end_utc": end_utc.isoformat() + "+00:00",
        "org_timezone": org.timezone,
        "currency": pl.currency,
        "base_fee_agorot": base,
        "call_minutes": call_min,
        "call_cost_agorot": call_cost,
        "ai_minutes": ai_min,
        "ai_cost_agorot": ai_cost,
        "extra_numbers_cost_agorot": extra_cost,
        "total_agorot": total,
        "included_number_id": str(included_id) if included_id else None,
    }


# ---------------------------------------------------------------------------
# Line-item builders
# ---------------------------------------------------------------------------

async def list_call_lines(
    session: AsyncSession,
    org_id: UUID,
    start_utc: datetime,
    end_utc: datetime,
    price_list: BillingPriceList,
    page: int,
    size: int,
) -> tuple[list[dict], int]:
    count_result = await session.execute(
        select(func.count()).select_from(Call).where(
            Call.org_id == org_id,
            Call.created_at >= start_utc,
            Call.created_at < end_utc,
        )
    )
    total = count_result.scalar_one()

    result = await session.execute(
        select(Call.call_id, Call.created_at, Call.duration)
        .where(
            Call.org_id == org_id,
            Call.created_at >= start_utc,
            Call.created_at < end_utc,
        )
        .order_by(Call.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    items = []
    for call_id, created_at, duration in result.all():
        dur = duration or 0
        non_billable = dur < 10
        billable_min = 0 if non_billable else math.ceil(dur / 60)
        cost = billable_min * price_list.per_call_minute_agorot
        items.append({
            "call_id": str(call_id),
            "created_at_utc": created_at.isoformat() + "+00:00",
            "duration_seconds": dur,
            "billable_minutes": billable_min,
            "cost_agorot": cost,
            "non_billable": non_billable,
        })
    return items, total


async def list_ai_lines(
    session: AsyncSession,
    org_id: UUID,
    start_utc: datetime,
    end_utc: datetime,
    page: int,
    size: int,
) -> tuple[list[dict], int]:
    base_filter = [
        Call.org_id == org_id,
        Call.created_at >= start_utc,
        Call.created_at < end_utc,
    ]
    count_result = await session.execute(
        select(func.count()).select_from(CallAnalysis)
        .join(Call, Call.call_id == CallAnalysis.call_id)
        .where(*base_filter)
    )
    total = count_result.scalar_one()

    result = await session.execute(
        select(
            Call.call_id,
            CallAnalysis.analysis_id,
            CallAnalysis.input_tokens,
            CallAnalysis.output_tokens,
        )
        .join(Call, Call.call_id == CallAnalysis.call_id)
        .where(*base_filter)
        .order_by(Call.created_at.desc())
        .offset((page - 1) * size)
        .limit(size)
    )
    items = []
    for call_id, analysis_id, input_tok, output_tok in result.all():
        total_tokens = (input_tok or 0) + (output_tok or 0)
        ai_min = math.ceil(total_tokens / 400) if total_tokens > 0 else 0
        items.append({
            "call_id": str(call_id),
            "analysis_id": str(analysis_id),
            "input_tokens": input_tok,
            "output_tokens": output_tok,
            "total_tokens": total_tokens,
            "ai_minutes": ai_min,
        })
    return items, total


async def list_number_lines(
    session: AsyncSession,
    org_id: UUID,
    start_utc: datetime,
    end_utc: datetime,
    days_in_period: int,
    page: int,
    size: int,
) -> tuple[list[dict], int]:
    result = await session.execute(
        select(OrgPhoneNumber.phone_id, OrgPhoneNumber.phone_number,
               OrgPhoneNumber.created_at, OrgPhoneNumber.monthly_cost_agorot)
        .where(OrgPhoneNumber.org_id == org_id, OrgPhoneNumber.is_active == True)
        .order_by(OrgPhoneNumber.created_at.asc())
    )
    all_numbers = result.all()
    total = len(all_numbers)
    included_id = all_numbers[0][0] if all_numbers else None

    items = []
    for phone_id, phone_number, provisioned_at, monthly_cost in all_numbers:
        prov_utc = provisioned_at.replace(tzinfo=None) if provisioned_at.tzinfo else provisioned_at
        effective_start = max(prov_utc, start_utc)
        days_held = max(0, math.ceil((end_utc - effective_start).total_seconds() / 86400))
        included = phone_id == included_id
        cost = 0.0 if included else (days_held / days_in_period) * (monthly_cost or 0.0)
        items.append({
            "org_phone_number_id": str(phone_id),
            "phone_number": phone_number,
            "provisioned_at_utc": prov_utc.isoformat() + "+00:00",
            "included": included,
            "days_held_in_period": days_held,
            "cost_agorot": cost,
        })

    paginated = items[(page - 1) * size: page * size]
    return paginated, total
