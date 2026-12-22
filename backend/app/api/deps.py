from __future__ import annotations

from typing import Any

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_session_token
from app.db.models import AppSetting
from app.db.session import get_db


async def get_admin_auth_setting(db: AsyncSession) -> dict[str, Any] | None:
    row = await db.get(AppSetting, "admin_auth")
    if row is None or not isinstance(row.value_json, dict):
        return None
    return row.value_json


async def require_auth(
    request: Request,
    db: AsyncSession = Depends(get_db),
    session_cookie: str | None = Cookie(default=None, alias="mihome_session"),
) -> dict[str, Any]:
    auth_cfg = await get_admin_auth_setting(db)
    if not auth_cfg or not auth_cfg.get("setup_completed"):
        raise HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail="Initial setup not completed",
        )

    token = session_cookie
    if not token:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            token = auth_header[7:].strip()

    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )

    payload = decode_session_token(token)
    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired session",
        )

    expected_ver = int(auth_cfg.get("token_version", 1))
    if int(payload.get("ver", 0)) != expected_ver:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session revoked",
        )

    return payload


async def verify_ws_token(db: AsyncSession, token: str | None) -> bool:
    if not token:
        return False
    auth_cfg = await get_admin_auth_setting(db)
    if not auth_cfg or not auth_cfg.get("setup_completed"):
        return False
    payload = decode_session_token(token)
    if not payload:
        return False
    expected_ver = int(auth_cfg.get("token_version", 1))
    return int(payload.get("ver", 0)) == expected_ver
