from __future__ import annotations

import math
import random
from datetime import datetime, timezone

from app.miot.models import (
    MiDeviceInfo,
    MiHomeInfo,
    MiRoomInfo,
    MiotPropertySpec,
    PropQueryItem,
    PropResult,
)


def get_demo_homes_and_devices() -> tuple[list[MiHomeInfo], list[MiDeviceInfo]]:
    homes = [
        MiHomeInfo(
            mi_home_id="demo_home_cn",
            region="cn",
            name="旗舰示范家庭 (中国区)",
            rooms=[
                MiRoomInfo("room_study", "书房与机柜", ["demo_plug_rack", "demo_air_purifier"]),
                MiRoomInfo("room_living", "客厅", ["demo_ac_living", "demo_env_living", "demo_door_entry"]),
                MiRoomInfo("room_bedroom", "主卧", ["demo_plug_dehum", "demo_env_bed", "demo_motion_bed"]),
            ],
        ),
        MiHomeInfo(
            mi_home_id="demo_home_sg",
            region="sg",
            name="海外工作室 (国际区 SG)",
            rooms=[
                MiRoomInfo("room_studio", "Studio Desk", ["demo_plug_studio"]),
            ],
        ),
    ]

    devices = [
        MiDeviceInfo("demo_plug_rack", "cn", "cuco.plug.v3", "书房机柜智能插座", None, "192.168.1.51", "AA:BB:CC:00:01:01", True, "demo_home_cn", "room_study"),
        MiDeviceInfo("demo_air_purifier", "cn", "zhimi.airp.mb4a", "米家空气净化器 4 Pro", None, "192.168.1.52", "AA:BB:CC:00:01:02", True, "demo_home_cn", "room_study"),
        MiDeviceInfo("demo_ac_living", "cn", "lumi.acpartner.mcn04", "客厅空调伴侣 Pro", None, "192.168.1.53", "AA:BB:CC:00:01:03", True, "demo_home_cn", "room_living"),
        MiDeviceInfo("demo_env_living", "cn", "miaomiaoce.sensor_ht.t2", "客厅温湿度计 2", None, None, "AA:BB:CC:00:01:04", True, "demo_home_cn", "room_living"),
        MiDeviceInfo("demo_door_entry", "cn", "lumi.sensor_magnet.aq2", "入户门窗传感器", None, None, "AA:BB:CC:00:01:05", True, "demo_home_cn", "room_living"),
        MiDeviceInfo("demo_plug_dehum", "cn", "zimi.powerstrip.v2", "卧室除湿机排插", None, "192.168.1.56", "AA:BB:CC:00:01:06", True, "demo_home_cn", "room_bedroom"),
        MiDeviceInfo("demo_env_bed", "cn", "qingping.sensor_ht.cgdk2", "主卧青萍空气检测仪", None, "192.168.1.57", "AA:BB:CC:00:01:07", True, "demo_home_cn", "room_bedroom"),
        MiDeviceInfo("demo_motion_bed", "cn", "lumi.motion.agl02", "主卧人体存在传感器", None, None, "AA:BB:CC:00:01:08", True, "demo_home_cn", "room_bedroom"),
        MiDeviceInfo("demo_plug_studio", "sg", "cuco.plug.v2eur", "Studio Server Plug", None, "10.0.1.20", "AA:BB:CC:00:02:01", True, "demo_home_sg", "room_studio"),
    ]
    return homes, devices


