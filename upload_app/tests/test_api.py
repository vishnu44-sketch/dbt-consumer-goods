"""API tests: temp input/staging folders and an in-memory upload log (no Oracle, real files untouched)."""

import hashlib
import io
import json
from pathlib import Path

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from tests.conftest import SOURCE_IDS, TEST_USERS, make_source_registry, make_user_store, product_rows

from backend.log_store import MemoryLogStore
from backend.main import create_app
from backend.settings import Settings


def xlsx_bytes(rows):
    buf = io.BytesIO()
    pd.DataFrame(rows).to_excel(buf, index=False)
    return buf.getvalue()


@pytest.fixture
def env(tmp_path):
    settings = Settings(
        input_dir=tmp_path / "input_data",
        staging_dir=tmp_path / "staging",
        jwt_secret="test-secret-that-is-long-enough-for-hs256",
        ui_dir=tmp_path / "no_ui",   # the real frontend/out is not used by the API tests
    )
    store = MemoryLogStore()
    app = create_app(settings=settings, log_store=store, user_store=make_user_store(),
                     source_registry=make_source_registry())
    with TestClient(app) as client:
        yield client, settings, store


def login(client, username="alice", password=None):
    password = password or TEST_USERS[username][1]
    res = client.post("/api/auth/login", json={"username": username, "password": password})
    assert res.status_code == 200, res.text
    return res.json()


def check(client, data, name="products_new.xlsx", source="products"):
    return client.post("/api/uploads/check", data={"source": source},
                       files={"file": (name, data, "application/octet-stream")})


# ---------------------------------------------------------------- auth

def test_login_sets_cookie_and_me_works(env):
    client, _, _ = env
    assert client.get("/api/auth/me").status_code == 401
    user = login(client)
    assert user == {"username": "alice", "full_name": "Alice", "role": "uploader"}
    assert any(c.name for c in client.cookies.jar)
    assert client.get("/api/auth/me").json() == user


def test_viewer_role_and_logout(env):
    client, _, _ = env
    assert login(client, "viewer")["role"] == "viewer"
    res = check(client, xlsx_bytes(product_rows(5)))
    assert res.status_code == 403
    assert isinstance(res.json()["detail"], str)
    assert client.get("/api/uploads/log").status_code == 200  # viewers may read the log
    assert client.post("/api/auth/logout").status_code in (200, 204)
    assert client.get("/api/auth/me").status_code == 401


def test_empty_login_is_rejected(env):
    client, _, _ = env
    res = client.post("/api/auth/login", json={"username": "", "password": ""})
    assert res.status_code == 401
    assert res.json() == {"detail": "Wrong username or password"}


def test_endpoints_need_login(env):
    client, _, _ = env
    assert client.get("/api/uploads/log").status_code == 401
    assert check(client, b"x").status_code == 401


# ---------------------------------------------------------------- sources

def test_sources(env):
    client, _, _ = env
    login(client)
    sources = client.get("/api/sources").json()
    assert sorted(s["id"] for s in sources) == sorted(SOURCE_IDS)
    assert all(s["columns"] for s in sources)
    products = next(s for s in sources if s["id"] == "products")
    assert set(products) == {"id", "name", "description", "format", "table", "columns"}
    assert (products["name"], products["format"], products["table"]) == ("Products", "xlsx", "BRZ_PRODUCTS")
    assert [c["name"] for c in products["columns"]] == ["sku_id", "product_name", "category", "pack_size",
                                                        "mrp", "shelf_life_days", "is_active"]
    assert products["columns"][4] == {"name": "mrp", "type": "number", "required": True, "description": "",
                                      "precision": 12, "scale": 2}


# ---------------------------------------------------------------- check + send

