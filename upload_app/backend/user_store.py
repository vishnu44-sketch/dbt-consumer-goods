"""App users: Oracle table APP_USERS (real app) or an in-memory dict (tests / no database).

Only the APP_USERS table is created here (if it does not exist yet). It is never dropped, and no
other table is touched. Users are never deleted - an admin deactivates them, so the history stays.

A user is a dict: username, full_name, role, is_active (bool), created_at, created_by, last_login
(ISO text or None) and password_hash (a bcrypt hash - never sent to the browser; see public()).
"""

from __future__ import annotations

import logging
import threading
from datetime import datetime

from .log_store import oracle_connect

log = logging.getLogger("upload_app.user_store")

TABLE = "APP_USERS"

CREATE_SQL = f"""
CREATE TABLE {TABLE} (
    USERNAME      VARCHAR2(50) PRIMARY KEY,
    FULL_NAME     VARCHAR2(100),
    PASSWORD_HASH VARCHAR2(255),
    ROLE          VARCHAR2(20) CHECK (ROLE IN ('admin', 'uploader', 'viewer')),
    IS_ACTIVE     CHAR(1) DEFAULT 'Y' CHECK (IS_ACTIVE IN ('Y', 'N')),
    CREATED_AT    TIMESTAMP DEFAULT SYSTIMESTAMP,
    CREATED_BY    VARCHAR2(50),
    LAST_LOGIN    TIMESTAMP
)"""

PUBLIC_KEYS = ("username", "full_name", "role", "is_active", "created_at", "created_by", "last_login")


class UserExists(Exception):
    pass


def public(user: dict) -> dict:
    """The user without the password hash."""
    return {k: user.get(k) for k in PUBLIC_KEYS}


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


class MemoryUserStore:
    """Same interface as OracleUserStore, kept in a dict. Used by the tests (and UPLOAD_LOG_STORE=memory)."""

    def __init__(self):
        self.users: dict[str, dict] = {}
        self._lock = threading.Lock()

    def init(self) -> None:
        pass

    def get(self, username: str) -> dict | None:
        with self._lock:
            user = self.users.get(username)
            return dict(user) if user else None

    def list(self) -> list[dict]:
        with self._lock:
            return [public(self.users[k]) for k in sorted(self.users)]

    def create(self, *, username, full_name, role, password_hash, created_by) -> dict:
        with self._lock:
            if username in self.users:
                raise UserExists(username)
            self.users[username] = {"username": username, "full_name": full_name, "role": role,
                                    "is_active": True, "created_at": _now_iso(), "created_by": created_by,
                                    "last_login": None, "password_hash": password_hash}
            return public(self.users[username])

    def update(self, username, *, full_name=None, role=None, is_active=None) -> dict | None:
        with self._lock:
            user = self.users.get(username)
            if user is None:
                return None
            for key, value in (("full_name", full_name), ("role", role), ("is_active", is_active)):
                if value is not None:
                    user[key] = value
            return public(user)

    def set_password(self, username, password_hash) -> bool:
        with self._lock:
            if username not in self.users:
                return False
            self.users[username]["password_hash"] = password_hash
            return True

    def touch_login(self, username) -> None:
        with self._lock:
            if username in self.users:
                self.users[username]["last_login"] = _now_iso()

    def count_active_admins(self) -> int:
        with self._lock:
            return sum(1 for u in self.users.values() if u["role"] == "admin" and u["is_active"])


