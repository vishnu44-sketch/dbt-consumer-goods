"""Mail admin API: recipients, mail server settings and the test mail (in-memory store, send_mail faked)."""

import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_USERS, make_user_store

from backend.log_store import MemoryLogStore
from backend.mail_admin import MemoryMailStore
from backend.main import create_app
from backend.settings import Settings

NOT_ADMIN = {"detail": "Only administrators can manage mail settings"}
BASE = "/api/admin/mail"


class FakeSender:
    """Stands in for mailer.send_mail: remembers the calls and answers with `result`."""

    def __init__(self):
        self.calls = []
        self.result = {"status": "sent", "detail": "Sent to 1 recipient", "eml_path": None}
        self.error = None

    def __call__(self, *, subject, html_body, text_body, to):
        self.calls.append({"subject": subject, "html": html_body, "text": text_body, "to": list(to)})
        if self.error:
            raise self.error
        return dict(self.result)


@pytest.fixture
def env(tmp_path, monkeypatch):
    for key in ("SMTP_USER", "SMTP_PASSWORD", "MAIL_FROM"):
        monkeypatch.delenv(key, raising=False)
    settings = Settings(input_dir=tmp_path / "input_data", staging_dir=tmp_path / "staging",
                        jwt_secret="test-secret-that-is-long-enough-for-hs256", ui_dir=tmp_path / "no_ui")
    sender = FakeSender()
    mail = MemoryMailStore(sender=sender)
    app = create_app(settings=settings, log_store=MemoryLogStore(), user_store=make_user_store(),
                     mail_store=mail)
    with TestClient(app) as client:
        yield client, mail, sender


def login(client, username):
    res = client.post("/api/auth/login", json={"username": username, "password": TEST_USERS[username][1]})
    assert res.status_code == 200


def add(client, email="ops@example.com", **extra):
    return client.post(f"{BASE}/recipients", json={"email": email, "name": "Ops", **extra})


# ---------------------------------------------------------------- access

def test_not_logged_in_gets_401(env):
    client, _, _ = env
    assert client.get(f"{BASE}/recipients").status_code == 401
    assert client.get(f"{BASE}/settings").status_code == 401


@pytest.mark.parametrize("username", ["alice", "viewer"])
def test_only_admins_can_manage_mail(env, username):
    client, mail, sender = env
    login(client, username)
    calls = [
        client.get(f"{BASE}/recipients"),
        add(client),
        client.patch(f"{BASE}/recipients/1", json={"is_active": False}),
        client.delete(f"{BASE}/recipients/1"),
        client.get(f"{BASE}/settings"),
        client.put(f"{BASE}/settings", json={"provider": "outlook"}),
        client.post(f"{BASE}/test", json={"to": "x@example.com"}),
    ]
    for res in calls:
        assert res.status_code == 403 and res.json() == NOT_ADMIN
    assert mail.recipients == {} and sender.calls == []


# ---------------------------------------------------------------- recipients

def test_recipient_crud(env):
    client, _, _ = env
    login(client, "admin")
    assert client.get(f"{BASE}/recipients").json() == []

    res = add(client, "  Ops@Example.COM ", on_failure=False)
    assert res.status_code == 201
    row = res.json()
    assert row["email"] == "ops@example.com" and row["name"] == "Ops"
    assert row["on_success"] is True and row["on_failure"] is False and row["is_active"] is True
    assert row["created_by"] == "admin" and row["created_at"]
    rid = row["id"]

    res = client.patch(f"{BASE}/recipients/{rid}", json={"on_failure": True, "is_active": False, "name": " Ops team "})
    assert res.status_code == 200
    assert res.json()["on_failure"] is True and res.json()["is_active"] is False
    assert res.json()["name"] == "Ops team" and res.json()["on_success"] is True

    assert [r["email"] for r in client.get(f"{BASE}/recipients").json()] == ["ops@example.com"]
    assert client.delete(f"{BASE}/recipients/{rid}").status_code == 204
    assert client.get(f"{BASE}/recipients").json() == []


def test_unknown_recipient_is_404(env):
    client, _, _ = env
    login(client, "admin")
    assert client.patch(f"{BASE}/recipients/999", json={"is_active": False}).status_code == 404
    assert client.delete(f"{BASE}/recipients/999").status_code == 404


@pytest.mark.parametrize("email", ["", "   ", "no-at-sign", "a@b", "two@@example.com", "sp ace@example.com",
                                   "x@example.com, y@example.com", "a" * 195 + "@example.com"])
def test_invalid_email_is_refused(env, email):
    client, mail, _ = env
    login(client, "admin")
    res = add(client, email)
    assert res.status_code == 400
    assert mail.recipients == {}


def test_duplicate_email_is_409(env):
    client, _, _ = env
    login(client, "admin")
    assert add(client, "ops@example.com").status_code == 201
    res = add(client, "OPS@example.com")
    assert res.status_code == 409
    assert res.json() == {"detail": "Recipient 'ops@example.com' already exists"}


def test_name_too_long_is_refused(env):
    client, _, _ = env
    login(client, "admin")
    assert client.post(f"{BASE}/recipients", json={"email": "a@example.com", "name": "x" * 101}).status_code == 400


# ---------------------------------------------------------------- settings

def test_settings_default_and_providers(env):
    client, _, _ = env
    login(client, "admin")
    body = client.get(f"{BASE}/settings").json()
    assert body["provider"] == "gmail"
    assert body["smtp_host"] == "smtp.gmail.com" and body["smtp_port"] == 587
    assert body["configured"] is False and body["sender"] is None
    ids = [p["id"] for p in body["providers"]]
    assert ids == ["gmail", "outlook", "office365", "custom"]
    gmail = body["providers"][0]
    assert "App Password" in gmail["help"]
    assert "smtp-mail.outlook.com" in body["providers"][1]["help"]
    assert "SMTP AUTH" in body["providers"][2]["help"]


