"""phase 4: user accounts (login credentials)

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-21

Adds one new table; no existing data is touched.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0004"
down_revision: str | Sequence[str] | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_accounts",
        sa.Column("emp_id", sa.String(length=20), nullable=False),
        sa.Column("password_hash", sa.String(length=255), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_login_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["emp_id"], ["employees.emp_id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("emp_id"),
    )


def downgrade() -> None:
    op.drop_table("user_accounts")
