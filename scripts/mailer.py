"""Send pipeline mails (Gmail / Outlook / Office 365 / custom SMTP). Shared module.

Used by scripts\\precheck_files.py and by the upload app (Mail page). Importing this
module does nothing: no database, no network, no .env read until a function is called.

  * Recipients and the provider are kept in Oracle: MAIL_RECIPIENTS and MAIL_SETTINGS
    (made by ensure_tables(); never dropped).
  * The login is ONLY in .env / the environment: SMTP_USER, SMTP_PASSWORD, MAIL_FROM (optional).
    Gmail needs an App Password; Outlook / Office 365 needs SMTP AUTH or an app password.
    The password is never stored, printed or written to a log.
  * Every mail is also saved as an .eml file in logs\\mail\\ (open it with Outlook / Thunderbird).
    Without a login the mail is only saved there (status "saved"), so the demo works offline.
"""

import mimetypes
import os
import re
import smtplib
import socket
import ssl
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr, formatdate, make_msgid
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
MAIL_DIR = ROOT / "logs" / "mail"
SMTP_TIMEOUT = 30

# provider -> (SMTP host, port). "custom" takes host and port from MAIL_SETTINGS.
PROVIDERS = {
    "gmail": ("smtp.gmail.com", 587),
    "outlook": ("smtp-mail.outlook.com", 587),
    "office365": ("smtp.office365.com", 587),
    "custom": (None, None),
}

DEFAULT_SETTINGS = {"provider": "gmail", "smtp_host": None, "smtp_port": None,
                    "from_name": "Data Pipeline", "updated_at": None, "updated_by": None}

_DDL = {
    "MAIL_RECIPIENTS": """
        CREATE TABLE MAIL_RECIPIENTS (
            ID          NUMBER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            EMAIL       VARCHAR2(200) NOT NULL UNIQUE,
            NAME        VARCHAR2(100),
            ON_SUCCESS  CHAR(1) DEFAULT 'Y' CHECK (ON_SUCCESS IN ('Y','N')),
            ON_FAILURE  CHAR(1) DEFAULT 'Y' CHECK (ON_FAILURE IN ('Y','N')),
            IS_ACTIVE   CHAR(1) DEFAULT 'Y' CHECK (IS_ACTIVE IN ('Y','N')),
            CREATED_AT  TIMESTAMP DEFAULT SYSTIMESTAMP,
            CREATED_BY  VARCHAR2(50),
            CONSTRAINT MAIL_RECIPIENTS_EMAIL_LC CHECK (EMAIL = LOWER(EMAIL))
        )""",
    "MAIL_SETTINGS": """
        CREATE TABLE MAIL_SETTINGS (
            ID          NUMBER PRIMARY KEY CHECK (ID = 1),
            PROVIDER    VARCHAR2(20) DEFAULT 'gmail'
                        CHECK (PROVIDER IN ('gmail','outlook','office365','custom')),
            SMTP_HOST   VARCHAR2(200),
            SMTP_PORT   NUMBER(5),
            FROM_NAME   VARCHAR2(100) DEFAULT 'Data Pipeline',
            UPDATED_AT  TIMESTAMP,
            UPDATED_BY  VARCHAR2(50)
        )""",
}

_env_loaded = False


def _load_env():
    """Read the root .env once (only when a function needs the SMTP login)."""
    global _env_loaded
    if not _env_loaded:
        from dotenv import load_dotenv
        load_dotenv(ROOT / ".env")
        _env_loaded = True


# ---------------------------------------------------------------- database

