"""Real users: login, change password, admin user management and role checks (in-memory stores, no Oracle)."""

import io

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from tests.conftest import TEST_USERS, make_user_store, product_rows

from backend.log_store import MemoryLogStore
from backend.main import create_app
from backend.settings import Settings

NOT_ADMIN = {"detail": "Only administrators can manage users"}
DISABLED = {"detail": "This account is disabled. Ask an administrator."}
WRONG = {"detail": "Wrong username or password"}


@pytest.fixture
def env(tmp_path):
    settings = Settings(input_dir=tmp_path / "input_data", staging_dir=tmp_path / "staging",
                        jwt_secret="test-secret-that-is-long-enough-for-hs256", ui_dir=tmp_path / "no_ui")
    users = make_user_store()
    app = create_app(settings=settings, log_store=MemoryLogStore(), user_store=users)
    with TestClient(app) as client:
        yield client, users


def login(client, username, password=None):
    return client.post("/api/auth/login",
                       json={"username": username, "password": password or TEST_USERS[username][1]})


def as_admin(client):
    assert login(client, "admin").status_code == 200


def xlsx_bytes(rows):
    buf = io.BytesIO()
    pd.DataFrame(rows).to_excel(buf, index=False)
    return buf.getvalue()


# ---------------------------------------------------------------- login

def test_login_success_sets_last_login(env):
    client, users = env
    assert users.get("alice")["last_login"] is None
    res = login(client, "alice")
    assert res.status_code == 200
    assert res.json() == {"username": "alice", "full_name": "Alice", "role": "uploader"}
    assert client.cookies.get("upload_session")
    assert users.get("alice")["last_login"] is not None
    assert client.get("/api/auth/me").json() == res.json()


def test_login_is_case_insensitive_for_the_username(env):
    client, _ = env
    res = login(client, "  ALICE ", TEST_USERS["alice"][1])
    assert res.status_code == 200 and res.json()["username"] == "alice"


def test_wrong_password_and_unknown_user_get_the_same_answer(env):
    client, _ = env
    for username, password in (("alice", "not-the-password"), ("nobody", "whatever-123"), ("", ""),
                               ("alice", "")):
        res = client.post("/api/auth/login", json={"username": username, "password": password})
        assert res.status_code == 401 and res.json() == WRONG
    assert client.get("/api/auth/me").status_code == 401


def test_inactive_user_cannot_log_in(env):
    client, users = env
    users.update("alice", is_active=False)
    res = login(client, "alice")
    assert res.status_code == 403 and res.json() == DISABLED
    # a wrong password for a disabled user does not reveal that it exists
    assert login(client, "alice", "wrong-password").json() == WRONG


def test_me_after_deactivation_is_401_and_role_change_is_immediate(env):
    client, users = env
    login(client, "alice")
    assert client.get("/api/auth/me").json()["role"] == "uploader"
    users.update("alice", role="viewer")
    assert client.get("/api/auth/me").json()["role"] == "viewer"
    users.update("alice", is_active=False)
    res = client.get("/api/auth/me")
    assert res.status_code == 401 and res.json() == DISABLED
    assert client.get("/api/uploads/log").status_code == 401


def test_password_hash_is_bcrypt_and_never_returned(env):
    client, users = env
    assert users.get("alice")["password_hash"].startswith("$2")
    as_admin(client)
    listed = client.get("/api/admin/users").json()
    assert all("password_hash" not in u for u in listed)
    assert not any(TEST_USERS["alice"][1] in str(v) for u in listed for v in u.values())


# ---------------------------------------------------------------- change password

def test_change_password(env):
    client, _ = env
    login(client, "viewer")
    url = "/api/auth/change-password"
    res = client.post(url, json={"current_password": "wrong-one!", "new_password": "new-password-1"})
    assert res.status_code == 400 and isinstance(res.json()["detail"], str)
    res = client.post(url, json={"current_password": TEST_USERS["viewer"][1], "new_password": "short"})
    assert res.status_code == 400
    res = client.post(url, json={"current_password": TEST_USERS["viewer"][1], "new_password": "new-password-1"})
    assert res.status_code == 204
    client.post("/api/auth/logout")
    assert login(client, "viewer").status_code == 401
    assert login(client, "viewer", "new-password-1").status_code == 200


