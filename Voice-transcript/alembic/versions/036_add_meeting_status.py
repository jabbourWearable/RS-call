"""add פגישה (Meeting) status to existing campaigns and leads

Revision ID: 036_add_meeting_status
Revises: 035_campaign_is_external
Create Date: 2026-06-04 00:00:00.000000

Feature 034-scheduled-meeting-calendar. The lead-detail status dropdown is
populated from each lead's snapshotted ``status.options`` array, which is copied
from the campaign's ``campaign_status.statuses`` list at lead-creation time.
Campaigns created via ``CampaignService.create_campaign`` got a default list
that omitted "פגישה" (Meeting), so those campaigns — and every lead under them —
never offered the Meeting status.

This is a pure data backfill (no schema change). It inserts "פגישה" into:
  * every ``campaignsettings.campaign_status.statuses`` list, and
  * every ``lead.status.options`` list,
positioned just before "אל תתקשר" (Do Not Call) to match the canonical ordering,
and only when the value is not already present. Idempotent and order-preserving.
"""
from typing import Sequence, Union
import json

from alembic import op
import sqlalchemy as sa

revision: str = '036_add_meeting_status'
down_revision: Union[str, None] = '035_campaign_is_external'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

MEETING = "פגישה"
DO_NOT_CALL = "אל תתקשר"


def _as_dict(value):
    """asyncpg returns a json column as a str; tolerate both str and dict."""
    if value is None:
        return None
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def _insert_meeting(options):
    """Return options with MEETING inserted before DO_NOT_CALL (or appended),
    only if not already present. Returns None if no change is needed."""
    if not isinstance(options, list) or MEETING in options:
        return None
    updated = list(options)
    if DO_NOT_CALL in updated:
        updated.insert(updated.index(DO_NOT_CALL), MEETING)
    else:
        updated.append(MEETING)
    return updated


def upgrade() -> None:
    bind = op.get_bind()

    # 1. campaignsettings.campaign_status.statuses
    rows = bind.execute(
        sa.text("SELECT settings_id, campaign_status FROM campaignsettings")
    ).fetchall()
    for settings_id, campaign_status in rows:
        data = _as_dict(campaign_status)
        if not isinstance(data, dict):
            continue
        new_statuses = _insert_meeting(data.get("statuses"))
        if new_statuses is None:
            continue
        data = {**data, "statuses": new_statuses}
        bind.execute(
            sa.text(
                "UPDATE campaignsettings SET campaign_status = CAST(:val AS json) "
                "WHERE settings_id = :id"
            ),
            {"val": json.dumps(data, ensure_ascii=False), "id": settings_id},
        )

    # 2. lead.status.options
    rows = bind.execute(
        sa.text("SELECT lead_id, status FROM lead")
    ).fetchall()
    for lead_id, status in rows:
        data = _as_dict(status)
        if not isinstance(data, dict):
            continue
        new_options = _insert_meeting(data.get("options"))
        if new_options is None:
            continue
        data = {**data, "options": new_options}
        bind.execute(
            sa.text(
                "UPDATE lead SET status = CAST(:val AS json) WHERE lead_id = :id"
            ),
            {"val": json.dumps(data, ensure_ascii=False), "id": lead_id},
        )


def downgrade() -> None:
    bind = op.get_bind()

    rows = bind.execute(
        sa.text("SELECT settings_id, campaign_status FROM campaignsettings")
    ).fetchall()
    for settings_id, campaign_status in rows:
        data = _as_dict(campaign_status)
        if not isinstance(data, dict) or MEETING not in (data.get("statuses") or []):
            continue
        data = {**data, "statuses": [s for s in data["statuses"] if s != MEETING]}
        bind.execute(
            sa.text(
                "UPDATE campaignsettings SET campaign_status = CAST(:val AS json) "
                "WHERE settings_id = :id"
            ),
            {"val": json.dumps(data, ensure_ascii=False), "id": settings_id},
        )

    rows = bind.execute(
        sa.text("SELECT lead_id, status FROM lead")
    ).fetchall()
    for lead_id, status in rows:
        data = _as_dict(status)
        if not isinstance(data, dict) or MEETING not in (data.get("options") or []):
            continue
        # Never strip the option from a lead that is actively in Meeting status —
        # the dropdown would then show a value missing from its own options list.
        if data.get("current") == MEETING:
            continue
        data = {**data, "options": [s for s in data["options"] if s != MEETING]}
        bind.execute(
            sa.text(
                "UPDATE lead SET status = CAST(:val AS json) WHERE lead_id = :id"
            ),
            {"val": json.dumps(data, ensure_ascii=False), "id": lead_id},
        )
