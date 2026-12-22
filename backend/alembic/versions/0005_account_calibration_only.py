"""Add calibration_only column to mi_accounts for Mi Cloud billing-calibration-only accounts.

Revision ID: 0005_account_calibration_only
Revises: 0004_energy_calibration
Create Date: 2026-12-23
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa

revision = "0005_account_calibration_only"
down_revision = "0004_energy_calibration"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mi_accounts",
        sa.Column(
            "calibration_only",
            sa.Boolean(),
            nullable=False,
            server_default=sa.text("false"),
        ),
    )


def downgrade() -> None:
    op.drop_column("mi_accounts", "calibration_only")
