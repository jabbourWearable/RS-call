"""normalize organization.bus_type to canonical business types

Revision ID: 038_normalize_bus_type
Revises: 036_add_meeting_status
Create Date: 2026-06-05 00:00:00.000000

Feature 036-realestate-market-briefing. The org `bus_type` becomes a constrained
value (``agency`` / ``real_estate`` / ``other``). This is a pure DATA migration
(no schema change): it folds every existing free-text value onto a canonical
type, derived from the value already stored (spec FR-003 / SC-007), mirroring
``app.core.business_types.normalize``:

  * recognized real-estate spellings → ``real_estate``
  * recognized agency spellings      → ``agency``
  * everything else, incl. NULL/empty/unknown → ``other``

Idempotent (re-running is a no-op). The downgrade is intentionally a no-op:
the original free-text values are not recoverable and there is nothing to undo
for the new value space.

MERGE NOTE: on this feature branch the head is ``036_add_meeting_status``. The
shared dev DB currently sits on feature-035's ``037_org_prompt_defaults`` (an
unmerged sibling branch not present in this tree), so this migration is
intentionally NOT applied here. When 035 and this branch merge, rebase
``down_revision`` onto the combined head so alembic has a single linear head,
then run ``alembic upgrade head``.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = '038_normalize_bus_type'
down_revision: Union[str, None] = '036_add_meeting_status'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    bind = op.get_bind()

    # 1. Real-estate aliases → 'real_estate'.
    bind.execute(sa.text("""
        UPDATE organization
        SET bus_type = 'real_estate'
        WHERE lower(btrim(bus_type)) IN (
            'real_estate', 'real estate', 'realstate', 'realestate', 'real-estate',
            'נדל"ן', 'נדל״ן', 'נדלן'
        )
    """))

    # 2. Agency aliases → 'agency'.
    bind.execute(sa.text("""
        UPDATE organization
        SET bus_type = 'agency'
        WHERE lower(btrim(bus_type)) IN ('agency', 'סוכנות')
    """))

    # 3. Everything else — NULL, empty, or any value not already canonical → 'other'.
    bind.execute(sa.text("""
        UPDATE organization
        SET bus_type = 'other'
        WHERE bus_type IS NULL
           OR lower(btrim(bus_type)) NOT IN ('agency', 'real_estate', 'other')
    """))


def downgrade() -> None:
    # Not reversible — original free-text values are not retained. No-op.
    pass