def test_settings_show_the_sender_but_never_the_password(env, monkeypatch):
    client, _, _ = env
    monkeypatch.setenv("SMTP_USER", "pipeline@example.com")
    monkeypatch.setenv("SMTP_PASSWORD", "super-secret-app-password")
    login(client, "admin")
    res = client.get(f"{BASE}/settings")
    body = res.json()
    assert body["configured"] is True and body["sender"] == "pipeline@example.com"
    assert "super-secret-app-password" not in res.text

    monkeypatch.setenv("MAIL_FROM", "reports@example.com")
    assert client.get(f"{BASE}/settings").json()["sender"] == "reports@example.com"

    monkeypatch.delenv("SMTP_PASSWORD")
    assert client.get(f"{BASE}/settings").json()["configured"] is False


def test_settings_update_preset(env):
    client, mail, _ = env
    login(client, "admin")
    # host / port sent for a preset are ignored: the preset's own server is used
    res = client.put(f"{BASE}/settings", json={"provider": "Office365", "smtp_host": "evil.example.com",
                                               "smtp_port": 25, "from_name": "  Plant data  "})
    assert res.status_code == 200
    body = res.json()
    assert body["provider"] == "office365"
    assert body["smtp_host"] == "smtp.office365.com" and body["smtp_port"] == 587
    assert body["from_name"] == "Plant data" and body["updated_by"] == "admin"
    assert mail.settings["provider"] == "office365"
    assert client.get(f"{BASE}/settings").json()["provider"] == "office365"


def test_settings_custom_needs_host_and_port(env):
    client, _, _ = env
    login(client, "admin")
    for payload in ({"provider": "custom"}, {"provider": "custom", "smtp_host": "mail.example.com"},
                    {"provider": "custom", "smtp_port": 587}, {"provider": "custom", "smtp_host": " ", "smtp_port": 587},
                    {"provider": "custom", "smtp_host": "mail.example.com", "smtp_port": 0},
                    {"provider": "custom", "smtp_host": "mail.example.com", "smtp_port": 70000},
                    {"provider": "custom", "smtp_host": "bad host", "smtp_port": 587}):
        assert client.put(f"{BASE}/settings", json=payload).status_code == 400, payload
    res = client.put(f"{BASE}/settings", json={"provider": "custom", "smtp_host": "mail.example.com",
                                               "smtp_port": 2525, "from_name": "Pipeline"})
    assert res.status_code == 200
    assert res.json()["smtp_host"] == "mail.example.com" and res.json()["smtp_port"] == 2525


def test_settings_unknown_provider(env):
    client, _, _ = env
    login(client, "admin")
    assert client.put(f"{BASE}/settings", json={"provider": "yahoo"}).status_code == 400
    assert client.put(f"{BASE}/settings", json={"provider": ""}).status_code == 400


# ---------------------------------------------------------------- test mail

def test_test_mail_to_one_address(env):
    client, _, sender = env
    login(client, "admin")
    res = client.post(f"{BASE}/test", json={"to": " Me@Example.com "})
    assert res.status_code == 200
    assert res.json() == {"status": "sent", "detail": "Sent to 1 recipient", "eml_path": None,
                          "to": ["me@example.com"]}
    assert sender.calls[0]["to"] == ["me@example.com"]
    assert "test mail" in sender.calls[0]["subject"].lower()


def test_test_mail_goes_to_active_recipients(env):
    client, _, sender = env
    login(client, "admin")
    add(client, "a@example.com")
    rid = add(client, "b@example.com").json()["id"]
    add(client, "c@example.com", on_success=False, on_failure=False)
    client.patch(f"{BASE}/recipients/{rid}", json={"is_active": False})
    res = client.post(f"{BASE}/test", json={})
    assert res.status_code == 200
    assert sender.calls[0]["to"] == ["a@example.com", "c@example.com"]


def test_test_mail_without_recipients_is_400(env):
    client, _, sender = env
    login(client, "admin")
    assert client.post(f"{BASE}/test", json={}).status_code == 400
    assert client.post(f"{BASE}/test").status_code == 400
    assert sender.calls == []


def test_test_mail_bad_address_is_400(env):
    client, _, sender = env
    login(client, "admin")
    assert client.post(f"{BASE}/test", json={"to": "not-an-email"}).status_code == 400
    assert sender.calls == []


def test_test_mail_saved_to_file(env):
    client, _, sender = env
    sender.result = {"status": "saved", "detail": "Mail login not set - saved as a file",
                     "eml_path": r"D:\vishnu\dbt-consumer-goods\logs\mail\test.eml"}
    login(client, "admin")
    body = client.post(f"{BASE}/test", json={"to": "me@example.com"}).json()
    assert body["status"] == "saved" and body["eml_path"].endswith("test.eml")


def test_test_mail_failure_hides_the_password(env, monkeypatch):
    client, _, sender = env
    monkeypatch.setenv("SMTP_PASSWORD", "super-secret-app-password")
    sender.result = {"status": "failed", "detail": "535 auth failed for super-secret-app-password",
                     "eml_path": None}
    login(client, "admin")
    res = client.post(f"{BASE}/test", json={"to": "me@example.com"})
    assert res.status_code == 200
    assert res.json()["status"] == "failed"
    assert "super-secret-app-password" not in res.text and "***" in res.json()["detail"]


def test_test_mail_exception_becomes_failed(env):
    client, _, sender = env
    sender.error = OSError("Connection refused")
    login(client, "admin")
    body = client.post(f"{BASE}/test", json={"to": "me@example.com"}).json()
    assert body["status"] == "failed" and "Connection refused" in body["detail"]
