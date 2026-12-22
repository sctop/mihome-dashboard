from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

CLOUD_REGIONS: tuple[str, ...] = ("cn", "sg", "de", "us", "ru", "i2")

REGION_LABELS: dict[str, str] = {
    "cn": "中国大陆 (cn)",
    "sg": "新加坡 / 亚太 (sg)",
    "de": "欧洲 / 德国 (de)",
    "us": "美国 (us)",
    "ru": "俄罗斯 (ru)",
    "i2": "印度 (i2)",
}


class MiAuthExpiredError(Exception):
    """Raised when Xiaomi session / OAuth token is expired or revoked."""


class MiRateLimitError(Exception):
    """Raised when Xiaomi Cloud signals throttling / HTTP 429."""


class MiApiError(Exception):
    """Raised on general Xiaomi API errors."""


@dataclass(slots=True)
class MiRoomInfo:
    mi_room_id: str
    name: str
    dids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MiHomeInfo:
    mi_home_id: str
    region: str
    name: str
    rooms: list[MiRoomInfo] = field(default_factory=list)
    unassigned_dids: list[str] = field(default_factory=list)


@dataclass(slots=True)
class MiDeviceInfo:
    did: str
    region: str
    model: str
    name: str
    spec_type: str | None = None
    local_ip: str | None = None
    mac: str | None = None
    is_online: bool = True
    mi_home_id: str | None = None
    mi_room_id: str | None = None
    extra_meta: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class MiotPropertySpec:
    siid: int
    piid: int
    prop_key: str
    service_name: str
    display_name: str
    value_type: str  # numeric | boolean | enum | string
    semantic_role: str  # power | energy | voltage | current | temperature | humidity | pm25 | co2 | battery | switch_state | contact_state | motion_state | mode | generic
    unit: str | None = None
    scale_factor: float = 1.0
    value_map: dict[str, str] | None = None
    recommended_poll: bool = False
    recommended_interval_sec: int | None = None


@dataclass(slots=True)
class PropQueryItem:
    metric_id: int
    did: str
    siid: int
    piid: int
    scale_factor: float = 1.0
    value_type: str = "numeric"


@dataclass(slots=True)
class PropResult:
    metric_id: int
    did: str
    siid: int
    piid: int
    ts: datetime
    value_num: float | None
    value_text: str | None
    quality: int = 0  # 0=ok, 1=mqtt/cached, 2=offline/error
    code: int = 0