def test_check_then_send_replaces_and_archives(env):
    client, settings, store = env
    login(client)
    old = xlsx_bytes(product_rows(5))
    settings.input_dir.mkdir(parents=True)
    (settings.input_dir / "products.xlsx").write_bytes(old)

    new = xlsx_bytes(product_rows(20))
    res = check(client, new)
    assert res.status_code == 200, res.text
    result = res.json()
    assert result["status"] == "OK", result
    assert result["source"] == "products"
    assert result["file_name"] == "products_new.xlsx"
    assert result["size_bytes"] == len(new)
    assert result["duplicate_of"] is None
    assert result["summary"]["rows"] == 20
    staged = list(settings.staging_dir.glob(f"{result['check_id']}.*"))
    assert any(p.suffix == ".xlsx" for p in staged)

    res = client.post(f"/api/uploads/{result['check_id']}/send")
    assert res.status_code == 200, res.text
    sent = res.json()
    assert sent["stored_name"] == "products.xlsx"
    assert Path(sent["stored_path"]) == settings.input_dir / "products.xlsx"
    assert (settings.input_dir / "products.xlsx").read_bytes() == new
    archived = settings.input_dir / "archive" / sent["archived_as"]
    assert archived.read_bytes() == old
    assert sent["archived_as"].endswith("_products.xlsx")
    assert isinstance(sent["log_id"], int)
    assert not list(settings.staging_dir.glob(f"{result['check_id']}.xlsx"))

    log = client.get("/api/uploads/log?limit=10").json()
    assert len(log) == 1
    entry = log[0]
    assert entry["id"] == sent["log_id"]
    assert entry["source"] == "products"
    assert entry["original_name"] == "products_new.xlsx"
    assert entry["stored_name"] == "products.xlsx"
    assert entry["uploaded_by"] == "alice"
    assert entry["row_count"] == 20
    assert entry["status"] == "OK"
    assert "T" in entry["uploaded_at"]
    assert store.rows[0]["file_hash"] == hashlib.sha256(new).hexdigest()

    # a second send of the same check is no longer possible
    res = client.post(f"/api/uploads/{result['check_id']}/send")
    assert res.status_code == 404


def test_send_without_previous_file_has_no_archive(env):
    client, settings, _ = env
    login(client)
    result = check(client, xlsx_bytes(product_rows(5))).json()
    sent = client.post(f"/api/uploads/{result['check_id']}/send").json()
    assert sent["archived_as"] is None
    assert (settings.input_dir / "products.xlsx").exists()


def test_same_file_again_is_not_flagged_but_hash_is_logged(env):
    client, settings, store = env
    login(client)
    data = xlsx_bytes(product_rows(5))
    first = check(client, data).json()
    client.post(f"/api/uploads/{first['check_id']}/send")
    again = check(client, data, name="copy.xlsx").json()
    assert again["duplicate_of"] is None
    assert again["status"] == "OK" and again["warnings"] == []
    client.post(f"/api/uploads/{again['check_id']}/send")
    assert [r["file_hash"] for r in store.rows] == [hashlib.sha256(data).hexdigest()] * 2


def test_row_level_problems_pass_and_extra_column_warns(env):
    client, _, _ = env
    login(client)
    rows = product_rows(10)
    rows[0]["is_active"] = "Yes"
    rows[1]["product_name"] = None
    rows.append(dict(rows[2]))
    res = check(client, xlsx_bytes(rows)).json()
    assert res["status"] == "OK" and res["warnings"] == [] and res["errors"] == []

    for r in rows:
        r["notes"] = "x"
    res = check(client, xlsx_bytes(rows)).json()
    assert res["status"] == "WARNING"
    assert res["columns"]["extra"] == ["notes"]


def test_refused_file_is_logged_but_not_kept_on_disk(env):
    client, settings, store = env
    login(client)
    res = check(client, b"sku_id,product_name\nSKU001,Soap\n", name="fake.xlsx")
    assert res.status_code == 200
    result = res.json()
    assert result["status"] == "REFUSED"
    # no rejected\ folder or file is written, and the uploaded file is not left in staging
    assert not (settings.input_dir / "rejected").exists()
    assert not any(settings.input_dir.rglob("*fake*"))
    assert [p.name for p in Path(settings.staging_dir).glob(f"{result['check_id']}.*")] == \
        [f"{result['check_id']}.json"]   # only the small check result, so Send can say why
    # the log entry is still written, with the full check result
    entry = store.rows[-1]
    assert entry["status"] == "REFUSED" and entry["original_name"] == "fake.xlsx"
    assert entry["stored_name"] is None
    assert json.loads(entry["result_json"])["status"] == "REFUSED"
    assert not (settings.input_dir / "products.xlsx").exists()

    res = client.post(f"/api/uploads/{result['check_id']}/send")
    assert res.status_code == 400
    assert isinstance(res.json()["detail"], str)