def ensure_tables(conn):
    """Create MAIL_RECIPIENTS and MAIL_SETTINGS (+ the row ID=1) if missing. Never drops."""
    with conn.cursor() as cur:
        cur.execute("SELECT table_name FROM user_tables WHERE table_name IN ('MAIL_RECIPIENTS','MAIL_SETTINGS')")
        existing = {r[0] for r in cur}
        for table, ddl in _DDL.items():
            if table not in existing:
                try:
                    cur.execute(ddl)
                except Exception as exc:          # ORA-00955: made at the same moment by another process
                    if "ORA-00955" not in str(exc):
                        raise
        try:
            cur.execute("""
                INSERT INTO MAIL_SETTINGS (ID, PROVIDER, FROM_NAME)
                SELECT 1, 'gmail', 'Data Pipeline' FROM dual
                WHERE NOT EXISTS (SELECT 1 FROM MAIL_SETTINGS WHERE ID = 1)""")
        except Exception as exc:                  # ORA-00001: inserted at the same moment elsewhere
            if "ORA-00001" not in str(exc):
                raise
    conn.commit()


def get_settings(conn):
    """MAIL_SETTINGS row 1 as a dict (defaults when conn is None or the row is missing)."""
    settings = dict(DEFAULT_SETTINGS)
    if conn is None:
        return settings
    with conn.cursor() as cur:
        cur.execute("""SELECT PROVIDER, SMTP_HOST, SMTP_PORT, FROM_NAME, UPDATED_AT, UPDATED_BY
                       FROM MAIL_SETTINGS WHERE ID = 1""")
        row = cur.fetchone()
    if row:
        provider, host, port, from_name, updated_at, updated_by = row
        settings.update(provider=(provider or "gmail").lower(), smtp_host=host,
                        smtp_port=int(port) if port is not None else None,
                        from_name=from_name or DEFAULT_SETTINGS["from_name"],
                        updated_at=updated_at, updated_by=updated_by)
    return settings


def get_recipients(conn, event):
    """Active e-mail addresses (lower case) that want this event: 'success' or 'failure'."""
    column = {"success": "ON_SUCCESS", "failure": "ON_FAILURE"}.get(event)
    if column is None:
        raise ValueError("event must be 'success' or 'failure'")
    with conn.cursor() as cur:
        cur.execute(f"""SELECT LOWER(EMAIL) FROM MAIL_RECIPIENTS
                        WHERE IS_ACTIVE = 'Y' AND {column} = 'Y' ORDER BY EMAIL""")
        return [r[0] for r in cur]


# ---------------------------------------------------------------- status

def _server(settings):
    """(host, port) for the provider in the settings."""
    provider = settings.get("provider") or "gmail"
    if provider == "custom":
        return settings.get("smtp_host"), settings.get("smtp_port") or 587
    return PROVIDERS.get(provider, PROVIDERS["gmail"])


def _sender():
    return os.getenv("MAIL_FROM") or os.getenv("SMTP_USER") or None


def mail_status(conn=None):
    """{provider, host, port, configured, sender} - no secrets. conn=None -> default provider."""
    _load_env()
    settings = get_settings(conn)
    host, port = _server(settings)
    return {
        "provider": settings["provider"],
        "host": host,
        "port": port,
        "configured": bool(os.getenv("SMTP_USER") and os.getenv("SMTP_PASSWORD")),
        "sender": _sender(),
    }


# ---------------------------------------------------------------- sending

def _slug(text):
    return (re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_") or "mail")[:50]


def _save_eml(msg, subject):
    MAIL_DIR.mkdir(parents=True, exist_ok=True)
    base = f"{datetime.now():%Y%m%d_%H%M%S}_{_slug(subject)}"
    path = MAIL_DIR / f"{base}.eml"
    n = 1
    while path.exists():
        n += 1
        path = MAIL_DIR / f"{base}_{n}.eml"
    path.write_bytes(msg.as_bytes())
    return path


def _rel(path):
    try:
        return str(Path(path).relative_to(ROOT))
    except ValueError:
        return str(path)


def _build(settings, subject, html_body, text_body, attachments, to):
    msg = EmailMessage()
    sender = _sender() or "data-pipeline@localhost"
    msg["Subject"] = subject
    msg["From"] = formataddr((settings.get("from_name") or "Data Pipeline", sender))
    msg["To"] = ", ".join(to)
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain=sender.split("@")[-1] or "localhost")
    msg.set_content(text_body or "See the HTML version of this mail.")
    if html_body:
        msg.add_alternative(html_body, subtype="html")
    for item in attachments or []:
        path = Path(item)
        ctype, _ = mimetypes.guess_type(path.name)
        maintype, subtype = (ctype or "application/octet-stream").split("/", 1)
        msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    return msg