def get_demo_specs_for_did(did: str) -> list[MiotPropertySpec]:
    if "plug" in did:
        return [
            MiotPropertySpec(2, 1, "on", "Switch", "开关状态", "boolean", "switch_state", None, 1.0, None, True),
            MiotPropertySpec(3, 1, "electric-power", "Power", "实时功率", "numeric", "power", "W", 1.0, None, True),
            MiotPropertySpec(3, 2, "power-consumption", "Power", "累计耗电量", "numeric", "energy", "kWh", 1.0, None, True, 15),
            MiotPropertySpec(3, 3, "voltage", "Power", "电压", "numeric", "voltage", "V", 1.0, None, True, 15),
            MiotPropertySpec(3, 4, "electric-current", "Power", "电流", "numeric", "current", "A", 1.0, None, False, 15),
        ]
    if "ac_" in did:
        return [
            MiotPropertySpec(2, 1, "on", "Air Conditioner", "开关状态", "boolean", "switch_state", None, 1.0, None, True),
            MiotPropertySpec(2, 2, "mode", "Air Conditioner", "运行模式", "enum", "mode", None, 1.0, {"0": "制冷", "1": "制热", "2": "除湿", "3": "送风"}, True, 15),
            MiotPropertySpec(3, 1, "electric-power", "Power", "实时功率", "numeric", "power", "W", 1.0, None, True),
            MiotPropertySpec(3, 2, "power-consumption", "Power", "累计耗电量", "numeric", "energy", "kWh", 1.0, None, True, 15),
        ]
    if "air_purifier" in did:
        return [
            MiotPropertySpec(2, 1, "on", "Air Purifier", "开关状态", "boolean", "switch_state", None, 1.0, None, True),
            MiotPropertySpec(3, 1, "pm2.5-density", "Environment", "PM2.5 浓度", "numeric", "pm25", "µg/m³", 1.0, None, True),
            MiotPropertySpec(3, 2, "temperature", "Environment", "温度", "numeric", "temperature", "°C", 1.0, None, True, 10),
            MiotPropertySpec(3, 3, "relative-humidity", "Environment", "相对湿度", "numeric", "humidity", "%", 1.0, None, True, 10),
            MiotPropertySpec(4, 1, "electric-power", "Power", "实时功率", "numeric", "power", "W", 1.0, None, True),
        ]
    if "env_" in did:
        specs = [
            MiotPropertySpec(2, 1, "temperature", "Environment", "温度", "numeric", "temperature", "°C", 1.0, None, True, 10),
            MiotPropertySpec(2, 2, "relative-humidity", "Environment", "相对湿度", "numeric", "humidity", "%", 1.0, None, True, 10),
            MiotPropertySpec(3, 1, "battery-level", "Battery", "电池电量", "numeric", "battery", "%", 1.0, None, True, 300),
        ]
        if "bed" in did:
            specs.insert(2, MiotPropertySpec(2, 3, "co2-density", "Environment", "CO2 浓度", "numeric", "co2", "ppm", 1.0, None, True, 10))
        return specs
    if "door" in did:
        return [
            MiotPropertySpec(2, 1, "contact-state", "Door Sensor", "门窗开合状态", "boolean", "contact_state", None, 1.0, None, True),
            MiotPropertySpec(3, 1, "battery-level", "Battery", "电池电量", "numeric", "battery", "%", 1.0, None, True, 300),
        ]
    return [
        MiotPropertySpec(2, 1, "motion-state", "Motion Sensor", "人体移动状态", "boolean", "motion_state", None, 1.0, None, True),
        MiotPropertySpec(2, 2, "illumination", "Motion Sensor", "光照强度", "numeric", "illuminance", "lux", 1.0, None, True, 15),
    ]


