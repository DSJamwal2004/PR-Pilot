"""finding code context

Revision ID: b5c1e2f3a4d6
Revises: a33b7492d184
Create Date: 2026-12-13

Stores a short, line-numbered, secret-redacted excerpt of the code around each finding so
reviewers can read findings in context. Nullable: older findings simply have none.
"""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "b5c1e2f3a4d6"
down_revision: str | Sequence[str] | None = "a33b7492d184"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("findings") as batch:
        batch.add_column(sa.Column("code_context", sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("findings") as batch:
        batch.drop_column("code_context")