def _error_text(exc, provider, host, port):
    """A clear reason for the user (never contains the password)."""
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        hint = {
            "gmail": "for Gmail use an App Password (Google account > Security > App passwords), "
                     "not the normal password",
            "outlook": "for Outlook.com use an app password, or check that SMTP AUTH is allowed",
            "office365": "for Office 365 SMTP AUTH must be enabled for the mailbox (or use an app password)",
        }.get(provider, "check SMTP_USER / SMTP_PASSWORD in .env")
        return f"authentication failed - {hint}"
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return f"the server refused the recipient(s): {', '.join(exc.recipients)}"
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return f"the server refused the sender {exc.sender} - check MAIL_FROM / SMTP_USER"
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return f"no answer from {host}:{port} within {SMTP_TIMEOUT} s"
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return f"{host}:{port} does not support STARTTLS / login"
    if isinstance(exc, smtplib.SMTPException):
        return f"mail server error: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}"
    if isinstance(exc, OSError):
        return f"could not reach {host}:{port} ({exc.strerror or exc})"
    return f"{type(exc).__name__}: {exc}"


def send_mail(conn, subject, html_body, text_body, attachments, to):
    """Send one mail and keep a copy as .eml in logs\\mail.

    Returns {"status": "sent"|"saved"|"skipped"|"failed", "detail": str, "eml_path": str|None}.
      skipped - no recipients (nothing saved)
      saved   - SMTP_USER / SMTP_PASSWORD not set: the mail is only saved as .eml
      sent    - sent with STARTTLS (copy saved as .eml)
      failed  - could not send; the reason is in detail (copy saved as .eml)
    conn is used only to read MAIL_SETTINGS (None -> default provider gmail).
    """
    recipients = []
    for addr in to or []:
        addr = (addr or "").strip().lower()
        if addr and addr not in recipients:
            recipients.append(addr)
    if not recipients:
        return {"status": "skipped", "detail": "No recipients for this event", "eml_path": None}

    _load_env()
    try:
        settings = get_settings(conn)
    except Exception:                              # mail must still work if the settings table is missing
        settings = dict(DEFAULT_SETTINGS)
    provider = settings.get("provider") or "gmail"
    host, port = _server(settings)

    msg = _build(settings, subject, html_body, text_body, attachments, recipients)
    eml = _save_eml(msg, subject)
    eml_rel = _rel(eml)

    user, password = os.getenv("SMTP_USER"), os.getenv("SMTP_PASSWORD")
    if not (user and password):
        return {"status": "saved", "eml_path": str(eml),
                "detail": f"Mail saved to {eml_rel} (mail not configured: set SMTP_USER and SMTP_PASSWORD in .env)"}
    if not host:
        return {"status": "failed", "eml_path": str(eml),
                "detail": f"provider 'custom' needs an SMTP host in the Mail settings (copy saved to {eml_rel})"}

    try:
        context = ssl.create_default_context()
        if int(port) == 465:                       # implicit TLS (custom servers only)
            server = smtplib.SMTP_SSL(host, port, timeout=SMTP_TIMEOUT, context=context)
        else:
            server = smtplib.SMTP(host, port, timeout=SMTP_TIMEOUT)
        with server:
            server.ehlo()
            if int(port) != 465:
                server.starttls(context=context)
                server.ehlo()
            server.login(user, password)
            server.send_message(msg)
    except Exception as exc:
        reason = _error_text(exc, provider, host, port)
        return {"status": "failed", "eml_path": str(eml),
                "detail": f"Mail NOT sent via {host}:{port}: {reason} (copy saved to {eml_rel})"}

    n = len(recipients)
    return {"status": "sent", "eml_path": str(eml),
            "detail": f"Mail sent to {n} recipient{'s' if n != 1 else ''} via {host} (copy saved to {eml_rel})"}
