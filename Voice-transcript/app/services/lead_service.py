from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import delete as sql_delete, update as sql_update, func, or_, cast, Text, not_
from typing import Optional, List, Dict, Tuple
from uuid import UUID
from datetime import datetime
import pandas as pd
import re
import io

from app.models.base import (
    Lead, Campaign, CampaignSettings, User, LeadStatusHistory, Call, LeadComment,
    InboundCallNotification, UnknownInbound,
)
from app.services import dashboard_service
from app.services.dashboard_service import invalidate_lm_for_lead, invalidate_lm_for_campaign
from app.services.campaign_service import CampaignService

# Roles allowed to assign a meeting's responsible agent to anyone in the org
# (feature 034-scheduled-meeting-calendar, owner decisions D2/D3).
ADMIN_ROLES = {"owner", "admin"}

# Hard upper bound on rows returned by a single list response.
# When the caller asks for "All" (all_mode=True), the server returns at most
# this many rows in canonical order and sets truncated=True if the true total
# exceeded the cap. See spec 023, FR-009.
LIST_HARD_CAP = 1000


# =========================
# Phone Number Normalizer
# =========================

def normalize_israeli_phone(raw: str) -> Optional[str]:
    """
    Converts any Israeli phone number into a normalized format.
    Mobile:   05XXXXXXXX  (10 digits)
    Landline: 0XXXXXXXXX  (9 digits) — 02, 03, 04, 08, 09
    """
    if not raw:
        return None

    cleaned = re.sub(r"[\s\-\.\(\)\/]", "", str(raw).strip())

    if cleaned.startswith("+972"):
        cleaned = "0" + cleaned[4:]
    elif cleaned.startswith("972"):
        cleaned = "0" + cleaned[3:]

    cleaned = re.sub(r"\D", "", cleaned)

    if re.match(r"^5\d{8}$", cleaned):
        cleaned = "0" + cleaned

    if re.match(r"^[2348]\d{7}$", cleaned):
        cleaned = "0" + cleaned

    if re.match(r"^05\d{8}$", cleaned):
        return cleaned

    if re.match(r"^0[2348]\d{7}$", cleaned):
        return cleaned

    return None


def e164_to_israeli_domestic(e164: str) -> Optional[str]:
    """Reverse of normalize_israeli_phone for E.164 input from Twilio.

    +972501234567 → 0501234567. Returns None for foreign / malformed input.
    """
    if not e164:
        return None
    cleaned = re.sub(r"[\s\-\.\(\)\/]", "", str(e164).strip())
    if cleaned.startswith("+972"):
        cleaned = "0" + cleaned[4:]
    elif cleaned.startswith("972"):
        cleaned = "0" + cleaned[3:]
    else:
        return None
    cleaned = re.sub(r"\D", "", cleaned)
    if re.match(r"^05\d{8}$", cleaned) or re.match(r"^0[2348]\d{7}$", cleaned):
        return cleaned
    return None


def domestic_to_e164(domestic: str) -> Optional[str]:
    """0501234567 → +972501234567."""
    if not domestic:
        return None
    cleaned = re.sub(r"\D", "", str(domestic).strip())
    if cleaned.startswith("0"):
        return "+972" + cleaned[1:]
    return None


# =========================
# LeadService
# =========================

