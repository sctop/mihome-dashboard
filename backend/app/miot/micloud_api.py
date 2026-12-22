from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any

import httpx

from app.miot.models import (
    CLOUD_REGIONS,
    MiApiError,
    MiAuthExpiredError,
    MiDeviceInfo,
    MiHomeInfo,
    MiRateLimitError,
    MiRoomInfo,
    PropQueryItem,
    PropResult,
)
from app.miot.rc4 import build_signed_rc4_params, decrypt_rc4

logger = logging.getLogger(__name__)


def micloud_api_host(region: str) -> str:
    r = (region or "cn").lower()
    if r == "cn":
        return "https://api.io.mi.com/app"
    return f"https://{r}.api.io.mi.com/app"


class MiCloudClient:
    """Async RC4-signed Xiaomi Mi Cloud client supporting CN and Global servers."""

    def __init__(self, credentials: dict[str, Any], timeout: float = 20.0) -> None:
        self.credentials = dict(credentials)
        self.timeout = timeout
        self._client: httpx.AsyncClient | None = None

    async def _http(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            self._client = httpx.AsyncClient(timeout=self.timeout)
        return self._client

    async def close(self) -> None:
        if self._client and not self._client.is_closed:
            await self._client.aclose()

    @property
    def user_id(self) -> str:
        return str(self.credentials.get("user_id") or "")

    @property
    def ssecurity(self) -> str:
        return str(self.credentials.get("ssecurity") or "")

    @property
    def service_token(self) -> str:
        return str(self.credentials.get("service_token") or "")

    @property
    def device_id(self) -> str:
        return str(self.credentials.get("device_id") or "mihome_dash_01")

    def _headers(self) -> dict[str, str]:
        return {
            "User-Agent": (
                f"Android-7.1.1-1.0.0-ONEPLUS A3010-136-{self.device_id} "
                "APP/com.xiaomi.smarthome APPV/62830"
            ),
            "Accept-Encoding": "identity",
            "x-xiaomi-protocal-flag-cli": "PROTOCAL-HTTP2",
            "MIOT-ENCRYPT-ALGORITHM": "ENCRYPT-RC4",
            "Content-Type": "application/x-www-form-urlencoded",
        }

    def _cookies(self) -> dict[str, str]:
        cookies = {
            "userId": self.user_id,
            "serviceToken": self.service_token,
            "yetAnotherServiceToken": self.service_token,
            "locale": "zh_CN",
            "timezone": "GMT+08:00",
            "is_daylight": "0",
            "dst_offset": "0",
            "channel": "MI_APP_STORE",
        }
        if self.credentials.get("c_user_id"):
            cookies["cUserId"] = str(self.credentials["c_user_id"])
        return cookies

    async def _request(self, region: str, path: str, data: dict[str, Any]) -> Any:
        base = micloud_api_host(region)
        url = f"{base}{path}"
        params, s_nonce = build_signed_rc4_params(path, self.ssecurity, data, method="POST")

        client = await self._http()
        resp = await client.post(
            url,
            data=params,
            headers=self._headers(),
            cookies=self._cookies(),
        )
        if resp.status_code == 429:
            raise MiRateLimitError(f"MiCloud HTTP 429 on {region}{path}")
        if resp.status_code in (401, 403):
            raise MiAuthExpiredError(f"MiCloud session expired (HTTP {resp.status_code})")
        if resp.status_code != 200:
            raise MiApiError(f"MiCloud HTTP {resp.status_code}: {resp.text[:200]}")

        raw_text = resp.text.strip()
        try:
            if raw_text.startswith("{"):
                decoded = json.loads(raw_text)
            else:
                plain = decrypt_rc4(s_nonce, raw_text)
                decoded = json.loads(plain.decode("utf-8"))
        except Exception as exc:
            raise MiApiError(f"Failed to decrypt/parse MiCloud response: {exc}") from exc

        code = int(decoded.get("code", 0))
        if code in (401, 403, -4004):
            raise MiAuthExpiredError(f"MiCloud auth error code={code}")
        if code in (429, -4007):
            raise MiRateLimitError(f"MiCloud rate limited code={code}")
        if code != 0:
            raise MiApiError(f"MiCloud API error code={code}: {decoded.get('message')}")
        return decoded.get("result")

    async def detect_regions(self) -> list[str]:
        """Concurrently probe CN and Global regions to auto-detect where devices live."""
        async def _probe(reg: str) -> str | None:
            try:
                homes = await self.get_homes(reg)
                if homes:
                    return reg
                devs = await self.get_devices(reg)
                if devs:
                    return reg
            except Exception as exc:
                logger.debug("MiCloud region probe %s failed: %s", reg, exc)
            return None

        results = await asyncio.gather(*(_probe(r) for r in CLOUD_REGIONS))
        found = [r for r in results if r]
        return found or ["cn"]

    async def get_homes(self, region: str) -> list[MiHomeInfo]:
        res = await self._request(
            region,
            "/v2/homeroom/gethome",
            {
                "fg": True,
                "fetch_share": True,
                "fetch_share_dev": True,
                "limit": 300,
                "app_ver": 7,
            },
        )
        homes: list[MiHomeInfo] = []
        if not isinstance(res, dict):
            return homes
        for h in res.get("homelist") or []:
            rooms: list[MiRoomInfo] = []
            for rm in h.get("roomlist") or []:
                rooms.append(
                    MiRoomInfo(
                        mi_room_id=str(rm.get("id")),
                        name=str(rm.get("name") or "未命名房间"),
                        dids=[str(d) for d in (rm.get("dids") or [])],
                    )
                )
            homes.append(
                MiHomeInfo(
                    mi_home_id=str(h.get("id")),
                    region=region,
                    name=str(h.get("name") or f"Home {h.get('id')}"),
                    rooms=rooms,
                    unassigned_dids=[str(d) for d in (h.get("dids") or [])],
                )
            )
        return homes

    async def get_devices(self, region: str) -> list[MiDeviceInfo]:
        res = await self._request(
            region,
            "/home/device_list",
            {"getVirtualModel": False, "getHuamiDevices": 0},
        )
        items = (res or {}).get("list") if isinstance(res, dict) else []
        devices: list[MiDeviceInfo] = []
        for d in items or []:
            did = str(d.get("did") or "")
            if not did:
                continue
            devices.append(
                MiDeviceInfo(
                    did=did,
                    region=region,
                    model=str(d.get("model") or "unknown"),
                    name=str(d.get("name") or did),
                    spec_type=d.get("spec_type"),
                    local_ip=d.get("localip"),
                    mac=d.get("mac"),
                    is_online=bool(d.get("isOnline", True)),
                    extra_meta={
                        "pid": d.get("pid"),
                        "ssid": d.get("ssid"),
                        "parent_id": d.get("parent_id"),
                    },
                )
            )
        return devices

    async def get_properties_batch(
        self,
        region: str,
        items: list[PropQueryItem],
    ) -> list[PropResult]:
        if not items:
            return []
        params = [
            {"did": it.did, "siid": it.siid, "piid": it.piid}
            for it in items
        ]
        res = await self._request(region, "/miotspec/prop/get", {"params": params})
        raw_list = res if isinstance(res, list) else ((res or {}).get("list") or [])
        now = datetime.now(timezone.utc)
        lookup = {(it.did, it.siid, it.piid): it for it in items}
        results: list[PropResult] = []
        for entry in raw_list:
            key = (str(entry.get("did")), int(entry.get("siid", 0)), int(entry.get("piid", 0)))
            q = lookup.get(key)
            if not q:
                continue
            code = int(entry.get("code", -1))
            val = entry.get("value")
            val_num: float | None = None
            val_text: str | None = None
            quality = 0 if code == 0 else 2
            if code == 0 and val is not None:
                if isinstance(val, bool):
                    val_num = 1.0 if val else 0.0
                    val_text = "true" if val else "false"
                elif isinstance(val, (int, float)):
                    val_num = float(val) * q.scale_factor
                    val_text = str(val_num)
                else:
                    val_text = str(val)
                    try:
                        val_num = float(val) * q.scale_factor
                    except (ValueError, TypeError):
                        pass
            results.append(
                PropResult(
                    metric_id=q.metric_id,
                    did=q.did,
                    siid=q.siid,
                    piid=q.piid,
                    ts=now,
                    value_num=val_num,
                    value_text=val_text,
                    quality=quality,
                    code=code,
                )
            )
        return results

    async def get_device_statistics(
        self,
        region: str,
        did: str,
        data_type: str,
        key: str,
        time_start: int,
        time_end: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Query Xiaomi Cloud SDS aggregated history via POST /v2/user/statistics.

        data_type: 'stat_hour_v3' | 'stat_day_v3' | 'stat_week_v3' | 'stat_month_v3'
        key: e.g. '11.1', '3.1', 'powerCost'
        """
        payload = {
            "did": str(did),
            "key": str(key),
            "data_type": str(data_type),
            "time_start": int(time_start),
            "time_end": int(time_end),
            "limit": int(limit),
            "accessKey": "IOS00026747c5acafc2",
        }
        res = await self._request(region, "/v2/user/statistics", payload)
        if isinstance(res, list):
            return res
        if isinstance(res, dict) and isinstance(res.get("list"), list):
            return res["list"]
        return []

    async def get_user_device_data(
        self,
        region: str,
        did: str,
        data_type: str,
        key: str,
        time_start: int,
        time_end: int,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """Legacy Xiaomi Cloud device history fallback via POST /user/get_user_device_data."""
        payload = {
            "did": str(did),
            "type": str(data_type),
            "key": str(key),
            "time_start": int(time_start),
            "time_end": int(time_end),
            "limit": int(limit),
        }
        res = await self._request(region, "/user/get_user_device_data", payload)
        if isinstance(res, list):
            return res
        if isinstance(res, dict) and isinstance(res.get("list"), list):
            return res["list"]
        return []
