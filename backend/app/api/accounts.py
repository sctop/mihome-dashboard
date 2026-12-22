from __future__ import annotations

import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import require_auth
from app.core.security import encrypt_credentials
from app.db.models import MiAccount, MiDevice, MiHome
from app.db.notify import CHANNEL_CONFIG_CHANGED, pg_notify
from app.db.session import get_db
from app.miot.micloud_auth import MiLoginSession, micloud_auth_manager
from app.miot.models import CLOUD_REGIONS, REGION_LABELS
from app.miot.oauth_client import (
    DEFAULT_OAUTH2_CLIENT_ID,
    DEFAULT_OAUTH2_REDIRECT_URI,
    XiaomiOAuthClient,
    build_oauth_authorize_url,
    extract_code_from_callback,
    resolve_device_id_for_state,
)
from app.miot.sync_service import sync_account_inventory

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/accounts", tags=["accounts"], dependencies=[Depends(require_auth)])


class OAuthStartRequest(BaseModel):
    client_id: str = DEFAULT_OAUTH2_CLIENT_ID
    redirect_uri: str = DEFAULT_OAUTH2_REDIRECT_URI


class OAuthCompleteRequest(BaseModel):
    callback_input: str = Field(..., min_length=4)
    label: str = Field(default="小米 OAuth 账号", max_length=120)
    region: str = Field(default="cn")
    client_id: str = DEFAULT_OAUTH2_CLIENT_ID
    redirect_uri: str = DEFAULT_OAUTH2_REDIRECT_URI
    device_id: str | None = None
    mqtt_enabled: bool = True


class QrStartRequest(BaseModel):
    label: str = Field(default="小米扫码账号", max_length=120)
    calibration_only: bool = False


class PasswordStartRequest(BaseModel):
    username: str = Field(..., min_length=2)
    password: str = Field(..., min_length=1)
    label: str = Field(default="小米账号", max_length=120)
    calibration_only: bool = False


class CaptchaSubmitRequest(BaseModel):
    session_id: str
    capt_code: str = Field(..., min_length=1)


class TwoFaSendRequest(BaseModel):
    session_id: str
    channel: str = Field(default="phone")


class TwoFaVerifyRequest(BaseModel):
    session_id: str
    ticket: str = Field(..., min_length=3)
    channel: str = Field(default="phone")


class AccountUpdateRequest(BaseModel):
    label: str | None = None
    enabled: bool | None = None
    calibration_only: bool | None = None
    mqtt_enabled: bool | None = None


async def _persist_micloud_session(db: AsyncSession, sess: MiLoginSession) -> dict[str, Any]:
    if not sess.credentials:
        raise ValueError("Missing credentials in completed login session")

    async with sess.persist_lock:
        if sess.persisted_result is not None:
            return sess.persisted_result

        sess.persisting = True
        try:
            creds = sess.credentials
            uid = str(creds.get("user_id") or "unknown")

            existing = (
                await db.scalars(
                    select(MiAccount)
                    .where(MiAccount.mi_user_id == uid, MiAccount.auth_type == "micloud")
                    .order_by(MiAccount.created_at.asc())
                )
            ).first()

            if existing:
                existing.encrypted_credentials = encrypt_credentials(creds)
                existing.status = "active"
                existing.last_error = None
                existing.enabled = True
                existing.calibration_only = sess.calibration_only
                if sess.label:
                    existing.label = sess.label
                account = existing
            else:
                account = MiAccount(
                    id=uuid.uuid4(),
                    label=sess.label or f"小米账号 ({uid})",
                    auth_type="micloud",
                    mi_user_id=uid,
                    nickname=sess.username or uid,
                    primary_region="cn",
                    detected_regions=["cn"],
                    encrypted_credentials=encrypt_credentials(creds),
                    mqtt_enabled=False,
                    enabled=True,
                    calibration_only=sess.calibration_only,
                    status="active",
                )
                db.add(account)

            # Commit account immediately so concurrent queries/reloads see it cleanly
            await db.commit()
            await db.refresh(account)

            summary: dict[str, Any] = {"calibration_only": account.calibration_only}
            if account.calibration_only:
                # Calibration-only accounts skip duplicate home/device sync and do not trigger collector polling
                await pg_notify(
                    db,
                    CHANNEL_CONFIG_CHANGED,
                    {"event": "account_calibration_only_bound", "account_id": str(account.id)},
                )
                await db.commit()
            else:
                try:
                    summary = await sync_account_inventory(db, account)
                except Exception as exc:
                    logger.warning("MiCloud login succeeded but inventory sync failed: %s", exc)
                    account.status = "error"
                    account.last_error = str(exc)
                    await db.commit()
                    summary = {"sync_error": str(exc)}

            res = {"account_id": str(account.id), "summary": summary}
            sess.credentials["account_id"] = str(account.id)
            sess.persisted_result = res
            return res
        finally:
            sess.persisting = False


