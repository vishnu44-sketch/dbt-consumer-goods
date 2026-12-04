"""Upload sources from the Oracle data dictionary (faked in memory), the template download, and the
generic check for a table nobody wrote code for."""

import io
import json
from datetime import datetime, timedelta

import pandas as pd
import pytest
from fastapi.testclient import TestClient
from openpyxl import load_workbook

from backend.catalog import Catalog
from backend.log_store import MemoryLogStore
from backend.main import create_app
from backend.settings import Settings
from backend.sources import (MemoryMetadataProvider, SourceRegistry, SourcesUnavailable, build_sources,
                             column_meta as c, map_column, table_meta as t)
from tests.conftest import (SOURCE_IDS, TEST_USERS, fake_bronze_tables, make_source_registry,
                            make_user_store, product_rows)

import validators


def new_table():
    """A table created in Oracle after the app was written: CREATE TABLE BRZ_ZZ_NEW (...)."""
    return t("BRZ_ZZ_NEW", [c("CODE", "VARCHAR2", 10), c("AMOUNT", "NUMBER", precision=8, scale=2),
                            c("ORDER_DATE", "DATE"),
                            c("LOADED_AT", "TIMESTAMP(6)", scale=6, char_used=None)])


def new_rows(n=10):
    return [{"code": f"C{i:03d}", "amount": 10.5 * i, "order_date": datetime(2025, 5, 1) + timedelta(days=i)}
            for i in range(1, n + 1)]


def xlsx_bytes(rows, columns=None):
    buf = io.BytesIO()
    pd.DataFrame(rows, columns=columns).to_excel(buf, index=False)
    return buf.getvalue()


def write_manifest(path, sources):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"nodes": {}, "sources": sources}), encoding="utf-8")


def dbt_source(name, description="", columns=None):
    return {"source_name": "bronze", "name": name, "identifier": name, "description": description,
            "columns": {k: {"name": k, "description": v} for k, v in (columns or {}).items()}}


# ---------------------------------------------------------------- discovery

def test_prefix_filter_ids_names_and_loaded_at_excluded():
    tables = fake_bronze_tables() + [t("SLV_PRODUCTS", [c("SKU_ID", "VARCHAR2", 20)]),
                                     t("XBRZ_OTHER", [c("A", "VARCHAR2", 5)])]
    sources = build_sources(tables)
    assert sorted(s["id"] for s in sources) == sorted(SOURCE_IDS)
    by_id = {s["id"]: s for s in sources}
    assert by_id["sales_orders"]["name"] == "Sales orders"
    assert by_id["production_batches"]["name"] == "Production batches"
    assert by_id["sales_orders"]["table"] == "BRZ_SALES_ORDERS"
    assert all(s["format"] == "xlsx" for s in sources)
    for s in sources:
        assert "loaded_at" not in [col["name"] for col in s["columns"]]
    assert [col["name"] for col in by_id["inventory"]["columns"]] == [
        "warehouse_id", "sku_id", "batch_id", "snapshot_date", "qty_on_hand"]


def test_table_with_only_loaded_at_or_unsafe_name_is_skipped():
    sources = build_sources([t("BRZ_EMPTY", [c("LOADED_AT", "TIMESTAMP(6)")]),
                             t("BRZ_A$B", [c("X", "VARCHAR2", 5)])])
    assert sources == []


def test_type_mapping():
    assert map_column(c("A", "VARCHAR2", 20)) == {"name": "a", "type": "text", "required": True,
                                                  "description": "", "max_length": 20, "length_unit": "byte"}
    assert map_column(c("A", "VARCHAR2", 20, char_used="C"))["length_unit"] == "char"
    assert map_column(c("A", "NVARCHAR2", 20, char_used="C"))["length_unit"] == "char"
    assert map_column(c("A", "CHAR", 1))["max_length"] == 1
    assert map_column(c("A", "NUMBER", precision=12, scale=2)) == {
        "name": "a", "type": "number", "required": True, "description": "", "precision": 12, "scale": 2}
    plain = map_column(c("A", "NUMBER"))
    assert plain["type"] == "number" and "precision" not in plain and "scale" not in plain
    assert map_column(c("A", "FLOAT", precision=126))["type"] == "number"
    assert "precision" not in map_column(c("A", "FLOAT", precision=126))   # binary precision: no limit
    for dtype in ("DATE", "TIMESTAMP(6)", "TIMESTAMP(6) WITH TIME ZONE"):
        assert map_column(c("A", dtype))["type"] == "date"
    assert map_column(c("A", "CLOB"))["type"] == "text"
    assert "max_length" not in map_column(c("A", "CLOB"))


