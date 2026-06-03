from datetime import date, datetime
from typing import Optional
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_session
from app.core.dependencies import get_current_user
from app.models.base import User
from app.services.lead_service import LeadService
from app.services.scheduled_meetings_service import ScheduledMeetingsService

router = APIRouter(prefix="/scheduled-meetings", tags=["scheduled-meetings"])


# ── Schemas ───────────────────────────────────────────────────────────────────

class CreateExternalMeetingRequest(BaseModel):
    name: str
    phone_number: str
    meeting_at: datetime
    meeting_end_at: Optional[datetime] = None
    meeting_location_type: str
    meeting_location_text: Optional[str] = None
    meeting_agent_id: Optional[UUID] = None


@router.get("", summary="List scheduled meetings (פגישה leads) for the caller's organization")
async def list_scheduled_meetings(
    mine: bool = False,
    from_date: Optional[date] = None,
    to_date: Optional[date] = None,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Returns all leads currently in פגישה status for the caller's organization
    as calendar events.

    Query params:
    - mine: if true, restrict to meetings scheduled by the current user
    - from_date: lower bound on meeting_at (YYYY-MM-DD, inclusive)
    - to_date: upper bound on meeting_at (YYYY-MM-DD, inclusive)
    """
    return await ScheduledMeetingsService.list_meetings(
        db=db,
        current_user=current_user,
        mine=mine,
        from_date=from_date,
        to_date=to_date,
    )


@router.post("", status_code=201, summary="Create an external (no-campaign) meeting")
async def create_external_meeting(
    payload: CreateExternalMeetingRequest,
    db: AsyncSession = Depends(get_session),
    current_user: User = Depends(get_current_user),
):
    """
    Creates an external meeting (name + phone, no campaign). The meeting is stored
    as a Lead in a hidden per-org external campaign, reusing all existing meeting
    machinery (status פגישה, meeting_* columns).
    """
    return await LeadService.create_external_meeting(
        db=db,
        current_user=current_user,
        name=payload.name,
        phone_number=payload.phone_number,
        meeting_at=payload.meeting_at,
        meeting_end_at=payload.meeting_end_at,
        meeting_location_type=payload.meeting_location_type,
        meeting_location_text=payload.meeting_location_text,
        meeting_agent_id=payload.meeting_agent_id,
    )
