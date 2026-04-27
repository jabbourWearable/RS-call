"""billing pricelist: change rate columns from integer to float

Revision ID: 012_billing_pricelist_float
Revises: 011_billing_pricelist
Create Date: 2026-04-27 00:00:00.000000

Changes billingpricelist rate columns to DOUBLE PRECISION so fractional
agorot values (e.g. 0.005) can be stored.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '012_billing_pricelist_float'
down_revision: Union[str, Sequence[str], None] = '011_billing_pricelist'
branch_labels = None
depends_on = None

_COLS = [
    "base_fee_agorot",
    "per_call_minute_agorot",
    "per_ai_minute_agorot",
    "per_extra_number_agorot",
]


def upgrade() -> None:
    for col in _COLS:
        op.alter_column(
            "billingpricelist",
            col,
            type_=sa.Double(),
            existing_type=sa.Integer(),
            existing_nullable=False,
        )


def downgrade() -> None:
    for col in _COLS:
        op.alter_column(
            "billingpricelist",
            col,
            type_=sa.Integer(),
            existing_type=sa.Double(),
            existing_nullable=False,
            postgresql_using=f"{col}::integer",
        )
