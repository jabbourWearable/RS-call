from datetime import datetime
from zoneinfo import ZoneInfo
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func

from app.core import cache as cache_helper
from app.models.base import Lead, Contact, Campaign, Call, Organization, User
from app.services import timezone_service


# ── Helpers ───────────────────────────────────────────────────────

def _today_range(org_tz: str) -> tuple[datetime, datetime]:
    """
    Returns (start_of_day_utc, end_of_day_utc) for today in the org's timezone.
    All datetimes in the DB are stored as UTC-naive values, so we shift by the
    org wall-clock offset before comparing.
    """
    zone = timezone_service.safe_zone(org_tz)
    now_local = datetime.now(zone)
    start_local = now_local.replace(hour=0, minute=0, second=0, microsecond=0)
    end_local = now_local.replace(hour=23, minute=59, second=59, microsecond=999999)
    start_utc = start_local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    end_utc = end_local.astimezone(ZoneInfo("UTC")).replace(tzinfo=None)
    return start_utc, end_utc


# ── LM cache key helpers (spec 022) ─────────────────────────────────

def _lm_leads_key(org_id, campaign_id) -> str:
    return f"lm:leads:{org_id}:{campaign_id}"

def _lm_stats_key(org_id, campaign_id) -> str:
    return f"lm:stats:{org_id}:{campaign_id}"

def _lm_timeline_key(org_id, lead_id) -> str:
    return f"lm:timeline:{org_id}:{lead_id}"

def _lm_timeline_full_key(org_id, lead_id) -> str:
    return f"lm:timeline_full:{org_id}:{lead_id}"

def _contacts_list_key(org_id) -> str:
    return f"contacts:list:{org_id}"


async def invalidate_lm_for_lead(org_id, lead_id, campaign_id=None) -> None:
    """Bust LM cache entries that change when a lead is mutated.

    Pass campaign_id whenever known so the leads-list and stats caches are
    also cleared; omit it only when the caller genuinely does not know which
    campaign the lead belongs to.
    """
    keys = [
        _lm_timeline_key(org_id, lead_id),
        _lm_timeline_full_key(org_id, lead_id),
    ]
    if campaign_id is not None:
        keys.extend([
            _lm_leads_key(org_id, campaign_id),
            _lm_stats_key(org_id, campaign_id),
        ])
    await cache_helper.invalidate(*keys)


async def invalidate_lm_for_campaign(org_id, campaign_id) -> None:
    """Bust LM leads-list and stats caches for one campaign (e.g. on roll dispatch)."""
    await cache_helper.invalidate(
        _lm_leads_key(org_id, campaign_id),
        _lm_stats_key(org_id, campaign_id),
    )


async def invalidate_contacts_for_org(org_id) -> None:
    """Bust the contacts-list cache entry for this org."""
    await cache_helper.invalidate(_contacts_list_key(org_id))


# ── Service ───────────────────────────────────────────────────────

async def get_overview(db: AsyncSession, current_user: User) -> dict:
    """
    Returns all dashboard data scoped to the current user's organisation.
    All time-sensitive queries use the organisation's configured IANA timezone
    (default Asia/Jerusalem; admin-configurable via General Settings).
    """
    # Cache-aside (feature 021-redis-cache-and-lock, FR-003).
    # 5-minute (300 s) staleness window. Every write that changes a value the
    # dashboard reports MUST call `invalidate_for_org_data(org_id, ...)`
    # immediately after its `db.commit()` — see the call sites in
    # lead_service, contact_service, call_service, roll_service,
    # inbound_call_service, and the inbound webhook in api/v1/calls.py. The
    # closed set of write-paths-that-must-invalidate is documented in
    # specs/021-redis-cache-and-lock/contracts/cache-keys.md.
    cache_key = f"dashboard:overview:{current_user.org_id}"

    async def _load() -> dict:
        return await _get_overview_uncached(db, current_user)

    return await cache_helper.get_or_set(
        cache_key,
        ttl_seconds=1800,
        loader=_load,
        expected_org_id=str(current_user.org_id),
    )


async def invalidate_for_org_data(org_id, campaign_id=None) -> None:
    """Bust every cache entry whose value depends on lead / contact / call
    data for this organization. Call this from EVERY write path that creates,
    updates, or deletes a Lead, Contact, or Call row.

    Optional ``campaign_id`` additionally busts the per-campaign overview
    cache (FR-004) — pass it whenever the writer knows which campaign the
    affected row belongs to (most lead/call writes do).

    Best-effort: a Redis failure here is logged but never raised, so a write
    that commits in PostgreSQL never appears to fail because a cache could
    not be busted. The cache will self-heal at its next TTL expiry."""
    keys = [
        f"dashboard:overview:{org_id}",
        f"campaigns:overviews:{org_id}",
    ]
    if campaign_id is not None:
        keys.append(f"campaign:overview:{org_id}:{campaign_id}")
    await cache_helper.invalidate(*keys)


