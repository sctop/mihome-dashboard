from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from pathlib import Path
from typing import Any

import httpx

from app.core.config import get_settings
from app.miot.models import MiotPropertySpec

logger = logging.getLogger(__name__)

SPEC_HOSTS = (
    "https://miot-spec.org",
    "https://spec.miot-spec.com",
)

# Numeric-only role classification rules:
# (exact_or_keyword_match_fn_keys, match_mode, semantic_role, default_unit, recommended_poll, interval_override)
_NUMERIC_ROLE_RULES: list[tuple[tuple[str, ...], str, str, str | None, bool, int | None]] = [
    (("electric-power", "power-consumption-rate", "load-power"), "exact", "power", "W", True, None),
    (("power-consumption", "electric-energy", "electricity", "energy-consumption"), "exact", "energy", "kWh", True, 30),
    (("voltage",), "contains", "voltage", "V", True, 15),
    (("electric-current", "current"), "exact", "current", "A", True, 15),
    (("target-temperature",), "exact", "target_temperature", "°C", True, 30),
    (("temperature",), "exact", "temperature", "°C", True, 10),
    (("relative-humidity", "humidity"), "exact", "humidity", "%", True, 10),
    (("pm2.5-density", "pm25"), "contains", "pm25", "µg/m³", True, 10),
    (("co2-density", "co2"), "contains", "co2", "ppm", True, 10),
    (("tvoc-density", "tvoc"), "contains", "tvoc", "mg/m³", True, 15),
    (("battery-level",), "exact", "battery", "%", True, 300),
    (("illumination",), "contains", "illuminance", "lux", True, 15),
]

_STATE_ROLE_RULES: list[tuple[tuple[str, ...], str, bool, int | None]] = [
    (("contact-state",), "contact_state", True, None),
    (("motion-state", "occupancy-status", "human-presence"), "motion_state", True, None),
]

_UNIT_MAP: dict[str, str] = {
    "celsius": "°C",
    "fahrenheit": "°F",
    "percentage": "%",
    "watt": "W",
    "kilowatt-hour": "kWh",
    "kwh": "kWh",
    "volt": "V",
    "ampere": "A",
    "lux": "lux",
    "ppm": "ppm",
    "ppb": "ppb",
    "μg/m3": "µg/m³",
    "ug/m3": "µg/m³",
    "mg/m3": "mg/m³",
    "seconds": "s",
    "minutes": "min",
    "hours": "h",
    "days": "d",
    "none": "",
}

_CN_PROP_NAMES: dict[str, str] = {
    "on": "开关状态",
    "electric-power": "实时功率",
    "power-consumption": "耗电量",
    "voltage": "电压",
    "electric-current": "电流",
    "temperature": "温度",
    "relative-humidity": "相对湿度",
    "pm2.5-density": "PM2.5 浓度",
    "co2-density": "CO2 浓度",
    "tvoc-density": "TVOC",
    "battery-level": "电池电量",
    "contact-state": "门窗开合状态",
    "motion-state": "人体移动状态",
    "illumination": "光照强度",
    "mode": "运行模式",
    "fan-level": "风速档位",
    "target-temperature": "目标温度",
    "brightness": "亮度",
    "color-temperature": "色温",
    "working-time": "运行时长",
    "filter-life-level": "滤芯剩余寿命",
}


def _urn_short_name(urn: str) -> str:
    # urn:miot-spec-v2:property:electric-power:00000066:...
    parts = urn.split(":")
    if len(parts) >= 4:
        return parts[3].lower()
    return urn.lower()


def classify_device_category(model: str, spec_type: str | None, specs: list[MiotPropertySpec]) -> str:
    text = f"{model} {spec_type or ''}".lower()
    roles = {s.semantic_role for s in specs}

    if "power" in roles or any(k in text for k in ("plug", "outlet", "powerstrip", "meter", "socket")):
        return "power"
    if any(k in text for k in ("aircondition", "acpartner", "heater", "dehumidifier", "fan")):
        return "climate"
    if any(r in roles for r in ("temperature", "humidity", "pm25", "co2")) or any(
        k in text for k in ("airpurifier", "thermometer", "hygrometer", "weather", "airmonitor")
    ):
        return "env"
    if any(r in roles for r in ("contact_state", "motion_state")) or "sensor" in text:
        return "sensor"
    if "switch_state" in roles or any(k in text for k in ("switch", "light", "lamp", "bulb")):
        return "switch"
    return "other"


