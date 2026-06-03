"""lead meeting end time: add meeting_end_at

Revision ID: 034_lead_meeting_end_at
Revises: 033_lead_meeting_fields
Create Date: 2026-06-03 00:00:00.000000

Feature 034-scheduled-meeting-calendar. Adds one nullable column to the lead
table so a פגישה (meeting) can carry an optional end time, letting the calendar
render a meeting as a slot "from X to Y".
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '034_lead_meeting_end_at'
down_revision: Union[str, None] = '033_lead_meeting_fields'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('lead', sa.Column('meeting_end_at', sa.DateTime(), nullable=True))


def downgrade() -> None:
    op.drop_column('lead', 'meeting_end_at')
