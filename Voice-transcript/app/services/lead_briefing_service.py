"""Lead Briefing Service.

Generates a short, agent-facing Hebrew briefing for a single lead from that
lead's fields (structured columns + `extra_data`). The briefing is produced
synchronously via the Groq LLM client, persisted one-per-lead, and surfaced on
the lead's call-timeline card.

This module intentionally does NOT pull in call history, transcripts, or prior
call summaries — that is a separate, future feature (spec FR-021).
"""
from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Optional, Tuple
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core import business_types, plans
from app.integrations.llm_client import LLMClient
from app.models.base import Campaign, CampaignSettings, Lead, LeadBriefing, Organization, User
from app.services import market_comparables_service, plan_service, timezone_service

logger = logging.getLogger(__name__)

DEFAULT_BRIEFING_PROMPT_VERSION = "default-v1"
CAMPAIGN_CUSTOM_PROMPT_VERSION = "campaign-custom"
REALESTATE_BRIEFING_PROMPT_VERSION = "realestate-default-v1"

DEFAULT_BRIEFING_PROMPT = """\
אתה עוזר למוקדן ישראלי בחברה שמתקשרת לבעלי נכסים שמעוניינים למכור או להשכיר
(דירות, בתים, נדל"ן). הלידים *אינם* קונים פוטנציאליים — הם בעלי הנכס שמציעים אותו.
קיבלת את נתוני הליד בפורמט JSON. צור תקציר קצר בעברית (פסקה אחת, 3–6 משפטים)
שמטרתו להכין את המוקדן לשיחה הקרובה. התקציר חייב לכלול:
  1) מי הליד (שם, מקום, פרטים חשובים),
  2) איזה נכס הוא מציע ובאילו תנאים (סוג הנכס, גודל, מחיר, מכירה או השכרה, כל פרט רלוונטי שמופיע בשדות),
  3) זווית פתיחה מומלצת אחת לשיחה.
אל תמציא מידע שלא קיים בנתונים. אם יש מעט מידע, אמור זאת בקצרה.
אין להזכיר שיחות קודמות או תמלילי שיחות — אלה אינם מסופקים.
החזר רק את הפסקה עצמה, ללא כותרות וללא פורמט נוסף.
"""

DEFAULT_REALESTATE_BRIEFING_PROMPT = """\
אתה אנליסט נדל"ן שמכין מתווך ישראלי לקראת שיחת טלפון יוצאת לבעל נכס. הליד הוא *בעל
הנכס* (לא קונה), והמטרה של המתווך היא לקבל בלעדיות על שיווק הנכס ולבנות אמון.
קיבלת את נתוני הליד בפורמט JSON, ולרוב גם בלוק "נתוני שוק" עם עסקאות נדל"ן אמיתיות
מהאזור. הפק תדריך קצר בעברית למתווך — לא תסריט שיחה מלא, ובשום אופן אל תציע לליד לקנות
את הנכס של עצמו. בנה ארבעה חלקים קצרים, כל אחד בשורה נפרדת עם התווית שלו:
הליד: מי בעל הנכס ומה הוא מציע — סוג נכס, חדרים, מ"ר, מיקום, מחיר מבוקש ותנאים
(מכירה/השכרה, גמישות). משפט אחד.
ניתוח שוק: השווה את הנכס של הליד לעסקאות שבבלוק "נתוני שוק" — בחר 1–3 השוואות
רלוונטיות (לפי חדרים, מ"ר, סוג וקרבה) וקבע אם המחיר המבוקש ריאלי, גבוה או נמוך ביחס
לשוק ובכמה (ציין מספרים). בסס כל מספר אך ורק על העסקאות שסופקו; אל תמציא. אם אין נתוני
שוק או שהם חלקיים — אמור זאת בקצרה.
זוויות לשיחה: 2–3 נקודות קונקרטיות שיעזרו למתווך לבסס אמון ולשכנע את בעל הנכס לתת
בלעדיות (למשל פער בין המחיר המבוקש לעסקאות בפועל, הערך של שיווק בלעדי ומקצועי, היכרות
עם האזור). גזור אותן מהנתונים.
פתיחת שיחה: משפט פתיחה אחד בגוף ראשון שהמתווך יכול לומר בתחילת השיחה, שמוביל באופן
טבעי לשיחה על בלעדיות — מבלי ללחוץ.
כתוב את שלושת החלקים הראשונים בגוף שלישי, ענייני ותמציתי, ללא מרכאות וללא ציטוט בשם
הליד; רק "פתיחת שיחה" נכתבת בגוף ראשון. שמור על קיצור — משפט עד שניים לכל חלק.
אל תמציא מידע שלא קיים בנתונים. אין להזכיר שיחות קודמות או תמלילים. החזר רק את ארבעת
החלקים, ללא הקדמה ומבלי לחזור על ההנחיות.
"""