async def _get_overview_uncached(db: AsyncSession, current_user: User) -> dict:
    org_id: UUID = current_user.org_id

    # Resolve the org timezone (FR-005, FR-007, FR-012).
    org_tz_result = await db.execute(
        select(Organization.timezone).where(Organization.org_id == org_id)
    )
    org_tz = org_tz_result.scalar() or "Asia/Jerusalem"
    today_start, today_end = _today_range(org_tz)

    # ── 1. Total Leads ─────────────────────────────────────────────
    total_leads_result = await db.execute(
        select(func.count(Lead.lead_id)).where(Lead.org_id == org_id)
    )
    total_leads: int = total_leads_result.scalar() or 0

    # ── 2. Total Contacts ──────────────────────────────────────────
    total_contacts_result = await db.execute(
        select(func.count(Contact.contact_id)).where(Contact.org_id == org_id)
    )
    total_contacts: int = total_contacts_result.scalar() or 0

    # ── 3. Closed Deals ────────────────────────────────────────────
    # Lead.status is a HebrewJSON column: {"current": "...", "options": [...]}
    # We cast the JSON field to text and match the Hebrew status value.
    all_leads_result = await db.execute(
        select(Lead.status).where(Lead.org_id == org_id)
    )
    all_statuses = all_leads_result.scalars().all()
    closed_deals: int = sum(
        1 for s in all_statuses
        if isinstance(s, dict) and s.get("current") == "עסקה נסגרה"
    )

    # ── 4. Follow-ups Today ────────────────────────────────────────
    # Leads whose status->current == "פולו אפ" AND follow_up_date falls today (Israel time)
    followup_leads_result = await db.execute(
        select(Lead.lead_id, Lead.name, Lead.campaign_name, Lead.follow_up_date, Lead.status)
        .where(
            Lead.org_id == org_id,
            Lead.follow_up_date >= today_start,
            Lead.follow_up_date <= today_end,
        )
    )
    followup_rows = followup_leads_result.all()

    follow_ups_today = [
        {
            "lead_id": str(row.lead_id),
            "name": row.name,
            "campaign_name": row.campaign_name,
            "follow_up_date": row.follow_up_date.isoformat() if row.follow_up_date else None,
        }
        for row in followup_rows
        if isinstance(row.status, dict) and row.status.get("current") == "פולו אפ"
    ]

    # ── 5. Campaigns with lead counts ──────────────────────────────
    campaigns_result = await db.execute(
        select(Campaign).where(Campaign.org_id == org_id)
    )
    campaigns = campaigns_result.scalars().all()

    # Count leads per campaign in a single aggregated query
    leads_per_campaign_result = await db.execute(
        select(Lead.campaign_id, func.count(Lead.lead_id).label("leads_count"))
        .where(Lead.org_id == org_id)
        .group_by(Lead.campaign_id)
    )
    leads_count_map: dict[UUID, int] = {
        row.campaign_id: row.leads_count
        for row in leads_per_campaign_result.all()
    }

    campaigns_data = [
        {
            "campaign_id": str(c.campaign_id),
            "name": c.name,
            "status": c.status,
            "leads_count": leads_count_map.get(c.campaign_id, 0),
        }
        for c in campaigns
    ]

    # ── 6. Total Calls & Calls Today ──────────────────────────────
    total_calls_result = await db.execute(
        select(func.count(Call.call_id)).where(Call.org_id == org_id)
    )
    total_calls: int = total_calls_result.scalar() or 0

    total_calls_today_result = await db.execute(
        select(func.count(Call.call_id)).where(
            Call.org_id == org_id,
            Call.created_at >= today_start,
            Call.created_at <= today_end,
        )
    )
    total_calls_today: int = total_calls_today_result.scalar() or 0

    # ── Assemble & Return ─────────────────────────────────────────
    return {
        "total_leads": total_leads,
        "total_contacts": total_contacts,
        "closed_deals": closed_deals,
        "total_calls": total_calls,
        "total_calls_today": total_calls_today,
        "follow_ups_today": follow_ups_today,
        "campaigns": campaigns_data,
    }
