"""billing pricelist and callanalysis tokens

Revision ID: 011_billing_pricelist
Revises: a1b2c3d4e5f6
Create Date: 2026-04-27 00:00:00.000000

Adds:
- billingpricelist table (one editable price-list row per org, all amounts in agorot)
- input_tokens / output_tokens nullable columns on callanalysis
- Data backfill: seeds one billingpricelist row per existing organization (all amounts 0)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
import sqlmodel


revision: str = '011_billing_pricelist'
down_revision: Union[str, Sequence[str], None] = 'a1b2c3d4e5f6'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── New table: billingpricelist ───────────────────────────────
    op.create_table(
        'billingpricelist',
        sa.Column('pricelist_id', sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('org_id', sa.dialects.postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('currency', sa.String(length=3), nullable=False, server_default='ILS'),
        sa.Column('base_fee_agorot', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('per_call_minute_agorot', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('per_ai_minute_agorot', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('per_extra_number_agorot', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.Column('updated_by', sa.dialects.postgresql.UUID(as_uuid=True), nullable=True),
        sa.ForeignKeyConstraint(['org_id'], ['organization.org_id']),
        sa.ForeignKeyConstraint(['updated_by'], ['user.user_id']),
        sa.PrimaryKeyConstraint('pricelist_id'),
        sa.UniqueConstraint('org_id', name='uq_billingpricelist_org_id'),
        sa.CheckConstraint('base_fee_agorot >= 0', name='ck_billing_base_fee_nonneg'),
        sa.CheckConstraint('per_call_minute_agorot >= 0', name='ck_billing_call_min_nonneg'),
        sa.CheckConstraint('per_ai_minute_agorot >= 0', name='ck_billing_ai_min_nonneg'),
        sa.CheckConstraint('per_extra_number_agorot >= 0', name='ck_billing_extra_num_nonneg'),
    )
    op.create_index(op.f('ix_billingpricelist_org_id'), 'billingpricelist', ['org_id'], unique=False)

    # ── Seed one row per existing org (all amounts 0; finance sets real values) ──
    op.execute("""
        INSERT INTO billingpricelist (
            pricelist_id, org_id, currency,
            base_fee_agorot, per_call_minute_agorot, per_ai_minute_agorot, per_extra_number_agorot,
            updated_at
        )
        SELECT
            gen_random_uuid(), org_id, 'ILS',
            0, 0, 0, 0,
            NOW()
        FROM organization
        ON CONFLICT (org_id) DO NOTHING
    """)

    # ── callanalysis: add nullable token columns ───────────────────
    op.add_column('callanalysis', sa.Column('input_tokens', sa.Integer(), nullable=True))
    op.add_column('callanalysis', sa.Column('output_tokens', sa.Integer(), nullable=True))
    op.create_check_constraint('ck_callanalysis_input_tokens_nonneg', 'callanalysis',
                               'input_tokens IS NULL OR input_tokens >= 0')
    op.create_check_constraint('ck_callanalysis_output_tokens_nonneg', 'callanalysis',
                               'output_tokens IS NULL OR output_tokens >= 0')


def downgrade() -> None:
    op.drop_constraint('ck_callanalysis_output_tokens_nonneg', 'callanalysis', type_='check')
    op.drop_constraint('ck_callanalysis_input_tokens_nonneg', 'callanalysis', type_='check')
    op.drop_column('callanalysis', 'output_tokens')
    op.drop_column('callanalysis', 'input_tokens')

    op.drop_index(op.f('ix_billingpricelist_org_id'), table_name='billingpricelist')
    op.drop_table('billingpricelist')