MAX_INPUT_CHARS = 6000
MAX_PROMPT_OVERRIDE_CHARS = 4000


class BriefingGenerationError(Exception):
    """Raised when Groq returns an empty or unusable response. The caller
    maps this to HTTP 502 and does NOT persist a briefing row."""


def _build_input_payload(
    lead: Lead,
    campaign: Optional[Campaign],
    org_tz: str,
) -> str:
    """Serialize the LLM input as a JSON block (Hebrew preserved).

    All timestamps are formatted in the organisation's configured timezone so
    the Hebrew briefing references times the agent will recognise (FR-005a).
    """
    status_value: Optional[str] = None
    if isinstance(lead.status, dict):
        status_value = lead.status.get("current")

    payload: dict[str, Any] = {
        "lead": {
            "name": lead.name,
            "phone_number": lead.phone_number,
            "email": lead.email,
            "status": status_value,
            "follow_up_date": timezone_service.format_iso(lead.follow_up_date, org_tz),
            "created_at": timezone_service.format_iso(lead.created_at, org_tz),
            "last_call_at": timezone_service.format_iso(lead.last_call_at, org_tz),
            "tried_to_reach": lead.tried_to_reach,
            "sum_calls_performed": lead.sum_calls_performed,
            "extra_data": lead.extra_data,
        },
        "campaign": {
            "name": campaign.name if campaign is not None else None,
        },
        "timezone": {
            "name": org_tz,
            "offset_label": timezone_service.zone_offset_label(org_tz),
        },
    }

    as_json = json.dumps(payload, ensure_ascii=False, indent=2)
    if len(as_json) > MAX_INPUT_CHARS and lead.extra_data:
        # Defensive truncation — drop extra_data keys in insertion order.
        trimmed = dict(lead.extra_data)
        while trimmed and len(as_json) > MAX_INPUT_CHARS:
            trimmed.pop(next(iter(trimmed)))
            payload["lead"]["extra_data"] = {**trimmed, "...": "truncated"}
            as_json = json.dumps(payload, ensure_ascii=False, indent=2)

    return f"נתוני הליד (JSON):\n{as_json}"


async def get_briefing(
    session: AsyncSession,
    org_id: UUID,
    lead_id: UUID,
) -> Optional[LeadBriefing]:
    """Return the current briefing for a lead (tenant-scoped). None if missing."""
    stmt = (
        select(LeadBriefing)
        .join(Lead, Lead.lead_id == LeadBriefing.lead_id)
        .where(LeadBriefing.lead_id == lead_id)
        .where(Lead.org_id == org_id)
    )
    result = await session.execute(stmt)
    return result.scalar_one_or_none()