@router.get("")
async def list_accounts(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    accounts = (await db.scalars(select(MiAccount).order_by(MiAccount.created_at.asc()))).all()
    items = []
    for a in accounts:
        home_cnt = await db.scalar(select(func.count(MiHome.id)).where(MiHome.account_id == a.id))
        dev_cnt = await db.scalar(select(func.count(MiDevice.id)).where(MiDevice.account_id == a.id))
        items.append(
            {
                "id": str(a.id),
                "label": a.label,
                "auth_type": a.auth_type,
                "mi_user_id": a.mi_user_id,
                "nickname": a.nickname,
                "primary_region": a.primary_region,
                "detected_regions": a.detected_regions or [],
                "mqtt_enabled": a.mqtt_enabled,
                "enabled": a.enabled,
                "calibration_only": a.calibration_only,
                "status": a.status,
                "last_error": a.last_error,
                "last_synced_at": a.last_synced_at.isoformat() if a.last_synced_at else None,
                "oauth_expires_at": a.oauth_expires_at.isoformat() if a.oauth_expires_at else None,
                "home_count": int(home_cnt or 0),
                "device_count": int(dev_cnt or 0),
            }
        )
    return {
        "accounts": items,
        "supported_regions": [{"code": r, "label": REGION_LABELS[r]} for r in CLOUD_REGIONS],
    }


@router.post("/oauth/start")
async def start_oauth(body: OAuthStartRequest) -> dict[str, Any]:
    url, state, device_id = build_oauth_authorize_url(
        client_id=body.client_id,
        redirect_uri=body.redirect_uri,
    )
    return {
        "authorize_url": url,
        "state": state,
        "device_id": device_id,
        "client_id": body.client_id,
        "redirect_uri": body.redirect_uri,
    }


@router.post("/oauth/complete")
async def complete_oauth(body: OAuthCompleteRequest, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    try:
        code, state = extract_code_from_callback(body.callback_input)
        paired_device_id = resolve_device_id_for_state(state) or body.device_id
        creds = await XiaomiOAuthClient.exchange_code(
            code=code,
            region=body.region,
            client_id=body.client_id,
            redirect_uri=body.redirect_uri,
            device_id=paired_device_id,
        )
    except Exception as exc:
        logger.warning("OAuth complete failed (region=%s): %s", body.region, exc)
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    uid = str(creds.get("user_id") or "")
    nickname = uid
    client = XiaomiOAuthClient(creds)
    try:
        user_info = await client.get_user_info(body.region)
        if user_info.get("userId") or user_info.get("userid"):
            uid = str(user_info.get("userId") or user_info.get("userid"))
            creds["user_id"] = uid
        nickname = str(
            user_info.get("miliaoNick")
            or user_info.get("nickname")
            or uid
            or "Xiaomi User"
        )
    finally:
        await client.close()

    if not uid:
        uid = f"oauth_{uuid.uuid4().hex[:8]}"
        creds["user_id"] = uid

    existing = await db.scalar(
        select(MiAccount).where(MiAccount.mi_user_id == uid, MiAccount.auth_type == "oauth2")
    )
    if existing:
        existing.label = body.label or existing.label
        existing.nickname = nickname
        existing.encrypted_credentials = encrypt_credentials(creds)
        existing.mqtt_enabled = body.mqtt_enabled
        existing.status = "active"
        existing.last_error = None
        account = existing
    else:
        account = MiAccount(
            id=uuid.uuid4(),
            label=body.label or f"小米 OAuth ({nickname})",
            auth_type="oauth2",
            mi_user_id=uid,
            nickname=nickname,
            primary_region=body.region,
            detected_regions=[body.region],
            encrypted_credentials=encrypt_credentials(creds),
            mqtt_enabled=body.mqtt_enabled,
            enabled=True,
            status="active",
        )
        db.add(account)
        await db.flush()

    try:
        summary = await sync_account_inventory(db, account)
    except Exception as exc:
        logger.exception("OAuth succeeded but inventory sync failed for uid=%s", uid)
        account.status = "error"
        account.last_error = str(exc)
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"账号授权成功但同步设备失败（账号已保存，可在列表点击重试同步）：{exc}",
        ) from exc
    return {"ok": True, "account_id": str(account.id), "summary": summary}


@router.post("/qr/start")
async def start_qr(body: QrStartRequest) -> dict[str, Any]:
    try:
        sess = await micloud_auth_manager.start_qr_login(
            label=body.label,
            calibration_only=body.calibration_only,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to start Xiaomi QR login: {exc}") from exc

    if sess.status == "failed":
        raise HTTPException(status_code=502, detail=sess.error or "QR generation failed")

    return {
        "session_id": sess.session_id,
        "status": sess.status,
        "qr_image_base64": sess.qr_image_base64,
        "qr_url": sess.qr_url,
        "expires_in": max(0, int(sess.expires_at - sess.created_at)),
    }


@router.get("/qr/{session_id}/status")
async def qr_status(session_id: str, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    sess = micloud_auth_manager.get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="QR session not found or expired")

    result: dict[str, Any] = {
        "session_id": sess.session_id,
        "status": sess.status,
        "error": sess.error,
    }
    if sess.status == "completed" and sess.credentials:
        if sess.persisted_result is not None:
            result["account_id"] = sess.persisted_result["account_id"]
            result["summary"] = sess.persisted_result["summary"]
        elif sess.persisting:
            # Another poll is already persisting/syncing; tell frontend to wait calmly
            result["status"] = "syncing"
        else:
            saved = await _persist_micloud_session(db, sess)
            result["account_id"] = saved["account_id"]
            result["summary"] = saved["summary"]
    return result


@router.post("/password/start")
async def start_password(body: PasswordStartRequest, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    try:
        sess = await micloud_auth_manager.start_password_login(
            username=body.username,
            password=body.password,
            label=body.label,
            calibration_only=body.calibration_only,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Xiaomi password login error: {exc}") from exc

    return await _format_password_session_response(db, sess)


@router.post("/password/captcha")
async def submit_password_captcha(body: CaptchaSubmitRequest, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    try:
        sess = await micloud_auth_manager.submit_captcha(body.session_id, body.capt_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _format_password_session_response(db, sess)


@router.post("/password/2fa/send")
async def send_password_2fa(body: TwoFaSendRequest) -> dict[str, Any]:
    try:
        return await micloud_auth_manager.send_2fa_code(body.session_id, body.channel)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/password/2fa/verify")
async def verify_password_2fa(body: TwoFaVerifyRequest, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    try:
        sess = await micloud_auth_manager.submit_2fa_code(body.session_id, body.ticket, body.channel)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return await _format_password_session_response(db, sess)


async def _format_password_session_response(db: AsyncSession, sess: MiLoginSession) -> dict[str, Any]:
    out: dict[str, Any] = {
        "session_id": sess.session_id,
        "status": sess.status,
        "error": sess.error,
        "captcha_image_base64": sess.captcha_image_base64,
        "verify_options": sess.verify_options,
    }
    if sess.status == "completed" and sess.credentials:
        saved = await _persist_micloud_session(db, sess)
        out["account_id"] = saved["account_id"]
        out["summary"] = saved["summary"]
    return out


@router.post("/demo")
async def add_demo_account(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    existing = await db.scalar(select(MiAccount).where(MiAccount.auth_type == "demo").limit(1))
    if existing:
        summary = await sync_account_inventory(db, existing)
        return {"ok": True, "account_id": str(existing.id), "summary": summary, "already_existed": True}

    acc = MiAccount(
        id=uuid.uuid4(),
        label="演示账号 (CN + SG 模拟)",
        auth_type="demo",
        mi_user_id="demo_888888",
        nickname="MiHome Demo",
        primary_region="cn",
        detected_regions=["cn", "sg"],
        encrypted_credentials=encrypt_credentials({"auth_type": "demo"}),
        mqtt_enabled=False,
        enabled=True,
        status="active",
    )
    db.add(acc)
    await db.flush()
    summary = await sync_account_inventory(db, acc)
    return {"ok": True, "account_id": str(acc.id), "summary": summary}


@router.post("/{account_id}/sync")
async def sync_account(account_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    acc = await db.get(MiAccount, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")
    if not acc.enabled:
        raise HTTPException(status_code=400, detail="账号已禁用，无法同步设备")
    if acc.calibration_only:
        raise HTTPException(status_code=400, detail="该账号处于「仅用于电费校准」模式，不参与设备同步与数据采集")
    try:
        summary = await sync_account_inventory(db, acc)
    except Exception as exc:
        acc.status = "error"
        acc.last_error = str(exc)
        await db.commit()
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    return {"ok": True, "summary": summary}


@router.patch("/{account_id}")
async def update_account(
    account_id: uuid.UUID,
    body: AccountUpdateRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    acc = await db.get(MiAccount, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")
    if body.label is not None:
        acc.label = body.label
    if body.enabled is not None:
        acc.enabled = body.enabled
    if body.calibration_only is not None:
        if body.calibration_only and acc.auth_type != "micloud":
            raise HTTPException(status_code=400, detail="仅传统小米云 (Mi Cloud) 账号支持「仅用于电费校准」模式")
        acc.calibration_only = body.calibration_only
        if body.calibration_only:
            acc.enabled = True
    if body.mqtt_enabled is not None:
        acc.mqtt_enabled = body.mqtt_enabled
    await pg_notify(db, CHANNEL_CONFIG_CHANGED, {"event": "account_updated", "account_id": str(acc.id)})
    await db.commit()
    return {"ok": True}


@router.delete("/{account_id}")
async def delete_account(account_id: uuid.UUID, db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    acc = await db.get(MiAccount, account_id)
    if not acc:
        raise HTTPException(status_code=404, detail="Account not found")
    await db.delete(acc)
    await pg_notify(db, CHANNEL_CONFIG_CHANGED, {"event": "account_deleted", "account_id": str(account_id)})
    await db.commit()
    return {"ok": True}
