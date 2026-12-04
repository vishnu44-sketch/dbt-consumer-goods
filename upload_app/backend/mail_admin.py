"""Mail notifications for admins: /api/admin/mail/... (recipients, mail server, test mail).

The pipeline sends its mails with scripts\\mailer.py; this file is only a small wrapper around it
for the web app. Tables MAIL_RECIPIENTS and MAIL_SETTINGS are created by mailer.ensure_tables().

The SMTP login (SMTP_USER, SMTP_PASSWORD, optional MAIL_FROM) lives ONLY in the root .env file:
it is never stored in the database and never sent to the browser (only the sender address is).
"""

from __future__ import annotations

import logging
import os
import re
import sys
import threading
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .auth import DB_DOWN, User, current_user, short_error
from .log_store import oracle_connect
from .settings import ROOT

log = logging.getLogger("upload_app.mail")

SCRIPTS_DIR = ROOT / "scripts"
NOT_ADMIN = "Only administrators can manage mail settings"

EMAIL_RE = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[A-Za-z]{2,}$")

# id -> (name, host, port, help). The preset servers are the same as mailer.PROVIDERS.
PROVIDER_INFO: dict[str, tuple[str, str | None, int | None, str]] = {
    "gmail": ("Gmail", "smtp.gmail.com", 587,
              "Gmail needs an App Password (Google account > Security > App passwords). "
              "Your normal Gmail password will not work."),
    "outlook": ("Outlook.com", "smtp-mail.outlook.com", 587,
                "Outlook.com (and Hotmail / Live) uses smtp-mail.outlook.com, port 587."),
    "office365": ("Office 365", "smtp.office365.com", 587,
                  "Office 365 needs SMTP AUTH enabled for the mailbox by your Microsoft 365 admin."),
    "custom": ("Custom SMTP", None, None,
               "Any other mail server: enter its host name and port (usually 587 with STARTTLS)."),
}
DEFAULT_PROVIDER = "gmail"
DEFAULT_FROM_NAME = "Data Pipeline"

TEST_SUBJECT = "Test mail from the data upload app"


class MailerMissing(Exception):
    pass


class RecipientExists(Exception):
    pass


# ---------------------------------------------------------------- scripts\mailer.py

_mailer_lock = threading.Lock()


def load_mailer():
    """scripts\\mailer.py as a module (the scripts folder is added to sys.path once)."""
    with _mailer_lock:
        if str(SCRIPTS_DIR) not in sys.path:
            sys.path.insert(0, str(SCRIPTS_DIR))
        try:
            import mailer   # noqa: PLC0415
        except ImportError as exc:
            raise MailerMissing(f"The mail module is missing (scripts\\mailer.py): {short_error(exc)}")
        return mailer


def env_status() -> dict:
    """configured = SMTP_USER and SMTP_PASSWORD are set; sender = MAIL_FROM or SMTP_USER (not secret)."""
    user = (os.getenv("SMTP_USER") or "").strip()
    configured = bool(user and os.getenv("SMTP_PASSWORD"))
    return {"configured": configured, "sender": (os.getenv("MAIL_FROM") or "").strip() or user or None}


def preset(provider: str) -> tuple[str | None, int | None]:
    _, host, port, _ = PROVIDER_INFO[provider]
    return host, port


def providers_list() -> list[dict]:
    return [{"id": pid, "name": name, "host": host, "port": port, "help": help_text}
            for pid, (name, host, port, help_text) in PROVIDER_INFO.items()]


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


# ---------------------------------------------------------------- stores