def test_change_password_needs_login(env):
    client, _ = env
    res = client.post("/api/auth/change-password", json={"current_password": "a", "new_password": "b" * 10})
    assert res.status_code == 401


# ---------------------------------------------------------------- admin endpoints: who may use them

@pytest.mark.parametrize("username", ["viewer", "alice"])
def test_admin_endpoints_are_403_for_non_admins(env, username):
    client, _ = env
    login(client, username)
    calls = [
        ("get", "/api/admin/users", None),
        ("post", "/api/admin/users", {"username": "bob", "full_name": "Bob", "role": "viewer",
                                      "password": "bob-pass-12"}),
        ("patch", "/api/admin/users/viewer", {"role": "admin"}),
        ("post", "/api/admin/users/viewer/reset-password", {"password": "new-password-1"}),
    ]
    for method, url, body in calls:
        res = getattr(client, method)(url, **({"json": body} if body is not None else {}))
        assert res.status_code == 403 and res.json() == NOT_ADMIN, (method, url)


def test_admin_endpoints_need_login(env):
    client, _ = env
    assert client.get("/api/admin/users").status_code == 401


def test_admin_lists_users_sorted(env):
    client, _ = env
    as_admin(client)
    res = client.get("/api/admin/users")
    assert res.status_code == 200
    listed = res.json()
    assert [u["username"] for u in listed] == ["admin", "alice", "viewer"]
    assert set(listed[0]) == {"username", "full_name", "role", "is_active", "created_at", "created_by",
                              "last_login"}
    assert listed[0]["is_active"] is True and "T" in listed[0]["created_at"]
    assert listed[0]["last_login"] is not None and listed[1]["last_login"] is None


# ---------------------------------------------------------------- create

def test_create_user_then_login(env):
    client, _ = env
    as_admin(client)
    res = client.post("/api/admin/users", json={"username": "Bob.Smith", "full_name": "Bob Smith",
                                                "role": "viewer", "password": "bob-pass-12"})
    assert res.status_code == 201, res.text
    user = res.json()
    assert user["username"] == "bob.smith" and user["role"] == "viewer" and user["is_active"] is True
    assert user["created_by"] == "admin" and user["last_login"] is None
    client.post("/api/auth/logout")
    res = login(client, "bob.smith", "bob-pass-12")
    assert res.json() == {"username": "bob.smith", "full_name": "Bob Smith", "role": "viewer"}


def test_create_duplicate_is_409(env):
    client, _ = env
    as_admin(client)
    res = client.post("/api/admin/users", json={"username": "ALICE", "full_name": "Other",
                                                "role": "viewer", "password": "some-pass-1"})
    assert res.status_code == 409 and res.json() == {"detail": "User 'alice' already exists"}


@pytest.mark.parametrize("body", [
    {"username": "ab", "role": "viewer", "password": "long-enough-1"},            # too short
    {"username": "a" * 51, "role": "viewer", "password": "long-enough-1"},        # too long
    {"username": "bob smith", "role": "viewer", "password": "long-enough-1"},     # space
    {"username": "bob@x", "role": "viewer", "password": "long-enough-1"},         # bad character
    {"username": "bob", "role": "superuser", "password": "long-enough-1"},        # bad role
    {"username": "bob", "role": "viewer", "password": "short"},                   # short password
    {"username": "bob", "role": "viewer", "password": "x" * 73},                  # over bcrypt's 72 bytes
])
def test_create_validation_is_400(env, body):
    client, users = env
    as_admin(client)
    res = client.post("/api/admin/users", json={"full_name": "Bob", **body})
    assert res.status_code == 400 and isinstance(res.json()["detail"], str)
    assert len(users.users) == 3


# ---------------------------------------------------------------- change (PATCH)

def test_patch_user(env):
    client, _ = env
    as_admin(client)
    res = client.patch("/api/admin/users/alice", json={"full_name": "Alice A.", "role": "viewer"})
    assert res.status_code == 200
    assert res.json()["full_name"] == "Alice A." and res.json()["role"] == "viewer"
    res = client.patch("/api/admin/users/ALICE", json={"is_active": False})
    assert res.status_code == 200 and res.json()["is_active"] is False
    assert login(client, "alice").status_code == 403
    login(client, "admin")
    assert client.patch("/api/admin/users/alice", json={"is_active": True}).json()["is_active"] is True
    assert login(client, "alice").status_code == 200


