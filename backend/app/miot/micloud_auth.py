from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import logging
import random
import secrets
import string
import time
import urllib.parse
from dataclasses import dataclass, field
from typing import Any

import httpx
import qrcode

logger = logging.getLogger(__name__)

PASSPORT_UA = (
    "Android-7.1.1-1.0.0-ONEPLUS A3010-136-"
    "APP/com.xiaomi.smarthome APPV/62830"
)


def _strip_mi_prefix(text: str) -> dict[str, Any]:
    cleaned = text.strip()
    if cleaned.startswith("&&&START&&&"):
        cleaned = cleaned[len("&&&START&&&") :]
    return json.loads(cleaned)


def _random_device_id() -> str:
    return "".join(random.choices(string.ascii_letters + string.digits, k=16))


def _make_qr_base64(url: str) -> str:
    qr = qrcode.QRCode(border=2, box_size=6)
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")


@dataclass
class MiLoginSession:
    session_id: str
    mode: str  # qr | password
    status: str = "pending"  # pending | scanned | captcha_required | verify_required | completed | expired | failed
    created_at: float = field(default_factory=time.time)
    expires_at: float = field(default_factory=lambda: time.time() + 300)
    device_id: str = field(default_factory=_random_device_id)
    label: str = ""
    calibration_only: bool = False
    # QR fields
    qr_url: str | None = None
    qr_image_base64: str | None = None
    lp_url: str | None = None
    # Password / Captcha / 2FA fields
    username: str | None = None
    password_md5: str | None = None
    sign: str | None = None
    qs: str | None = None
    callback: str | None = None
    captcha_image_base64: str | None = None
    notification_url: str | None = None
    verify_options: list[dict[str, str]] = field(default_factory=list)
    verify_context: dict[str, Any] = field(default_factory=dict)
    # Cookies preserved across steps
    cookies: dict[str, str] = field(default_factory=dict)
    # Result & persistence concurrency guard
    credentials: dict[str, Any] | None = None
    error: str | None = None
    persisting: bool = False
    persisted_result: dict[str, Any] | None = None
    persist_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    _poll_task: asyncio.Task[None] | None = field(default=None, repr=False)


