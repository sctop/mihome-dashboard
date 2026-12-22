"""Initial schema with TimescaleDB hypertable, compression, retention, and continuous aggregates.

Revision ID: 0001_initial_schema
Revises: None
Create Date: 2026-12-22
"""
from __future__ import annotations

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Enable TimescaleDB extension
    op.execute("CREATE EXTENSION IF NOT EXISTS timescaledb;")

    op.create_table(
        "app_settings",
        sa.Column("key", sa.String(128), primary_key=True),
        sa.Column("value_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    op.create_table(
        "mi_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("auth_type", sa.String(24), nullable=False),
        sa.Column("mi_user_id", sa.String(64), nullable=False),
        sa.Column("nickname", sa.String(120), nullable=True),
        sa.Column("primary_region", sa.String(16), nullable=False, server_default="cn"),
        sa.Column("detected_regions", postgresql.JSONB(), nullable=False, server_default=sa.text("'[\"cn\"]'::jsonb")),
        sa.Column("encrypted_credentials", sa.LargeBinary(), nullable=False),
        sa.Column("oauth_expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("mqtt_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("status", sa.String(32), nullable=False, server_default="active"),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_synced_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )
    op.create_index("ix_mi_accounts_mi_user_id", "mi_accounts", ["mi_user_id"])

    op.create_table(
        "mi_homes",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mi_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mi_home_id", sa.String(64), nullable=False),
        sa.Column("region", sa.String(16), nullable=False, server_default="cn"),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("poll_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("stats_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("account_id", "region", "mi_home_id", name="uq_mi_homes_account_region_home"),
    )
    op.create_index("ix_mi_homes_account_id", "mi_homes", ["account_id"])

    op.create_table(
        "mi_rooms",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("home_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mi_homes.id", ondelete="CASCADE"), nullable=False),
        sa.Column("mi_room_id", sa.String(64), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("poll_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("stats_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("home_id", "mi_room_id", name="uq_mi_rooms_home_room"),
    )
    op.create_index("ix_mi_rooms_home_id", "mi_rooms", ["home_id"])

    op.create_table(
        "mi_devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mi_accounts.id", ondelete="CASCADE"), nullable=False),
        sa.Column("home_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mi_homes.id", ondelete="CASCADE"), nullable=True),
        sa.Column("room_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mi_rooms.id", ondelete="SET NULL"), nullable=True),
        sa.Column("did", sa.String(128), nullable=False),
        sa.Column("region", sa.String(16), nullable=False, server_default="cn"),
        sa.Column("model", sa.String(128), nullable=False),
        sa.Column("spec_type", sa.String(256), nullable=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("custom_alias", sa.String(128), nullable=True),
        sa.Column("category", sa.String(32), nullable=False, server_default="other"),
        sa.Column("local_ip", sa.String(64), nullable=True),
        sa.Column("mac", sa.String(32), nullable=True),
        sa.Column("is_online", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("poll_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("stats_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("poll_interval_sec", sa.Integer(), nullable=False, server_default="5"),
        sa.Column("extra_meta", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.UniqueConstraint("account_id", "region", "did", name="uq_mi_devices_account_region_did"),
    )
    op.create_index("ix_mi_devices_account_id", "mi_devices", ["account_id"])
    op.create_index("ix_mi_devices_home_id", "mi_devices", ["home_id"])
    op.create_index("ix_mi_devices_room_id", "mi_devices", ["room_id"])
    op.create_index("ix_mi_devices_did", "mi_devices", ["did"])

    op.create_table(
        "device_metrics",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("device_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mi_devices.id", ondelete="CASCADE"), nullable=False),
        sa.Column("siid", sa.Integer(), nullable=False),
        sa.Column("piid", sa.Integer(), nullable=False),
        sa.Column("prop_key", sa.String(128), nullable=False),
        sa.Column("service_name", sa.String(128), nullable=False, server_default=""),
        sa.Column("display_name", sa.String(128), nullable=False),
        sa.Column("custom_alias", sa.String(128), nullable=True),
        sa.Column("value_type", sa.String(24), nullable=False, server_default="numeric"),
        sa.Column("semantic_role", sa.String(32), nullable=False, server_default="generic"),
        sa.Column("unit", sa.String(32), nullable=True),
        sa.Column("scale_factor", sa.Double(), nullable=False, server_default="1.0"),
        sa.Column("value_map", postgresql.JSONB(), nullable=True),
        sa.Column("poll_enabled", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("stats_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("poll_interval_override", sa.Integer(), nullable=True),
        sa.Column("last_value_num", sa.Double(), nullable=True),
        sa.Column("last_value_text", sa.String(256), nullable=True),
        sa.Column("last_updated_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint("device_id", "siid", "piid", name="uq_device_metrics_device_siid_piid"),
    )
    op.create_index("ix_device_metrics_device_id", "device_metrics", ["device_id"])
    op.create_index("ix_device_metrics_semantic_role", "device_metrics", ["semantic_role"])

    op.create_table(
        "metric_samples",
        sa.Column("ts", sa.DateTime(timezone=True), nullable=False),
        sa.Column("metric_id", sa.BigInteger(), nullable=False),
        sa.Column("value_num", sa.Double(), nullable=True),
        sa.Column("value_text", sa.String(256), nullable=True),
        sa.Column("quality", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.PrimaryKeyConstraint("metric_id", "ts", name="pk_metric_samples"),
    )
    op.create_index("ix_metric_samples_metric_ts", "metric_samples", ["metric_id", sa.text("ts DESC")])

    op.create_table(
        "virtual_groups",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("aggregation", sa.String(16), nullable=False, server_default="sum"),
        sa.Column("semantic_role", sa.String(32), nullable=False, server_default="power"),
        sa.Column("unit", sa.String(32), nullable=True),
        sa.Column("home_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mi_homes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("stats_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    op.create_table(
        "virtual_group_items",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("group_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("virtual_groups.id", ondelete="CASCADE"), nullable=False),
        sa.Column("metric_id", sa.BigInteger(), sa.ForeignKey("device_metrics.id", ondelete="CASCADE"), nullable=False),
        sa.Column("weight", sa.Double(), nullable=False, server_default="1.0"),
        sa.UniqueConstraint("group_id", "metric_id", name="uq_virtual_group_items_group_metric"),
    )
    op.create_index("ix_virtual_group_items_group_id", "virtual_group_items", ["group_id"])
    op.create_index("ix_virtual_group_items_metric_id", "virtual_group_items", ["metric_id"])

    op.create_table(
        "tariff_plans",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("home_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("mi_homes.id", ondelete="SET NULL"), nullable=True),
        sa.Column("currency", sa.String(8), nullable=False, server_default="CNY"),
        sa.Column("currency_symbol", sa.String(8), nullable=False, server_default="¥"),
        sa.Column("mode", sa.String(24), nullable=False, server_default="tou"),
        sa.Column("flat_rate", sa.Double(), nullable=False, server_default="0.55"),
        sa.Column("tou_rules", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("tier_rules", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    op.create_table(
        "dashboard_views",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("slug", sa.String(128), unique=True, nullable=False),
        sa.Column("icon", sa.String(64), nullable=False, server_default="layout-grid"),
        sa.Column("sort_order", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("is_default", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("kiosk_include", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("layout_json", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'::jsonb")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
    )

    # Convert metric_samples to a TimescaleDB hypertable (1 day chunks)
    op.execute(
        "SELECT create_hypertable('metric_samples', by_range('ts', INTERVAL '1 day'), if_not_exists => TRUE);"
    )

    # Enable native columnar compression after 7 days
    op.execute(
        """
        ALTER TABLE metric_samples SET (
            timescaledb.compress,
            timescaledb.compress_segmentby = 'metric_id',
            timescaledb.compress_orderby = 'ts DESC'
        );
        """
    )
    op.execute(
        "SELECT add_compression_policy('metric_samples', INTERVAL '7 days', if_not_exists => TRUE);"
    )

    # Default retention policy: 180 days for raw 5s samples (configurable in WebUI)
    op.execute(
        "SELECT add_retention_policy('metric_samples', INTERVAL '180 days', if_not_exists => TRUE);"
    )

    # Note: Continuous Aggregates cannot be created inside a transaction block in older PG/TSDB,
    # so we use autocommit_block() cleanly.
    with op.get_context().autocommit_block():
        op.execute(
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS metric_samples_1m
            WITH (timescaledb.continuous) AS
            SELECT
                time_bucket(INTERVAL '1 minute', ts) AS bucket,
                metric_id,
                avg(value_num) AS avg_val,
                min(value_num) AS min_val,
                max(value_num) AS max_val,
                first(value_num, ts) AS first_val,
                last(value_num, ts) AS last_val,
                last(value_text, ts) AS last_text,
                count(*) AS sample_count
            FROM metric_samples
            GROUP BY bucket, metric_id
            WITH NO DATA;
            """
        )
        op.execute(
            """
            SELECT add_continuous_aggregate_policy('metric_samples_1m',
                start_offset => INTERVAL '2 hours',
                end_offset => INTERVAL '1 minute',
                schedule_interval => INTERVAL '1 minute',
                if_not_exists => TRUE
            );
            """
        )

        op.execute(
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS metric_samples_1h
            WITH (timescaledb.continuous) AS
            SELECT
                time_bucket(INTERVAL '1 hour', ts) AS bucket,
                metric_id,
                avg(value_num) AS avg_val,
                min(value_num) AS min_val,
                max(value_num) AS max_val,
                first(value_num, ts) AS first_val,
                last(value_num, ts) AS last_val,
                last(value_text, ts) AS last_text,
                count(*) AS sample_count
            FROM metric_samples
            GROUP BY bucket, metric_id
            WITH NO DATA;
            """
        )
        op.execute(
            """
            SELECT add_continuous_aggregate_policy('metric_samples_1h',
                start_offset => INTERVAL '3 days',
                end_offset => INTERVAL '5 minutes',
                schedule_interval => INTERVAL '15 minutes',
                if_not_exists => TRUE
            );
            """
        )

        op.execute(
            """
            CREATE MATERIALIZED VIEW IF NOT EXISTS metric_samples_1d
            WITH (timescaledb.continuous) AS
            SELECT
                time_bucket(INTERVAL '1 day', ts) AS bucket,
                metric_id,
                avg(value_num) AS avg_val,
                min(value_num) AS min_val,
                max(value_num) AS max_val,
                first(value_num, ts) AS first_val,
                last(value_num, ts) AS last_val,
                last(value_text, ts) AS last_text,
                count(*) AS sample_count
            FROM metric_samples
            GROUP BY bucket, metric_id
            WITH NO DATA;
            """
        )
        op.execute(
            """
            SELECT add_continuous_aggregate_policy('metric_samples_1d',
                start_offset => INTERVAL '14 days',
                end_offset => INTERVAL '1 hour',
                schedule_interval => INTERVAL '1 hour',
                if_not_exists => TRUE
            );
            """
        )


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("DROP MATERIALIZED VIEW IF EXISTS metric_samples_1d CASCADE;")
        op.execute("DROP MATERIALIZED VIEW IF EXISTS metric_samples_1h CASCADE;")
        op.execute("DROP MATERIALIZED VIEW IF EXISTS metric_samples_1m CASCADE;")
    op.drop_table("dashboard_views")
    op.drop_table("tariff_plans")
    op.drop_table("virtual_group_items")
    op.drop_table("virtual_groups")
    op.drop_table("metric_samples")
    op.drop_table("device_metrics")
    op.drop_table("mi_devices")
    op.drop_table("mi_rooms")
    op.drop_table("mi_homes")
    op.drop_table("mi_accounts")
    op.drop_table("app_settings")
