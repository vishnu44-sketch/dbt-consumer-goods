"""User management for admins: /api/admin/users. There is no delete - deactivate a user instead."""

from __future__ import annotations

import logging
import threading

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .auth import DB_DOWN, User, require_admin, short_error
from .passwords import (hash_password, normalize_username, password_problem, role_problem,
                        username_problem)
from .user_store import UserExists

log = logging.getLogger("upload_app.admin")

router = APIRouter(prefix="/admin", tags=["admin"])

# one change at a time, so two requests cannot both remove "the other" last admin
_change_lock = threading.Lock()


class NewUser(BaseModel):
    username: str = ""
    full_name: str = ""
    role: str = "uploader"
    password: str = ""


class UserChange(BaseModel):
    full_name: str | None = None
    role: str | None = None
    is_active: bool | None = None


class NewPassword(BaseModel):
    password: str = ""


def _store(request: Request):
    return request.app.state.user_store


def _db(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except (HTTPException, UserExists):
        raise
    except Exception as exc:
        log.error("User store error: %s", short_error(exc))
        raise HTTPException(503, DB_DOWN.format(short_error(exc)))


def _full_name(value: str, fallback: str) -> str:
    name = (value or "").strip() or fallback
    if len(name) > 100:
        raise HTTPException(400, "The full name can be at most 100 characters.")
    return name


@router.get("/users")
def list_users(request: Request, admin: User = Depends(require_admin)):
    return _db(_store(request).list)


@router.post("/users", status_code=201)
def create_user(body: NewUser, request: Request, admin: User = Depends(require_admin)):
    username = normalize_username(body.username)
    for problem in (username_problem(username), role_problem(body.role), password_problem(body.password)):
        if problem:
            raise HTTPException(400, problem)
    full_name = _full_name(body.full_name, username)
    try:
        user = _db(_store(request).create, username=username, full_name=full_name, role=body.role,
                   password_hash=hash_password(body.password), created_by=admin.username)
    except UserExists:
        raise HTTPException(409, f"User '{username}' already exists")
    log.info("%s created user %s (%s)", admin.username, username, body.role)
    return user


@router.patch("/users/{username}")
def change_user(username: str, body: UserChange, request: Request, admin: User = Depends(require_admin)):
    store = _store(request)
    username = normalize_username(username)
    if body.role is not None and role_problem(body.role):
        raise HTTPException(400, role_problem(body.role))
    full_name = _full_name(body.full_name, "") if body.full_name is not None else None
    if full_name == "":
        raise HTTPException(400, "The full name cannot be empty.")
    with _change_lock:
        current = _db(store.get, username)
        if current is None:
            raise HTTPException(404, f"User '{username}' not found")
        new_role = body.role if body.role is not None else current["role"]
        new_active = body.is_active if body.is_active is not None else current["is_active"]
        loses_admin = current["role"] == "admin" and current["is_active"] and \
            not (new_role == "admin" and new_active)
        if loses_admin:
            if username == admin.username:
                raise HTTPException(400, "You cannot remove your own admin access")
            if _db(store.count_active_admins) <= 1:
                raise HTTPException(400, "At least one active admin is needed")
        user = _db(store.update, username, full_name=full_name, role=body.role, is_active=body.is_active)
    if user is None:
        raise HTTPException(404, f"User '{username}' not found")
    log.info("%s changed user %s: %s", admin.username, username, body.model_dump(exclude_none=True))
    return user


@router.post("/users/{username}/reset-password", status_code=204)
def reset_password(username: str, body: NewPassword, request: Request, admin: User = Depends(require_admin)):
    username = normalize_username(username)
    problem = password_problem(body.password)
    if problem:
        raise HTTPException(400, problem)
    if not _db(_store(request).set_password, username, hash_password(body.password)):
        raise HTTPException(404, f"User '{username}' not found")
    log.info("%s reset the password of %s", admin.username, username)
    return Response(status_code=204)
