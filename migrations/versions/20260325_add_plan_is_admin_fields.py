"""add plan and is_admin fields for users

Revision ID: 20260325_add_plan_is_admin
Revises:
Create Date: 2026-03-25
"""

from alembic import op
import sqlalchemy as sa


revision = "20260325_add_plan_is_admin"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    # В текущем demo users хранятся в users.json.
    # Миграция оставлена для совместимости с Flask-Migrate окружениями,
    # где существует SQL-таблица users.
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("plan", sa.String(length=32), nullable=False, server_default="pro"))
        batch_op.add_column(sa.Column("is_admin", sa.Boolean(), nullable=False, server_default=sa.false()))


def downgrade():
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("is_admin")
        batch_op.drop_column("plan")

