"""org-level default AI prompts: add summary_prompt_default, briefing_prompt_default

Revision ID: 037_org_prompt_defaults
Revises: 036_add_meeting_status
Create Date: 2026-06-05 00:00:00.000000

Feature 035-campaign-prompt-studio (customizable AI output). Adds two nullable
TEXT columns to the organization table so an owner can set an org-wide default
prompt for the call summary and the lead briefing. Resolution precedence is:
CampaignSettings.*_override -> organization.*_prompt_default -> system default.
NULL means "use the system default", so no backfill is required.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '037_org_prompt_defaults'
down_revision: Union[str, None] = '036_add_meeting_status'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('organization', sa.Column('summary_prompt_default', sa.Text(), nullable=True))
    op.add_column('organization', sa.Column('briefing_prompt_default', sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column('organization', 'briefing_prompt_default')
    op.drop_column('organization', 'summary_prompt_default')