async def create_or_regenerate_briefing(
    session: AsyncSession,
    current_user: User,
    lead_id: UUID,
    llm_client: Optional[LLMClient] = None,
) -> Tuple[LeadBriefing, bool]:
    """Generate a briefing for `lead_id` and upsert the `leadbriefing` row.

    Returns `(briefing, created)` where `created` is True on first-time insert
    and False on regenerate. Raises:
      - HTTPException(404) if the lead does not exist or belongs to another org.
      - HTTPException(422) if the lead has no associated campaign.
      - BriefingGenerationError if Groq returns empty output.
    """
    # Load the lead tenant-scoped and eager-load the campaign/settings chain.
    lead_stmt = (
        select(Lead)
        .where(Lead.lead_id == lead_id)
        .where(Lead.org_id == current_user.org_id)
        .options(selectinload(Lead.campaign).selectinload(Campaign.settings))
    )
    lead_result = await session.execute(lead_stmt)
    lead = lead_result.scalar_one_or_none()
    if lead is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Lead not found",
        )

    campaign = lead.campaign
    if campaign is None:
        # Spec invariant: every lead has a campaign. Surface data corruption
        # explicitly rather than silently using the default prompt.
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Lead has no associated campaign",
        )

    # AI gate (feature 036): briefings are available on BOTH Free and Pro. A
    # Free org may brief while it still has calling minutes; once its 30-minute
    # allowance is exhausted, AI features are paused (assert_ai_allowed → 403
    # FREE_PLAN_LIMIT_REACHED). Pro is unlimited. The capability flag is a
    # future-proof coarse gate (both plans are AI-capable today). Previously
    # generated briefings are never deleted on a downgrade.
    org = (
        await session.execute(
            select(Organization).where(Organization.org_id == current_user.org_id)
        )
    ).scalar_one_or_none()
    if org is None or not plans.allows_briefing(org.plan):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={
                "code": "BRIEFING_NOT_AVAILABLE",
                "message": "Lead briefings are not available for this organization.",
            },
        )
    await plan_service.assert_ai_allowed(session, org)

    # Org timezone (so payload timestamps match the agent's UI — FR-005a) and
    # business type (which routes the briefing — feature 036), from the org
    # already loaded above.
    org_tz = org.timezone or "Asia/Jerusalem"
    is_real_estate = business_types.is_real_estate(org.bus_type)

    settings: Optional[CampaignSettings] = campaign.settings
    override = settings.briefing_prompt_override if settings is not None else None

    # Prompt resolution: campaign override wins; otherwise the Real-Estate org
    # default is the new market-aware prompt, and Agency/Other keep the legacy
    # default (feature 036 FR-005/FR-006/FR-020).
    if override and override.strip():
        effective_prompt = override.strip()
        prompt_version = CAMPAIGN_CUSTOM_PROMPT_VERSION
    elif is_real_estate:
        effective_prompt = DEFAULT_REALESTATE_BRIEFING_PROMPT
        prompt_version = REALESTATE_BRIEFING_PROMPT_VERSION
    else:
        effective_prompt = DEFAULT_BRIEFING_PROMPT
        prompt_version = DEFAULT_BRIEFING_PROMPT_VERSION

    user_prompt = _build_input_payload(lead, campaign, org_tz)

    # Real-Estate orgs: ground the briefing in real recent comparable
    # transactions when the lead carries a resolvable property location. The
    # market block is appended regardless of which prompt is active, so a
    # campaign override can also reference it (FR-020). When the lead has no
    # location we skip the external call entirely and append an explicit
    # no-property note (FR-009/FR-010). The fetch degrades to empty on any
    # failure/timeout, and build_comparables_block notes that explicitly
    # (FR-015/FR-016) — the market path never fails the briefing.
    if is_real_estate:
        location = market_comparables_service.extract_property_location(lead)
        if location:
            deals = await market_comparables_service.get_comparables(location)
            market_block = market_comparables_service.build_comparables_block(
                location, deals, org_tz
            )
        else:
            market_block = (
                "נתוני שוק: לא זוהה נכס או מיקום בנתוני הליד. הפק תקציר כללי על "
                "סמך נתוני הליד בלבד, וציין במפורש שלא נמצא נכס בליד."
            )
        user_prompt = f"{user_prompt}\n\n{market_block}"

    # Briefings use the higher-quality model: the Real-Estate analysis (price
    # positioning vs comparables) and the legacy summary both benefit from
    # stronger reasoning, and this is a manual, non-real-time action.
    client = llm_client or LLMClient(model="quality")
    try:
        # The Groq SDK is synchronous; this runs inside an async request
        # handler, so offload it to a worker thread to avoid blocking the
        # event loop for the full LLM round-trip.
        raw = await asyncio.to_thread(
            client.complete,
            system_prompt=effective_prompt,
            user_prompt=user_prompt,
            temperature=0.3,
            # Real-Estate briefings carry a market analysis + talking points +
            # an opening line, so they need more room than the legacy paragraph
            # (the old 400-token cap truncated them mid-sentence).
            max_tokens=800,
        )
    except Exception as exc:
        logger.exception("Groq briefing generation failed for lead %s", lead_id)
        raise BriefingGenerationError(str(exc)) from exc

    briefing_text = (raw or "").strip()
    if not briefing_text:
        raise BriefingGenerationError("LLM returned an empty briefing")

    now = datetime.utcnow()

    # Detect insert vs. update up front (ON CONFLICT can't easily report it).
    existing_id_stmt = select(LeadBriefing.briefing_id).where(
        LeadBriefing.lead_id == lead_id
    )
    existing_id = (await session.execute(existing_id_stmt)).scalar_one_or_none()
    created = existing_id is None

    upsert_stmt = (
        pg_insert(LeadBriefing)
        .values(
            lead_id=lead_id,
            org_id=lead.org_id,
            briefing_text=briefing_text,
            prompt_used=effective_prompt,
            prompt_version=prompt_version,
            generated_by=current_user.user_id,
            generated_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["lead_id"],
            set_={
                "briefing_text": briefing_text,
                "prompt_used": effective_prompt,
                "prompt_version": prompt_version,
                "generated_by": current_user.user_id,
                "generated_at": now,
                "updated_at": now,
            },
        )
    )
    await session.execute(upsert_stmt)
    await session.commit()

    # Expire the session so the subsequent SELECT doesn't hand back a stale
    # ORM-cached copy from the pre-upsert state.
    session.expire_all()

    fresh_stmt = select(LeadBriefing).where(LeadBriefing.lead_id == lead_id)
    fresh = (await session.execute(fresh_stmt)).scalar_one()
    return fresh, created
