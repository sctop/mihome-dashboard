from __future__ import annotations

from datetime import datetime, timezone

from app.collector import main as collector_main
from app.collector import scheduler as collector_scheduler
from app.main import app
from app.miot.demo_provider import (
    DemoTelemetryGenerator,
    get_demo_homes_and_devices,
    get_demo_specs_for_did,
)
from app.miot.models import PropQueryItem


def test_fastapi_routes_and_openapi_schema():
    schema = app.openapi()
    paths = set(schema["paths"].keys())
    expected = {
        "/api/v1/health",
        "/api/v1/auth/status",
        "/api/v1/auth/setup",
        "/api/v1/auth/login",
        "/api/v1/accounts",
        "/api/v1/accounts/oauth/start",
        "/api/v1/accounts/oauth/complete",
        "/api/v1/accounts/qr/start",
        "/api/v1/accounts/password/start",
        "/api/v1/accounts/demo",
        "/api/v1/inventory",
        "/api/v1/devices",
        "/api/v1/devices/billing-selection",
        "/api/v1/groups",
        "/api/v1/metrics/overview-summary",
        "/api/v1/metrics/timeseries",
        "/api/v1/metrics/compare",
        "/api/v1/metrics/energy",
        "/api/v1/metrics/share",
        "/api/v1/metrics/timeline",
        "/api/v1/metrics/heatmap",
        "/api/v1/tariffs",
        "/api/v1/tariffs/calibration",
        "/api/v1/tariffs/calibration/sync-provider",
        "/api/v1/dashboards",
        "/api/v1/exports/meta",
        "/api/v1/exports/estimate",
        "/api/v1/exports/data",
        "/api/v1/exports/tariff-bill",
        "/api/v1/exports/energy-detail",
        "/api/v1/system/status",
        "/api/v1/system/retention",
        "/api/v1/system/collector-config",
        "/api/v1/system/rebuild-energy-rollups",
        "/api/v1/system/preferences",
    }
    missing = expected - paths
    assert not missing, f"Missing expected API paths: {missing}"

    # Verify enable/disable schema fields & include_disabled parameters exist
    inv_params = {p["name"] for p in schema["paths"]["/api/v1/inventory"]["get"].get("parameters", [])}
    dev_params = {p["name"] for p in schema["paths"]["/api/v1/devices"]["get"].get("parameters", [])}
    assert "include_disabled" in inv_params
    assert "include_disabled" in dev_params

    # Verify heatmap, timeline, energy & bill export device/metric filters
    heatmap_params = {p["name"] for p in schema["paths"]["/api/v1/metrics/heatmap"]["get"].get("parameters", [])}
    assert {"device_ids", "metric_ids", "metric_id", "semantic_role", "agg", "dimension"}.issubset(heatmap_params)
    timeline_params = {p["name"] for p in schema["paths"]["/api/v1/metrics/timeline"]["get"].get("parameters", [])}
    assert {"device_ids", "metric_ids", "only_active_or_changed", "power_threshold_w"}.issubset(timeline_params)
    bill_params = {p["name"] for p in schema["paths"]["/api/v1/exports/tariff-bill"]["get"].get("parameters", [])}
    assert "device_ids" in bill_params
    detail_params = {p["name"] for p in schema["paths"]["/api/v1/exports/energy-detail"]["get"].get("parameters", [])}
    assert "device_ids" in detail_params

    schemas = schema["components"]["schemas"]
    assert "enabled" in schemas["ScopeToggleRequest"]["properties"]
    assert "enabled" in schemas["DeviceUpdateRequest"]["properties"]
    assert "enabled" in schemas["BulkDeviceUpdateRequest"]["properties"]


def test_collector_module_imports():
    assert callable(collector_main.main)
    assert collector_scheduler.CollectorScheduler is not None


def test_demo_telemetry_generator_produces_samples():
    homes, devices = get_demo_homes_and_devices()
    assert len(homes) == 2
    assert {h.region for h in homes} == {"cn", "sg"}
    assert len(devices) == 9

    gen = DemoTelemetryGenerator()
    items = []
    mid = 1
    for d in devices:
        for spec in get_demo_specs_for_did(d.did):
            items.append(
                PropQueryItem(
                    metric_id=mid,
                    did=d.did,
                    siid=spec.siid,
                    piid=spec.piid,
                    scale_factor=spec.scale_factor,
                    value_type=spec.value_type,
                )
            )
            mid += 1

    now = datetime.now(timezone.utc)
    results = gen.sample_batch(items, now=now)
    assert len(results) == len(items)
    assert all(r.quality == 0 and r.value_num is not None for r in results)
