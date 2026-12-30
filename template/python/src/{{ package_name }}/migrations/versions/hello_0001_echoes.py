# managed by template-core while the hello example is on; `make example-off` removes it.
"""The hello example's table: every echo it recorded (an example, removed by `make example-off`).

Revision ID: hello0001
Revises:
Create Date: 2026-12-01 00:00:00
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "hello0001"
down_revision: str | Sequence[str] | None = None
# Its own branch: the project's revisions (branch `<package>`) never build on the example's. env.py
# takes it out of a database once this file is gone: it knows this revision and this table only.
branch_labels: str | Sequence[str] | None = ("hello",)
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        "hello_echoes",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("text", sa.String(length=100), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_hello_echoes")),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table("hello_echoes")
