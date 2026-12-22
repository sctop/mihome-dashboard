"""Add master enabled column to mi_homes and mi_devices.

Revision ID: 0006_home_device_enabled
Revises: 0005_account_calibration_only
Create Date: 2026-12-23
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0006_home_device_enabled"
down_revision = "0005_account_calibration_only"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mi_homes",
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )
    op.add_column(
        "mi_devices",
        sa.Column(
            "enabled",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("true"),
        ),
    )


def downgrade() -> None:
    op.drop_column("mi_devices", "enabled")
    op.drop_column("mi_homes", "enabled")
