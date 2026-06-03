from datetime import date, datetime
from typing import Optional
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.future import select
from sqlalchemy import func, and_

from app.models.base import Lead, User, Campaign

LIST_HARD_CAP = 1000

# Roles that can see all org meetings + use the Mine/All toggle (decision D2).
ADMIN_ROLES = {"owner", "admin"}


class ScheduledMeetingsService:

    @staticmethod
    async def list_meetings(
        db: AsyncSession,
        current_user: User,
        mine: bool = False,
        from_date: Optional[date] = None,
        to_date: Optional[date] = None,
    ) -> dict:
        """Return פגישה leads for the caller's org as calendar events.

        Visibility (decision D2): a regular member sees ONLY meetings they are
        responsible for (Lead.meeting_scheduled_by == self), regardless of the
        ``mine`` arg. Admins/owners see all org meetings and may use the
        Mine/All toggle (mine=True → only their own).
        """

        is_admin = current_user.role in ADMIN_ROLES

        filters = [
            Lead.org_id == current_user.org_id,
            func.json_extract_path_text(Lead.status, "current") == "פגישה",
        ]

        # Members are always scoped to their own meetings; admins only when
        # they explicitly ask for "Mine".
        if not is_admin or mine:
            filters.append(Lead.meeting_scheduled_by == current_user.user_id)

        if from_date:
            filters.append(Lead.meeting_at >= datetime(from_date.year, from_date.month, from_date.day))

        if to_date:
            # inclusive upper bound: end of the to_date day
            to_end = datetime(to_date.year, to_date.month, to_date.day, 23, 59, 59)
            filters.append(Lead.meeting_at <= to_end)

        stmt = (
            select(
                Lead,
                User.full_name.label("agent_name"),
                User.email.label("agent_email"),
                Campaign.is_external.label("is_external"),
            )
            .outerjoin(User, User.user_id == Lead.meeting_scheduled_by)
            .outerjoin(Campaign, Campaign.campaign_id == Lead.campaign_id)
            .where(and_(*filters))
            .order_by(Lead.meeting_at.asc())
        )

        result = await db.execute(stmt)
        rows = result.all()

        truncated = len(rows) > LIST_HARD_CAP
        rows = rows[:LIST_HARD_CAP]

        if truncated:
            import logging
            logging.getLogger(__name__).warning(
                "list_meetings: result capped at %d for org %s",
                LIST_HARD_CAP,
                current_user.org_id,
            )

        meetings = [
            {
                "lead_id": str(row.Lead.lead_id),
                "campaign_id": str(row.Lead.campaign_id),
                "campaign_name": row.Lead.campaign_name,
                "name": row.Lead.name,
                "phone_number": row.Lead.phone_number,
                "meeting_at": row.Lead.meeting_at.isoformat() if row.Lead.meeting_at else None,
                "meeting_end_at": row.Lead.meeting_end_at.isoformat() if row.Lead.meeting_end_at else None,
                "meeting_location_type": row.Lead.meeting_location_type,
                "meeting_location_text": row.Lead.meeting_location_text,
                "scheduled_by": str(row.Lead.meeting_scheduled_by) if row.Lead.meeting_scheduled_by else None,
                "scheduled_by_name": row.agent_name or row.agent_email or None,
                "is_external": bool(row.is_external),
            }
            for row in rows
        ]

        return {
            "meetings": meetings,
            "total": len(meetings),
            "truncated": truncated,
        }