class MemoryMailStore:
    """Same interface as OracleMailStore, kept in memory. Used by the tests (and UPLOAD_LOG_STORE=memory).

    `sender(subject, html_body, text_body, to)` sends the mail; the tests pass a fake one.
    Without a sender (memory mode) nothing is sent.
    """

    def __init__(self, sender=None):
        self.recipients: dict[int, dict] = {}
        self._next_id = 1
        host, port = preset(DEFAULT_PROVIDER)
        self.settings = {"provider": DEFAULT_PROVIDER, "smtp_host": host, "smtp_port": port,
                         "from_name": DEFAULT_FROM_NAME, "updated_at": None, "updated_by": None}
        self.sender = sender
        self._lock = threading.Lock()

    def init(self) -> None:
        pass

    def list_recipients(self) -> list[dict]:
        return sorted((dict(r) for r in self.recipients.values()), key=lambda r: r["email"])

    def get_recipient(self, rid: int) -> dict | None:
        row = self.recipients.get(rid)
        return dict(row) if row else None

    def create_recipient(self, *, email, name, on_success, on_failure, created_by) -> dict:
        with self._lock:
            if any(r["email"] == email for r in self.recipients.values()):
                raise RecipientExists(email)
            row = {"id": self._next_id, "email": email, "name": name, "on_success": on_success,
                   "on_failure": on_failure, "is_active": True, "created_at": _now_iso(),
                   "created_by": created_by}
            self.recipients[row["id"]] = row
            self._next_id += 1
            return dict(row)

    def update_recipient(self, rid: int, **changes) -> dict | None:
        with self._lock:
            row = self.recipients.get(rid)
            if row is None:
                return None
            row.update({k: v for k, v in changes.items() if v is not None})
            return dict(row)

    def delete_recipient(self, rid: int) -> bool:
        with self._lock:
            return self.recipients.pop(rid, None) is not None

    def get_settings(self) -> dict:
        return dict(self.settings)

    def save_settings(self, *, provider, smtp_host, smtp_port, from_name, updated_by) -> dict:
        self.settings = {"provider": provider, "smtp_host": smtp_host, "smtp_port": smtp_port,
                         "from_name": from_name, "updated_at": _now_iso(), "updated_by": updated_by}
        return dict(self.settings)

    def status(self) -> dict:
        return env_status()

    def send(self, *, subject, html_body, text_body, to) -> dict:
        if self.sender is None:
            return {"status": "skipped", "detail": "No database (memory mode): the test mail was not sent.",
                    "eml_path": None}
        return self.sender(subject=subject, html_body=html_body, text_body=text_body, to=to)


