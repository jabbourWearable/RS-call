"""lead meeting fields: add meeting_at, meeting_location_type, meeting_location_text, meeting_scheduled_by

Revision ID: 033_lead_meeting_fields
Revises: 032_org_plan_free_minutes
Create Date: 2026-06-03 00:00:00.000000

Feature 033-lead-meeting-calendar. Adds four nullable columns to the lead table
for the new פגישה (meeting) status, and backfills "פגישה" into existing
lead.status->options arrays and campaignsettings.campaign_status->statuses arrays
so all pre-existing records support the new status option.
"""
from typing import Sequence, Union
import json

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = '033_lead_meeting_fields'
down_revision: Union[str, None] = '032_org_plan_free_minutes'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── Add 4 meeting columns to lead ────────────────────────────────────────
    op.add_column('lead', sa.Column('meeting_at', sa.DateTime(), nullable=True))
    op.add_column('lead', sa.Column('meeting_location_type', sa.String(length=16), nullable=True))
    op.add_column('lead', sa.Column('meeting_location_text', sa.String(length=512), nullable=True))
    op.add_column('lead', sa.Column(
        'meeting_scheduled_by',
        postgresql.UUID(as_uuid=True),
        sa.ForeignKey('user.user_id'),
        nullable=True,
    ))

    # ── Backfill "פגישה" into existing lead.status options ───────────────────
    # status is stored as JSON (not JSONB), so cast to jsonb for the operators.
    # Uses jsonb_typeof / jsonb_array_elements to safely check without the ?
    # containment operator, which is JSONB-only.
    op.execute("""
        UPDATE lead
        SET status = jsonb_set(
            status::jsonb,
            '{options}',
            (status::jsonb->'options') || '["פגישה"]'::jsonb,
            false
        )::json
        WHERE status IS NOT NULL
          AND jsonb_typeof(status::jsonb->'options') = 'array'
          AND NOT EXISTS (
              SELECT 1 FROM jsonb_array_elements(status::jsonb->'options') AS elem
              WHERE elem = '"פגישה"'::jsonb
          )
    """)

    # ── Backfill "פגישה" into existing campaignsettings.campaign_status statuses ──
    op.execute("""
        UPDATE campaignsettings
        SET campaign_status = jsonb_set(
            campaign_status::jsonb,
            '{statuses}',
            (campaign_status::jsonb->'statuses') || '["פגישה"]'::jsonb,
            false
        )::json
        WHERE campaign_status IS NOT NULL
          AND jsonb_typeof(campaign_status::jsonb->'statuses') = 'array'
          AND NOT EXISTS (
              SELECT 1 FROM jsonb_array_elements(campaign_status::jsonb->'statuses') AS elem
              WHERE elem = '"פגישה"'::jsonb
          )
    """)


def downgrade() -> None:
    # ── Remove "פגישה" from existing lead.status options ─────────────────────
    op.execute("""
        UPDATE lead
        SET status = jsonb_set(
            status::jsonb,
            '{options}',
            (
                SELECT jsonb_agg(elem)
                FROM jsonb_array_elements(status::jsonb->'options') AS elem
                WHERE elem <> '"פגישה"'::jsonb
            ),
            false
        )::json
        WHERE status IS NOT NULL
          AND jsonb_typeof(status::jsonb->'options') = 'array'
          AND EXISTS (
              SELECT 1 FROM jsonb_array_elements(status::jsonb->'options') AS elem
              WHERE elem = '"פגישה"'::jsonb
          )
    """)

    # ── Remove "פגישה" from existing campaignsettings.campaign_status statuses ──
    op.execute("""
        UPDATE campaignsettings
        SET campaign_status = jsonb_set(
            campaign_status::jsonb,
            '{statuses}',
            (
                SELECT jsonb_agg(elem)
                FROM jsonb_array_elements(campaign_status::jsonb->'statuses') AS elem
                WHERE elem <> '"פגישה"'::jsonb
            ),
            false
        )::json
        WHERE campaign_status IS NOT NULL
          AND jsonb_typeof(campaign_status::jsonb->'statuses') = 'array'
          AND EXISTS (
              SELECT 1 FROM jsonb_array_elements(campaign_status::jsonb->'statuses') AS elem
              WHERE elem = '"פגישה"'::jsonb
          )
    """)

    # ── Drop meeting columns ─────────────────────────────────────────────────
    op.drop_column('lead', 'meeting_scheduled_by')
    op.drop_column('lead', 'meeting_location_text')
    op.drop_column('lead', 'meeting_location_type')
    op.drop_column('lead', 'meeting_at')