class DemoTelemetryGenerator:
    """Deterministic + smoothly noisy simulator for realistic 5s telemetry."""

    def __init__(self) -> None:
        self._energy_accum: dict[str, float] = {
            "demo_plug_rack": 142.3,
            "demo_ac_living": 286.7,
            "demo_plug_dehum": 64.2,
            "demo_plug_studio": 95.8,
        }
        self._last_ts: dict[str, float] = {}

    def sample_batch(self, items: list[PropQueryItem], now: datetime | None = None) -> list[PropResult]:
        ts = now or datetime.now(timezone.utc)
        t = ts.timestamp()
        hour = (ts.hour + ts.minute / 60.0 + ts.second / 3600.0)
        # Diurnal factor peaks around 14:00 and 20:30
        diurnal = 0.55 + 0.35 * math.sin((hour - 8) * math.pi / 12) + 0.15 * math.cos((hour - 20) * math.pi / 6)

        results: list[PropResult] = []
        for it in items:
            v_num, v_txt = self._compute_value(it.did, it.siid, it.piid, t, diurnal)
            results.append(
                PropResult(
                    metric_id=it.metric_id,
                    did=it.did,
                    siid=it.siid,
                    piid=it.piid,
                    ts=ts,
                    value_num=v_num,
                    value_text=v_txt,
                    quality=0,
                    code=0,
                )
            )
        return results

    def _compute_value(
        self, did: str, siid: int, piid: int, t: float, diurnal: float
    ) -> tuple[float | None, str | None]:
        rng = random.Random(int(t // 5) ^ hash((did, siid, piid)))

        # Power plugs & AC companion
        if did == "demo_plug_rack":
            power = 185.0 + 42.0 * math.sin(t / 120.0) + 18.0 * math.sin(t / 17.0) + rng.uniform(-6, 6)
            if (siid, piid) == (2, 1):
                return 1.0, "true"
            if (siid, piid) == (3, 1):
                p = round(max(120.0, power), 2)
                return p, str(p)
            if (siid, piid) == (3, 2):
                val = self._step_energy(did, power, t)
                return val, str(val)
            if (siid, piid) == (3, 3):
                v = round(221.5 + 1.8 * math.sin(t / 300.0) + rng.uniform(-0.4, 0.4), 2)
                return v, str(v)
            if (siid, piid) == (3, 4):
                a = round(power / 221.5, 3)
                return a, str(a)

        if did == "demo_ac_living":
            # AC cycles on/off smoothly over ~18 min cycles during active hours
            cycle_on = math.sin(t / 540.0) > -0.25
            power = (680.0 * diurnal + 160.0 * math.sin(t / 95.0) + rng.uniform(-25, 25)) if cycle_on else rng.uniform(2.5, 4.2)
            if (siid, piid) == (2, 1):
                return (1.0, "true") if cycle_on else (0.0, "false")
            if (siid, piid) == (2, 2):
                mode = 1 if diurnal < 0.5 else 0
                return float(mode), str(mode)
            if (siid, piid) == (3, 1):
                p = round(max(2.0, power), 2)
                return p, str(p)
            if (siid, piid) == (3, 2):
                val = self._step_energy(did, power, t)
                return val, str(val)

        if did == "demo_plug_dehum":
            on_flag = math.sin(t / 420.0 + 1.2) > 0.1
            power = (210.0 + 15.0 * math.sin(t / 60.0) + rng.uniform(-5, 5)) if on_flag else 1.4
            if (siid, piid) == (2, 1):
                return (1.0, "true") if on_flag else (0.0, "false")
            if (siid, piid) == (3, 1):
                p = round(power, 2)
                return p, str(p)
            if (siid, piid) == (3, 2):
                val = self._step_energy(did, power, t)
                return val, str(val)
            if (siid, piid) == (3, 3):
                v = round(222.0 + rng.uniform(-0.8, 0.8), 2)
                return v, str(v)

        if did == "demo_plug_studio":
            power = 115.0 + 55.0 * diurnal + rng.uniform(-8, 8)
            if (siid, piid) == (2, 1):
                return 1.0, "true"
            if (siid, piid) == (3, 1):
                p = round(max(45.0, power), 2)
                return p, str(p)
            if (siid, piid) == (3, 2):
                val = self._step_energy(did, power, t)
                return val, str(val)
            if (siid, piid) == (3, 3):
                v = round(230.2 + rng.uniform(-0.7, 0.7), 2)
                return v, str(v)

        if did == "demo_air_purifier":
            if (siid, piid) == (2, 1):
                return 1.0, "true"
            if (siid, piid) == (3, 1):
                pm = round(max(4.0, 18.0 + 12.0 * math.sin(t / 600.0) + rng.uniform(-2.0, 2.0)), 1)
                return pm, str(pm)
            if (siid, piid) == (3, 2):
                tmp = round(23.8 + 1.2 * diurnal + rng.uniform(-0.1, 0.1), 2)
                return tmp, str(tmp)
            if (siid, piid) == (3, 3):
                hum = round(48.0 - 4.0 * math.sin(t / 700.0) + rng.uniform(-0.5, 0.5), 1)
                return hum, str(hum)
            if (siid, piid) == (4, 1):
                p = round(24.5 + 8.0 * abs(math.sin(t / 600.0)), 1)
                return p, str(p)

        if did == "demo_env_living":
            if (siid, piid) == (2, 1):
                tmp = round(24.2 + 1.5 * diurnal + rng.uniform(-0.08, 0.08), 2)
                return tmp, str(tmp)
            if (siid, piid) == (2, 2):
                hum = round(51.5 + 5.0 * math.cos(t / 900.0) + rng.uniform(-0.3, 0.3), 1)
                return hum, str(hum)
            return 88.0, "88"

        if did == "demo_env_bed":
            if (siid, piid) == (2, 1):
                tmp = round(22.6 + 1.1 * diurnal + rng.uniform(-0.08, 0.08), 2)
                return tmp, str(tmp)
            if (siid, piid) == (2, 2):
                hum = round(54.0 + 4.5 * math.sin(t / 800.0) + rng.uniform(-0.3, 0.3), 1)
                return hum, str(hum)
            if (siid, piid) == (2, 3):
                co2 = round(620.0 + 240.0 * abs(math.sin(t / 1200.0)) + rng.uniform(-12, 12), 0)
                return co2, str(co2)
            return 94.0, "94"

        if did == "demo_door_entry":
            if (siid, piid) == (2, 1):
                # Open briefly every ~15 minutes
                opened = (int(t) % 900) < 35
                return (1.0, "true") if opened else (0.0, "false")
            return 91.0, "91"

        if did == "demo_motion_bed":
            if (siid, piid) == (2, 1):
                present = math.sin(t / 210.0) > -0.1
                return (1.0, "true") if present else (0.0, "false")
            lux = round(max(5.0, 260.0 * diurnal + rng.uniform(-15, 15)), 1)
            return lux, str(lux)

        return 0.0, "0"

    def _step_energy(self, did: str, power_w: float, t: float) -> float:
        last = self._last_ts.get(did)
        if last is None:
            self._last_ts[did] = t
            return round(self._energy_accum.get(did, 10.0), 4)
        dt = max(0.0, min(t - last, 3600.0))
        self._last_ts[did] = t
        inc_kwh = (max(0.0, power_w) * dt) / 3_600_000.0
        self._energy_accum[did] = self._energy_accum.get(did, 10.0) + inc_kwh
        return round(self._energy_accum[did], 4)


demo_generator = DemoTelemetryGenerator()