class OracleMailStore:
    """MAIL_RECIPIENTS + MAIL_SETTINGS in Oracle; mails go out through scripts\\mailer.py."""

    CONNECT_TRIES = 3
    RETRY_SECONDS = 3
    _COLUMNS = ("ID, EMAIL, NAME, ON_SUCCESS, ON_FAILURE, IS_ACTIVE, CREATED_AT, CREATED_BY, "
                "TO_CHAR(SYSTIMESTAMP, 'TZH:TZM')")

    def __init__(self, env_file=None):
        if env_file is not None:
            from dotenv import load_dotenv
            load_dotenv(env_file)          # does not override variables already set
        self._env_file = env_file
        self._ready = False
        self._lock = threading.Lock()

    def _connect(self):
        return oracle_connect(self.CONNECT_TRIES, self.RETRY_SECONDS)

    def init(self) -> None:
        """Let the mailer create MAIL_RECIPIENTS / MAIL_SETTINGS if they do not exist yet."""
        with self._lock:
            if self._ready:
                return
            mailer = load_mailer()
            with self._connect() as conn:
                mailer.ensure_tables(conn)
                conn.commit()
            self._ready = True

    @staticmethod
    def _row(row) -> dict:
        rid, email, name, ok, fail, active, created, created_by, tz = row
        return {"id": int(rid), "email": email, "name": name or "", "on_success": ok == "Y",
                "on_failure": fail == "Y", "is_active": active == "Y",
                "created_at": created.isoformat(timespec="seconds") + tz if created else None,
                "created_by": created_by}

    def _get(self, cur, rid: int) -> dict | None:
        cur.execute(f"SELECT {self._COLUMNS} FROM MAIL_RECIPIENTS WHERE ID = :id", id=rid)
        row = cur.fetchone()
        return self._row(row) if row else None

    def list_recipients(self) -> list[dict]:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(f"SELECT {self._COLUMNS} FROM MAIL_RECIPIENTS ORDER BY EMAIL")
            return [self._row(r) for r in cur.fetchall()]

    def get_recipient(self, rid: int) -> dict | None:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            return self._get(cur, rid)

    def create_recipient(self, *, email, name, on_success, on_failure, created_by) -> dict:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM MAIL_RECIPIENTS WHERE LOWER(EMAIL) = :e", e=email)
            if cur.fetchone()[0]:
                raise RecipientExists(email)
            new_id = cur.var(int)
            try:
                cur.execute("""
                    INSERT INTO MAIL_RECIPIENTS (EMAIL, NAME, ON_SUCCESS, ON_FAILURE, IS_ACTIVE, CREATED_BY)
                    VALUES (:email, :name, :on_ok, :on_fail, 'Y', :created_by) RETURNING ID INTO :new_id""",
                    email=email, name=name or None, on_ok="Y" if on_success else "N",
                    on_fail="Y" if on_failure else "N", created_by=created_by, new_id=new_id)
            except Exception as exc:
                if "ORA-00001" in str(exc):          # unique email: added meanwhile
                    raise RecipientExists(email) from None
                raise
            conn.commit()
            return self._get(cur, int(new_id.getvalue()[0]))

    def update_recipient(self, rid: int, **changes) -> dict | None:
        self.init()
        sets, binds = [], {"id": rid}
        if changes.get("name") is not None:
            sets.append("NAME = :name")
            binds["name"] = changes["name"] or None
        for key, col in (("on_success", "ON_SUCCESS"), ("on_failure", "ON_FAILURE"), ("is_active", "IS_ACTIVE")):
            if changes.get(key) is not None:
                sets.append(f"{col} = :{key}")
                binds[key] = "Y" if changes[key] else "N"
        with self._connect() as conn, conn.cursor() as cur:
            if sets:
                cur.execute(f"UPDATE MAIL_RECIPIENTS SET {', '.join(sets)} WHERE ID = :id", binds)
                conn.commit()
            return self._get(cur, rid)

    def delete_recipient(self, rid: int) -> bool:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM MAIL_RECIPIENTS WHERE ID = :id", id=rid)
            deleted = cur.rowcount
            conn.commit()
            return deleted > 0

    def get_settings(self) -> dict:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("SELECT PROVIDER, SMTP_HOST, SMTP_PORT, FROM_NAME, UPDATED_AT, UPDATED_BY "
                        "FROM MAIL_SETTINGS WHERE ID = 1")
            row = cur.fetchone()
        if row is None:
            host, port = preset(DEFAULT_PROVIDER)
            return {"provider": DEFAULT_PROVIDER, "smtp_host": host, "smtp_port": port,
                    "from_name": DEFAULT_FROM_NAME,
                    "updated_at": None, "updated_by": None}
        provider, host, port, from_name, updated_at, updated_by = row
        return {"provider": (provider or DEFAULT_PROVIDER).lower(), "smtp_host": host,
                "smtp_port": int(port) if port is not None else None, "from_name": from_name or "",
                "updated_at": updated_at.isoformat(timespec="seconds") if updated_at else None,
                "updated_by": updated_by}

    def save_settings(self, *, provider, smtp_host, smtp_port, from_name, updated_by) -> dict:
        self.init()
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("""
                MERGE INTO MAIL_SETTINGS s USING (SELECT 1 AS ID FROM dual) d ON (s.ID = d.ID)
                WHEN MATCHED THEN UPDATE SET PROVIDER = :p, SMTP_HOST = :h, SMTP_PORT = :port,
                     FROM_NAME = :f, UPDATED_AT = SYSTIMESTAMP, UPDATED_BY = :updated_by
                WHEN NOT MATCHED THEN INSERT (ID, PROVIDER, SMTP_HOST, SMTP_PORT, FROM_NAME, UPDATED_AT, UPDATED_BY)
                     VALUES (1, :p, :h, :port, :f, SYSTIMESTAMP, :updated_by)""",
                p=provider, h=smtp_host, port=smtp_port, f=from_name or None, updated_by=updated_by)
            conn.commit()
        return self.get_settings()

    def status(self) -> dict:
        try:
            info = load_mailer().mail_status()
            return {"configured": bool(info.get("configured")), "sender": info.get("sender") or None}
        except Exception as exc:   # fall back to what the app sees in its own environment
            log.warning("mailer.mail_status() failed: %s", short_error(exc))
            return env_status()

    def send(self, *, subject, html_body, text_body, to) -> dict:
        mailer = load_mailer()
        self.init()
        with self._connect() as conn:
            return mailer.send_mail(conn, subject, html_body, text_body, [], to)