def test_unknown_check_is_404_with_message(env):
    client, _, _ = env
    login(client)
    res = client.post("/api/uploads/does-not-exist/send")
    assert res.status_code == 404
    assert res.json()["detail"] == "This check has expired. Please check the file again."


def test_expired_check_is_404(env):
    client, settings, _ = env
    login(client)
    result = check(client, xlsx_bytes(product_rows(5))).json()
    settings.check_ttl_seconds = 0
    res = client.post(f"/api/uploads/{result['check_id']}/send")
    assert res.status_code == 404


def test_unknown_source_is_400(env):
    client, _, _ = env
    login(client)
    res = check(client, xlsx_bytes(product_rows(5)), source="nope")
    assert res.status_code == 400
    assert res.json()["detail"] == "Unknown source 'nope'"


def test_too_big_upload_is_413(env):
    client, settings, _ = env
    login(client)
    settings.max_upload_bytes = 1000
    res = check(client, b"PK\x03\x04" + b"x" * 5000)
    assert res.status_code == 413
    assert isinstance(res.json()["detail"], str)


def test_log_is_newest_first_and_limited(env):
    client, _, _ = env
    login(client)
    for n in (3, 4, 5):
        r = check(client, xlsx_bytes(product_rows(n))).json()
        client.post(f"/api/uploads/{r['check_id']}/send")
    log = client.get("/api/uploads/log?limit=2").json()
    assert [e["row_count"] for e in log] == [5, 4]


# ---------------------------------------------------------------- one server: API under /api, web page at /

def ui_client(tmp_path, ui_dir):
    settings = Settings(input_dir=tmp_path / "input_data", staging_dir=tmp_path / "staging",
                        jwt_secret="test-secret-that-is-long-enough-for-hs256", ui_dir=ui_dir)
    return TestClient(create_app(settings=settings, log_store=MemoryLogStore(), user_store=make_user_store(),
                                 source_registry=make_source_registry()))


def test_old_api_paths_without_prefix_are_gone(env):
    client, _, _ = env
    assert client.post("/auth/login", json={"username": "a", "password": "b"}).status_code in (404, 405)
    res = client.get("/api/no-such-thing")
    assert res.status_code == 404 and res.json()["detail"] == "Not Found"


def test_exported_page_is_served_next_to_the_api(tmp_path):
    out = tmp_path / "out"
    for page in ("", "login/", "upload/", "log/"):
        (out / page).mkdir(parents=True, exist_ok=True)
        (out / page / "index.html").write_text(f"<html>page {page or 'home'}</html>", encoding="utf-8")
    (out / "404.html").write_text("<html>not found page</html>", encoding="utf-8")
    with ui_client(tmp_path, out) as client:
        home = client.get("/", follow_redirects=False)
        assert home.status_code == 307 and home.headers["location"] == "/upload/"
        assert "page upload/" in client.get("/").text
        for page in ("login", "upload", "log"):
            res = client.get(f"/{page}/")
            assert res.status_code == 200 and f"page {page}/" in res.text
            assert client.get(f"/{page}").status_code == 200        # redirected to /<page>/
        missing = client.get("/no-such-page/")
        assert missing.status_code == 404 and "not found page" in missing.text
        assert client.get("/api/no-such-thing").json()["detail"] == "Not Found"   # JSON, not the page
        login(client)
        assert client.get("/api/auth/me").json()["username"] == "alice"


def test_missing_export_gives_a_build_hint(tmp_path):
    with ui_client(tmp_path, tmp_path / "not_built") as client:
        res = client.get("/")
        assert res.status_code == 200 and "npm run build" in res.text
        login(client)
        assert client.get("/api/sources").status_code == 200
