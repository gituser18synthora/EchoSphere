"""intents: training phrases grouped by language.

Revision ID: b6e8d0f2a4c7
Revises: a4fd6b8c0e35
Create Date: 2026-12-28

`samples_by_language` holds {"<language code>": ["phrase", ...]}; the key
"und" holds phrases with no assigned language. `samples` stays the flat
union the runtime reads. Additive and nullable: existing rows keep NULL and
are read as {"und": samples}; nothing is rewritten.
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b6e8d0f2a4c7"
down_revision: Union[str, None] = "a4fd6b8c0e35"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(table: str, column: str) -> bool:
    inspector = sa.inspect(op.get_bind())
    return column in {c["name"] for c in inspector.get_columns(table)}


def upgrade() -> None:
    if not _has_column("intents", "samples_by_language"):
        op.add_column("intents", sa.Column("samples_by_language", sa.JSON, nullable=True))


def downgrade() -> None:
    if _has_column("intents", "samples_by_language"):
        op.drop_column("intents", "samples_by_language")