def test_descriptions_dbt_then_oracle_comment_then_default(tmp_path):
    tables = [t("BRZ_PRODUCTS", [c("SKU_ID", "VARCHAR2", 20, comment="Oracle sku comment"),
                                 c("MRP", "NUMBER", precision=12, scale=2, comment="Oracle mrp comment")],
                comment="Oracle table comment"),
              t("BRZ_COMMENTED", [c("A", "VARCHAR2", 5, comment="Column A")], comment="From Oracle"),
              t("BRZ_PLAIN", [c("A", "VARCHAR2", 5)])]
    manifest = tmp_path / "manifest.json"
    write_manifest(manifest, {"source.x.bronze.brz_products": dbt_source(
        "brz_products", "Products from dbt.", {"sku_id": "SKU from dbt."})})
    registry = SourceRegistry(MemoryMetadataProvider(tables), manifest_path=manifest)
    by_id = {s["id"]: s for s in registry.sources()}
    products = by_id["products"]
    assert products["description"] == "Products from dbt."
    assert [col["description"] for col in products["columns"]] == ["SKU from dbt.", "Oracle mrp comment"]
    assert by_id["commented"]["description"] == "From Oracle"
    assert by_id["commented"]["columns"][0]["description"] == "Column A"
    assert by_id["plain"]["description"] == "Upload file for table BRZ_PLAIN"
    assert by_id["plain"]["columns"][0]["description"] == ""
    # dbt sources first (dbt order), then new tables alphabetically
    assert [s["id"] for s in registry.sources()] == ["products", "commented", "plain"]


def test_dbt_order_is_kept(tmp_path):
    manifest = tmp_path / "manifest.json"
    write_manifest(manifest, {f"source.x.bronze.brz_{sid}": dbt_source(f"brz_{sid}", "d") for sid in SOURCE_IDS})
    registry = make_source_registry(manifest_path=manifest)
    assert [s["id"] for s in registry.sources()] == SOURCE_IDS


# ---------------------------------------------------------------- cache and fallback

def test_cache_refresh_and_last_good_list():
    registry = make_source_registry()
    provider = registry.provider
    assert len(registry.sources()) == 5
    assert len(registry.sources()) == 5
    assert provider.calls == 1                       # cached
    provider.add(new_table())
    assert len(registry.sources()) == 5              # still cached ...
    assert len(registry.sources(refresh=True)) == 6  # ... unless asked to read again
    provider.down = True
    registry.ttl = 0
    assert len(registry.sources(refresh=True)) == 6  # Oracle down: the last good list


def test_no_list_yet_and_oracle_down_raises():
    registry = make_source_registry()
    registry.provider.down = True
    with pytest.raises(SourcesUnavailable, match="Could not read the upload sources"):
        registry.sources()


def test_unknown_id_reads_again_once():
    registry = make_source_registry()
    registry.sources()
    registry.provider.add(new_table())
    registry._loaded_at -= 10                        # cache a little older
    assert registry.get("zz_new")["table"] == "BRZ_ZZ_NEW"


# ---------------------------------------------------------------- API: new source, template, check

@pytest.fixture
def api(tmp_path):
    settings = Settings(input_dir=tmp_path / "input_data", staging_dir=tmp_path / "staging",
                        jwt_secret="test-secret-that-is-long-enough-for-hs256", ui_dir=tmp_path / "no_ui",
                        dbt_target_dir=tmp_path / "no_target")
    registry = make_source_registry()
    app = create_app(settings=settings, log_store=MemoryLogStore(), user_store=make_user_store(),
                     source_registry=registry)
    with TestClient(app) as client:
        client.registry = registry
        yield client


def login(client, username="alice"):
    res = client.post("/api/auth/login", json={"username": username, "password": TEST_USERS[username][1]})
    assert res.status_code == 200, res.text


