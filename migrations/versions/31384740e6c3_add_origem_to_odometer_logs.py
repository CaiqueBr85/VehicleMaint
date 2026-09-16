"""add origem to odometer_logs

Revision ID: 31384740e6c3
Revises: 6c98f8c5fda1
Create Date: 2026-05-18 13:07:56.652553

"""
from alembic import op
import sqlalchemy as sa

revision = "31384740e6c3"
down_revision = "6c98f8c5fda1"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("odometer_logs", recreate="always") as batch_op:
        batch_op.add_column(
            sa.Column("origem", sa.String(length=20), nullable=False, server_default="manual")
        )


def downgrade():
    with op.batch_alter_table("odometer_logs", recreate="always") as batch_op:
        batch_op.drop_column("origem")