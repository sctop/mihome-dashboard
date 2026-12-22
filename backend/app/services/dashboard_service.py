from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import AppSetting, DashboardView, TariffPlan


DEFAULT_OVERVIEW_LAYOUT: list[dict[str, Any]] = [
    {
        "i": "kpi-total-power",
        "x": 0,
        "y": 0,
        "w": 3,
        "h": 3,
        "type": "kpi_metric",
        "title": "当前总功率",
        "config": {
            "mode": "billing_sum",
            "semantic_role": "power",
            "unit": "W",
            "color": "#FF6900",
            "decimals": 1,
            "show_sparkline": True,
        },
    },
    {
        "i": "kpi-today-energy",
        "x": 3,
        "y": 0,
        "w": 3,
        "h": 3,
        "type": "tariff_cost",
        "title": "今日耗电与电费",
        "config": {"period": "today", "show_projection": True, "show_tier": True},
    },
    {
        "i": "kpi-online-devices",
        "x": 6,
        "y": 0,
        "w": 3,
        "h": 3,
        "type": "kpi_metric",
        "title": "在线设备数",
        "config": {"mode": "online_devices", "color": "#10B981"},
    },
    {
        "i": "kpi-collector-health",
        "x": 9,
        "y": 0,
        "w": 3,
        "h": 3,
        "type": "collector_health",
        "title": "采集引擎状态",
        "config": {"sub_type": "runtime"},
    },
    {
        "i": "chart-live-power",
        "x": 0,
        "y": 3,
        "w": 8,
        "h": 8,
        "type": "realtime_line",
        "title": "实时功率与核心曲线",
        "config": {"semantic_role": "power", "area": True, "metric_ids": [], "group_ids": []},
    },
    {
        "i": "chart-room-share",
        "x": 8,
        "y": 3,
        "w": 4,
        "h": 8,
        "type": "share_donut",
        "title": "房间/设备能耗占比",
        "config": {"group_by": "room", "semantic_role": "power"},
    },
    {
        "i": "chart-energy-bar",
        "x": 0,
        "y": 11,
        "w": 6,
        "h": 7,
        "type": "energy_bar",
        "title": "周期用电趋势",
        "config": {"granularity": "auto", "stacked": True},
    },
    {
        "i": "chart-state-timeline",
        "x": 6,
        "y": 11,
        "w": 6,
        "h": 7,
        "type": "state_timeline",
        "title": "关键设备状态时间轴",
        "config": {"metric_ids": []},
    },
    {
        "i": "grid-device-cards",
        "x": 0,
        "y": 18,
        "w": 12,
        "h": 7,
        "type": "device_quick_grid",
        "title": "设备实时快览",
        "config": {"category": "all", "max_items": 12},
    },
]

DEFAULT_ENV_LAYOUT: list[dict[str, Any]] = [
    {
        "i": "env-temp-line",
        "x": 0,
        "y": 0,
        "w": 6,
        "h": 8,
        "type": "realtime_line",
        "title": "各房间温度实时曲线",
        "config": {"semantic_role": "temperature", "area": False, "metric_ids": [], "group_ids": []},
    },
    {
        "i": "env-humi-line",
        "x": 6,
        "y": 0,
        "w": 6,
        "h": 8,
        "type": "realtime_line",
        "title": "各房间湿度实时曲线",
        "config": {"semantic_role": "humidity", "area": True, "metric_ids": [], "group_ids": []},
    },
    {
        "i": "env-heatmap",
        "x": 0,
        "y": 8,
        "w": 12,
        "h": 7,
        "type": "heatmap_matrix",
        "title": "24 小时功率/环境热力分布",
        "config": {"semantic_role": "power"},
    },
]

DEFAULT_TARIFF_TOU: list[dict[str, Any]] = [
    {"name": "peak", "label": "峰时", "start": "08:00", "end": "22:00", "rate": 0.617},
    {"name": "valley", "label": "谷时", "start": "22:00", "end": "08:00", "rate": 0.307},
]

DEFAULT_TARIFF_TIERS: dict[str, Any] = {
    "period": "yearly",
    "tiers": [
        {"name": "tier1", "label": "第一档", "upto_kwh": 2760, "extra_rate": 0.0},
        {"name": "tier2", "label": "第二档", "upto_kwh": 4800, "extra_rate": 0.05},
        {"name": "tier3", "label": "第三档", "upto_kwh": None, "extra_rate": 0.30},
    ],
}


async def ensure_default_resources(db: AsyncSession) -> None:
    """Idempotently seed default dashboard views, default tariff plan, and retention config."""
    view_count = await db.scalar(select(func.count(DashboardView.id)))
    if not view_count:
        db.add(
            DashboardView(
                id=uuid.uuid4(),
                name="综合总览",
                slug="overview",
                icon="layout-dashboard",
                sort_order=0,
                is_default=True,
                kiosk_include=True,
                layout_json=DEFAULT_OVERVIEW_LAYOUT,
            )
        )
        db.add(
            DashboardView(
                id=uuid.uuid4(),
                name="环境与热力监控",
                slug="environment",
                icon="thermometer",
                sort_order=1,
                is_default=False,
                kiosk_include=True,
                layout_json=DEFAULT_ENV_LAYOUT,
            )
        )

    tariff_count = await db.scalar(select(func.count(TariffPlan.id)))
    if not tariff_count:
        db.add(
            TariffPlan(
                id=uuid.uuid4(),
                name="默认峰谷阶梯电价 (居民标准)",
                home_id=None,
                currency="CNY",
                currency_symbol="¥",
                mode="tou_tiered",
                flat_rate=0.55,
                tou_rules=DEFAULT_TARIFF_TOU,
                tier_rules=DEFAULT_TARIFF_TIERS,
                is_default=True,
            )
        )

    retention = await db.get(AppSetting, "retention_policy")
    if retention is None:
        db.add(
            AppSetting(
                key="retention_policy",
                value_json={
                    "raw_retention_days": 180,
                    "compress_after_days": 7,
                },
            )
        )
