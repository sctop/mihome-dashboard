"""Add energy_baselines table and per-device energy calibration columns.

Revision ID: 0004_energy_calibration
Revises: 0003_add_device_billing_enabled
Create Date: 2026-12-22
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0004_energy_calibration"
down_revision = "0003_add_device_billing_enabled"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "mi_devices",
        sa.Column("energy_scale_factor", sa.Double(), nullable=False, server_default="1.0"),
    )
    op.add_column(
        "mi_devices",
        sa.Column("energy_offset_kwh", sa.Double(), nullable=False, server_default="0.0"),
    )
    op.add_column(
        "mi_devices",
        sa.Column("energy_offset_as_of", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "energy_baselines",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "home_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mi_homes.id", ondelete="CASCADE"),
            nullable=True,
            unique=True,
        ),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("today_base_kwh", sa.Double(), nullable=False, server_default="0.0"),
        sa.Column("month_base_kwh", sa.Double(), nullable=False, server_default="0.0"),
        sa.Column("year_prior_kwh", sa.Double(), nullable=False, server_default="0.0"),
        sa.Column("source", sa.String(32), nullable=False, server_default="manual"),
        sa.Column(
            "provider_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mi_accounts.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("auto_sync_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("auto_sync_interval_min", sa.Integer(), nullable=False, server_default="60"),
        sa.Column("source_meta", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )


def downgrade() -> None:
    op.drop_table("energy_baselines")
    op.drop_column("mi_devices", "energy_offset_as_of")
    op.drop_column("mi_devices", "energy_offset_kwh")
    op.drop_column("mi_devices", "energy_scale_factor")
