from __future__ import annotations

import base64
import hashlib
import os
import struct
import time
from typing import Any


class RC4:
    """Standard RC4 stream cipher with Xiaomi's 1024-byte initial keystream drop."""

    def __init__(self, key: bytes) -> None:
        self._s = list(range(256))
        j = 0
        key_len = len(key)
        for i in range(256):
            j = (j + self._s[i] + key[i % key_len]) & 0xFF
            self._s[i], self._s[j] = self._s[j], self._s[i]
        self._i = 0
        self._j = 0

    def crypt(self, data: bytes) -> bytes:
        s = self._s
        i = self._i
        j = self._j
        out = bytearray(len(data))
        for idx, b in enumerate(data):
            i = (i + 1) & 0xFF
            j = (j + s[i]) & 0xFF
            s[i], s[j] = s[j], s[i]
            out[idx] = b ^ s[(s[i] + s[j]) & 0xFF]
        self._i = i
        self._j = j
        return bytes(out)

    def drop(self, n: int = 1024) -> RC4:
        self.crypt(bytes(n))
        return self


def generate_nonce(millis: int | None = None) -> str:
    """Generate Xiaomi Cloud 12-byte base64 nonce (8 random bytes + 4-byte minute timestamp)."""
    ts_min = int((millis if millis is not None else int(time.time() * 1000)) / 60000)
    raw = os.urandom(8) + struct.pack(">I", ts_min)
    return base64.b64encode(raw).decode("ascii")


def signed_nonce(ssecurity: str, nonce: str) -> str:
    """Derive base64 SHA-256(b64decode(ssecurity) + b64decode(nonce))."""
    h = hashlib.sha256()
    h.update(base64.b64decode(ssecurity))
    h.update(base64.b64decode(nonce))
    return base64.b64encode(h.digest()).decode("ascii")


def generate_enc_signature(
    url_path: str,
    method: str,
    signed_nonce_str: str,
    params: dict[str, str],
) -> str:
    parts = [method.upper(), url_path]
    for key in sorted(params.keys()):
        parts.append(f"{key}={params[key]}")
    parts.append(signed_nonce_str)
    joined = "&".join(parts)
    digest = hashlib.sha1(joined.encode("utf-8")).digest()
    return base64.b64encode(digest).decode("ascii")


def encrypt_rc4(password_b64: str, payload: str) -> str:
    cipher = RC4(base64.b64decode(password_b64)).drop(1024)
    return base64.b64encode(cipher.crypt(payload.encode("utf-8"))).decode("ascii")


def decrypt_rc4(password_b64: str, payload_b64: str) -> bytes:
    cipher = RC4(base64.b64decode(password_b64)).drop(1024)
    return cipher.crypt(base64.b64decode(payload_b64))


def build_signed_rc4_params(
    url_path: str,
    ssecurity: str,
    data: dict[str, Any],
    method: str = "POST",
) -> tuple[dict[str, str], str]:
    """Build Xiaomi Cloud RC4-encrypted form parameters and return (params, s_nonce)."""
    import json

    nonce = generate_nonce()
    s_nonce = signed_nonce(ssecurity, nonce)
    raw_params: dict[str, str] = {
        "data": json.dumps(data, ensure_ascii=False, separators=(",", ":")),
    }
    raw_params["rc4_hash__"] = generate_enc_signature(url_path, method, s_nonce, raw_params)

    encrypted: dict[str, str] = {}
    for k, v in raw_params.items():
        encrypted[k] = encrypt_rc4(s_nonce, v)

    encrypted["signature"] = generate_enc_signature(url_path, method, s_nonce, encrypted)
    encrypted["ssecurity"] = ssecurity
    encrypted["_nonce"] = nonce
    return encrypted, s_nonce
