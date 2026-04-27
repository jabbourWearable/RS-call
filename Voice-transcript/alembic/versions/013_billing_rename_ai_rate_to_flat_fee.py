"""billing: rename per_ai_minute_agorot to ai_fee_agorot (flat fixed fee)

Revision ID: 013_billing_ai_flat_fee
Revises: 012_billing_pricelist_float
Create Date: 2026-04-27 00:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = '013_billing_ai_flat_fee'
down_revision: Union[str, Sequence[str], None] = '012_billing_pricelist_float'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "billingpricelist",
        "per_ai_minute_agorot",
        new_column_name="ai_fee_agorot",
    )


def downgrade() -> None:
    op.alter_column(
        "billingpricelist",
        "ai_fee_agorot",
        new_column_name="per_ai_minute_agorot",
    )
