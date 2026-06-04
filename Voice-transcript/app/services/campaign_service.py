from uuid import UUID
from datetime import datetime
import asyncio

from fastapi import HTTPException, status
from sqlalchemy.future import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlalchemy import func, cast, Date, update

from app.core import cache as cache_helper
from app.models.base import Campaign, CampaignSettings, Lead, Call, User, LeadComment, LeadStatusHistory, LeadBriefing, InboundCallNotification, UnknownInbound
from app.services.org_phone_number_service import OrgPhoneNumberService


# ── Cache-key helpers (feature 021-redis-cache-and-lock) ─────────────────
# Centralized here so the read sites and the invalidation sites construct
# byte-identical keys (a typo at one site silently misses the cache forever).

def _campaign_overview_key(org_id, campaign_id) -> str:
    return f"campaign:overview:{org_id}:{campaign_id}"


def _campaigns_overviews_key(org_id) -> str:
    return f"campaigns:overviews:{org_id}"


DEFAULT_STATUS_OPTIONS = {
    "statuses": [
        "ממתין",        # pending
        "ענה",          # answered
        "לא רלוונטי",   # not relevant
        "עסקה נסגרה",   # closed deal
        "פולו אפ",      # follow up
        "פגישה",        # meeting (scheduled-meeting calendar — feature 034)
        "אל תתקשר"      # do not call
    ]
}


