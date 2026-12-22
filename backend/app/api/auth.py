from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_admin_auth_setting, require_auth
from app.core.config import get_settings
from app.core.security import (
    create_session_token,
    hash_password,
    login_rate_limiter,
    verify_password,
)
from app.db.models import AppSetting, utcnow
from app.db.session import get_db
from app.services.dashboard_service import ensure_default_resources

router = APIRouter(prefix="/auth", tags=["auth"])


class AuthStatusResponse(BaseModel):
    setup_completed: bool
    authenticated: bool
    demo_mode: bool


class SetupRequest(BaseModel):
    password: str = Field(..., min_length=8, max_length=128)
    confirm_password: str = Field(..., min_length=8, max_length=128)


class LoginRequest(BaseModel):
    password: str = Field(..., min_length=1, max_length=128)


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(..., min_length=1, max_length=128)
    new_password: str = Field(..., min_length=8, max_length=128)


def _set_session_cookie(response: Response, token: str) -> None:
    settings = get_settings()
    response.set_cookie(
        key=settings.cookie_name,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.cookie_secure,
        max_age=settings.jwt_expire_hours * 3600,
        path="/",
    )


def _client_key(request: Request) -> str:
    forwarded = request.headers.get("X-Forwarded-For")
    if forwarded:
        return forwarded.split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@router.get("/status", response_model=AuthStatusResponse)
async def auth_status(request: Request, db: AsyncSession = Depends(get_db)) -> AuthStatusResponse:
    settings = get_settings()
    auth_cfg = await get_admin_auth_setting(db)
    setup_completed = bool(auth_cfg and auth_cfg.get("setup_completed"))
    authenticated = False

    if setup_completed:
        token = request.cookies.get(settings.cookie_name)
        if not token:
            auth_header = request.headers.get("Authorization", "")
            if auth_header.startswith("Bearer "):
                token = auth_header[7:].strip()
        if token:
            from app.core.security import decode_session_token

            payload = decode_session_token(token)
            if payload and int(payload.get("ver", 0)) == int(auth_cfg.get("token_version", 1)):
                authenticated = True

    return AuthStatusResponse(
        setup_completed=setup_completed,
        authenticated=authenticated,
        demo_mode=settings.demo_mode,
    )


@router.post("/setup")
async def initial_setup(
    body: SetupRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    auth_cfg = await get_admin_auth_setting(db)
    if auth_cfg and auth_cfg.get("setup_completed"):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Admin password has already been initialized",
        )

    if body.password != body.confirm_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Passwords do not match",
        )

    setting = await db.get(AppSetting, "admin_auth")
    payload = {
        "password_hash": hash_password(body.password),
        "setup_completed": True,
        "token_version": 1,
        "updated_at": utcnow().isoformat(),
    }
    if setting:
        setting.value_json = payload
    else:
        db.add(AppSetting(key="admin_auth", value_json=payload))

    await ensure_default_resources(db)
    await db.commit()

    token = create_session_token(subject="admin", token_version=1)
    _set_session_cookie(response, token)
    return {"ok": True, "setup_completed": True}


@router.post("/login")
async def login(
    body: LoginRequest,
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
) -> dict[str, object]:
    auth_cfg = await get_admin_auth_setting(db)
    if not auth_cfg or not auth_cfg.get("setup_completed"):
        raise HTTPException(
            status_code=status.HTTP_428_PRECONDITION_REQUIRED,
            detail="Initial setup not completed",
        )

    key = _client_key(request)
    allowed, retry_after = login_rate_limiter.check(key)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed login attempts. Try again in {retry_after}s.",
        )

    if not verify_password(str(auth_cfg.get("password_hash", "")), body.password):
        login_rate_limiter.record_failure(key)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid password",
        )

    login_rate_limiter.reset(key)
    ver = int(auth_cfg.get("token_version", 1))
    token = create_session_token(subject="admin", token_version=ver)
    _set_session_cookie(response, token)
    return {"ok": True}


@router.post("/logout")
async def logout(response: Response) -> dict[str, object]:
    settings = get_settings()
    response.delete_cookie(key=settings.cookie_name, path="/")
    return {"ok": True}


@router.post("/change-password")
async def change_password(
    body: ChangePasswordRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
    _user: dict = Depends(require_auth),
) -> dict[str, object]:
    setting = await db.get(AppSetting, "admin_auth")
    if not setting or not verify_password(
        str(setting.value_json.get("password_hash", "")), body.current_password
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect",
        )

    new_ver = int(setting.value_json.get("token_version", 1)) + 1
    setting.value_json = {
        "password_hash": hash_password(body.new_password),
        "setup_completed": True,
        "token_version": new_ver,
        "updated_at": utcnow().isoformat(),
    }
    await db.commit()

    token = create_session_token(subject="admin", token_version=new_ver)
    _set_session_cookie(response, token)
    return {"ok": True}