def check(client, data, source, name="file.xlsx"):
    return client.post("/api/uploads/check", data={"source": source},
                       files={"file": (name, data, "application/octet-stream")})


def test_new_table_appears_without_code_change(api):
    login(api)
    assert "zz_new" not in [s["id"] for s in api.get("/api/sources").json()]
    api.registry.provider.add(new_table())
    sources = api.get("/api/sources?refresh=true").json()
    new = next(s for s in sources if s["id"] == "zz_new")
    assert new["name"] == "Zz new"
    assert new["description"] == "Upload file for table BRZ_ZZ_NEW"
    assert [(col["name"], col["type"]) for col in new["columns"]] == [
        ("code", "text"), ("amount", "number"), ("order_date", "date")]

    ok = check(api, xlsx_bytes(new_rows()), "zz_new").json()
    assert ok["status"] == "OK", ok
    assert (ok["summary"]["min_date"], ok["summary"]["max_date"]) == ("2025-05-02", "2025-05-11")
    sent = api.post(f"/api/uploads/{ok['check_id']}/send").json()
    assert sent["stored_name"] == "zz_new.xlsx"

    rows = [{k: v for k, v in r.items() if k != "amount"} for r in new_rows()]
    refused = check(api, xlsx_bytes(rows), "zz_new").json()
    assert refused["status"] == "REFUSED" and refused["columns"]["missing"] == ["amount"]

    api.registry.provider.drop("BRZ_ZZ_NEW")
    assert "zz_new" not in [s["id"] for s in api.get("/api/sources?refresh=true").json()]
    assert check(api, xlsx_bytes(new_rows()), "zz_new").status_code == 400


def test_generic_check_of_a_new_table(api):
    login(api)
    api.registry.provider.add(new_table())
    cols = ["code", "amount", "order_date"]

    def run(rows, columns=None):
        return check(api, xlsx_bytes(rows, columns), "zz_new").json()

    extra = [dict(r, note="x") for r in new_rows()]
    res = run(extra)
    assert res["status"] == "WARNING" and res["columns"]["extra"] == ["note"]

    res = run(new_rows(), columns=["amount", "code", "order_date"])
    assert res["status"] == "WARNING" and [w["check"] for w in res["warnings"]] == ["column_order"]

    rows = new_rows()
    rows[2]["amount"] = "twelve"
    res = run(rows, cols)
    assert res["status"] == "REFUSED" and res["errors"][0]["check"] == "number_format"
    assert res["errors"][0]["row"] == 4

    rows = new_rows()
    rows[0]["code"] = "X" * 11                      # VARCHAR2(10)
    res = run(rows, cols)
    assert res["status"] == "REFUSED" and res["errors"][0]["check"] == "text_length"

    rows = new_rows()
    rows[1]["order_date"] = "someday"
    res = run(rows, cols)
    assert res["status"] == "REFUSED" and res["errors"][0]["check"] == "date_format"

    rows = new_rows()
    rows[1]["amount"] = 1234567.5                   # NUMBER(8,2): at most 6 digits before the point
    res = run(rows, cols)
    assert res["status"] == "REFUSED" and "too large" in res["errors"][0]["message"]


