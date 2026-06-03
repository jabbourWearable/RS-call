"""campaign is_external flag: add is_external

Revision ID: 035_campaign_is_external
Revises: 034_lead_meeting_end_at
Create Date: 2026-06-04 00:00:00.000000

Feature 034-scheduled-meeting-calendar. Adds one boolean column to the campaign
table so a reserved per-org bucket campaign can be flagged as holding external
(no-campaign) meetings. External campaigns are excluded from the campaigns
dropdown/list while still reusing all existing meeting machinery.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '035_campaign_is_external'
down_revision: Union[str, None] = '034_lead_meeting_end_at'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('campaign', sa.Column('is_external', sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade() -> None:
    op.drop_column('campaign', 'is_external')
