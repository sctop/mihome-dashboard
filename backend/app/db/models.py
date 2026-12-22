from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy import (
    BigInteger,
    Boolean,
    DateTime,
    Double,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    SmallInteger,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.session import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class AppSetting(Base):
    __tablename__ = "app_settings"

    key: Mapped[str] = mapped_column(String(128), primary_key=True)
    value_json: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class MiAccount(Base):
    __tablename__ = "mi_accounts"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    label: Mapped[str] = mapped_column(String(120), nullable=False)
    auth_type: Mapped[str] = mapped_column(String(24), nullable=False)  # oauth2 | micloud | demo
    mi_user_id: Mapped[str] = mapped_column(String(64), index=True, nullable=False)
    nickname: Mapped[str | None] = mapped_column(String(120), nullable=True)
    primary_region: Mapped[str] = mapped_column(String(16), default="cn", nullable=False)
    detected_regions: Mapped[list[str]] = mapped_column(JSONB, default=list, nullable=False)
    encrypted_credentials: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    oauth_expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    mqtt_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    calibration_only: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    status: Mapped[str] = mapped_column(String(32), default="active", nullable=False)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    homes: Mapped[list[MiHome]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )
    devices: Mapped[list[MiDevice]] = relationship(
        back_populates="account", cascade="all, delete-orphan"
    )


class MiHome(Base):
    __tablename__ = "mi_homes"
    __table_args__ = (
        UniqueConstraint("account_id", "region", "mi_home_id", name="uq_mi_homes_account_region_home"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    mi_home_id: Mapped[str] = mapped_column(String(64), nullable=False)
    region: Mapped[str] = mapped_column(String(16), default="cn", nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    poll_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stats_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    account: Mapped[MiAccount] = relationship(back_populates="homes")
    rooms: Mapped[list[MiRoom]] = relationship(back_populates="home", cascade="all, delete-orphan")
    devices: Mapped[list[MiDevice]] = relationship(back_populates="home", cascade="all, delete-orphan")


class MiRoom(Base):
    __tablename__ = "mi_rooms"
    __table_args__ = (
        UniqueConstraint("home_id", "mi_room_id", name="uq_mi_rooms_home_room"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    home_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_homes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    mi_room_id: Mapped[str] = mapped_column(String(64), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    poll_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stats_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    home: Mapped[MiHome] = relationship(back_populates="rooms")
    devices: Mapped[list[MiDevice]] = relationship(back_populates="room")


class MiDevice(Base):
    __tablename__ = "mi_devices"
    __table_args__ = (
        UniqueConstraint("account_id", "region", "did", name="uq_mi_devices_account_region_did"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_accounts.id", ondelete="CASCADE"), nullable=False, index=True
    )
    home_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_homes.id", ondelete="CASCADE"), nullable=True, index=True
    )
    room_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_rooms.id", ondelete="SET NULL"), nullable=True, index=True
    )
    did: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    region: Mapped[str] = mapped_column(String(16), default="cn", nullable=False)
    model: Mapped[str] = mapped_column(String(128), nullable=False)
    spec_type: Mapped[str | None] = mapped_column(String(256), nullable=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    custom_alias: Mapped[str | None] = mapped_column(String(128), nullable=True)
    category: Mapped[str] = mapped_column(String(32), default="other", nullable=False)
    local_ip: Mapped[str | None] = mapped_column(String(64), nullable=True)
    mac: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_online: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    poll_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    stats_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    billing_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    energy_scale_factor: Mapped[float] = mapped_column(Double, default=1.0, nullable=False)
    energy_offset_kwh: Mapped[float] = mapped_column(Double, default=0.0, nullable=False)
    energy_offset_as_of: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    poll_interval_sec: Mapped[int] = mapped_column(Integer, default=5, nullable=False)
    extra_meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    account: Mapped[MiAccount] = relationship(back_populates="devices")
    home: Mapped[MiHome | None] = relationship(back_populates="devices")
    room: Mapped[MiRoom | None] = relationship(back_populates="devices")
    metrics: Mapped[list[DeviceMetric]] = relationship(
        back_populates="device", cascade="all, delete-orphan"
    )

    @property
    def effective_name(self) -> str:
        return self.custom_alias or self.name


class DeviceMetric(Base):
    __tablename__ = "device_metrics"
    __table_args__ = (
        UniqueConstraint("device_id", "siid", "piid", name="uq_device_metrics_device_siid_piid"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    device_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_devices.id", ondelete="CASCADE"), nullable=False, index=True
    )
    siid: Mapped[int] = mapped_column(Integer, nullable=False)
    piid: Mapped[int] = mapped_column(Integer, nullable=False)
    prop_key: Mapped[str] = mapped_column(String(128), nullable=False)
    service_name: Mapped[str] = mapped_column(String(128), default="", nullable=False)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    custom_alias: Mapped[str | None] = mapped_column(String(128), nullable=True)
    value_type: Mapped[str] = mapped_column(String(24), default="numeric", nullable=False)
    semantic_role: Mapped[str] = mapped_column(String(32), default="generic", nullable=False, index=True)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    scale_factor: Mapped[float] = mapped_column(Double, default=1.0, nullable=False)
    value_map: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    poll_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    stats_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    poll_interval_override: Mapped[int | None] = mapped_column(Integer, nullable=True)
    last_value_num: Mapped[float | None] = mapped_column(Double, nullable=True)
    last_value_text: Mapped[str | None] = mapped_column(String(256), nullable=True)
    last_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    device: Mapped[MiDevice] = relationship(back_populates="metrics")

    @property
    def effective_name(self) -> str:
        return self.custom_alias or self.display_name


class MetricSample(Base):
    """TimescaleDB Hypertable for high-frequency 5s telemetry samples."""

    __tablename__ = "metric_samples"
    __table_args__ = (
        Index("ix_metric_samples_metric_ts", "metric_id", "ts"),
    )

    ts: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True, nullable=False)
    metric_id: Mapped[int] = mapped_column(BigInteger, primary_key=True, nullable=False)
    value_num: Mapped[float | None] = mapped_column(Double, nullable=True)
    value_text: Mapped[str | None] = mapped_column(String(256), nullable=True)
    quality: Mapped[int] = mapped_column(SmallInteger, default=0, nullable=False)


class EnergyHourlyRollup(Base):
    """Pre-aggregated hourly energy rollups per device.

    Preserves exact trapezoidal power integrals and monotonic meter deltas across polling-interval
    changes and beyond the raw 5s metric_samples retention cutoff.
    """

    __tablename__ = "energy_hourly_rollups"
    __table_args__ = (
        Index("ix_energy_hourly_rollups_device_hour", "device_id", "bucket_hour"),
    )

    bucket_hour: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True, nullable=False)
    device_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_devices.id", ondelete="CASCADE"), primary_key=True, nullable=False
    )
    meter_kwh: Mapped[float] = mapped_column(Double, default=0.0, nullable=False)
    power_kwh: Mapped[float] = mapped_column(Double, default=0.0, nullable=False)
    meter_samples: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    power_samples: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    active_seconds: Mapped[float] = mapped_column(Double, default=0.0, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class VirtualGroup(Base):
    __tablename__ = "virtual_groups"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    aggregation: Mapped[str] = mapped_column(String(16), default="sum", nullable=False)  # sum | avg | max | min
    semantic_role: Mapped[str] = mapped_column(String(32), default="power", nullable=False)
    unit: Mapped[str | None] = mapped_column(String(32), nullable=True)
    home_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_homes.id", ondelete="SET NULL"), nullable=True
    )
    stats_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )

    items: Mapped[list[VirtualGroupItem]] = relationship(
        back_populates="group", cascade="all, delete-orphan"
    )


class VirtualGroupItem(Base):
    __tablename__ = "virtual_group_items"
    __table_args__ = (
        UniqueConstraint("group_id", "metric_id", name="uq_virtual_group_items_group_metric"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    group_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("virtual_groups.id", ondelete="CASCADE"), nullable=False, index=True
    )
    metric_id: Mapped[int] = mapped_column(
        BigInteger, ForeignKey("device_metrics.id", ondelete="CASCADE"), nullable=False, index=True
    )
    weight: Mapped[float] = mapped_column(Double, default=1.0, nullable=False)

    group: Mapped[VirtualGroup] = relationship(back_populates="items")
    metric: Mapped[DeviceMetric] = relationship()


class TariffPlan(Base):
    __tablename__ = "tariff_plans"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    home_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_homes.id", ondelete="SET NULL"), nullable=True
    )
    currency: Mapped[str] = mapped_column(String(8), default="CNY", nullable=False)
    currency_symbol: Mapped[str] = mapped_column(String(8), default="¥", nullable=False)
    mode: Mapped[str] = mapped_column(String(24), default="tou", nullable=False)  # flat | tou | tiered | tou_tiered
    flat_rate: Mapped[float] = mapped_column(Double, default=0.55, nullable=False)
    tou_rules: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    tier_rules: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class EnergyBaseline(Base):
    """Unified Layer-A electricity calibration baseline (manual or auto-filled by providers like Mi Cloud)."""

    __tablename__ = "energy_baselines"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    home_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_homes.id", ondelete="CASCADE"), nullable=True, unique=True
    )
    as_of: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    today_base_kwh: Mapped[float] = mapped_column(Double, default=0.0, nullable=False)
    month_base_kwh: Mapped[float] = mapped_column(Double, default=0.0, nullable=False)
    year_prior_kwh: Mapped[float] = mapped_column(Double, default=0.0, nullable=False)
    source: Mapped[str] = mapped_column(String(32), default="manual", nullable=False)  # manual | micloud_stats
    provider_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("mi_accounts.id", ondelete="SET NULL"), nullable=True
    )
    auto_sync_enabled: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    auto_sync_interval_min: Mapped[int] = mapped_column(Integer, default=60, nullable=False)
    source_meta: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )


class DashboardView(Base):
    __tablename__ = "dashboard_views"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    slug: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    icon: Mapped[str] = mapped_column(String(64), default="layout-grid", nullable=False)
    sort_order: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    is_default: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    kiosk_include: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    layout_json: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow, nullable=False
    )
