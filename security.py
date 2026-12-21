"""Password hashing (bcrypt) and JWT helpers.

The database API issues tokens; the model API only verifies them (same
JWT_SECRET) to protect POST /models/train, without touching the database.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import bcrypt
import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

import settings
from hub_auth_client import HubAuthError, HubVerifier

_bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), hashed.encode("ascii"))
    except ValueError:
        return False


def create_token(user_id: int, username: str) -> tuple[str, int]:
    """Return (token, lifetime in seconds)."""
    lifetime = settings.JWT_EXPIRE_MINUTES * 60
    now = datetime.now(UTC)
    payload = {
        "sub": str(user_id),
        "username": username,
        "iat": now,
        "exp": now + timedelta(seconds=lifetime),
    }
    return jwt.encode(payload, settings.jwt_secret(), algorithm=settings.JWT_ALGORITHM), lifetime


# --- Dang nhap chung (Hub Auth): token RS256 do dich vu xac thuc trung tam ky, xac minh bang JWKS ---
_hub = HubVerifier()
# db_api dat ham nay de doi (claims) -> id tai khoan cuc bo; API mo hinh khong cham CSDL nen id = 0.
hub_user_resolver = None


def _decode_hub_token(token: str) -> dict:
    try:
        claims = _hub.verify(token)
    except HubAuthError as exc:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, str(exc)) from None
    sub = str(claims["sub"])
    # Ten cuc bo luon la hub-<id>, KHONG dung ten do nguoi dung chon, de khong ai mao danh "admin".
    # `role` nam trong token da ky boi Hub Auth nen tin duoc (khac voi `username` do nguoi dung chon).
    return {"id": hub_user_resolver(claims) if hub_user_resolver else 0, "username": f"hub-{sub}",
            "role": "admin" if claims.get("role") == "admin" else "user"}


def admin_usernames() -> set[str]:
    """Tai khoan cuc bo duoc coi la quan tri (cung danh sach voi trang SQL: SQL_VIEWER_USERS, mac dinh `admin`)."""
    return {u.lower() for u in settings.csv_list("SQL_VIEWER_USERS", "admin")}


def decode_token(token: str) -> dict:
    try:
        alg = jwt.get_unverified_header(token).get("alg")
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token không hợp lệ") from None
    if alg == "RS256":
        return _decode_hub_token(token)
    try:
        payload = jwt.decode(token, settings.jwt_secret(), algorithms=[settings.JWT_ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Phiên đăng nhập đã hết hạn, hãy đăng nhập lại") from None
    except jwt.InvalidTokenError:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Token không hợp lệ") from None
    username = payload.get("username", "")
    return {"id": int(payload["sub"]), "username": username,
            "role": "admin" if username.lower() in admin_usernames() else "user"}


def current_user(credentials: HTTPAuthorizationCredentials | None = Depends(_bearer)) -> dict:
    """FastAPI dependency: the user carried by the `Authorization: Bearer` header."""
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status.HTTP_401_UNAUTHORIZED,
            "Cần đăng nhập",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return decode_token(credentials.credentials)


def require_admin(user: dict = Depends(current_user)) -> dict:
    """Dependency cho thao tac nang/ghi de mo hinh (train, reload): chi quan tri.

    Quan tri = tai khoan cuc bo trong SQL_VIEWER_USERS, hoac tai khoan Hub co claim role=admin do Hub Auth ky.
    """
    if user.get("role") != "admin":
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Chỉ quản trị viên được phép thực hiện thao tác này")
    return user