class CampaignService:

    # ── CREATE CAMPAIGN + AUTO CREATE SETTINGS ────────────────────────────────

    @staticmethod
    async def create_campaign(db: AsyncSession, payload, current_user: User) -> Campaign:

        # Guard: campaign name must be unique within the org
        result = await db.execute(
            select(Campaign).where(
                Campaign.name == payload.name,
                Campaign.org_id == current_user.org_id
            )
        )
        if result.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail=f"Campaign '{payload.name}' already exists in your organization.",
            )

        # Create Campaign
        campaign = Campaign(
            org_id=current_user.org_id,
            created_by=current_user.user_id,
            name=payload.name,
            description=payload.description,
            status=payload.status,
        )
        db.add(campaign)
        await db.flush()        # get campaign_id before creating settings

        # Auto-create default CampaignSettings
        settings = CampaignSettings(
            campaign_id=campaign.campaign_id,
            max_calls_to_unanswered_lead=3,
            campaign_status=DEFAULT_STATUS_OPTIONS,
        )
        db.add(settings)
        await db.commit()

        # Reload with settings relationship
        result = await db.execute(
            select(Campaign)
            .where(Campaign.campaign_id == campaign.campaign_id)
            .options(selectinload(Campaign.settings))
        )
        # Invalidate campaigns list + dashboard cache so the new campaign
        # appears immediately in the Leads and Lead Management dropdowns.
        await cache_helper.invalidate(
            _campaigns_overviews_key(current_user.org_id),
            f"dashboard:overview:{current_user.org_id}",
        )
        return result.scalars().first()

    # ── GET OR CREATE EXTERNAL-MEETINGS BUCKET ───────────────────────────────

    @staticmethod
    async def get_or_create_external_campaign(db: AsyncSession, current_user: User) -> Campaign:
        """Return the per-org hidden campaign that holds external (no-campaign)
        meetings, creating it (and its CampaignSettings row) on first use.

        Flagged is_external=True so it is excluded from list_campaigns
        (feature 034, owner decision D4). Mirrors create_campaign so no
        NOT-NULL / relationship invariants break.
        """
        result = await db.execute(
            select(Campaign)
            .where(
                Campaign.org_id == current_user.org_id,
                Campaign.is_external == True,  # noqa: E712
            )
            .limit(1)
        )
        existing = result.scalars().first()
        if existing:
            return existing

        campaign = Campaign(
            org_id=current_user.org_id,
            created_by=current_user.user_id,
            name="External Meetings",
            description="Auto-created bucket for external (no-campaign) meetings",
            status="active",
            is_external=True,
        )
        db.add(campaign)
        await db.flush()        # get campaign_id before creating settings

        # Mirror create_campaign: every campaign owns a CampaignSettings row.
        settings = CampaignSettings(
            campaign_id=campaign.campaign_id,
            max_calls_to_unanswered_lead=3,
            campaign_status=DEFAULT_STATUS_OPTIONS,
        )
        db.add(settings)
        await db.commit()
        await db.refresh(campaign)
        return campaign

    # ── LIST CAMPAIGNS ────────────────────────────────────────────────────────

    @staticmethod
    async def list_campaigns(db: AsyncSession, current_user: User):
        # Exclude the reserved external-meetings bucket (is_external=True) so it
        # never appears in the dropdown/list (feature 034, owner decision D4).
        result = await db.execute(
            select(Campaign)
            .where(
                Campaign.org_id == current_user.org_id,
                Campaign.is_external == False,  # noqa: E712
            )
            .options(selectinload(Campaign.settings))
            .order_by(Campaign.created_at.desc())
        )
        return result.scalars().all()

    # ── GET SINGLE CAMPAIGN ───────────────────────────────────────────────────

    @staticmethod
    async def get_campaign(db: AsyncSession, campaign_id: UUID, current_user: User) -> Campaign:
        result = await db.execute(
            select(Campaign)
            .where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id     # org isolation
            )
            .options(selectinload(Campaign.settings))
        )
        campaign = result.scalars().first()
        if not campaign:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Campaign not found.",
            )
        return campaign

    # ── UPDATE SETTINGS ───────────────────────────────────────────────────────

    @staticmethod
    async def update_settings(db: AsyncSession, campaign_id: UUID, payload, current_user: User) -> CampaignSettings:

        # Guard: campaign must belong to same org
        camp_result = await db.execute(
            select(Campaign).where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id
            )
        )
        if not camp_result.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Campaign not found.",
            )

        # Get settings
        result = await db.execute(
            select(CampaignSettings).where(CampaignSettings.campaign_id == campaign_id)
        )
        settings = result.scalars().first()
        if not settings:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Campaign settings not found.",
            )

        # Update only fields that were sent
        if payload.primary_phone_id is not None:
            await OrgPhoneNumberService.validate_phone_for_org(db, payload.primary_phone_id, current_user.org_id)
            settings.primary_phone_id = payload.primary_phone_id
        if payload.secondary_phone_id is not None:
            await OrgPhoneNumberService.validate_phone_for_org(db, payload.secondary_phone_id, current_user.org_id)
            settings.secondary_phone_id = payload.secondary_phone_id
        if (
            (payload.primary_phone_id or settings.primary_phone_id)
            and (payload.secondary_phone_id or settings.secondary_phone_id)
        ):
            p_id = payload.primary_phone_id or settings.primary_phone_id
            s_id = payload.secondary_phone_id or settings.secondary_phone_id
            if p_id == s_id:
                raise HTTPException(
                    status_code=400,
                    detail="Primary and secondary phone numbers must be different.",
                )
        if payload.change_number_after is not None:
            settings.change_number_after = payload.change_number_after
        if payload.max_calls_to_unanswered_lead is not None:
            settings.max_calls_to_unanswered_lead = payload.max_calls_to_unanswered_lead
        if payload.campaign_status is not None:
            settings.campaign_status = payload.campaign_status
        
        if payload.calling_algorithm is not None:

            if payload.calling_algorithm not in {"priority", "random", "sequential"}:
                raise HTTPException(
                    status_code=400,
                    detail="calling_algorithm must be one of: priority, random, sequential"
                )
            
            settings.calling_algorithm = payload.calling_algorithm

        if payload.cooldown_minutes is not None:
            settings.cooldown_minutes = payload.cooldown_minutes

        if payload.ring_timeout_seconds is not None:
            settings.ring_timeout_seconds = max(5, payload.ring_timeout_seconds)

        settings.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(settings)
        # Invalidate cached overviews after settings edit (feature 021, FR-007).
        await cache_helper.invalidate(
            _campaign_overview_key(current_user.org_id, campaign_id),
            _campaigns_overviews_key(current_user.org_id),
            f"dashboard:overview:{current_user.org_id}",
        )
        return settings

    # ── UPDATE PROMPTS (owner-only, feature 035) ──────────────────────────────

    @staticmethod
    async def update_prompts(db: AsyncSession, campaign_id: UUID, payload, current_user: User) -> CampaignSettings:

        # Guard: campaign must belong to same org
        camp_result = await db.execute(
            select(Campaign).where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id
            )
        )
        if not camp_result.scalars().first():
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Campaign not found.",
            )

        # Get settings
        result = await db.execute(
            select(CampaignSettings).where(CampaignSettings.campaign_id == campaign_id)
        )
        settings = result.scalars().first()
        if not settings:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Campaign settings not found.",
            )

        # Apply revert-or-override logic for summary prompt
        if getattr(payload, "revert_summary_prompt", False):
            settings.summary_prompt_override = None
        elif getattr(payload, "summary_prompt_override", None) is not None:
            settings.summary_prompt_override = payload.summary_prompt_override

        # Apply revert-or-override logic for briefing prompt
        if getattr(payload, "revert_briefing_prompt", False):
            settings.briefing_prompt_override = None
        elif getattr(payload, "briefing_prompt_override", None) is not None:
            settings.briefing_prompt_override = payload.briefing_prompt_override

        settings.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(settings)
        # Invalidate cached overviews (same as update_settings).
        await cache_helper.invalidate(
            _campaign_overview_key(current_user.org_id, campaign_id),
            _campaigns_overviews_key(current_user.org_id),
            f"dashboard:overview:{current_user.org_id}",
        )
        return settings

    # ── UPDATE CAMPAIGN ───────────────────────────────────────────────────────

    @staticmethod
    async def update_campaign(db: AsyncSession, campaign_id: UUID, payload, current_user: User) -> Campaign:

        # Guard: campaign must exist and belong to same org
        result = await db.execute(
            select(Campaign)
            .where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id
            )
            .options(selectinload(Campaign.settings))
        )
        campaign = result.scalars().first()
        if not campaign:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Campaign not found.",
            )

        # Guard: new name must not conflict with another campaign in the same org
        if payload.name is not None and payload.name != campaign.name:
            conflict = await db.execute(
                select(Campaign).where(
                    Campaign.name == payload.name,
                    Campaign.org_id == current_user.org_id,
                    Campaign.campaign_id != campaign_id,
                )
            )
            if conflict.scalars().first():
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=f"A campaign named '{payload.name}' already exists in your organization.",
                )

        # Guard: status must be a valid value
        if payload.status is not None:
            valid_statuses = {"draft", "active", "paused", "completed"}
            if payload.status not in valid_statuses:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Invalid status. Must be one of: {', '.join(valid_statuses)}",
                )

        # Apply only the supplied fields
        if payload.name is not None:
            campaign.name = payload.name
        if payload.description is not None:
            campaign.description = payload.description
        if payload.status is not None:
            campaign.status = payload.status

        campaign.updated_at = datetime.utcnow()
        await db.commit()
        await db.refresh(campaign)
        # Invalidate cached overviews after campaign edit (feature 021, FR-007).
        await cache_helper.invalidate(
            _campaign_overview_key(current_user.org_id, campaign_id),
            _campaigns_overviews_key(current_user.org_id),
            f"dashboard:overview:{current_user.org_id}",
        )
        return campaign

    # ── CAMPAIGN OVERVIEW (settings + full stats) ────────────────────────────

    @staticmethod
    async def get_campaign_overview(db: AsyncSession, campaign_id: UUID, current_user: User) -> dict:
        # Cache-aside (feature 021-redis-cache-and-lock, FR-004):
        # 1800-second (30-minute) staleness; explicit invalidation on every
        # campaign edit + every lead/call write for this campaign keeps the
        # cache fresh, so the long TTL is a safety-net only.
        cache_key = _campaign_overview_key(current_user.org_id, campaign_id)

        async def _load() -> dict:
            return await CampaignService._get_campaign_overview_uncached(db, campaign_id, current_user)

        return await cache_helper.get_or_set(
            cache_key,
            ttl_seconds=1800,
            loader=_load,
            expected_org_id=str(current_user.org_id),
        )

    @staticmethod
    async def _get_campaign_overview_uncached(db: AsyncSession, campaign_id: UUID, current_user: User) -> dict:
        # Guard: campaign must exist and belong to the org
        camp_result = await db.execute(
            select(Campaign)
            .where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id
            )
            .options(selectinload(Campaign.settings))
        )
        campaign = camp_result.scalars().first()
        if not campaign:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Campaign not found.",
            )

        settings = campaign.settings

        # ── Lead stats ────────────────────────────────────────────────────────
        leads_result = await db.execute(
            select(Lead).where(
                Lead.campaign_id == campaign_id,
                Lead.org_id == current_user.org_id,
            )
        )
        all_leads = leads_result.scalars().all()

        today = datetime.utcnow().date()
        stat_map = {
            "total_leads": len(all_leads),
            "pending": 0,
            "answered": 0,
            "not_relevant": 0,
            "closed_deals": 0,
            "follow_up": 0,
            "do_not_call": 0,
        }
        for lead in all_leads:
            cur = lead.status.get("current", "ממתין") if lead.status else "ממתין"
            if cur == "ממתין":          stat_map["pending"]      += 1
            elif cur == "ענה":          stat_map["answered"]     += 1
            elif cur == "לא רלוונטי":  stat_map["not_relevant"] += 1
            elif cur == "עסקה נסגרה":  stat_map["closed_deals"] += 1
            elif cur == "פולו אפ":     stat_map["follow_up"]    += 1
            elif cur == "אל תתקשר":   stat_map["do_not_call"]  += 1

        # ── Call stats ────────────────────────────────────────────────────────
        total_calls_result = await db.execute(
            select(func.count(Call.call_id)).where(
                Call.campaign_id == campaign_id,
                Call.org_id == current_user.org_id,
            )
        )
        total_calls = total_calls_result.scalar() or 0

        answered_calls_result = await db.execute(
            select(func.count(Call.call_id)).where(
                Call.campaign_id == campaign_id,
                Call.org_id == current_user.org_id,
                Call.status == "completed",
            )
        )
        answered_calls = answered_calls_result.scalar() or 0

        today_calls_result = await db.execute(
            select(func.count(Call.call_id)).where(
                Call.campaign_id == campaign_id,
                Call.org_id == current_user.org_id,
                cast(Call.created_at, Date) == today,
            )
        )
        calls_today = today_calls_result.scalar() or 0

        return {
            "campaign_id": str(campaign.campaign_id),
            "name": campaign.name,
            "description": campaign.description,
            "status": campaign.status,
            "created_at": campaign.created_at,
            "updated_at": campaign.updated_at,
            "settings": settings,
            "stats": {
                **stat_map,
                "total_calls": total_calls,
                "answered_calls": answered_calls,
                "calls_today": calls_today,
            },
        }

    # ── LIST ALL OVERVIEWS ────────────────────────────────────────────────────

    @staticmethod
    async def list_all_overviews(db: AsyncSession, current_user: User) -> list:
        """Returns settings + full stats for every campaign in the org in one shot."""
        # Cache-aside (feature 021-redis-cache-and-lock, FR-004):
        # 1800-second (30-minute) staleness; same invalidation triggers as the
        # per-campaign overview (any campaign edit/create/delete + any
        # lead/call write invalidates the list view).
        cache_key = _campaigns_overviews_key(current_user.org_id)

        async def _load() -> list:
            return await CampaignService._list_all_overviews_uncached(db, current_user)

        return await cache_helper.get_or_set(
            cache_key,
            ttl_seconds=1800,
            loader=_load,
            # The cached list is a JSON array, not an object — the helper's
            # org_id defense-in-depth check trusts the key shape in that case.
            expected_org_id=str(current_user.org_id),
        )

    @staticmethod
    async def _list_all_overviews_uncached(db: AsyncSession, current_user: User) -> list:
        campaigns_result = await db.execute(
            select(Campaign)
            .where(Campaign.org_id == current_user.org_id)
            .order_by(Campaign.created_at.desc())
        )
        campaigns = campaigns_result.scalars().all()

        overviews = await asyncio.gather(*[
            CampaignService._get_campaign_overview_uncached(
                db=db,
                campaign_id=campaign.campaign_id,
                current_user=current_user,
            )
            for campaign in campaigns
        ])
        return list(overviews)

    # ── DELETE CAMPAIGN ───────────────────────────────────────────────────────

    @staticmethod
    async def delete_campaign(db: AsyncSession, campaign_id: UUID, current_user: User):
        result = await db.execute(
            select(Campaign).where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id
            )
        )
        campaign = result.scalars().first()
        if not campaign:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Campaign not found.",
            )

        # Delete lead children first (LeadComment, LeadStatusHistory, LeadBriefing),
        # then the leads themselves, then settings, then the campaign.
        # lead.campaign_id is NOT NULL so SQLAlchemy cannot SET NULL — must delete explicitly.
        leads_result = await db.execute(
            select(Lead).where(Lead.campaign_id == campaign_id)
        )
        leads = leads_result.scalars().all()
        lead_ids = [lead.lead_id for lead in leads]

        if lead_ids:
            for child_model in (LeadComment, LeadStatusHistory, LeadBriefing):
                children = await db.execute(
                    select(child_model).where(child_model.lead_id.in_(lead_ids))
                )
                for child in children.scalars().all():
                    await db.delete(child)
            await db.flush()

            # Null out nullable FKs on tables that reference lead but use no ON DELETE rule
            await db.execute(
                update(InboundCallNotification)
                .where(InboundCallNotification.lead_id.in_(lead_ids))
                .values(lead_id=None)
            )
            await db.execute(
                update(UnknownInbound)
                .where(UnknownInbound.converted_to_lead_id.in_(lead_ids))
                .values(converted_to_lead_id=None)
            )
            await db.flush()

            for lead in leads:
                await db.delete(lead)
            await db.flush()

        settings_result = await db.execute(
            select(CampaignSettings).where(CampaignSettings.campaign_id == campaign_id)
        )
        settings = settings_result.scalars().first()
        if settings:
            await db.delete(settings)
            await db.flush()

        await db.delete(campaign)
        await db.commit()
        # Invalidate cached overviews after campaign deletion (feature 021, FR-007).
        await cache_helper.invalidate(
            _campaign_overview_key(current_user.org_id, campaign_id),
            _campaigns_overviews_key(current_user.org_id),
            f"dashboard:overview:{current_user.org_id}",
        )
        return None