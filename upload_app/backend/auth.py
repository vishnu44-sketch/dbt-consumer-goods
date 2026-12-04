"""Login sessions: a JWT (HS256, 8 hours) in an httpOnly cookie, for the users in APP_USERS.

The user is read from the user store again on every request, so a deactivated user or a role
change takes effect right away (the token only says who is logged in).

Roles: admin (everything, incl. managing users), uploader (check + send files), viewer (read-only).
"""

import logging
from datetime import datetime, timedelta, timezone

import jwt
from fastapi import Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .passwords import normalize_username, verify_password

log = logging.getLogger("upload_app.auth")

ALGORITHM = "HS256"
UPLOAD_ROLES = ("admin", "uploader")

WRONG_LOGIN = "Wrong username or password"
DISABLED = "This account is disabled. Ask an administrator."
NOT_ADMIN = "Only administrators can manage users"
DB_DOWN = "Could not reach the database ({}). Please try again in a minute."


def short_error(exc: Exception) -> str:
    return (str(exc).splitlines() or [type(exc).__name__])[0][:200]


class User(BaseModel):
    username: str
    full_name: str = ""
    role: str   # "admin" | "uploader" | "viewer"


class LoginRequest(BaseModel):
    username: str = ""
    password: str = ""


def as_user(row: dict) -> User:
    return User(username=row["username"], full_name=row.get("full_name") or "", role=row["role"])


def load_user(store, username: str) -> dict | None:
    """Read a user from the store; a database problem becomes a 503 with a readable message."""
    try:
        return store.get(normalize_username(username))
    except Exception as exc:
        log.error("Reading the user failed: %s", short_error(exc))
        raise HTTPException(503, DB_DOWN.format(short_error(exc)))


def check_credentials(store, username: str, password: str) -> User:
    """The user for a correct username + password. Raises 401 (same message for a wrong username
    and a wrong password) or 403 for a disabled account."""
    row = load_user(store, username) if normalize_username(username) else None
    if not verify_password(password, row["password_hash"] if row else None):
        raise HTTPException(401, WRONG_LOGIN)
    if not row["is_active"]:
        raise HTTPException(403, DISABLED)
    return as_user(row)


def make_token(settings, user: User) -> str:
    now = datetime.now(timezone.utc)
    payload = {"sub": user.username, "iat": now, "exp": now + timedelta(hours=settings.session_hours)}
    return jwt.encode(payload, settings.jwt_secret, algorithm=ALGORITHM)


def set_session_cookie(response: Response, settings, token: str) -> None:
    response.set_cookie(settings.cookie_name, token, max_age=settings.session_hours * 3600,
                        httponly=True, samesite="lax", secure=False, path="/")


def clear_session_cookie(response: Response, settings) -> None:
    response.delete_cookie(settings.cookie_name, path="/", httponly=True, samesite="lax", secure=False)


def current_user(request: Request) -> User:
    settings = request.app.state.settings
    token = request.cookies.get(settings.cookie_name)
    if not token:
        raise HTTPException(401, "Please log in.")
    try:
        payload = jwt.decode(token, settings.jwt_secret, algorithms=[ALGORITHM])
    except jwt.ExpiredSignatureError:
        raise HTTPException(401, "Your session has expired. Please log in again.")
    except jwt.InvalidTokenError:
        raise HTTPException(401, "Please log in.")
    row = load_user(request.app.state.user_store, str(payload.get("sub", "")))
    if row is None:
        raise HTTPException(401, "Please log in.")
    if not row["is_active"]:
        raise HTTPException(401, DISABLED)
    return as_user(row)


def require_uploader(user: User = Depends(current_user)) -> User:
    if user.role not in UPLOAD_ROLES:
        raise HTTPException(403, "Your account can only view the upload log. Ask an admin for upload rights.")
    return user


def require_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, NOT_ADMIN)
    return user
