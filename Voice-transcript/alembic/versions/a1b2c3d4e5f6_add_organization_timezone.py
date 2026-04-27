"""add_organization_timezone

Revision ID: a1b2c3d4e5f6
Revises: 55568dfa24bc
Create Date: 2026-04-27 12:00:00.000000

Adds per-organization IANA timezone (defaults to Asia/Jerusalem to match the
existing Hebrew-first user base) plus a `timezone_is_default` boolean that
drives the "default marker" UX in General Settings. Backfills both columns
for any pre-existing rows.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a1b2c3d4e5f6'
down_revision: Union[str, Sequence[str], None] = '55568dfa24bc'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    # Add columns as nullable first so the ALTER does not require a default
    # for existing rows; then backfill; then enforce NOT NULL.
    op.add_column(
        'organization',
        sa.Column('timezone', sa.String(length=64), nullable=True),
    )
    op.add_column(
        'organization',
        sa.Column('timezone_is_default', sa.Boolean(), nullable=True),
    )

    # Backfill every pre-existing organization to the Hebrew-first default.
    op.execute(
        "UPDATE organization "
        "SET timezone = 'Asia/Jerusalem', timezone_is_default = true "
        "WHERE timezone IS NULL OR timezone_is_default IS NULL"
    )

    # Now enforce NOT NULL and set server-side defaults for future inserts.
    op.alter_column(
        'organization',
        'timezone',
        existing_type=sa.String(length=64),
        nullable=False,
        server_default=sa.text("'Asia/Jerusalem'"),
    )
    op.alter_column(
        'organization',
        'timezone_is_default',
        existing_type=sa.Boolean(),
        nullable=False,
        server_default=sa.true(),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('organization', 'timezone_is_default')
    op.drop_column('organization', 'timezone')
