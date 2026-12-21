"""JWT (HS256) & bcrypt authentication utilities and FastAPI Principal dependencies."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import time
from typing import Any

import bcrypt
from fastapi import Depends, HTTPException, Query, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from dockflow_contracts.models import Principal

_BEARER = HTTPBearer(auto_error=False)


def _jwt_secret() -> bytes:
    return os.getenv("JWT_SECRET", "dockflow-dev-secret-change-in-prod").encode("utf-8")


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


def _b64url_decode(segment: str) -> bytes:
    padding = "=" * (-len(segment) % 4)
    return base64.urlsafe_b64decode(segment + padding)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except ValueError:
        return False


def create_access_token(principal: Principal, ttl_seconds: int = 86400) -> str:
    now = int(time.time())
    header = _b64url_encode(json.dumps({"alg": "HS256", "typ": "JWT"}, separators=(",", ":")).encode("utf-8"))
    payload_obj: dict[str, Any] = {
        "sub": principal.user_id,
        "email": principal.email,
        "full_name": principal.full_name,
        "org_id": principal.org_id,
        "org_name": principal.org_name,
        "org_type": principal.org_type,
        "role": principal.role,
        "iat": now,
        "exp": now + ttl_seconds,
    }
    payload = _b64url_encode(json.dumps(payload_obj, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header}.{payload}".encode("ascii")
    sig = _b64url_encode(hmac.new(_jwt_secret(), signing_input, hashlib.sha256).digest())
    return f"{header}.{payload}.{sig}"


def decode_access_token(token: str) -> Principal:
    try:
        header_b64, payload_b64, sig_b64 = token.split(".")
        signing_input = f"{header_b64}.{payload_b64}".encode("ascii")
        expected_sig = _b64url_encode(hmac.new(_jwt_secret(), signing_input, hashlib.sha256).digest())
        if not hmac.compare_digest(sig_b64, expected_sig):
            raise ValueError("Invalid token signature")
        data = json.loads(_b64url_decode(payload_b64))
        if int(data.get("exp", 0)) < int(time.time()):
            raise ValueError("Token expired")
        return Principal(
            user_id=data["sub"],
            email=data["email"],
            full_name=data["full_name"],
            org_id=data["org_id"],
            org_name=data["org_name"],
            org_type=data["org_type"],
            role=data["role"],
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid or expired credentials: {exc}",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc


async def get_current_principal(
    creds: HTTPAuthorizationCredentials | None = Depends(_BEARER),
    token_qs: str | None = Query(default=None, alias="token"),
) -> Principal:
    raw_token = creds.credentials if creds else token_qs
    if not raw_token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_access_token(raw_token)