def test_patch_unknown_user_is_404_and_bad_role_400(env):
    client, _ = env
    as_admin(client)
    assert client.patch("/api/admin/users/nobody", json={"role": "viewer"}).status_code == 404
    assert client.patch("/api/admin/users/alice", json={"role": "boss"}).status_code == 400


def test_admin_cannot_demote_or_deactivate_themself(env):
    client, users = env
    users.create(username="admin2", full_name="Second", role="admin", password_hash="x", created_by="t")
    as_admin(client)
    for change in ({"role": "uploader"}, {"is_active": False}):
        res = client.patch("/api/admin/users/admin", json=change)
        assert res.status_code == 400
        assert res.json() == {"detail": "You cannot remove your own admin access"}
    assert users.get("admin")["role"] == "admin" and users.get("admin")["is_active"]
    # changing their own name is fine
    assert client.patch("/api/admin/users/admin", json={"full_name": "Boss"}).status_code == 200


def test_last_active_admin_rule(env, monkeypatch):
    client, users = env
    users.create(username="admin2", full_name="Second", role="admin", password_hash="x", created_by="t")
    as_admin(client)
    # two active admins: the other one can be demoted / deactivated
    assert client.patch("/api/admin/users/admin2", json={"role": "uploader"}).status_code == 200
    assert client.patch("/api/admin/users/admin2", json={"role": "admin"}).status_code == 200
    assert client.patch("/api/admin/users/admin2", json={"is_active": False}).status_code == 200
    assert users.count_active_admins() == 1
    # an inactive admin can be changed freely (it is not an active admin)
    assert client.patch("/api/admin/users/admin2", json={"role": "viewer"}).status_code == 200
    users.update("admin2", role="admin", is_active=True)
    # if the database says only one active admin is left (e.g. another admin was disabled at the
    # same moment), the change is refused
    monkeypatch.setattr(users, "count_active_admins", lambda: 1)
    for change in ({"role": "viewer"}, {"is_active": False}):
        res = client.patch("/api/admin/users/admin2", json=change)
        assert res.status_code == 400 and res.json() == {"detail": "At least one active admin is needed"}
    assert users.get("admin2")["role"] == "admin" and users.get("admin2")["is_active"]


# ---------------------------------------------------------------- reset password

def test_reset_password_then_login(env):
    client, _ = env
    as_admin(client)
    url = "/api/admin/users/alice/reset-password"
    assert client.post(url, json={"password": "short"}).status_code == 400
    assert client.post("/api/admin/users/nobody/reset-password",
                       json={"password": "long-enough-1"}).status_code == 404
    res = client.post(url, json={"password": "fresh-password-1"})
    assert res.status_code == 204
    assert login(client, "alice").status_code == 401
    assert login(client, "alice", "fresh-password-1").status_code == 200


def test_there_is_no_delete(env):
    client, users = env
    as_admin(client)
    assert client.delete("/api/admin/users/alice").status_code in (404, 405)
    assert users.get("alice") is not None


# ---------------------------------------------------------------- roles on the upload endpoints

@pytest.mark.parametrize("username, allowed", [("admin", True), ("alice", True), ("viewer", False)])
def test_who_can_check_and_send(env, username, allowed):
    client, _ = env
    login(client, username)
    res = client.post("/api/uploads/check", data={"source": "products"},
                      files={"file": ("p.xlsx", xlsx_bytes(product_rows(5)), "application/octet-stream")})
    if not allowed:
        assert res.status_code == 403
        assert client.post("/api/uploads/x/send").status_code == 403
        assert client.get("/api/uploads/log").status_code == 200      # read-only is fine
        return
    assert res.status_code == 200 and res.json()["status"] == "OK"
    sent = client.post(f"/api/uploads/{res.json()['check_id']}/send")
    assert sent.status_code == 200
    assert client.get("/api/uploads/log").json()[0]["uploaded_by"] == username
