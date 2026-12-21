"""phase 3: leave types, holidays, delegation, notifications, workflows, ticket SLA, profiles

Revision ID: 0003
Revises: 0002
Create Date: 2026-12-21

No data is lost: new columns have defaults, new tables start empty, and existing rows are
back-filled (sick balance, ticket status history). Existing tickets get no SLA due time.
"""
from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0003"
down_revision: str | Sequence[str] | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table('departments',
    sa.Column('dept_id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.Column('head_id', sa.String(length=20), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.PrimaryKeyConstraint('dept_id'),
    sa.UniqueConstraint('name')
    )
    op.create_table('holidays',
    sa.Column('holiday_date', sa.Date(), nullable=False),
    sa.Column('name', sa.String(length=100), nullable=False),
    sa.PrimaryKeyConstraint('holiday_date')
    )
    op.create_table('workflow_runs',
    sa.Column('run_id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('subject_emp_id', sa.String(length=20), nullable=False),
    sa.Column('status', sa.String(length=15), nullable=False),
    sa.Column('started_by', sa.String(length=20), nullable=False),
    sa.Column('input_json', sa.Text(), nullable=False),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.PrimaryKeyConstraint('run_id')
    )
    with op.batch_alter_table('workflow_runs', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_workflow_runs_kind'), ['kind'], unique=False)
        batch_op.create_index(batch_op.f('ix_workflow_runs_subject_emp_id'), ['subject_emp_id'], unique=False)

    op.create_table('workflow_steps',
    sa.Column('step_id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('run_id', sa.Integer(), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('name', sa.String(length=50), nullable=False),
    sa.Column('status', sa.String(length=20), nullable=False),
    sa.Column('attempts', sa.Integer(), nullable=False),
    sa.Column('result_json', sa.Text(), nullable=False),
    sa.Column('last_error', sa.Text(), nullable=True),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('finished_at', sa.DateTime(timezone=True), nullable=True),
    sa.ForeignKeyConstraint(['run_id'], ['workflow_runs.run_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('step_id')
    )
    with op.batch_alter_table('workflow_steps', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_workflow_steps_run_id'), ['run_id'], unique=False)

    op.create_table('delegations',
    sa.Column('delegation_id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('manager_id', sa.String(length=20), nullable=False),
    sa.Column('delegate_id', sa.String(length=20), nullable=False),
    sa.Column('start_date', sa.Date(), nullable=False),
    sa.Column('end_date', sa.Date(), nullable=False),
    sa.Column('revoked_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['delegate_id'], ['employees.emp_id'], ),
    sa.ForeignKeyConstraint(['manager_id'], ['employees.emp_id'], ),
    sa.PrimaryKeyConstraint('delegation_id')
    )
    with op.batch_alter_table('delegations', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_delegations_delegate_id'), ['delegate_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_delegations_manager_id'), ['manager_id'], unique=False)

    op.create_table('leave_ledger',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('emp_id', sa.String(length=20), nullable=False),
    sa.Column('leave_type', sa.String(length=10), nullable=False),
    sa.Column('kind', sa.String(length=10), nullable=False),
    sa.Column('period', sa.String(length=7), nullable=False),
    sa.Column('amount', sa.Float(), nullable=False),
    sa.Column('note', sa.String(length=200), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['emp_id'], ['employees.emp_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('emp_id', 'leave_type', 'kind', 'period', name='uq_leave_ledger_entry')
    )
    with op.batch_alter_table('leave_ledger', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_leave_ledger_emp_id'), ['emp_id'], unique=False)

    op.create_table('notifications',
    sa.Column('notification_id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('emp_id', sa.String(length=20), nullable=False),
    sa.Column('kind', sa.String(length=30), nullable=False),
    sa.Column('title', sa.String(length=150), nullable=False),
    sa.Column('body', sa.String(length=500), nullable=False),
    sa.Column('link', sa.String(length=200), nullable=True),
    sa.Column('read_at', sa.DateTime(timezone=True), nullable=True),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['emp_id'], ['employees.emp_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('notification_id')
    )
    with op.batch_alter_table('notifications', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_notifications_emp_id'), ['emp_id'], unique=False)

    op.create_table('ticket_status_history',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('ticket_id', sa.String(length=20), nullable=False),
    sa.Column('from_status', sa.String(length=30), nullable=True),
    sa.Column('to_status', sa.String(length=30), nullable=False),
    sa.Column('changed_by', sa.String(length=20), nullable=True),
    sa.Column('note', sa.String(length=300), nullable=False),
    sa.Column('changed_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['ticket_id'], ['tickets.ticket_id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ticket_status_history', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ticket_status_history_ticket_id'), ['ticket_id'], unique=False)

    with op.batch_alter_table('employees', schema=None) as batch_op:
        batch_op.add_column(sa.Column('title', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('department_id', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('location', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('status', sa.String(length=15), server_default='active', nullable=False))
        batch_op.add_column(sa.Column('timezone', sa.String(length=50), server_default='UTC', nullable=False))
        batch_op.create_index(batch_op.f('ix_employees_department_id'), ['department_id'], unique=False)
        batch_op.create_foreign_key('fk_employees_department', 'departments', ['department_id'], ['dept_id'])

    with op.batch_alter_table('leave_balances', schema=None) as batch_op:
        batch_op.add_column(sa.Column('sick_balance', sa.Float(), server_default='0', nullable=False))
        batch_op.add_column(sa.Column('earned_balance', sa.Float(), server_default='0', nullable=False))
        batch_op.alter_column('balance',
               existing_type=sa.INTEGER(),
               type_=sa.Float(),
               existing_nullable=False)

    with op.batch_alter_table('leave_requests', schema=None) as batch_op:
        batch_op.add_column(sa.Column('leave_type', sa.String(length=10), server_default='casual', nullable=False))
        batch_op.add_column(sa.Column('half_day', sa.String(length=12), nullable=True))
        batch_op.add_column(sa.Column('escalated_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.alter_column('days_requested',
               existing_type=sa.INTEGER(),
               type_=sa.Float(),
               existing_nullable=False)

    with op.batch_alter_table('meetings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('duration_minutes', sa.Integer(), server_default='30', nullable=False))

    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.add_column(sa.Column('priority', sa.String(length=10), server_default='medium', nullable=False))
        batch_op.add_column(sa.Column('assignee_id', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('due_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.add_column(sa.Column('resolved_at', sa.DateTime(timezone=True), nullable=True))
        batch_op.create_index(batch_op.f('ix_tickets_assignee_id'), ['assignee_id'], unique=False)
        batch_op.create_foreign_key('fk_tickets_assignee', 'employees', ['assignee_id'], ['emp_id'])


    # Back-fill existing rows.
    op.execute("UPDATE leave_balances SET sick_balance = 10")
    op.execute(
        "INSERT INTO ticket_status_history (ticket_id, from_status, to_status, changed_by, note, changed_at) "
        "SELECT ticket_id, NULL, status, NULL, 'Existing ticket (migrated)', created_at FROM tickets"
    )


def downgrade() -> None:
    with op.batch_alter_table('tickets', schema=None) as batch_op:
        batch_op.drop_constraint('fk_tickets_assignee', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_tickets_assignee_id'))
        batch_op.drop_column('resolved_at')
        batch_op.drop_column('due_at')
        batch_op.drop_column('assignee_id')
        batch_op.drop_column('priority')

    with op.batch_alter_table('meetings', schema=None) as batch_op:
        batch_op.drop_column('duration_minutes')

    with op.batch_alter_table('leave_requests', schema=None) as batch_op:
        batch_op.alter_column('days_requested',
               existing_type=sa.Float(),
               type_=sa.INTEGER(),
               existing_nullable=False)
        batch_op.drop_column('escalated_at')
        batch_op.drop_column('half_day')
        batch_op.drop_column('leave_type')

    with op.batch_alter_table('leave_balances', schema=None) as batch_op:
        batch_op.alter_column('balance',
               existing_type=sa.Float(),
               type_=sa.INTEGER(),
               existing_nullable=False)
        batch_op.drop_column('earned_balance')
        batch_op.drop_column('sick_balance')

    with op.batch_alter_table('employees', schema=None) as batch_op:
        batch_op.drop_constraint('fk_employees_department', type_='foreignkey')
        batch_op.drop_index(batch_op.f('ix_employees_department_id'))
        batch_op.drop_column('timezone')
        batch_op.drop_column('status')
        batch_op.drop_column('location')
        batch_op.drop_column('department_id')
        batch_op.drop_column('title')

    with op.batch_alter_table('ticket_status_history', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ticket_status_history_ticket_id'))

    op.drop_table('ticket_status_history')
    with op.batch_alter_table('notifications', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_notifications_emp_id'))

    op.drop_table('notifications')
    with op.batch_alter_table('leave_ledger', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_leave_ledger_emp_id'))

    op.drop_table('leave_ledger')
    with op.batch_alter_table('delegations', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_delegations_manager_id'))
        batch_op.drop_index(batch_op.f('ix_delegations_delegate_id'))

    op.drop_table('delegations')
    with op.batch_alter_table('workflow_steps', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_workflow_steps_run_id'))

    op.drop_table('workflow_steps')
    with op.batch_alter_table('workflow_runs', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_workflow_runs_subject_emp_id'))
        batch_op.drop_index(batch_op.f('ix_workflow_runs_kind'))

    op.drop_table('workflow_runs')
    op.drop_table('holidays')
    op.drop_table('departments')