class MiotSpecRegistry:
    """Fetches, caches, and classifies MIoT device specifications."""

    def __init__(self, cache_dir: str | None = None) -> None:
        self.cache_dir = Path(cache_dir or get_settings().spec_cache_dir)
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self._instances_map: dict[str, str] | None = None
        self._lock = asyncio.Lock()

    def _safe_filename(self, key: str) -> Path:
        safe = re.sub(r"[^a-zA-Z0-9._-]+", "_", key)
        return self.cache_dir / f"{safe}.json"

    async def _fetch_json(self, path: str, timeout: float = 15.0) -> dict[str, Any] | None:
        async with httpx.AsyncClient(timeout=timeout, follow_redirects=True) as client:
            for host in SPEC_HOSTS:
                try:
                    resp = await client.get(f"{host}{path}")
                    if resp.status_code == 200:
                        return resp.json()
                except Exception as exc:
                    logger.debug("MIoT spec fetch failed from %s%s: %s", host, path, exc)
        return None

    async def resolve_spec_type(self, model: str) -> str | None:
        """Resolve model (e.g. cuco.plug.v2eur) to its latest MIoT Spec URN."""
        async with self._lock:
            if self._instances_map is None:
                cache_file = self.cache_dir / "_instances_all.json"
                data: dict[str, Any] | None = None
                if cache_file.exists() and (time.time() - cache_file.stat().st_mtime) < 7 * 86400:
                    try:
                        data = json.loads(cache_file.read_text(encoding="utf-8"))
                    except Exception:
                        data = None
                if data is None:
                    data = await self._fetch_json("/miot-spec-v2/instances?status=all", timeout=25.0)
                    if data:
                        try:
                            cache_file.write_text(json.dumps(data), encoding="utf-8")
                        except OSError:
                            pass
                mapping: dict[str, tuple[int, str]] = {}
                if data and isinstance(data.get("instances"), list):
                    for item in data["instances"]:
                        m = item.get("model")
                        urn = item.get("type")
                        ver = int(item.get("version") or 1)
                        status_rank = 2 if item.get("status") == "released" else 1
                        score = status_rank * 1000 + ver
                        if m and urn:
                            prev = mapping.get(m)
                            if prev is None or score > prev[0]:
                                mapping[m] = (score, urn)
                self._instances_map = {k: v[1] for k, v in mapping.items()}
        return self._instances_map.get(model) if self._instances_map else None

    async def get_raw_spec(self, spec_type: str) -> dict[str, Any] | None:
        cache_file = self._safe_filename(spec_type)
        if cache_file.exists() and (time.time() - cache_file.stat().st_mtime) < 14 * 86400:
            try:
                return json.loads(cache_file.read_text(encoding="utf-8"))
            except Exception:
                pass

        data = await self._fetch_json(f"/miot-spec-v2/instance?type={spec_type}")
        if data:
            try:
                cache_file.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            except OSError:
                pass
        return data

    async def get_device_properties(
        self,
        model: str,
        spec_type: str | None = None,
    ) -> tuple[str | None, list[MiotPropertySpec]]:
        resolved_urn = spec_type or await self.resolve_spec_type(model)
        if not resolved_urn:
            return None, self._fallback_specs_for_model(model)

        raw = await self.get_raw_spec(resolved_urn)
        if not raw or not isinstance(raw.get("services"), list):
            return resolved_urn, self._fallback_specs_for_model(model)

        specs = self.parse_spec_json(raw)
        return resolved_urn, specs

    def parse_spec_json(self, raw: dict[str, Any]) -> list[MiotPropertySpec]:
        results: list[MiotPropertySpec] = []
        services = raw.get("services") or []
        for svc in services:
            siid = int(svc.get("iid") or 0)
            svc_urn = str(svc.get("type") or "")
            svc_short = _urn_short_name(svc_urn)
            if siid <= 1 or svc_short == "device-information":
                # Service 1 is static device metadata (manufacturer, serial, firmware)
                continue
            svc_desc = str(svc.get("description") or svc_short)

            for prop in svc.get("properties") or []:
                access = prop.get("access") or []
                if "read" not in access and "notify" not in access:
                    continue

                piid = int(prop.get("iid") or 0)
                if piid <= 0:
                    continue

                prop_urn = str(prop.get("type") or "")
                prop_key = _urn_short_name(prop_urn)
                fmt = str(prop.get("format") or "float").lower()
                raw_unit = str(prop.get("unit") or "").lower()
                unit = _UNIT_MAP.get(raw_unit, raw_unit) or None

                value_list = prop.get("value-list")
                value_map: dict[str, str] | None = None
                if isinstance(value_list, list) and value_list:
                    value_map = {
                        str(entry.get("value")): str(entry.get("description", entry.get("value")))
                        for entry in value_list
                        if "value" in entry
                    }

                if fmt == "bool":
                    value_type = "boolean"
                elif value_map is not None:
                    value_type = "enum"
                elif fmt in ("int8", "int16", "int32", "int64", "uint8", "uint16", "uint32", "uint64", "float"):
                    value_type = "numeric"
                else:
                    value_type = "string"

                semantic_role = "generic"
                recommended_poll = False
                interval_override: int | None = None

                # Special check for primary switch/light power state
                if prop_key == "on" and svc_short in (
                    "switch",
                    "light",
                    "air-conditioner",
                    "air-purifier",
                    "fan",
                    "heater",
                    "humidifier",
                    "dehumidifier",
                    "outlet",
                ):
                    semantic_role = "switch_state"
                    recommended_poll = True
                elif value_type == "numeric":
                    for keywords, match_mode, role, default_unit, rec, rec_int in _NUMERIC_ROLE_RULES:
                        matched = (
                            (prop_key in keywords)
                            if match_mode == "exact"
                            else any(kw in prop_key for kw in keywords)
                        )
                        if matched:
                            semantic_role = role
                            if not unit and default_unit:
                                unit = default_unit
                            recommended_poll = rec
                            interval_override = rec_int
                            break
                else:
                    # Boolean / enum state roles (never assign numeric roles like energy/power to booleans!)
                    for keywords, role, rec, rec_int in _STATE_ROLE_RULES:
                        if any(kw in prop_key for kw in keywords):
                            semantic_role = role
                            recommended_poll = rec
                            interval_override = rec_int
                            break
                    if (
                        semantic_role == "generic"
                        and prop_key == "mode"
                        and value_type == "enum"
                        and svc_short not in ("indicator-light", "charging-protection")
                    ):
                        semantic_role = "mode"
                        recommended_poll = True
                        interval_override = 15

                # Scale factor heuristic: some MIoT energy specs report in 0.01 kWh or Wh
                scale_factor = 1.0
                if semantic_role == "energy" and raw_unit in ("wh", "watt-hour"):
                    scale_factor = 0.001
                    unit = "kWh"

                base_name = _CN_PROP_NAMES.get(prop_key) or str(prop.get("description") or prop_key)
                display_name = (
                    f"{svc_desc} · {base_name}"
                    if svc_short not in ("power-consumption", "environment", "switch", "battery")
                    and base_name == "开关状态"
                    else base_name
                )

                results.append(
                    MiotPropertySpec(
                        siid=siid,
                        piid=piid,
                        prop_key=prop_key,
                        service_name=svc_desc,
                        display_name=display_name,
                        value_type=value_type,
                        semantic_role=semantic_role,
                        unit=unit,
                        scale_factor=scale_factor,
                        value_map=value_map,
                        recommended_poll=recommended_poll,
                        recommended_interval_sec=interval_override,
                    )
                )

        # Ensure at least one property is enabled if none matched smart presets
        if results and not any(p.recommended_poll for p in results):
            for p in results[:3]:
                p.recommended_poll = True

        return results

    def _fallback_specs_for_model(self, model: str) -> list[MiotPropertySpec]:
        m = model.lower()
        if any(k in m for k in ("plug", "outlet", "powerstrip")):
            return [
                MiotPropertySpec(2, 1, "on", "Switch", "开关状态", "boolean", "switch_state", None, 1.0, None, True),
                MiotPropertySpec(3, 1, "power-consumption", "Power", "耗电量", "numeric", "energy", "kWh", 1.0, None, True, 30),
                MiotPropertySpec(3, 2, "electric-power", "Power", "实时功率", "numeric", "power", "W", 1.0, None, True),
            ]
        if any(k in m for k in ("sensor_ht", "thermometer", "weather")):
            return [
                MiotPropertySpec(2, 1, "temperature", "Environment", "温度", "numeric", "temperature", "°C", 1.0, None, True, 10),
                MiotPropertySpec(2, 2, "relative-humidity", "Environment", "相对湿度", "numeric", "humidity", "%", 1.0, None, True, 10),
                MiotPropertySpec(3, 1, "battery-level", "Battery", "电池电量", "numeric", "battery", "%", 1.0, None, True, 300),
            ]
        return [
            MiotPropertySpec(2, 1, "on", "Device", "开关状态", "boolean", "switch_state", None, 1.0, None, True),
        ]


spec_registry = MiotSpecRegistry()