def make_mail_store(settings, env_file=None):
    return MemoryMailStore() if settings.log_store == "memory" else OracleMailStore(env_file=env_file)


# ---------------------------------------------------------------- API

router = APIRouter(prefix="/admin/mail", tags=["mail"])


def require_mail_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, NOT_ADMIN)
    return user


class NewRecipient(BaseModel):
    email: str = ""
    name: str = ""
    on_success: bool = True
    on_failure: bool = True


class RecipientChange(BaseModel):
    name: str | None = None
    on_success: bool | None = None
    on_failure: bool | None = None
    is_active: bool | None = None


class MailSettingsIn(BaseModel):
    provider: str = ""
    smtp_host: str | None = None
    smtp_port: int | None = None
    from_name: str | None = None


class TestMail(BaseModel):
    to: str | None = None


def _store(request: Request):
    return request.app.state.mail_store


def _db(call, *args, **kwargs):
    try:
        return call(*args, **kwargs)
    except (HTTPException, RecipientExists):
        raise
    except MailerMissing as exc:
        log.error("%s", exc)
        raise HTTPException(503, str(exc))
    except Exception as exc:
        log.error("Mail store error: %s", short_error(exc))
        raise HTTPException(503, DB_DOWN.format(short_error(exc)))


def _redact(text: str) -> str:
    """Never let a secret from .env end up in an answer (e.g. inside an SMTP error message)."""
    for key in ("SMTP_PASSWORD", "ORACLE_PASSWORD"):
        secret = os.getenv(key)
        if secret and len(secret) >= 4:
            text = text.replace(secret, "***")
    return text


def clean_email(value: str) -> str:
    email = (value or "").strip().lower()
    if not email:
        raise HTTPException(400, "Enter an email address.")
    if len(email) > 200 or not EMAIL_RE.match(email):
        raise HTTPException(400, f"'{email[:200]}' is not a valid email address.")
    return email


def _clean_name(value: str | None, field: str = "name") -> str:
    name = (value or "").strip()
    if len(name) > 100:
        raise HTTPException(400, f"The {field} can be at most 100 characters.")
    return name


def _settings_answer(store) -> dict:
    current = _db(store.get_settings)
    status = store.status()
    provider = current["provider"] if current["provider"] in PROVIDER_INFO else DEFAULT_PROVIDER
    host, port = current.get("smtp_host"), current.get("smtp_port")
    if provider != "custom":   # a preset always uses its own server
        host, port = preset(provider)
    return {"provider": provider, "smtp_host": host, "smtp_port": port,
            "from_name": current.get("from_name") or "",
            "configured": bool(status.get("configured")), "sender": status.get("sender"),
            "updated_at": current.get("updated_at"), "updated_by": current.get("updated_by"),
            "providers": providers_list()}


@router.get("/recipients")
def list_recipients(request: Request, admin: User = Depends(require_mail_admin)):
    return _db(_store(request).list_recipients)


@router.post("/recipients", status_code=201)
def add_recipient(body: NewRecipient, request: Request, admin: User = Depends(require_mail_admin)):
    email = clean_email(body.email)
    name = _clean_name(body.name)
    try:
        row = _db(_store(request).create_recipient, email=email, name=name, on_success=body.on_success,
                  on_failure=body.on_failure, created_by=admin.username)
    except RecipientExists:
        raise HTTPException(409, f"Recipient '{email}' already exists")
    log.info("%s added mail recipient %s", admin.username, email)
    return row


