"""usage_records: costs keep six decimals, like the events they add up.

Revision ID: a4fd6b8c0e35
Revises: 93ec5a7b9d24
Create Date: 2026-12-27

Every usage event is added to its day as it happens. With four decimals each
addition was rounded (an average call's speech recognition costs 0.000144
USD), so a busy day's total drifted away from its own events: +0.3 % on
PRODUCTION on 2026-12-26. Existing values are kept as they are.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a4fd6b8c0e35"
down_revision: Union[str, None] = "93ec5a7b9d24"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_COLUMNS = ("cost_llm", "cost_tts", "cost_stt", "cost_embedding", "cost_telephony")


def _resize(old: sa.Numeric, new: sa.Numeric) -> None:
    with op.batch_alter_table("usage_records") as table:
        for column in _COLUMNS:
            table.alter_column(column, existing_type=old, type_=new, existing_nullable=False)


def upgrade() -> None:
    _resize(sa.Numeric(10, 4), sa.Numeric(14, 6))


def downgrade() -> None:
    _resize(sa.Numeric(14, 6), sa.Numeric(10, 4))