class OracleUserStore:
    """APP_USERS in Oracle. Login comes from the root .env (via environment variables)."""

    CONNECT_TRIES = 3
    RETRY_SECONDS = 3
    _COLUMNS = ("USERNAME, FULL_NAME, ROLE, IS_ACTIVE, CREATED_AT, CREATED_BY, LAST_LOGIN, PASSWORD_HASH, "
                "TO_CHAR(SYSTIMESTAMP, 'TZH:TZM')")

    def __init__(self, env_file=None):
        if env_file is not None:
            from dotenv import load_dotenv
            load_dotenv(env_file)          # does not override variables already set
        self._ready = False
        self._lock = threading.Lock()

    def _connect(self):
        return oracle_connect(self.CONNECT_TRIES, self.RETRY_SECONDS)

    def init(self) -> None:
        """Create APP_USERS if it does not exist yet."""
        with self._lock:
            if self._ready:
                return
            with self._connect() as conn, conn.cursor() as cur:
                cur.execute("SELECT COUNT(*) FROM user_tables WHERE table_name = :t", t=TABLE)
                if cur.fetchone()[0] == 0:
                    try:
                        cur.execute(CREATE_SQL)
                        log.info("Created table %s", TABLE)
                    except Exception as exc:
                        if "ORA-00955" not in str(exc):   # created meanwhile by someone else: fine
                            raise
            self._ready = True

    @staticmethod
    def _row(row) -> dict:
        username, full_name, role, active, created, created_by, last_login, pw_hash, tz = row
        # the TIMESTAMP columns hold the DB server's local time (SYSTIMESTAMP); add its offset
        return {"username": username, "full_name": full_name or "", "role": role,
                "is_active": active == "Y",
                "created_at": created.isoformat(timespec="seconds") + tz if created else None,
                "created_by": created_by,
                "last_login": last_login.isoformat(timespec="seconds") + tz if last_login else None,
                "password_hash": pw_hash}

    def _get(self, cur, username) -> dict | None:
        cur.execute(f"SELECT {self._COLUMNS} FROM {TABLE} WHERE USERNAME = :u", u=username)
        row = cur.fetchone()
        return self._row(row) if row else None

    def get(self, username: str) -> dict | None:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            return self._get(cur, username)

    def list(self) -> list[dict]:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(f"SELECT {self._COLUMNS} FROM {TABLE} ORDER BY USERNAME")
            return [public(self._row(r)) for r in cur.fetchall()]

    def create(self, *, username, full_name, role, password_hash, created_by) -> dict:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            try:
                cur.execute(f"""
                    INSERT INTO {TABLE} (USERNAME, FULL_NAME, PASSWORD_HASH, ROLE, IS_ACTIVE, CREATED_BY)
                    VALUES (:username, :full_name, :password_hash, :role, 'Y', :created_by)""",
                    username=username, full_name=full_name, password_hash=password_hash, role=role,
                    created_by=created_by)
            except Exception as exc:
                if "ORA-00001" in str(exc):          # primary key: the user exists already
                    raise UserExists(username) from None
                raise
            conn.commit()
            return public(self._get(cur, username))

    def update(self, username, *, full_name=None, role=None, is_active=None) -> dict | None:
        self.init()
        sets, binds = [], {"u": username}
        if full_name is not None:
            sets.append("FULL_NAME = :full_name")
            binds["full_name"] = full_name
        if role is not None:
            sets.append("ROLE = :role")
            binds["role"] = role
        if is_active is not None:
            sets.append("IS_ACTIVE = :active")
            binds["active"] = "Y" if is_active else "N"
        with self._connect() as conn, conn.cursor() as cur:
            if sets:
                cur.execute(f"UPDATE {TABLE} SET {', '.join(sets)} WHERE USERNAME = :u", binds)
                conn.commit()
            user = self._get(cur, username)
            return public(user) if user else None

    def set_password(self, username, password_hash) -> bool:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(f"UPDATE {TABLE} SET PASSWORD_HASH = :h WHERE USERNAME = :u", h=password_hash, u=username)
            changed = cur.rowcount
            conn.commit()
            return changed > 0

    def touch_login(self, username) -> None:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(f"UPDATE {TABLE} SET LAST_LOGIN = SYSTIMESTAMP WHERE USERNAME = :u", u=username)
            conn.commit()

    def count_active_admins(self) -> int:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(f"SELECT COUNT(*) FROM {TABLE} WHERE ROLE = 'admin' AND IS_ACTIVE = 'Y'")
            return int(cur.fetchone()[0])
