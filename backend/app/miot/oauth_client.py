from __future__ import annotations

import hashlib
import json
import logging
import secrets
import time
import urllib.parse
import uuid
from datetime import datetime, timedelta, timezone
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

logger = logging.getLogger(__name__)

# Standard Xiaomi Home OAuth2 protocol parameters (compatible with official ha_xiaomi_home flow)
DEFAULT_OAUTH2_CLIENT_ID = "2882303761520251711"
DEFAULT_OAUTH2_REDIRECT_URI = "http://homeassistant.local:8123"
OAUTH2_AUTHORIZE_URL = "https://account.xiaomi.com/oauth2/authorize"
XIAOMI_PROFILE_URL = "https://open.account.xiaomi.com/user/profile"


def oauth_api_host(region: str) -> str:
    """Regional Xiaomi Home OAuth API host: CN uses ha.api.io.mi.com, others use {region}.ha.api.io.mi.com."""
    r = (region or "cn").lower().strip()
    if r == "cn":
        return "https://ha.api.io.mi.com"
    return f"https://{r}.ha.api.io.mi.com"


def mqtt_broker_host(region: str) -> str:
    """Regional Xiaomi Home Cloud MQTT broker host (TLS port 8883)."""
    r = (region or "cn").lower().strip()
    return f"{r}-ha.mqtt.io.mi.com"


# In-memory map of OAuth state -> device_id (so authorize and get_token always share identical device_id)
_OAUTH_STATE_DEVICE_MAP: dict[str, tuple[str, float]] = {}


def generate_oauth_device_id() -> str:
    return f"ha.{uuid.uuid4().hex}"


def resolve_device_id_for_state(state: str | None) -> str | None:
    if not state:
        return None
    now = time.time()
    # Clean stale entries older than 30 minutes
    stale = [k for k, (_, ts) in _OAUTH_STATE_DEVICE_MAP.items() if now - ts > 1800]
    for k in stale:
        _OAUTH_STATE_DEVICE_MAP.pop(k, None)
    entry = _OAUTH_STATE_DEVICE_MAP.get(state)
    return entry[0] if entry else None


def build_oauth_authorize_url(
    state: str | None = None,
    client_id: str = DEFAULT_OAUTH2_CLIENT_ID,
    redirect_uri: str = DEFAULT_OAUTH2_REDIRECT_URI,
    skip_confirm: bool = False,
    device_id: str | None = None,
) -> tuple[str, str, str]:
    """Return (authorize_url, state, device_id) with paired ha.<uuid> device_id."""
    dev_id = device_id or generate_oauth_device_id()
    st = state or hashlib.sha1(f"d={dev_id}".encode("utf-8")).hexdigest()
    _OAUTH_STATE_DEVICE_MAP[st] = (dev_id, time.time())
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "device_id": dev_id,
        "state": st,
        "skip_confirm": "true" if skip_confirm else "false",
    }
    url = f"{OAUTH2_AUTHORIZE_URL}?{urllib.parse.urlencode(params)}"
    return url, st, dev_id


def extract_code_from_callback(callback_input: str) -> tuple[str, str | None]:
    """Accept either a raw authorization code or full pasted callback URL."""
    raw = callback_input.strip()
    if not raw:
        raise ValueError("授权码或回调链接不能为空")

    if "account.xiaomi.com/oauth2/authorize" in raw:
        raise ValueError(
            "你粘贴的是登录前的授权页地址，请先在浏览器完成小米账号登录并点击确认，再复制跳转后的回调地址（含 ?code=...）"
        )

    if raw.startswith("http://") or raw.startswith("https://") or "?" in raw or "&" in raw:
        parsed = urllib.parse.urlparse(raw)
        qs = urllib.parse.parse_qs(parsed.query)
        if not qs and parsed.fragment:
            qs = urllib.parse.parse_qs(parsed.fragment)
        if not qs and "code=" in raw:
            qs = urllib.parse.parse_qs(raw.lstrip("?#"))
        code = (qs.get("code") or [""])[0].strip()
        state = (qs.get("state") or [None])[0]
        if not code:
            err = (qs.get("error_description") or qs.get("error") or [""])[0]
            if err:
                raise ValueError(f"小米 OAuth 授权回调返回错误: {err}")
            raise ValueError("回调链接中未找到 code 参数，请确认复制了完整的跳转 URL")
        return code, state

    return raw, None


