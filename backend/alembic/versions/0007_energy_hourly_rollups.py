"""Add energy_hourly_rollups pre-aggregation table and enable real-time TimescaleDB CAGGs.

Revision ID: 0007_energy_hourly_rollups
Revises: 0006_home_device_enabled
Create Date: 2026-12-23
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007_energy_hourly_rollups"
down_revision = "0006_home_device_enabled"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "energy_hourly_rollups",
        sa.Column("bucket_hour", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "device_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("mi_devices.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("meter_kwh", sa.Double(), nullable=False, server_default="0.0"),
        sa.Column("power_kwh", sa.Double(), nullable=False, server_default="0.0"),
        sa.Column("meter_samples", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("power_samples", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("active_seconds", sa.Double(), nullable=False, server_default="0.0"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.PrimaryKeyConstraint("bucket_hour", "device_id", name="pk_energy_hourly_rollups"),
    )
    op.create_index(
        "ix_energy_hourly_rollups_device_hour",
        "energy_hourly_rollups",
        ["device_id", "bucket_hour"],
    )

    # Enable real-time continuous aggregates so querying 1m/1h/1d CAGGs seamlessly unions
    # materialized historical buckets with the latest un-materialized raw samples.
    with op.get_context().autocommit_block():
        op.execute("ALTER MATERIALIZED VIEW metric_samples_1m SET (timescaledb.materialized_only = false);")
        op.execute("ALTER MATERIALIZED VIEW metric_samples_1h SET (timescaledb.materialized_only = false);")
        op.execute("ALTER MATERIALIZED VIEW metric_samples_1d SET (timescaledb.materialized_only = false);")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("ALTER MATERIALIZED VIEW metric_samples_1d SET (timescaledb.materialized_only = true);")
        op.execute("ALTER MATERIALIZED VIEW metric_samples_1h SET (timescaledb.materialized_only = true);")
        op.execute("ALTER MATERIALIZED VIEW metric_samples_1m SET (timescaledb.materialized_only = true);")
    op.drop_index("ix_energy_hourly_rollups_device_hour", table_name="energy_hourly_rollups")
    op.drop_table("energy_hourly_rollups")
