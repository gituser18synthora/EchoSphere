"""usage_events: an index on session_id.

Revision ID: 93ec5a7b9d24
Revises: 82db4f6a8c13
Create Date: 2026-12-26

GET /conversations/{id} sums one call's usage by ``session_id``. Without an
index MySQL read every usage row of the tenant for each request (about
125,000 rows, 1.6 s on PRODUCTION on 2026-12-26), which held the API's
database connections until its pool ran out.

The index may already exist: it can be added by hand on a busy server before
this revision runs there. An existing one is left as it is.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import context, op

revision: str = "93ec5a7b9d24"
down_revision: Union[str, None] = "82db4f6a8c13"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLE = "usage_events"
_INDEX = "ix_usage_events_session"


def _exists() -> bool:
    inspector = sa.inspect(op.get_bind())
    return any(ix["name"] == _INDEX for ix in inspector.get_indexes(_TABLE))


def upgrade() -> None:
    if context.is_offline_mode() or not _exists():
        op.create_index(_INDEX, _TABLE, ["session_id"])


def downgrade() -> None:
    if context.is_offline_mode() or _exists():
        op.drop_index(_INDEX, table_name=_TABLE)