@router.patch("/recipients/{rid}")
def change_recipient(rid: int, body: RecipientChange, request: Request,
                     admin: User = Depends(require_mail_admin)):
    name = _clean_name(body.name) if body.name is not None else None
    row = _db(_store(request).update_recipient, rid, name=name, on_success=body.on_success,
              on_failure=body.on_failure, is_active=body.is_active)
    if row is None:
        raise HTTPException(404, f"Recipient {rid} not found")
    log.info("%s changed mail recipient %s: %s", admin.username, row["email"], body.model_dump(exclude_none=True))
    return row


@router.delete("/recipients/{rid}", status_code=204)
def delete_recipient(rid: int, request: Request, admin: User = Depends(require_mail_admin)):
    if not _db(_store(request).delete_recipient, rid):
        raise HTTPException(404, f"Recipient {rid} not found")
    log.info("%s deleted mail recipient %s", admin.username, rid)
    return Response(status_code=204)


@router.get("/settings")
def get_settings(request: Request, admin: User = Depends(require_mail_admin)):
    return _settings_answer(_store(request))


@router.put("/settings")
def save_settings(body: MailSettingsIn, request: Request, admin: User = Depends(require_mail_admin)):
    provider = (body.provider or "").strip().lower()
    if provider not in PROVIDER_INFO:
        raise HTTPException(400, f"Unknown mail provider '{body.provider}'. "
                                 f"Choose one of: {', '.join(PROVIDER_INFO)}.")
    if provider == "custom":
        host = (body.smtp_host or "").strip()
        port = body.smtp_port
        if not host or port is None:
            raise HTTPException(400, "Custom SMTP needs a server host and a port.")
        if len(host) > 200 or not re.match(r"^[A-Za-z0-9.-]+$", host):
            raise HTTPException(400, f"'{host[:200]}' is not a valid server host name.")
        if not 1 <= port <= 65535:
            raise HTTPException(400, "The port must be a number from 1 to 65535.")
    else:
        host, port = None, None   # like scripts\mailer.py: a preset's server comes from mailer.PROVIDERS
    from_name = _clean_name(body.from_name, "sender name")
    store = _store(request)
    _db(store.save_settings, provider=provider, smtp_host=host, smtp_port=port, from_name=from_name,
        updated_by=admin.username)
    log.info("%s saved the mail settings: %s %s", admin.username, provider, f"{host}:{port}" if host else "")
    return _settings_answer(store)


def _test_bodies(admin: User) -> tuple[str, str]:
    when = datetime.now().strftime("%d %b %Y %H:%M")
    text = (f"Hello,\n\nThis is a test mail from the data upload app, sent by {admin.username} on {when}.\n"
            "If you can read this, the pipeline mails will reach you too.\n")
    html = ("<div style=\"font-family:Segoe UI,Arial,sans-serif;font-size:14px;color:#0f172a\">"
            "<h2 style=\"margin:0 0 12px;font-size:18px\">Test mail</h2>"
            f"<p>This is a test mail from the data upload app, sent by <b>{admin.username}</b> on {when}.</p>"
            "<p style=\"color:#047857\">If you can read this, the pipeline mails will reach you too.</p>"
            "</div>")
    return html, text


@router.post("/test")
def send_test_mail(request: Request, body: TestMail | None = None,
                   admin: User = Depends(require_mail_admin)):
    store = _store(request)
    to_text = (body.to if body else None) or ""
    if to_text.strip():
        to = [clean_email(to_text)]
    else:
        to = [r["email"] for r in _db(store.list_recipients) if r["is_active"]]
        if not to:
            raise HTTPException(400, "There are no active recipients. Add one, or type an email address.")
    html, text = _test_bodies(admin)
    try:
        result = store.send(subject=TEST_SUBJECT, html_body=html, text_body=text, to=to) or {}
    except MailerMissing as exc:
        raise HTTPException(503, str(exc))
    except Exception as exc:
        log.error("Test mail failed: %s", short_error(exc))
        result = {"status": "failed", "detail": short_error(exc), "eml_path": None}
    status = str(result.get("status") or "failed")
    detail = _redact(str(result.get("detail") or ""))[:500]
    eml_path = result.get("eml_path")
    log.info("%s sent a test mail to %s: %s", admin.username, ", ".join(to), status)
    return {"status": status, "detail": detail, "eml_path": str(eml_path) if eml_path else None,
            "to": to}