def _format_oauth_token_error(data: dict[str, Any]) -> str:
    res = data.get("result") if isinstance(data.get("result"), dict) else {}
    err_code = res.get("error")
    err_desc = res.get("error_description") or data.get("message") or str(data)
    if str(err_code) == "96013" or "invalid authorization code" in str(err_desc).lower():
        return (
            "小米 OAuth 授权码无效或已过期 (error=96013)。"
            "授权码仅单次有效且约 60 秒内过期，请重新点击「打开小米官方 OAuth2 登录授权页」获取新的回调 URL，并确认所选区域与账号所属区一致。"
        )
    if "redirect_uri" in str(err_desc).lower():
        return f"redirect_uri 不匹配 ({err_desc})，请确保与打开授权页时使用的 redirect_uri 完全一致。"
    return f"小米 OAuth 换取 Token 失败 (code={data.get('code')}): {err_desc}"


class XiaomiOAuthClient:
    """Clean-room async client for Xiaomi Home Official OAuth2 Cloud API."""

    def __init__(
        self,
        credentials: dict[str, Any],
        timeout: float = 20.0,
    ) -> None:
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
    def access_token(self) -> str:
        return str(self.credentials.get("access_token") or "")

    @property
    def refresh_token(self) -> str:
        return str(self.credentials.get("refresh_token") or "")

    @property
    def client_id(self) -> str:
        return str(self.credentials.get("client_id") or DEFAULT_OAUTH2_CLIENT_ID)

    @property
    def redirect_uri(self) -> str:
        return str(self.credentials.get("redirect_uri") or DEFAULT_OAUTH2_REDIRECT_URI)

    @property
    def device_id(self) -> str:
        did = self.credentials.get("device_id")
        if not did:
            did = secrets.token_hex(16)
            self.credentials["device_id"] = did
        return str(did)

    def _headers(self) -> dict[str, str]:
        # Xiaomi's ha.api.io.mi.com gateway strictly expects NO space between 'Bearer' and the token.
        return {
            "Content-Type": "application/json",
            "X-Client-BizId": "haapi",
            "X-Client-AppId": self.client_id,
            "Authorization": f"Bearer{self.access_token}",
        }

    @classmethod
    async def exchange_code(
        cls,
        code: str,
        region: str = "cn",
        client_id: str = DEFAULT_OAUTH2_CLIENT_ID,
        redirect_uri: str = DEFAULT_OAUTH2_REDIRECT_URI,
        device_id: str | None = None,
    ) -> dict[str, Any]:
        """Exchange OAuth2 authorization code via GET /app/v2/ha/oauth/get_token?data={...}."""
        data_param: dict[str, Any] = {
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "code": code,
        }
        # Only send device_id when it matches the device_id used in /oauth2/authorize
        if device_id:
            data_param["device_id"] = device_id
        effective_device_id = device_id or generate_oauth_device_id()

        host = oauth_api_host(region)
        url = f"{host}/app/v2/ha/oauth/get_token"
        logger.info(
            "Exchanging Xiaomi OAuth2 code via GET %s (region=%s, paired_device_id=%s)",
            url,
            region,
            bool(device_id),
        )

        async with httpx.AsyncClient(timeout=25.0) as client:
            resp = await client.get(
                url,
                params={"data": json.dumps(data_param, separators=(",", ":"))},
                headers={"content-type": "application/x-www-form-urlencoded"},
            )
            if resp.status_code != 200:
                raise MiApiError(
                    f"小米 OAuth 接口返回 HTTP {resp.status_code} ({host}): {resp.text[:240]}"
                )
            try:
                data = resp.json()
            except Exception as exc:
                raise MiApiError(f"小米 OAuth 返回非 JSON 响应: {resp.text[:200]}") from exc

        if int(data.get("code", 0)) != 0:
            raise MiApiError(_format_oauth_token_error(data))

        res = data.get("result") if isinstance(data.get("result"), dict) else data
        access_token = res.get("access_token")
        if not access_token:
            raise MiApiError(_format_oauth_token_error(data))

        expires_in = int(res.get("expires_in") or 7200)
        return {
            "auth_type": "oauth2",
            "access_token": access_token,
            "refresh_token": res.get("refresh_token", ""),
            "expires_in": expires_in,
            "expires_at": int(time.time()) + expires_in,
            "user_id": str(res.get("user_id") or res.get("uid") or ""),
            "client_id": client_id,
            "redirect_uri": redirect_uri,
            "device_id": effective_device_id,
            "primary_region": region,
        }

    async def refresh_access_token(self, region: str | None = None) -> dict[str, Any]:
        if not self.refresh_token:
            raise MiAuthExpiredError("Missing OAuth refresh_token")
        target_region = region or str(self.credentials.get("primary_region") or "cn")
        host = oauth_api_host(target_region)
        client = await self._http()
        data_param = {
            "client_id": self.client_id,
            "redirect_uri": self.redirect_uri,
            "refresh_token": self.refresh_token,
        }
        resp = await client.get(
            f"{host}/app/v2/ha/oauth/get_token",
            params={"data": json.dumps(data_param, separators=(",", ":"))},
            headers={"content-type": "application/x-www-form-urlencoded"},
        )
        if resp.status_code in (401, 403):
            raise MiAuthExpiredError("OAuth refresh token rejected")
        if resp.status_code != 200:
            raise MiApiError(f"OAuth refresh HTTP {resp.status_code}")
        data = resp.json()
        if int(data.get("code", 0)) != 0:
            raise MiAuthExpiredError(_format_oauth_token_error(data))
        res = data.get("result") if isinstance(data.get("result"), dict) else data
        if not res.get("access_token"):
            raise MiAuthExpiredError(f"OAuth refresh returned no access_token: {data}")
        expires_in = int(res.get("expires_in") or 7200)
        self.credentials["access_token"] = res["access_token"]
        if res.get("refresh_token"):
            self.credentials["refresh_token"] = res["refresh_token"]
        self.credentials["expires_at"] = int(time.time()) + expires_in
        return self.credentials

    def token_needs_refresh(self, margin_sec: int = 600) -> bool:
        exp = int(self.credentials.get("expires_at") or 0)
        return exp > 0 and time.time() >= (exp - margin_sec)

    async def _post(self, region: str, path: str, body: dict[str, Any]) -> Any:
        if self.token_needs_refresh():
            await self.refresh_access_token(region)
        client = await self._http()
        url = f"{oauth_api_host(region)}{path}"
        resp = await client.post(url, json=body, headers=self._headers())
        if resp.status_code == 429:
            raise MiRateLimitError(f"OAuth API HTTP 429 on {region}{path}")
        if resp.status_code in (401, 403):
            logger.warning(
                "OAuth API HTTP %s on %s%s (body=%s); attempting token refresh",
                resp.status_code,
                region,
                path,
                resp.text[:240],
            )
            # Attempt single refresh then retry once
            await self.refresh_access_token(region)
            resp = await client.post(url, json=body, headers=self._headers())
            if resp.status_code in (401, 403):
                logger.warning(
                    "OAuth API still HTTP %s after refresh on %s%s (body=%s)",
                    resp.status_code,
                    region,
                    path,
                    resp.text[:240],
                )
                raise MiAuthExpiredError(
                    f"OAuth unauthorized on {region}{path} (HTTP {resp.status_code}: {resp.text[:180]})"
                )
        if resp.status_code != 200:
            raise MiApiError(f"OAuth API HTTP {resp.status_code}: {resp.text[:240]}")
        data = resp.json()
        code = int(data.get("code", 0))
        if code in (9, 401, 403, -4004, 10001):
            raise MiAuthExpiredError(f"OAuth API auth error code={code}: {data.get('message')}")
        if code in (429, -4007):
            raise MiRateLimitError(f"OAuth API rate limit code={code}")
        if code != 0:
            raise MiApiError(f"OAuth API error code={code}: {data.get('message')}")
        return data.get("result")

    async def get_user_info(self, region: str = "cn") -> dict[str, Any]:
        """Fetch Xiaomi OAuth user profile (userId, miliaoNick) via open.account.xiaomi.com."""
        try:
            client = await self._http()
            resp = await client.get(
                XIAOMI_PROFILE_URL,
                params={"clientId": self.client_id, "token": self.access_token},
            )
            if resp.status_code == 200:
                body = resp.json()
                if isinstance(body.get("data"), dict):
                    return body["data"]
                return body
        except Exception as exc:
            logger.debug("OAuth user profile fetch failed: %s", exc)
        return {}

    async def detect_regions(self) -> list[str]:
        """Probe CN and Global regions to find all regions containing homes or devices."""
        primary = str(self.credentials.get("primary_region") or "cn")
        ordered = [primary] + [r for r in CLOUD_REGIONS if r != primary]
        found: list[str] = []
        for region in ordered:
            try:
                homes = await self.get_homes(region)
                if homes:
                    found.append(region)
            except Exception as exc:
                logger.debug("OAuth region probe %s failed: %s", region, exc)
        if not found:
            found.append(primary)
        return found

    async def get_homes(self, region: str) -> list[MiHomeInfo]:
        res = await self._post(
            region,
            "/app/v2/homeroom/gethome",
            {
                "limit": 150,
                "fetch_share": True,
                "fetch_share_dev": True,
                "plat_form": 0,
                "app_ver": 9,
            },
        )
        res = res or {}
        homes: list[MiHomeInfo] = []
        seen_home_ids: set[str] = set()
        for list_key in ("homelist", "share_home_list"):
            for h in res.get(list_key) or []:
                hid = str(h.get("id") or "")
                if not hid or hid in seen_home_ids:
                    continue
                seen_home_ids.add(hid)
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
                        mi_home_id=hid,
                        region=region,
                        name=str(h.get("name") or f"Home {hid}"),
                        rooms=rooms,
                        unassigned_dids=[str(d) for d in (h.get("dids") or [])],
                    )
                )
        return homes

    async def get_devices(
        self,
        region: str,
        dids: list[str] | None = None,
    ) -> list[MiDeviceInfo]:
        """Fetch paginated device list; supports chunked dids lookup (<=150) or full-page scan."""
        raw_items: list[dict[str, Any]] = []

        if dids:
            unique_dids = list(dict.fromkeys(dids))
            for i in range(0, len(unique_dids), 150):
                chunk = unique_dids[i : i + 150]
                res = await self._post(
                    region,
                    "/app/v2/home/device_list_page",
                    {"dids": chunk, "limit": 150},
                )
                if isinstance(res, dict) and isinstance(res.get("list"), list):
                    raw_items.extend(res["list"])
        else:
            start_did = ""
            for _ in range(20):
                body: dict[str, Any] = {"limit": 150}
                if start_did:
                    body["start_did"] = start_did
                res = await self._post(region, "/app/v2/home/device_list_page", body)
                if not isinstance(res, dict):
                    break
                page = res.get("list") or []
                raw_items.extend(page)
                if not res.get("has_more") or not res.get("next_start_did"):
                    break
                start_did = str(res["next_start_did"])

        devices: list[MiDeviceInfo] = []
        seen: set[str] = set()
        for d in raw_items:
            did = str(d.get("did") or "")
            if not did or did in seen:
                continue
            seen.add(did)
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
        params = [{"did": it.did, "siid": it.siid, "piid": it.piid} for it in items]
        res = await self._post(
            region,
            "/app/v2/miotspec/prop/get",
            {"datasource": 1, "params": params},
        )
        raw_list = (
            res
            if isinstance(res, list)
            else ((res or {}).get("list") or (res or {}).get("result") or [])
        )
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

    def expires_at_datetime(self) -> datetime | None:
        exp = self.credentials.get("expires_at")
        if exp:
            return datetime.fromtimestamp(int(exp), tz=timezone.utc)
        return datetime.now(timezone.utc) + timedelta(hours=2)
