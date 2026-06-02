"""subscription plans: add free_call_minutes_allowance + free_minutes_started_at to organization

Revision ID: 032_org_plan_free_minutes
Revises: 014_phone_monthly_cost
Create Date: 2026-06-01 00:00:00.000000

Feature 032-subscription-plan-tiers. Adds the two columns that back the Free
plan's 50-minute trial allowance. Backfills existing Free organizations so they
become genuinely limited (no org is left unlimited-by-default — spec SC-007):
every row whose plan is 'free' (or empty/unknown) gets a 30-minute allowance
starting from its created_at and a 2-seat limit. Paid plans keep NULL (unlimited).
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '032_org_plan_free_minutes'
down_revision: Union[str, Sequence[str], None] = '014_phone_monthly_cost'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'organization',
        sa.Column('free_call_minutes_allowance', sa.Integer(), nullable=True),
    )
    op.add_column(
        'organization',
        sa.Column('free_minutes_started_at', sa.DateTime(), nullable=True),
    )

    # Backfill: any existing free (or unknown) org becomes a limited Free org
    # with a fresh 30-minute allowance (cap 30) and a 2-seat limit, starting at
    # its creation time. Matches the shipped product (Free = 30 min, 2 seats).
    op.execute(
        """
        UPDATE organization
        SET free_call_minutes_allowance = 30,
            free_minutes_started_at = created_at,
            num_agents = 2
        WHERE COALESCE(NULLIF(LOWER(TRIM(plan)), ''), 'free') = 'free'
        """
    )


def downgrade() -> None:
    op.drop_column('organization', 'free_minutes_started_at')
    op.drop_column('organization', 'free_call_minutes_allowance')
