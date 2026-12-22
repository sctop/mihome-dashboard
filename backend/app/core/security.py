from __future__ import annotations

import base64
import hashlib
import json
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone
from typing import Any

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError
from cryptography.fernet import Fernet, InvalidToken

from app.core.config import get_settings

_ph = PasswordHasher(time_cost=2, memory_cost=65536, parallelism=2)


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except VerifyMismatchError:
        return False
    except Exception:
        return False


def _derive_fernet_key(secret: str) -> bytes:
    digest = hashlib.sha256(secret.encode("utf-8")).digest()
    return base64.urlsafe_b64encode(digest)


def get_fernet() -> Fernet:
    secret = get_settings().resolve_secret_key()
    return Fernet(_derive_fernet_key(secret))


def encrypt_credentials(payload: dict[str, Any]) -> bytes:
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return get_fernet().encrypt(raw)


def decrypt_credentials(blob: bytes) -> dict[str, Any]:
    try:
        raw = get_fernet().decrypt(blob)
        return json.loads(raw.decode("utf-8"))
    except (InvalidToken, ValueError, TypeError) as exc:
        raise ValueError("Failed to decrypt stored Xiaomi credentials (check APP_SECRET_KEY)") from exc


def create_session_token(subject: str = "admin", token_version: int = 1) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": subject,
        "ver": token_version,
        "iat": int(now.timestamp()),
        "exp": int((now + timedelta(hours=settings.jwt_expire_hours)).timestamp()),
    }
    return jwt.encode(payload, settings.resolve_secret_key(), algorithm="HS256")


def decode_session_token(token: str) -> dict[str, Any] | None:
    settings = get_settings()
    try:
        return jwt.decode(token, settings.resolve_secret_key(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None


class LoginRateLimiter:
    """In-memory sliding-window brute-force limiter per client IP."""

    def __init__(self, max_attempts: int = 8, window_sec: int = 300, lock_sec: int = 300) -> None:
        self.max_attempts = max_attempts
        self.window_sec = window_sec
        self.lock_sec = lock_sec
        self._attempts: dict[str, list[float]] = defaultdict(list)
        self._locked_until: dict[str, float] = {}

    def check(self, key: str) -> tuple[bool, int]:
        now = time.monotonic()
        until = self._locked_until.get(key, 0.0)
        if until > now:
            return False, int(until - now) + 1
        return True, 0

    def record_failure(self, key: str) -> None:
        now = time.monotonic()
        recent = [t for t in self._attempts[key] if now - t <= self.window_sec]
        recent.append(now)
        self._attempts[key] = recent
        if len(recent) >= self.max_attempts:
            self._locked_until[key] = now + self.lock_sec
            self._attempts[key] = []

    def reset(self, key: str) -> None:
        self._attempts.pop(key, None)
        self._locked_until.pop(key, None)


login_rate_limiter = LoginRateLimiter()