class MiCloudAuthManager:
    """Manages interactive QR, Password, Captcha, and 2FA (SMS/Email) Mi Cloud login flows."""

    def __init__(self) -> None:
        self._sessions: dict[str, MiLoginSession] = {}

    def _cleanup_expired(self) -> None:
        now = time.time()
        expired = [sid for sid, s in self._sessions.items() if now > s.expires_at + 120]
        for sid in expired:
            sess = self._sessions.pop(sid, None)
            if sess and sess._poll_task and not sess._poll_task.done():
                sess._poll_task.cancel()

    def get_session(self, session_id: str) -> MiLoginSession | None:
        self._cleanup_expired()
        return self._sessions.get(session_id)

    def _base_headers(self, device_id: str) -> dict[str, str]:
        return {
            "User-Agent": PASSPORT_UA,
            "Accept": "application/json, text/plain, */*",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            "Cookie": f"deviceId={device_id}; sdkVersion=accountsdk-18.8.15",
        }

    # ------------------------------------------------------------------
    # 1. QR Code Login Flow
    # ------------------------------------------------------------------
    async def start_qr_login(self, label: str = "", calibration_only: bool = False) -> MiLoginSession:
        self._cleanup_expired()
        sid = secrets.token_urlsafe(18)
        sess = MiLoginSession(
            session_id=sid,
            mode="qr",
            label=label,
            calibration_only=calibration_only,
        )
        self._sessions[sid] = sess

        params = {
            "_dc": str(int(time.time() * 1000)),
            "sid": "xiaomiio",
            "qs": "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
            "callback": "https://sts.api.io.mi.com/sts",
            "_hasLogo": "false",
            "theme": "",
            "bizDeviceType": "",
            "serviceParam": json.dumps(
                {"checkSafePhone": False, "checkSafeAddress": False, "lsrp_score": 0.0}
            ),
            "_qrsize": "240",
        }

        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                "https://account.xiaomi.com/longPolling/loginUrl",
                params=params,
                headers=self._base_headers(sess.device_id),
            )
            data = _strip_mi_prefix(resp.text)

        if data.get("code") != 0 or not data.get("qr"):
            sess.status = "failed"
            sess.error = data.get("desc") or "Failed to obtain Xiaomi QR code"
            return sess

        sess.qr_url = str(data.get("loginUrl") or data.get("qr"))
        sess.lp_url = str(data.get("lp") or "")
        timeout_sec = int(data.get("timeout") or 300)
        sess.expires_at = time.time() + timeout_sec
        sess.qr_image_base64 = _make_qr_base64(sess.qr_url)
        sess.status = "pending"

        # Launch background long-polling listener
        sess._poll_task = asyncio.create_task(self._poll_qr_session(sess))
        return sess

    async def _poll_qr_session(self, sess: MiLoginSession) -> None:
        if not sess.lp_url:
            sess.status = "failed"
            sess.error = "Missing long-polling URL"
            return

        try:
            async with httpx.AsyncClient(timeout=120.0, follow_redirects=False) as client:
                while time.time() < sess.expires_at and sess.status in ("pending", "scanned"):
                    try:
                        resp = await client.get(
                            sess.lp_url,
                            headers=self._base_headers(sess.device_id),
                        )
                    except httpx.ReadTimeout:
                        continue
                    except Exception as exc:
                        logger.debug("QR long-poll transient error: %s", exc)
                        await asyncio.sleep(2.0)
                        continue

                    if resp.status_code != 200:
                        await asyncio.sleep(2.0)
                        continue

                    try:
                        data = _strip_mi_prefix(resp.text)
                    except Exception:
                        await asyncio.sleep(2.0)
                        continue

                    code = int(data.get("code", -1))
                    if code == 0 and data.get("location"):
                        await self._finalize_from_location(
                            sess=sess,
                            location=str(data["location"]),
                            user_id=str(data.get("userId") or ""),
                            c_user_id=str(data.get("cUserId") or ""),
                            ssecurity=str(data.get("ssecurity") or ""),
                            pass_token=str(data.get("passToken") or ""),
                            client=client,
                        )
                        return
                    elif code == 70016:
                        sess.status = "expired"
                        sess.error = "QR code expired"
                        return
                    elif data.get("status") == "scanned":
                        sess.status = "scanned"
                    await asyncio.sleep(1.0)

            if sess.status in ("pending", "scanned"):
                sess.status = "expired"
                sess.error = "QR code timed out"
        except asyncio.CancelledError:
            pass
        except Exception as exc:
            sess.status = "failed"
            sess.error = str(exc)

    # ------------------------------------------------------------------
    # 2. Password + Captcha + 2FA Login Flow
    # ------------------------------------------------------------------
    async def start_password_login(
        self,
        username: str,
        password: str,
        label: str = "",
        calibration_only: bool = False,
    ) -> MiLoginSession:
        self._cleanup_expired()
        sid = secrets.token_urlsafe(18)
        sess = MiLoginSession(
            session_id=sid,
            mode="password",
            label=label,
            calibration_only=calibration_only,
            username=username.strip(),
            password_md5=hashlib.md5(password.encode("utf-8")).hexdigest().upper(),
        )
        self._sessions[sid] = sess

        async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
            # Step 1: Fetch _sign, qs, callback
            r1 = await client.get(
                "https://account.xiaomi.com/pass/serviceLogin",
                params={"sid": "xiaomiio", "_json": "true"},
                headers=self._base_headers(sess.device_id),
            )
            sess.cookies.update(dict(r1.cookies))
            d1 = _strip_mi_prefix(r1.text)
            sess.sign = d1.get("_sign", "")
            sess.qs = d1.get("qs", "%3Fsid%3Dxiaomiio%26_json%3Dtrue")
            sess.callback = d1.get("callback", "https://sts.api.io.mi.com/sts")

            # Step 2: Submit credentials
            await self._submit_auth2(sess, client, capt_code=None)

        return sess

    async def submit_captcha(self, session_id: str, capt_code: str) -> MiLoginSession:
        sess = self.get_session(session_id)
        if not sess:
            raise ValueError("Login session expired or not found")
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
            await self._submit_auth2(sess, client, capt_code=capt_code.strip())
        return sess

    async def _submit_auth2(
        self,
        sess: MiLoginSession,
        client: httpx.AsyncClient,
        capt_code: str | None,
    ) -> None:
        form: dict[str, str] = {
            "qs": sess.qs or "%3Fsid%3Dxiaomiio%26_json%3Dtrue",
            "sid": "xiaomiio",
            "_json": "true",
            "callback": sess.callback or "https://sts.api.io.mi.com/sts",
            "user": sess.username or "",
            "hash": sess.password_md5 or "",
            "_sign": sess.sign or "",
        }
        if capt_code:
            form["captCode"] = capt_code

        r2 = await client.post(
            "https://account.xiaomi.com/pass/serviceLoginAuth2",
            data=form,
            headers=self._base_headers(sess.device_id),
            cookies=sess.cookies,
        )
        sess.cookies.update(dict(r2.cookies))
        d2 = _strip_mi_prefix(r2.text)

        # Case A: Direct login success
        if d2.get("ssecurity") and d2.get("location"):
            await self._finalize_from_location(
                sess=sess,
                location=str(d2["location"]),
                user_id=str(d2.get("userId") or ""),
                c_user_id=str(d2.get("cUserId") or ""),
                ssecurity=str(d2.get("ssecurity") or ""),
                pass_token=str(d2.get("passToken") or ""),
                client=client,
            )
            return

        # Case B: Graphic Captcha required
        if d2.get("captchaUrl"):
            cap_url = str(d2["captchaUrl"])
            if cap_url.startswith("/"):
                cap_url = f"https://account.xiaomi.com{cap_url}"
            r_cap = await client.get(
                cap_url,
                headers=self._base_headers(sess.device_id),
                cookies=sess.cookies,
            )
            sess.cookies.update(dict(r_cap.cookies))
            sess.captcha_image_base64 = "data:image/jpeg;base64," + base64.b64encode(
                r_cap.content
            ).decode("ascii")
            sess.status = "captcha_required"
            sess.error = d2.get("desc") or "请输入图形验证码"
            return

        # Case C: 2FA Verification (SMS / Email) required
        if d2.get("notificationUrl"):
            notif = str(d2["notificationUrl"])
            if notif.startswith("/"):
                notif = f"https://account.xiaomi.com{notif}"
            sess.notification_url = notif
            await self._prepare_2fa_options(sess, client, notif)
            return

        # Otherwise failed
        sess.status = "failed"
        sess.error = d2.get("desc") or f"Login failed (code={d2.get('code')})"

    async def _prepare_2fa_options(
        self,
        sess: MiLoginSession,
        client: httpx.AsyncClient,
        notification_url: str,
    ) -> None:
        parsed = urllib.parse.urlparse(notification_url)
        qs = urllib.parse.parse_qs(parsed.query)
        context = (qs.get("context") or [""])[0]
        sess.verify_context = {"context": context, "notification_url": notification_url}

        r = await client.get(
            notification_url,
            headers=self._base_headers(sess.device_id),
            cookies=sess.cookies,
            follow_redirects=True,
        )
        sess.cookies.update(dict(r.cookies))

        options: list[dict[str, str]] = []
        try:
            list_url = "https://account.xiaomi.com/identity/list"
            r_list = await client.get(
                list_url,
                params={"context": context, "sid": "xiaomiio"},
                headers=self._base_headers(sess.device_id),
                cookies=sess.cookies,
            )
            sess.cookies.update(dict(r_list.cookies))
            info = _strip_mi_prefix(r_list.text)
            if info.get("phone"):
                options.append({"channel": "phone", "address": str(info["phone"])})
            if info.get("email"):
                options.append({"channel": "email", "address": str(info["email"])})
            sess.verify_context["flag"] = info.get("flag", 4)
        except Exception as exc:
            logger.debug("Could not parse identity/list cleanly: %s", exc)

        if not options:
            options = [
                {"channel": "phone", "address": "绑定手机号"},
                {"channel": "email", "address": "绑定邮箱"},
            ]

        sess.verify_options = options
        sess.status = "verify_required"
        sess.error = "账号触发安全验证，请选择短信或邮箱发送验证码"

    async def send_2fa_code(self, session_id: str, channel: str = "phone") -> dict[str, Any]:
        sess = self.get_session(session_id)
        if not sess or sess.status != "verify_required":
            raise ValueError("2FA verification session not active")

        endpoint = (
            "https://account.xiaomi.com/identity/auth/sendEmailTicket"
            if channel == "email"
            else "https://account.xiaomi.com/identity/auth/sendPhoneTicket"
        )
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.post(
                endpoint,
                data={
                    "retry": "0",
                    "icode": "",
                    "_json": "true",
                    "context": sess.verify_context.get("context", ""),
                },
                headers=self._base_headers(sess.device_id),
                cookies=sess.cookies,
            )
            sess.cookies.update(dict(resp.cookies))
            try:
                data = _strip_mi_prefix(resp.text)
            except Exception:
                data = {"code": -1, "desc": resp.text[:160]}
        if int(data.get("code", -1)) != 0:
            raise ValueError(data.get("desc") or f"Failed to send verification code: {data}")
        sess.verify_context["channel"] = channel
        return {"ok": True, "channel": channel}

    async def submit_2fa_code(self, session_id: str, ticket: str, channel: str = "phone") -> MiLoginSession:
        sess = self.get_session(session_id)
        if not sess or sess.status != "verify_required":
            raise ValueError("2FA verification session not active")

        ch = channel or sess.verify_context.get("channel") or "phone"
        endpoint = (
            "https://account.xiaomi.com/identity/auth/verifyEmail"
            if ch == "email"
            else "https://account.xiaomi.com/identity/auth/verifyPhone"
        )
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=False) as client:
            resp = await client.post(
                endpoint,
                data={
                    "_flag": str(sess.verify_context.get("flag", 4)),
                    "ticket": ticket.strip(),
                    "trust": "true",
                    "_json": "true",
                    "context": sess.verify_context.get("context", ""),
                },
                headers=self._base_headers(sess.device_id),
                cookies=sess.cookies,
            )
            sess.cookies.update(dict(resp.cookies))
            data = _strip_mi_prefix(resp.text)
            if int(data.get("code", -1)) != 0:
                sess.error = data.get("desc") or "验证码错误或已过期"
                return sess

            loc = data.get("location")
            if loc:
                r_end = await client.get(
                    str(loc),
                    headers=self._base_headers(sess.device_id),
                    cookies=sess.cookies,
                    follow_redirects=True,
                )
                sess.cookies.update(dict(r_end.cookies))

            # Retry serviceLogin now that session is trusted
            r1 = await client.get(
                "https://account.xiaomi.com/pass/serviceLogin",
                params={"sid": "xiaomiio", "_json": "true"},
                headers=self._base_headers(sess.device_id),
                cookies=sess.cookies,
            )
            sess.cookies.update(dict(r1.cookies))
            d1 = _strip_mi_prefix(r1.text)
            if d1.get("ssecurity") and d1.get("location"):
                await self._finalize_from_location(
                    sess=sess,
                    location=str(d1["location"]),
                    user_id=str(d1.get("userId") or ""),
                    c_user_id=str(d1.get("cUserId") or ""),
                    ssecurity=str(d1.get("ssecurity") or ""),
                    pass_token=str(d1.get("passToken") or ""),
                    client=client,
                )
            else:
                sess.sign = d1.get("_sign", sess.sign or "")
                await self._submit_auth2(sess, client, capt_code=None)
        return sess

    async def _finalize_from_location(
        self,
        sess: MiLoginSession,
        location: str,
        user_id: str,
        c_user_id: str,
        ssecurity: str,
        pass_token: str,
        client: httpx.AsyncClient,
    ) -> None:
        r_sts = await client.get(
            location,
            headers=self._base_headers(sess.device_id),
            cookies=sess.cookies,
            follow_redirects=True,
        )
        all_cookies = {**sess.cookies, **dict(r_sts.cookies)}
        service_token = all_cookies.get("serviceToken")
        if not service_token:
            for c in client.cookies.jar:
                if c.name == "serviceToken":
                    service_token = c.value
                    break
        if not service_token:
            sess.status = "failed"
            sess.error = "Unable to extract serviceToken from Xiaomi STS callback"
            return

        sess.credentials = {
            "auth_type": "micloud",
            "user_id": user_id or all_cookies.get("userId", ""),
            "c_user_id": c_user_id or all_cookies.get("cUserId", ""),
            "ssecurity": ssecurity,
            "service_token": service_token,
            "pass_token": pass_token or all_cookies.get("passToken", ""),
            "device_id": sess.device_id,
        }
        sess.status = "completed"
        sess.error = None


micloud_auth_manager = MiCloudAuthManager()