def test_template_download(api):
    login(api, "viewer")                            # any logged-in user
    res = api.get("/api/sources/sales_orders/template")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith(
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")
    assert res.headers["content-disposition"] == 'attachment; filename="sales_orders_template.xlsx"'
    wb = load_workbook(io.BytesIO(res.content))
    assert wb.sheetnames == ["sales_orders"]
    ws = wb["sales_orders"]
    rows = list(ws.iter_rows(values_only=True))
    expected = ["order_id", "line_no", "distributor_id", "sku_id", "order_date", "ship_date",
                "qty", "unit_price", "discount_pct"]
    assert rows == [tuple(expected)]               # header only: no types, no data
    assert ws["A1"].font.b

    # a template filled in with data checks OK
    df = pd.read_excel(io.BytesIO(res.content))
    assert list(df.columns) == expected and len(df) == 0


def test_template_of_new_table_and_404_and_login(api):
    assert api.get("/api/sources/products/template").status_code == 401
    login(api)
    assert api.get("/api/sources/nope/template").status_code == 404
    api.registry.provider.add(new_table())
    api.get("/api/sources?refresh=true")
    res = api.get("/api/sources/zz_new/template")
    assert res.status_code == 200
    ws = load_workbook(io.BytesIO(res.content)).active
    assert [cell.value for cell in ws[1]] == ["code", "amount", "order_date"]
    assert ws.max_row == 1


def test_every_template_matches_its_source_and_checks_columns(api):
    login(api)
    for source in api.get("/api/sources").json():
        res = api.get(f"/api/sources/{source['id']}/template")
        header = [cell.value for cell in load_workbook(io.BytesIO(res.content)).active[1]]
        assert header == [col["name"] for col in source["columns"]]
        # header only -> refused only because there are no rows, never for the columns
        result = check(api, res.content, source["id"], name="t.xlsx").json()
        assert result["columns"]["missing"] == [] and result["columns"]["extra"] == []
        assert [e["check"] for e in result["errors"]] == ["empty_file"]


def test_sources_503_when_oracle_never_answered(api):
    login(api)
    api.registry.provider.down = True
    res = api.get("/api/sources")
    assert res.status_code == 503
    assert "Could not read the upload sources" in res.json()["detail"]
    assert check(api, xlsx_bytes(product_rows(3)), "products").status_code == 503


# ---------------------------------------------------------------- data catalog

def test_catalog_lists_bronze_table_not_in_dbt(tmp_path):
    from tests.test_catalog import FakeCounter, write_artifacts

    target = tmp_path / "target"
    write_artifacts(target)                     # dbt knows BRZ_SALES and BRZ_PRODUCTS
    registry = make_source_registry(tables=[
        t("BRZ_SALES", [c("SKU_ID", "VARCHAR2", 50)]),
        t("BRZ_ZZ_NEW", new_table()["columns"], comment="ignored, dbt text wins")])
    settings = Settings(input_dir=tmp_path / "in", staging_dir=tmp_path / "st", ui_dir=tmp_path / "no_ui",
                        jwt_secret="test-secret-that-is-long-enough-for-hs256", log_store="memory",
                        dbt_target_dir=target)
    app = create_app(settings=settings, log_store=MemoryLogStore(), user_store=make_user_store(),
                     source_registry=registry)
    app.state.catalog = Catalog(target, row_counter=FakeCounter(), source_registry=registry)
    with TestClient(app) as client:
        login(client, "viewer")
        layers = {l["id"]: l["table_count"] for l in client.get("/api/catalog/layers").json()}
        assert layers["bronze"] == 3
        bronze = client.get("/api/catalog/layers/bronze/tables").json()
        assert [b["name"] for b in bronze] == ["BRZ_PRODUCTS", "BRZ_SALES", "BRZ_ZZ_NEW"]
        new = bronze[2]
        assert new["description"] == "New table - not yet modelled in dbt"
        assert new["model"] == "brz_zz_new" and new["column_count"] == 4
        detail = client.get("/api/catalog/tables/brz_zz_new").json()
        assert [(col["name"], col["type"]) for col in detail["columns"]] == [
            ("code", "VARCHAR2"), ("amount", "NUMBER"), ("order_date", "DATE"), ("loaded_at", "TIMESTAMP")]
        assert detail["layer"] == "bronze" and detail["depends_on"] == [] and detail["table_rules"] == []
        # the dbt description still wins for a table dbt knows
        assert client.get("/api/catalog/tables/BRZ_SALES").json()["description"] == "Sales as received."

        registry.provider.down = True            # Oracle down later: last good list, nothing breaks
        registry.ttl = 0
        assert len(client.get("/api/catalog/layers/bronze/tables").json()) == 3


def test_catalog_without_oracle_lists_dbt_tables_only(tmp_path):
    from tests.test_catalog import FakeCounter, write_artifacts

    target = tmp_path / "target"
    write_artifacts(target)
    registry = make_source_registry()
    registry.provider.down = True
    cat = Catalog(target, row_counter=FakeCounter(), source_registry=registry)
    assert sorted(n for n, e in cat.tables().items() if e["layer"] == "bronze") == ["BRZ_PRODUCTS", "BRZ_SALES"]


def test_validators_package_has_no_per_source_modules():
    import importlib.util

    for sid in SOURCE_IDS:
        assert importlib.util.find_spec(f"validators.{sid}") is None
    assert callable(validators.validate)
