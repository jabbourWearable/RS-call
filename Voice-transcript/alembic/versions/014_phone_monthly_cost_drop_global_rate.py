"""phone numbers: add monthly_cost_agorot; billing: drop per_extra_number_agorot

Revision ID: 014_phone_monthly_cost
Revises: 013_billing_ai_flat_fee
Create Date: 2026-04-27 00:00:00.000000

Each phone number now carries its own monthly cost. The global per-number
rate on the price list is removed.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '014_phone_monthly_cost'
down_revision: Union[str, Sequence[str], None] = '013_billing_ai_flat_fee'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "orgphonenumber",
        sa.Column("monthly_cost_agorot", sa.Double(), nullable=False, server_default="0"),
    )
    op.drop_column("billingpricelist", "per_extra_number_agorot")


def downgrade() -> None:
    op.add_column(
        "billingpricelist",
        sa.Column("per_extra_number_agorot", sa.Double(), nullable=False, server_default="0"),
    )
    op.drop_column("orgphonenumber", "monthly_cost_agorot")