class LeadService:

    # ── 1. PREVIEW COLUMNS ───────────────────────────────────────────────────

    @staticmethod
    async def preview_columns(contents: bytes, filename: str) -> dict:
        try:
            if filename.endswith(".csv"):
                df = pd.read_csv(io.BytesIO(contents), nrows=3)
            elif filename.endswith(".xlsx") or filename.endswith(".xls"):
                df = pd.read_excel(io.BytesIO(contents), nrows=3)
            else:
                raise HTTPException(
                    status_code=400,
                    detail="Unsupported file format. Use .csv or .xlsx only."
                )
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Could not read file: {str(e)}")

        return {
            "columns": list(df.columns),
            "sample_rows": df.fillna("").to_dict(orient="records"),
            "total_columns": len(df.columns),
        }

    # ── 2. UPLOAD LEADS ──────────────────────────────────────────────────────

    @staticmethod
    async def upload_leads(
        db: AsyncSession,
        contents: bytes,
        filename: str,
        campaign_id: UUID,
        phone_column: str,
        name_column: Optional[str],
        email_column: Optional[str],
        current_user: User,
    ) -> dict:

        # Organization Guard: Ensure campaign exists for this org
        camp_result = await db.execute(
            select(Campaign).where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id
            )
        )
        campaign = camp_result.scalars().first()
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found.")

        # Load DataFrame
        try:
            if filename.endswith(".csv"):
                df = pd.read_csv(io.BytesIO(contents))
            else:
                df = pd.read_excel(io.BytesIO(contents))
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid file: {str(e)}")

        # Validation: Ensure mapping columns exist in file
        for col, col_name in [(phone_column, "phone_column"), (name_column, "name_column"), (email_column, "email_column")]:
            if col and col not in df.columns:
                raise HTTPException(status_code=400, detail=f"Column '{col}' ({col_name}) not found in file.")

        mapped_columns = {phone_column, name_column, email_column} - {None}

        # Get Campaign specific status options
        settings_result = await db.execute(
            select(CampaignSettings).where(CampaignSettings.campaign_id == campaign_id)
        )
        settings = settings_result.scalars().first()
        status_options = ["ממתין", "ענה", "לא רלוונטי", "עסקה נסגרה", "פולו אפ", "פגישה", "אל תתקשר"]
        if settings and settings.campaign_status:
            status_options = settings.campaign_status.get("statuses", status_options)

        # Processing loop
        total_rows, imported, skipped, failed = len(df), 0, 0, 0
        errors = []

        for index, row in df.iterrows():
            row_num = index + 2
            raw_phone = str(row.get(phone_column, "")).strip()
            
            phone_number = normalize_israeli_phone(raw_phone)
            if not phone_number:
                errors.append(f"Row {row_num}: Invalid phone '{raw_phone}'")
                failed += 1
                continue

            # Duplicate Check within campaign
            dup = await db.execute(select(Lead).where(Lead.phone_number == phone_number, Lead.campaign_id == campaign_id))
            if dup.scalars().first():
                skipped += 1
                continue

            # Build extra_data (non-mapped columns)
            extra_data = {}
            for col in df.columns:
                if col not in mapped_columns and pd.notna(row[col]):
                    val = row[col]
                    if isinstance(val, datetime):
                        val = val.isoformat()
                    extra_data[col] = val

            lead = Lead(
                org_id=current_user.org_id,
                campaign_id=campaign_id,
                campaign_name=campaign.name,
                phone_number=phone_number,
                name=str(row.get(name_column)).strip() if name_column and pd.notna(row.get(name_column)) else None,
                email=str(row.get(email_column)).strip() if email_column and pd.notna(row.get(email_column)) else None,
                created_by=current_user.user_id,
                extra_data=extra_data if extra_data else None,
                status={"current": "ממתין", "options": status_options}
            )
            db.add(lead)
            imported += 1

        await db.commit()
        if imported > 0:
            await dashboard_service.invalidate_for_org_data(current_user.org_id, campaign_id)
            await invalidate_lm_for_campaign(current_user.org_id, campaign_id)
        return {
            "total_rows": total_rows,
            "imported": imported,
            "skipped_duplicates": skipped,
            "failed_invalid": failed,
            "errors": errors[:50]  # Limit error list
        }

    # ── 3. CREATE LEAD MANUALLY ──────────────────────────────────────────────

    @staticmethod
    async def create_lead_manual(
        db: AsyncSession,
        campaign_id: UUID,
        phone_number: str,
        current_user: User,
        name: Optional[str] = None,
        email: Optional[str] = None,
        extra_data: Optional[Dict] = None,
    ) -> Lead:
        # ── Org + campaign guard ──────────────────────────────────
        camp_result = await db.execute(
            select(Campaign).where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id,
            )
        )
        campaign = camp_result.scalars().first()
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found.")

        # ── Normalize phone ───────────────────────────────────────
        normalized = normalize_israeli_phone(phone_number)
        if not normalized:
            raise HTTPException(
                status_code=400,
                detail=f"Invalid Israeli phone number: '{phone_number}'",
            )

        # ── Duplicate check within campaign ──────────────────────
        dup = await db.execute(
            select(Lead).where(
                Lead.phone_number == normalized,
                Lead.campaign_id == campaign_id,
            )
        )
        if dup.scalars().first():
            raise HTTPException(
                status_code=409,
                detail=f"A lead with phone '{normalized}' already exists in this campaign.",
            )

        # ── Get campaign status options ───────────────────────────
        settings_result = await db.execute(
            select(CampaignSettings).where(CampaignSettings.campaign_id == campaign_id)
        )
        settings = settings_result.scalars().first()
        status_options = ["ממתין", "ענה", "לא רלוונטי", "עסקה נסגרה", "פולו אפ", "פגישה", "אל תתקשר"]
        if settings and settings.campaign_status:
            status_options = settings.campaign_status.get("statuses", status_options)

        lead = Lead(
            org_id=current_user.org_id,
            campaign_id=campaign_id,
            campaign_name=campaign.name,
            phone_number=normalized,
            name=name,
            email=email,
            created_by=current_user.user_id,
            extra_data=extra_data,
            status={"current": "ממתין", "options": status_options},
        )
        db.add(lead)
        await db.commit()
        await db.refresh(lead)
        await dashboard_service.invalidate_for_org_data(current_user.org_id, campaign_id)
        await invalidate_lm_for_campaign(current_user.org_id, campaign_id)
        return lead

    # ── 4. LIST LEADS (paginated, feature 023) ───────────────────────────────

    @staticmethod
    def _apply_lead_search_filter(stmt, q: Optional[str]):
        """Apply case-insensitive ILIKE filter over name/email/phone if q is set."""
        if q and q.strip():
            pattern = f"%{q.strip()}%"
            stmt = stmt.where(
                or_(
                    Lead.name.ilike(pattern),
                    Lead.email.ilike(pattern),
                    Lead.phone_number.ilike(pattern),
                )
            )
        return stmt

    @staticmethod
    async def _paginate_leads(
        db: AsyncSession,
        base_filter,
        page: int,
        page_size: int,
        all_mode: bool,
        q: Optional[str],
        include_meetings: bool = False,
    ) -> Tuple[List[Lead], int, bool]:
        """Shared pagination/sort/count helper for both campaign-scoped and org-scoped lists.

        Canonical order: created_at DESC, lead_id ASC (deterministic tiebreaker).
        Cap: at most LIST_HARD_CAP rows returned per response (regardless of mode).
        include_meetings=False excludes פגישה leads from the list (FR-006).
        """
        if not include_meetings:
            # Exclude leads whose status.current == "פגישה".
            base_filter = base_filter & not_(
                func.json_extract_path_text(Lead.status, "current") == "פגישה"
            )

        # Total count of rows matching the scope + optional search filter,
        # independent of page/cap. See data-model.md INV-3.
        count_stmt = LeadService._apply_lead_search_filter(
            select(func.count()).select_from(Lead).where(base_filter), q
        )
        total = (await db.execute(count_stmt)).scalar_one()

        # Items query — ordered, sliced.
        items_stmt = LeadService._apply_lead_search_filter(
            select(Lead).where(base_filter).order_by(Lead.created_at.desc(), Lead.lead_id.asc()),
            q,
        )
        if all_mode:
            items_stmt = items_stmt.limit(LIST_HARD_CAP)
        else:
            effective_size = max(1, min(page_size, LIST_HARD_CAP))
            offset = (max(1, page) - 1) * effective_size
            items_stmt = items_stmt.limit(effective_size).offset(offset)

        items = (await db.execute(items_stmt)).scalars().all()
        truncated = bool(all_mode and total > LIST_HARD_CAP)
        return list(items), int(total), truncated

    @staticmethod
    async def list_leads(
        db: AsyncSession,
        campaign_id: UUID,
        current_user: User,
        page: int = 1,
        page_size: int = 50,
        all_mode: bool = False,
        q: Optional[str] = None,
    ) -> Tuple[List[Lead], int, bool]:
        """List leads in one campaign, paginated. Returns (items, total, truncated).

        Raises 404 if the campaign is not visible to the caller's org.
        """
        campaign = (await db.execute(
            select(Campaign).where(
                Campaign.campaign_id == campaign_id,
                Campaign.org_id == current_user.org_id,
            )
        )).scalars().first()
        if not campaign:
            raise HTTPException(status_code=404, detail="Campaign not found.")

        base_filter = (Lead.campaign_id == campaign_id) & (Lead.org_id == current_user.org_id)
        return await LeadService._paginate_leads(
            db, base_filter, page, page_size, all_mode, q
        )

    @staticmethod
    async def list_leads_for_org(
        db: AsyncSession,
        current_user: User,
        page: int = 1,
        page_size: int = 50,
        all_mode: bool = False,
        q: Optional[str] = None,
    ) -> Tuple[List[Lead], int, bool]:
        """List leads across all campaigns in the caller's org, paginated."""
        base_filter = Lead.org_id == current_user.org_id
        return await LeadService._paginate_leads(
            db, base_filter, page, page_size, all_mode, q
        )

    # ── 5. UPDATE LEAD STATUS ────────────────────────────────────────────────

    @staticmethod
    async def _resolve_meeting_agent(
        db: AsyncSession,
        current_user: User,
        meeting_agent_id: Optional[UUID],
        existing_agent_id: Optional[UUID] = None,
    ) -> UUID:
        """Resolve the responsible agent (Lead.meeting_scheduled_by) for a meeting.

        - None or self → the current user (no permission check).
        - equal to the meeting's existing agent → kept as-is. This is a no-op
          re-assert that any caller may submit (e.g. an admin editing the time of a
          meeting whose owner is now inactive, without changing the owner).
        - someone else → only an admin/owner may assign; the target must be an
          active user in the same org. See owner decisions D3.
        """
        if meeting_agent_id is None or meeting_agent_id == current_user.user_id:
            return current_user.user_id

        if existing_agent_id is not None and meeting_agent_id == existing_agent_id:
            return meeting_agent_id

        if current_user.role not in ADMIN_ROLES:
            raise HTTPException(
                status_code=403,
                detail="Only an admin or owner can assign a meeting to another agent",
            )

        result = await db.execute(
            select(User).where(
                User.user_id == meeting_agent_id,
                User.org_id == current_user.org_id,
                User.is_active == True,  # noqa: E712
            )
        )
        if not result.scalars().first():
            raise HTTPException(
                status_code=400,
                detail="Assigned agent not found in your organization",
            )
        return meeting_agent_id

    @staticmethod
    def _validate_meeting_fields(
        meeting_at: Optional[datetime],
        meeting_end_at: Optional[datetime],
        location_type: Optional[str],
        location_text: Optional[str],
    ) -> Tuple[datetime, Optional[datetime]]:
        """Validate the meeting (פגישה) fields and return tz-naive datetimes.

        - meeting_at required, tz-stripped, must be in the future.
        - meeting_end_at optional, tz-stripped, must be after meeting_at.
        - location_type in {online, location, none}; location_text required
          when location_type == 'location'.
        Raises HTTPException(400) on any violation.
        """
        VALID_LOCATION_TYPES = {"online", "location", "none"}

        if not meeting_at:
            raise HTTPException(status_code=400, detail="meeting_at is required for 'פגישה'")
        if meeting_at.tzinfo is not None:
            meeting_at = meeting_at.replace(tzinfo=None)
        if meeting_at <= datetime.utcnow():
            raise HTTPException(status_code=400, detail="Meeting date/time must be in the future")
        if meeting_end_at is not None:
            if meeting_end_at.tzinfo is not None:
                meeting_end_at = meeting_end_at.replace(tzinfo=None)
            if meeting_end_at <= meeting_at:
                raise HTTPException(
                    status_code=400,
                    detail="meeting_end_at must be after meeting_at",
                )
        if not location_type or location_type not in VALID_LOCATION_TYPES:
            raise HTTPException(
                status_code=400,
                detail=f"meeting_location_type must be one of: {', '.join(VALID_LOCATION_TYPES)}"
            )
        if location_type == "location" and not location_text:
            raise HTTPException(
                status_code=400,
                detail="meeting_location_text is required when meeting_location_type is 'location'"
            )
        return meeting_at, meeting_end_at

    @staticmethod
    async def update_lead_status(
        db: AsyncSession,
        campaign_id: UUID,
        lead_id: UUID,
        new_status: str,
        follow_up_date: Optional[datetime],
        current_user: User,
        comment: Optional[str] = None,
        meeting_at: Optional[datetime] = None,
        meeting_end_at: Optional[datetime] = None,
        meeting_location_type: Optional[str] = None,
        meeting_location_text: Optional[str] = None,
        meeting_agent_id: Optional[UUID] = None,
    ) -> dict:

        VALID_STATUSES = {"ממתין", "ענה", "לא ענה", "לא רלוונטי", "עסקה נסגרה", "פולו אפ", "פגישה", "אל תתקשר"}

        # 1. Basic Status Validation
        if new_status not in VALID_STATUSES:
            raise HTTPException(status_code=400, detail=f"Invalid status '{new_status}'")

        # 2. Follow-up Logic & Future Date Validation
        if new_status == "פולו אפ":
            if not follow_up_date:
                raise HTTPException(status_code=400, detail="follow_up_date is required for 'פולו אפ'")

            # Fix: Ensure follow_up_date is offset-naive to match DB (strips timezone)
            if follow_up_date.tzinfo is not None:
                follow_up_date = follow_up_date.replace(tzinfo=None)

            # Validation: Date must be in the future
            if follow_up_date <= datetime.utcnow():
                raise HTTPException(
                    status_code=400,
                    detail="Follow-up date must be in the future (תאריך פולו-אפ חייב להיות עתידי)"
                )
        else:
            follow_up_date = None

        # 3. Meeting Logic & Future Date Validation (פגישה)
        meeting_agent_resolved: Optional[UUID] = None
        if new_status == "פגישה":
            meeting_at, meeting_end_at = LeadService._validate_meeting_fields(
                meeting_at, meeting_end_at, meeting_location_type, meeting_location_text
            )
        else:
            meeting_at = None
            meeting_end_at = None
            meeting_location_type = None
            meeting_location_text = None

        # 4. Fetch Lead
        result = await db.execute(
            select(Lead).where(
                Lead.lead_id == lead_id,
                Lead.campaign_id == campaign_id,
                Lead.org_id == current_user.org_id,
            )
        )
        lead = result.scalars().first()
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found.")

        old_status = lead.status.get("current", "") if lead.status else ""

        # Resolve the responsible agent now that the lead's current owner is known
        # (D2/D3). Re-asserting the existing agent is a no-op allowed for any caller,
        # so editing a meeting whose owner is now inactive does not fail.
        if new_status == "פגישה":
            meeting_agent_resolved = await LeadService._resolve_meeting_agent(
                db, current_user, meeting_agent_id, existing_agent_id=lead.meeting_scheduled_by
            )

        # 5. Update
        lead.status = {
            "current": new_status,
            "options": list(VALID_STATUSES)
        }
        lead.follow_up_date = follow_up_date
        lead.meeting_at = meeting_at
        lead.meeting_end_at = meeting_end_at
        lead.meeting_location_type = meeting_location_type
        lead.meeting_location_text = meeting_location_text
        lead.meeting_scheduled_by = meeting_agent_resolved if new_status == "פגישה" else None

        # 6. Auto-log status change to LeadStatusHistory
        history = LeadStatusHistory(
            lead_id=lead.lead_id,
            org_id=lead.org_id,
            user_id=current_user.user_id,
            old_status=old_status,
            new_status=new_status,
            follow_up_date=follow_up_date if new_status == "פולו אפ" else None,
            comment=comment,
        )
        db.add(history)

        try:
            await db.commit()
        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        # Status change can move a lead in/out of closed_deals or follow_ups_today.
        await dashboard_service.invalidate_for_org_data(current_user.org_id, campaign_id)
        await invalidate_lm_for_lead(current_user.org_id, lead_id, campaign_id)

        return {
            "lead_id": str(lead_id),
            "name": lead.name,
            "old_status": old_status,
            "new_status": new_status,
            "follow_up_date": lead.follow_up_date,
            "meeting_at": lead.meeting_at,
            "meeting_end_at": lead.meeting_end_at,
            "meeting_location_type": lead.meeting_location_type,
            "meeting_location_text": lead.meeting_location_text,
            "updated_at": datetime.utcnow(),
        }

    # ── 5b. CREATE EXTERNAL MEETING ──────────────────────────────────────────

    @staticmethod
    async def create_external_meeting(
        db: AsyncSession,
        current_user: User,
        name: str,
        phone_number: str,
        meeting_at: Optional[datetime],
        meeting_end_at: Optional[datetime],
        meeting_location_type: Optional[str],
        meeting_location_text: Optional[str],
        meeting_agent_id: Optional[UUID] = None,
    ) -> dict:
        """Create an external (no-campaign) meeting (feature 034, owner decision D4).

        Stored as a Lead in the per-org hidden Campaign(is_external=True), in פגישה
        status, reusing all the existing meeting machinery.
        """
        VALID_STATUSES = {"ממתין", "ענה", "לא ענה", "לא רלוונטי", "עסקה נסגרה", "פולו אפ", "פגישה", "אל תתקשר"}

        # Resolve the responsible agent (same permission rules as update_lead_status).
        agent_id = await LeadService._resolve_meeting_agent(db, current_user, meeting_agent_id)

        # Validate meeting fields (tz-strip + future + end-after-start + location).
        meeting_at, meeting_end_at = LeadService._validate_meeting_fields(
            meeting_at, meeting_end_at, meeting_location_type, meeting_location_text
        )

        # Require name + phone.
        if not name or not name.strip() or not phone_number or not phone_number.strip():
            raise HTTPException(status_code=400, detail="name and phone_number are required")

        normalized = normalize_israeli_phone(phone_number)
        if not normalized:
            raise HTTPException(status_code=400, detail="Invalid phone number")

        # Reserved hidden bucket campaign for external meetings.
        campaign = await CampaignService.get_or_create_external_campaign(db, current_user)

        lead = Lead(
            org_id=current_user.org_id,
            campaign_id=campaign.campaign_id,
            campaign_name=campaign.name,
            created_by=current_user.user_id,
            phone_number=normalized,
            name=name.strip(),
            status={"current": "פגישה", "options": list(VALID_STATUSES)},
            meeting_at=meeting_at,
            meeting_end_at=meeting_end_at,
            meeting_location_type=meeting_location_type,
            meeting_location_text=meeting_location_text,
            meeting_scheduled_by=agent_id,
        )
        db.add(lead)
        try:
            await db.commit()
            await db.refresh(lead)
        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")

        # Best-effort cache invalidation (same caches update_lead_status touches).
        try:
            await dashboard_service.invalidate_for_org_data(current_user.org_id, campaign.campaign_id)
            await invalidate_lm_for_campaign(current_user.org_id, campaign.campaign_id)
        except Exception:
            pass

        return {
            "lead_id": str(lead.lead_id),
            "campaign_id": str(lead.campaign_id),
            "name": lead.name,
            "phone_number": lead.phone_number,
            "meeting_at": lead.meeting_at.isoformat() if lead.meeting_at else None,
            "meeting_end_at": lead.meeting_end_at.isoformat() if lead.meeting_end_at else None,
            "meeting_location_type": lead.meeting_location_type,
            "meeting_location_text": lead.meeting_location_text,
            "meeting_scheduled_by": str(lead.meeting_scheduled_by) if lead.meeting_scheduled_by else None,
        }

    # ── 6. DELETE LEAD ───────────────────────────────────────────────────────

    @staticmethod
    async def delete_lead(db: AsyncSession, campaign_id: UUID, lead_id: UUID, current_user: User) -> dict:
        result = await db.execute(
            select(Lead).where(
                Lead.lead_id == lead_id,
                Lead.campaign_id == campaign_id,
                Lead.org_id == current_user.org_id
            )
        )
        lead = result.scalars().first()
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found.")

        # Delete in correct order to avoid NOT NULL FK constraint violations.
        # Call records are preserved but disassociated from the lead.
        # CallAnalysis.call_id is NOT NULL so we cannot SET NULL through ORM cascade.
        await db.execute(sql_update(Call).where(Call.lead_id == lead_id).values(lead_id=None))
        # Inbound-call artifacts reference the lead; null the FK so the notification
        # history + unknown-inbound promotions survive lead deletion.
        await db.execute(
            sql_update(InboundCallNotification)
            .where(InboundCallNotification.lead_id == lead_id)
            .values(lead_id=None)
        )
        await db.execute(
            sql_update(UnknownInbound)
            .where(UnknownInbound.converted_to_lead_id == lead_id)
            .values(converted_to_lead_id=None)
        )
        await db.execute(sql_delete(LeadComment).where(LeadComment.lead_id == lead_id))
        await db.execute(sql_delete(LeadStatusHistory).where(LeadStatusHistory.lead_id == lead_id))
        await db.execute(sql_delete(Lead).where(Lead.lead_id == lead_id))
        await db.commit()
        # Lead deletion drops total_leads and per-campaign overview leads_count.
        await dashboard_service.invalidate_for_org_data(current_user.org_id, campaign_id)
        await invalidate_lm_for_lead(current_user.org_id, lead_id, campaign_id)
        return {"status": "deleted", "lead_id": str(lead_id)}

    # ── 7. UPDATE LEAD ───────────────────────────────────────────────────────

    @staticmethod
    async def update_lead(
        db: AsyncSession,
        campaign_id: UUID,
        lead_id: UUID,
        current_user: User,
        phone_number: Optional[str] = None,
        name: Optional[str] = None,
        email: Optional[str] = None,
        status: Optional[str] = None,
        follow_up_date: Optional[datetime] = None,
        extra_data: Optional[Dict] = None,
    ) -> Lead:
        # ── Fetch lead with org + campaign guard ──────────────────
        result = await db.execute(
            select(Lead).where(
                Lead.lead_id == lead_id,
                Lead.campaign_id == campaign_id,
                Lead.org_id == current_user.org_id,
            )
        )
        lead = result.scalars().first()
        if not lead:
            raise HTTPException(status_code=404, detail="Lead not found.")

        # ── Update phone_number if provided ───────────────────────
        if phone_number is not None:
            normalized = normalize_israeli_phone(phone_number)
            if not normalized:
                raise HTTPException(
                    status_code=400,
                    detail=f"Invalid Israeli phone number: '{phone_number}'",
                )
            # Duplicate check within campaign (exclude current lead)
            dup = await db.execute(
                select(Lead).where(
                    Lead.phone_number == normalized,
                    Lead.campaign_id == campaign_id,
                    Lead.lead_id != lead_id,
                )
            )
            if dup.scalars().first():
                raise HTTPException(
                    status_code=409,
                    detail=f"A lead with phone '{normalized}' already exists in this campaign.",
                )
            lead.phone_number = normalized

        # ── Update remaining fields if provided ───────────────────
        if name is not None:
            lead.name = name
        if email is not None:
            lead.email = email
        if extra_data is not None:
            lead.extra_data = extra_data

        # ── Update status if provided ─────────────────────────────
        if status is not None:
            if status == "פגישה":
                raise HTTPException(
                    status_code=400,
                    detail="Use the status endpoint (PATCH /lead_management/.../status) to schedule a meeting"
                )
            VALID_STATUSES = {"ממתין", "ענה", "לא ענה", "לא רלוונטי", "עסקה נסגרה", "פולו אפ", "פגישה", "אל תתקשר"}
            if status not in VALID_STATUSES:
                raise HTTPException(status_code=400, detail=f"Invalid status '{status}'")
            lead.status = {"current": status, "options": list(VALID_STATUSES)}
            if status == "פולו אפ" and follow_up_date is not None:
                if follow_up_date.tzinfo is not None:
                    follow_up_date = follow_up_date.replace(tzinfo=None)
                lead.follow_up_date = follow_up_date
            else:
                lead.follow_up_date = None

        try:
            await db.commit()
            await db.refresh(lead)
        except Exception as e:
            await db.rollback()
            raise HTTPException(status_code=500, detail=f"Database error: {str(e)}")
        # Generic lead update can change any dashboard-relevant field (status,
        # follow-up). Invalidate defensively.
        await dashboard_service.invalidate_for_org_data(current_user.org_id, campaign_id)
        await invalidate_lm_for_lead(current_user.org_id, lead_id, campaign_id)
        return lead