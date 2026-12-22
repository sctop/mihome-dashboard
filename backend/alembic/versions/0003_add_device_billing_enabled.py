"""Add billing_enabled column to mi_devices for explicit electricity cost device selection.

Revision ID: 0003_add_device_billing_enabled
Revises: 0002_fix_metric_roles
Create Date: 2026-12-22
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0003_add_device_billing_enabled"
down_revision = "0002_fix_metric_roles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mi_devices",
        sa.Column(
            "billing_enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )


def downgrade() -> None:
    op.drop_column("mi_devices", "billing_enabled")
