"""add operator join status

Revision ID: c1a7b4e92f30
Revises: 7ce4e9f80189
Create Date: 2026-09-07 09:12:04.118273

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c1a7b4e92f30"
down_revision: str | Sequence[str] | None = "7ce4e9f80189"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: Matches enum_column and every other enum in this schema: a VARCHAR rather
#: than a native enum type, so adding a fourth state later is an ordinary
#: migration. No CHECK constraint — the models do not declare one, and adding
#: it here alone puts the migrations and the models permanently out of step.
_JOIN_STATUS = sa.Enum(
    "none",
    "join",
    "bad",
    name="joinstatus",
    native_enum=False,
    length=32,
)


def upgrade() -> None:
    """Upgrade schema."""
    # A server default as well as a Python-side one: existing rows have to land
    # somewhere, and NOT NULL cannot be added to a populated table without it.
    op.add_column(
        "discord_servers",
        sa.Column(
            "join_status",
            _JOIN_STATUS,
            nullable=False,
            server_default="none",
        ),
    )
    op.create_index(
        "ix_discord_servers_join_status",
        "discord_servers",
        ["join_status"],
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index("ix_discord_servers_join_status", table_name="discord_servers")
    op.drop_column("discord_servers", "join_status")
