"""phase 2: roles, audit outcome, idempotency keys, e-mail outbox, consistent leave IDs

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-21

No data is lost: new columns have defaults, new tables are empty, and the data fix only
rewrites ``leave_history.request_id`` so it points at the matching approved leave request.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0002"
down_revision: str | Sequence[str] | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("employees", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("role", sa.String(length=20), nullable=False, server_default="employee")
        )
    with op.batch_alter_table("audit_logs", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("outcome", sa.String(length=10), nullable=False, server_default="success")
        )

    op.create_table(
        "idempotency_keys",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("actor_id", sa.String(length=20), nullable=False),
        sa.Column("action", sa.String(length=50), nullable=False),
        sa.Column("key", sa.String(length=100), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.Column("response", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("actor_id", "action", "key", name="uq_idempotency_actor_action_key"),
    )
    op.create_table(
        "email_outbox",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("to_emails", sa.Text(), nullable=False),
        sa.Column("subject", sa.String(length=250), nullable=False),
        sa.Column("body", sa.Text(), nullable=False),
        sa.Column("is_html", sa.Boolean(), nullable=False),
        sa.Column("mode", sa.String(length=10), nullable=False),
        sa.Column("status", sa.String(length=10), nullable=False),
        sa.Column("attempts", sa.Integer(), nullable=False),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(length=20), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("email_outbox", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_email_outbox_status"), ["status"], unique=False)

    # Data fix: history rows used their own counter. Point them at the approved request
    # that covers the date (history can then be joined to requests).
    op.execute(
        """
        UPDATE leave_history
        SET request_id = (
            SELECT r.request_id FROM leave_requests r
            WHERE r.emp_id = leave_history.emp_id AND r.status = 'approved'
              AND leave_history.leave_date BETWEEN r.start_date AND r.end_date
            ORDER BY r.request_id LIMIT 1)
        WHERE EXISTS (
            SELECT 1 FROM leave_requests r
            WHERE r.emp_id = leave_history.emp_id AND r.status = 'approved'
              AND leave_history.leave_date BETWEEN r.start_date AND r.end_date)
        """
    )


def downgrade() -> None:
    with op.batch_alter_table("email_outbox", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_email_outbox_status"))
    op.drop_table("email_outbox")
    op.drop_table("idempotency_keys")
    with op.batch_alter_table("audit_logs", schema=None) as batch_op:
        batch_op.drop_column("outcome")
    with op.batch_alter_table("employees", schema=None) as batch_op:
        batch_op.drop_column("role")
