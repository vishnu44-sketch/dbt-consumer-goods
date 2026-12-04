"""Data catalog API: small fake dbt artifacts in tmp_path and a fake row counter (no Oracle)."""

import json
import os
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from backend.catalog import Catalog
from backend.log_store import MemoryLogStore
from backend.main import create_app
from backend.settings import Settings
from tests.conftest import TEST_USERS, make_user_store

REAL_TARGET = Path(__file__).resolve().parent.parent.parent / "dbt_project" / "target"
P = "model.demo."
NOT_RUN = {"status": "not_run", "failures": None, "message": None}


def col(name, desc=""):
    return {"name": name, "description": desc}


def model(name, path, columns=(), materialized="table", deps=(), desc=""):
    return {"resource_type": "model", "name": name, "alias": name, "path": path,
            "description": desc, "config": {"materialized": materialized},
            "columns": {c["name"]: c for c in columns}, "depends_on": {"nodes": list(deps)}}


def make_test(name, kind, kwargs, attached=None, column=None, desc="", severity="ERROR", deps=()):
    return {"resource_type": "test", "name": name, "attached_node": attached, "column_name": column,
            "description": desc, "config": {"severity": severity},
            "test_metadata": {"name": kind, "kwargs": kwargs, "namespace": None},
            "depends_on": {"nodes": list(deps)}}


def cat_item(table, columns):
    return {"metadata": {"name": table, "type": "BASE TABLE"},
            "columns": {c: {"name": c, "type": t, "index": i + 1} for i, (c, t) in enumerate(columns)}}


def fake_manifest():
    nodes = {
        P + "int_sales_checked": model("int_sales_checked", "silver\\intermediate\\int_sales_checked.sql",
                                       materialized="ephemeral",
                                       deps=["source.demo.bronze.brz_sales", P + "slv_products"]),
        P + "slv_sales": model("slv_sales", "silver\\clean\\slv_sales.sql",
                               [col("order_id", "Order key."), col("qty", "Quantity ordered."),
                                col("is_paid", "Y or N.")],
                               deps=[P + "int_sales_checked"], desc="Valid sales lines."),
        P + "slv_products": model("slv_products", "silver/clean/slv_products.sql", [col("sku_id", "SKU.")]),
        P + "slv_sales_rejected": model("slv_sales_rejected", "silver/rejected/slv_sales_rejected.sql",
                                        deps=[P + "int_sales_checked"]),
        P + "fct_sales": model("fct_sales", "gold/facts/fct_sales.sql", [col("sku_id")],
                               deps=[P + "slv_sales", P + "dim_product"]),
        P + "dim_product": model("dim_product", "gold/dims/dim_product.sql", [col("sku_id")]),
        P + "rpt_top": model("rpt_top", "gold/reports/rpt_top.sql"),
        P + "dim_date": model("dim_date", "gold/dims/dim_date.sql"),
        "test.demo.nn": make_test("not_null_slv_sales_order_id", "not_null", {"column_name": "order_id"},
                                  P + "slv_sales", "order_id"),
        "test.demo.av": make_test("accepted_values_slv_sales_is_paid__Y__N", "accepted_values",
                                  {"column_name": "is_paid", "values": ["Y", "N"]}, P + "slv_sales", "is_paid"),
        "test.demo.r001": make_test("R001_qty_greater_than_0_silver", "expression_is_true",
                                    {"expression": "qty > 0"}, P + "slv_sales",
                                    desc="R001 - Quantity must be greater than 0."),
        "test.demo.uc": make_test("unique_combination_slv_sales_order_id__qty", "unique_combination",
                                  {"columns": ["order_id", "qty"]}, P + "slv_sales"),
        "test.demo.rel": make_test("relationships_fct_sales_sku_id__sku_id__ref_dim_product_", "relationships",
                                   {"column_name": "sku_id", "to": "ref('dim_product')", "field": "sku_id"},
                                   P + "fct_sales", "sku_id"),
        "test.demo.uq": make_test("unique_dim_product_sku_id", "unique", {"column_name": "sku_id"},
                                  P + "dim_product", "sku_id"),
        # a bronze (source) test: no attached_node, the table is in kwargs.model
        "test.demo.r006b": make_test("R006_sku_exists_bronze", "relationships",
                                     {"column_name": "sku_id", "to": "source('bronze', 'brz_products')",
                                      "field": "sku_id",
                                      "model": "{{ get_where_subquery(source('bronze', 'brz_sales')) }}"},
                                     column="sku_id", severity="warn",
                                     deps=["source.demo.bronze.brz_products", "source.demo.bronze.brz_sales"]),
    }
    sources = {
        "source.demo.bronze.brz_sales": {"source_name": "bronze", "name": "brz_sales", "identifier": "brz_sales",
                                         "description": "Sales as received.",
                                         "columns": {"sku_id": col("sku_id", "SKU as typed.")}},
        "source.demo.bronze.brz_products": {"source_name": "bronze", "name": "brz_products",
                                            "identifier": "brz_products", "description": "", "columns": {}},
        "source.demo.other.ext": {"source_name": "other", "name": "ext", "identifier": "ext",
                                  "description": "", "columns": {}},
    }
    return {"metadata": {"project_name": "demo"}, "nodes": nodes, "sources": sources}


def fake_catalog():
    return {"nodes": {
        P + "slv_sales": cat_item("SLV_SALES", [("IS_PAID", "CHAR(1)"), ("ORDER_ID", "VARCHAR2(20)"),
                                                ("QTY", "NUMBER"), ("LOADED_AT", "TIMESTAMP(6)")]),
        P + "fct_sales": cat_item("FCT_SALES", [("SKU_ID", "VARCHAR2(20)")]),
    }, "sources": {
        "source.demo.bronze.brz_sales": cat_item("BRZ_SALES", [("SKU_ID", "VARCHAR2(50)"),
                                                               ("SALE_DATE", "DATE")]),
    }}


class FakeCounter:
    def __init__(self):
        self.calls = []

    def counts(self, tables):
        self.calls.append(list(tables))
        return {t: (42 if t == "SLV_SALES" else None) for t in tables}


def write_artifacts(target, manifest=None, catalog=None):
    target.mkdir(parents=True, exist_ok=True)
    (target / "manifest.json").write_text(json.dumps(manifest or fake_manifest()), encoding="utf-8")
    (target / "catalog.json").write_text(json.dumps(catalog or fake_catalog()), encoding="utf-8")


def make_client(tmp_path, target):
    settings = Settings(input_dir=tmp_path / "input_data", staging_dir=tmp_path / "staging",
                        jwt_secret="test-secret-that-is-long-enough-for-hs256", ui_dir=tmp_path / "no_ui",
                        log_store="memory", dbt_target_dir=target)
    app = create_app(settings=settings, log_store=MemoryLogStore(), user_store=make_user_store())
    counter = FakeCounter()
    app.state.catalog = Catalog(target, row_counter=counter)
    return TestClient(app), counter


@pytest.fixture
def client(tmp_path):
    target = tmp_path / "target"
    write_artifacts(target)
    c, counter = make_client(tmp_path, target)
    with c:
        assert c.post("/api/auth/login", json={"username": "viewer", "password": TEST_USERS["viewer"][1]}).status_code == 200
        c.counter, c.target = counter, target
        yield c


def test_login_required(tmp_path):
    target = tmp_path / "target"
    write_artifacts(target)
    c, _ = make_client(tmp_path, target)
    with c:
        for url in ("/api/catalog/layers", "/api/catalog/layers/bronze/tables", "/api/catalog/tables/SLV_SALES"):
            assert c.get(url).status_code == 401, url


def test_layers(client):
    res = client.get("/api/catalog/layers")
    assert res.status_code == 200
    layers = res.json()
    assert [l["id"] for l in layers] == ["bronze", "silver_clean", "silver_rejected", "gold"]
    assert [l["name"] for l in layers] == ["Bronze", "Silver - clean", "Silver - rejected", "Gold"]
    assert {l["id"]: l["table_count"] for l in layers} == {
        "bronze": 2, "silver_clean": 2, "silver_rejected": 1, "gold": 4}
    assert all(l["description"] for l in layers)


def test_tables_per_layer(client):
    clean = client.get("/api/catalog/layers/silver_clean/tables").json()
    assert [t["name"] for t in clean] == ["SLV_PRODUCTS", "SLV_SALES"]     # ephemeral int_* left out
    sales = clean[1]
    assert sales == {"name": "SLV_SALES", "model": "slv_sales", "layer": "silver_clean", "group": None,
                     "description": "Valid sales lines.", "row_count": 42, "column_count": 4}
    assert clean[0]["row_count"] is None

    gold = client.get("/api/catalog/layers/gold/tables").json()
    assert [(t["group"], t["name"]) for t in gold] == [
        ("dims", "DIM_DATE"), ("dims", "DIM_PRODUCT"), ("facts", "FCT_SALES"), ("reports", "RPT_TOP")]

    bronze = client.get("/api/catalog/layers/bronze/tables").json()
    assert [(t["name"], t["model"]) for t in bronze] == [("BRZ_PRODUCTS", "brz_products"),
                                                         ("BRZ_SALES", "brz_sales")]
    assert client.get("/api/catalog/layers/platinum/tables").status_code == 404


def test_table_detail(client):
    res = client.get("/api/catalog/tables/slv_sales")      # case-insensitive
    assert res.status_code == 200
    t = res.json()
    assert (t["name"], t["model"], t["layer"], t["layer_name"], t["group"], t["row_count"]) == (
        "SLV_SALES", "slv_sales", "silver_clean", "Silver - clean", None, 42)
    # Oracle catalog order, lower-case names, size stripped from the type
    assert [(c["name"], c["type"]) for c in t["columns"]] == [
        ("is_paid", "CHAR"), ("order_id", "VARCHAR2"), ("qty", "NUMBER"), ("loaded_at", "TIMESTAMP")]
    cols = {c["name"]: c for c in t["columns"]}
    assert cols["qty"]["description"] == "Quantity ordered."
    assert cols["loaded_at"]["description"] == ""
    assert cols["order_id"]["rules"] == [{"test": "not_null_slv_sales_order_id", "rule_id": None,
                                          "label": "not blank", "severity": "error", "column": "order_id",
                                          "result": NOT_RUN}]
    assert cols["is_paid"]["rules"][0]["label"] == "allowed: Y, N"
    assert {r["test"]: (r["rule_id"], r["label"]) for r in t["table_rules"]} == {
        "R001_qty_greater_than_0_silver": ("R001", "R001 Quantity must be greater than 0"),
        "unique_combination_slv_sales_order_id__qty": (None, "unique together: order_id, qty"),
    }
    # the ephemeral int_sales_checked is looked through
    assert t["depends_on"] == ["BRZ_SALES", "SLV_PRODUCTS"]


def test_gold_and_bronze_detail(client):
    fct = client.get("/api/catalog/tables/FCT_SALES").json()
    assert fct["group"] == "facts"
    assert fct["depends_on"] == ["SLV_SALES", "DIM_PRODUCT"]
    assert fct["columns"][0]["rules"][0]["label"] == "must exist in DIM_PRODUCT"
    assert client.get("/api/catalog/tables/DIM_PRODUCT").json()["columns"][0]["rules"][0]["label"] == "unique"

    brz = client.get("/api/catalog/tables/brz_sales").json()
    assert (brz["layer"], brz["layer_name"], brz["description"], brz["depends_on"]) == (
        "bronze", "Bronze", "Sales as received.", [])
    assert [(c["name"], c["type"], c["description"]) for c in brz["columns"]] == [
        ("sku_id", "VARCHAR2", "SKU as typed."), ("sale_date", "DATE", "")]
    assert brz["columns"][0]["rules"] == [{"test": "R006_sku_exists_bronze", "rule_id": "R006",
                                           "label": "R006 must exist in BRZ_PRODUCTS", "severity": "warn",
                                           "column": "sku_id", "result": NOT_RUN}]


def singular_test(name, deps, header=(), desc="", severity="ERROR"):
    """A singular test as dbt writes it: no test_metadata / attached_node, the file text in raw_code."""
    raw = "".join(f"-- {k}: {v}\n" for k, v in header) + "{{ config(severity='error') }}\nselect 1 from dual\n"
    return {"resource_type": "test", "name": name, "attached_node": None, "column_name": None,
            "description": desc, "config": {"severity": severity}, "test_metadata": None,
            "original_file_path": f"tests\\business_rules\\{name}.sql", "raw_code": raw,
            "depends_on": {"nodes": list(deps)}}


def test_singular_tests_are_mapped_by_dependency_and_header(tmp_path):
    manifest = fake_manifest()
    manifest["nodes"].update({
        # several dependencies: the "-- table:" header decides; column and label from the header
        "test.demo.R004_price_silver": singular_test(
            "R004_price_silver", [P + "slv_products", P + "slv_sales"],
            [("rule_id", "R004"), ("layer", "silver"), ("table", "slv_sales"), ("column", "qty"),
             ("description", "Price must not be above the MRP (unknown SKUs are skipped)"),
             ("severity", "error")]),
        # one dependency (a source), description from the manifest, no column -> a table rule
        "test.demo.R002_dates_bronze": singular_test(
            "R002_dates_bronze", ["source.demo.bronze.brz_sales"],
            [("rule_id", "R002"), ("layer", "bronze"), ("table", "brz_sales"), ("column", "")],
            desc="R002 - Expiry must be after manufacturing.", severity="warn"),
        # several dependencies and no header: the first dependency
        "test.demo.R009_no_header_silver": singular_test(
            "R009_no_header_silver", [P + "slv_products", P + "slv_sales"]),
        # reads nothing the catalog knows: left out
        "test.demo.R010_orphan": singular_test("R010_orphan", [P + "int_sales_checked"]),
    })
    target = tmp_path / "target"
    write_artifacts(target, manifest=manifest)
    c, _ = make_client(tmp_path, target)
    with c:
        assert c.post("/api/auth/login", json={"username": "viewer",
                                               "password": TEST_USERS["viewer"][1]}).status_code == 200
        write_run_results(target, [run_result("test.demo.R004_price_silver", "fail", 3)])
        sales = c.get("/api/catalog/tables/SLV_SALES").json()
        qty = next(col_ for col_ in sales["columns"] if col_["name"] == "qty")
        assert [(r["test"], r["rule_id"], r["label"], r["severity"], r["column"], r["result"]["status"],
                 r["result"]["failures"]) for r in qty["rules"]] == [
            ("R004_price_silver", "R004", "R004 Price must not be above the MRP", "error", "qty", "fail", 3)]
        assert "R004_price_silver" not in [r["test"] for r in sales["table_rules"]]

        brz = c.get("/api/catalog/tables/BRZ_SALES").json()
        assert [(r["test"], r["rule_id"], r["label"], r["severity"], r["column"]) for r in brz["table_rules"]] == [
            ("R002_dates_bronze", "R002", "R002 Expiry must be after manufacturing", "warn", None)]

        products = c.get("/api/catalog/tables/SLV_PRODUCTS").json()
        assert [r["test"] for r in products["table_rules"]] == ["R009_no_header_silver"]
        every = [r["test"] for name in ("SLV_SALES", "SLV_PRODUCTS", "BRZ_SALES", "FCT_SALES")
                 for r in c.get(f"/api/catalog/tables/{name}/rules").json()["rules"]]
        assert "R010_orphan" not in every


def test_manifest_order_without_catalog_entry(client):
    t = client.get("/api/catalog/tables/SLV_PRODUCTS").json()
    assert [(c["name"], c["type"]) for c in t["columns"]] == [("sku_id", None)]


def test_unknown_table_404(client):
    assert client.get("/api/catalog/tables/INT_SALES_CHECKED").status_code == 404   # ephemeral
    assert client.get("/api/catalog/tables/NOPE").status_code == 404
    assert client.get("/api/catalog/tables/EXT").status_code == 404                 # not the bronze source


def test_rule_id_parsing(client):
    from backend.catalog import RULE_ID
    assert RULE_ID.match("R001_sales_qty_greater_than_0_silver").group(1) == "R001"
    assert RULE_ID.match("R0012_x") is None
    assert RULE_ID.match("not_null_R001") is None


def test_reload_when_files_change(client):
    assert client.get("/api/catalog/layers").json()[3]["table_count"] == 4
    manifest = fake_manifest()
    del manifest["nodes"][P + "rpt_top"]
    write_artifacts(client.target, manifest=manifest)
    stamp = time.time() + 5
    os.utime(client.target / "manifest.json", (stamp, stamp))
    assert client.get("/api/catalog/layers").json()[3]["table_count"] == 3


def test_503_when_artifacts_missing(tmp_path):
    target = tmp_path / "empty_target"
    c, _ = make_client(tmp_path, target)
    with c:
        c.post("/api/auth/login", json={"username": "alice", "password": TEST_USERS["alice"][1]})
        for url in ("/api/catalog/layers", "/api/catalog/layers/bronze/tables", "/api/catalog/tables/X"):
            res = c.get(url)
            assert res.status_code == 503
            assert res.json() == {"detail": "The data catalog is not available yet. "
                                            "Run .\\run_demo.ps1 once (it runs dbt docs generate)."}


def test_row_counter_failure_gives_null(tmp_path):
    class Broken:
        def counts(self, tables):
            raise RuntimeError("Oracle down")

    target = tmp_path / "target"
    write_artifacts(target)
    cat = Catalog(target, row_counter=Broken())
    assert cat.row_counts(["SLV_SALES"]) == {"SLV_SALES": None}


@pytest.mark.skipif(not ((REAL_TARGET / "manifest.json").exists() and (REAL_TARGET / "catalog.json").exists()),
                    reason="real dbt artifacts not generated yet")
def test_real_artifacts(tmp_path):
    c, _ = make_client(tmp_path, REAL_TARGET)
    with c:
        c.post("/api/auth/login", json={"username": "alice", "password": TEST_USERS["alice"][1]})
        layers = c.get("/api/catalog/layers").json()
        assert {l["id"]: l["table_count"] for l in layers} == {
            "bronze": 5, "silver_clean": 5, "silver_rejected": 5, "gold": 10}
        gold = c.get("/api/catalog/layers/gold/tables").json()
        assert [t["group"] for t in gold] == ["dims"] * 3 + ["facts"] * 3 + ["reports"] * 4
        t = c.get("/api/catalog/tables/SLV_SALES_ORDERS").json()
        assert t["columns"] and all(col["type"] for col in t["columns"])
        rules = [r for col in t["columns"] for r in col["rules"]] + t["table_rules"]   # R001 sits on qty
        assert any(r["rule_id"] == "R001" for r in rules)


# ---------------------------------------------------------------- last test results (run_results.json)

def run_result(uid, status, failures=0, message=None):
    return {"unique_id": uid, "status": status, "failures": failures, "message": message,
            "execution_time": 0.1, "timing": [], "thread_id": "Thread-1"}


def write_run_results(target, results, generated_at="2026-11-27T09:51:53.593021Z"):
    path = target / "run_results.json"
    path.write_text(json.dumps({"metadata": {"generated_at": generated_at},
                                "args": {"which": "test"}, "results": results}), encoding="utf-8")
    stamp = time.time() + 10      # make sure the mtime differs from any earlier version
    os.utime(path, (stamp, stamp))


def fake_test_run():
    return [
        run_result("test.demo.nn", "pass"),
        run_result("test.demo.av", "warn", 2, "Got 2 results, configured to warn if != 0"),
        run_result("test.demo.r001", "fail", 7, "Got 7 results, configured to fail if != 0"),
        run_result("test.demo.uc", "error", None, "Database Error: ORA-00942"),
        run_result("test.demo.r006b", "warn", 5, "Got 5 results, configured to warn if != 0"),
        run_result("model.demo.slv_sales", "success", None, "OK"),
    ]


def test_results_mapped_from_run_results(client):
    write_run_results(client.target, fake_test_run())
    t = client.get("/api/catalog/tables/SLV_SALES").json()
    assert t["tests_run_at"] == "2026-11-27T09:51:53.593021Z"
    cols = {c["name"]: c for c in t["columns"]}
    assert cols["order_id"]["rules"][0]["result"] == {"status": "pass", "failures": 0, "message": None}
    av = cols["is_paid"]["rules"][0]
    assert (av["column"], av["result"]) == ("is_paid", {
        "status": "warn", "failures": 2, "message": "Got 2 results, configured to warn if != 0"})
    table = {r["test"]: r for r in t["table_rules"]}
    r001 = table["R001_qty_greater_than_0_silver"]
    assert (r001["rule_id"], r001["column"], r001["result"]["status"], r001["result"]["failures"]) == (
        "R001", None, "fail", 7)
    uc = table["unique_combination_slv_sales_order_id__qty"]["result"]
    assert (uc["status"], uc["failures"], uc["message"]) == ("error", None, "Database Error: ORA-00942")
    assert all("_uid" not in r for r in t["table_rules"])

    brz = client.get("/api/catalog/tables/BRZ_SALES").json()
    assert brz["columns"][0]["rules"][0]["result"]["status"] == "warn"
    # a test that is not in run_results (e.g. a partial `dbt test --select`) was not run
    dim = client.get("/api/catalog/tables/DIM_PRODUCT").json()
    assert dim["columns"][0]["rules"][0]["result"] == NOT_RUN


def test_rules_endpoint_flattens_column_and_table_rules(client):
    write_run_results(client.target, fake_test_run())
    res = client.get("/api/catalog/tables/slv_sales/rules")
    assert res.status_code == 200
    body = res.json()
    assert (body["table"], body["tests_run_at"]) == ("SLV_SALES", "2026-11-27T09:51:53.593021Z")
    # column rules in column order (is_paid, order_id), then the table rules
    assert [(r["column"], r["test"], r["rule_id"], r["result"]["status"]) for r in body["rules"]] == [
        ("is_paid", "accepted_values_slv_sales_is_paid__Y__N", None, "warn"),
        ("order_id", "not_null_slv_sales_order_id", None, "pass"),
        (None, "R001_qty_greater_than_0_silver", "R001", "fail"),
        (None, "unique_combination_slv_sales_order_id__qty", None, "error"),
    ]
    assert client.get("/api/catalog/tables/NOPE/rules").status_code == 404


def test_missing_run_results_means_not_run(client):
    assert not (client.target / "run_results.json").exists()
    t = client.get("/api/catalog/tables/SLV_SALES").json()
    assert t["tests_run_at"] is None
    rules = [r for c in t["columns"] for r in c["rules"]] + t["table_rules"]
    assert rules and all(r["result"] == NOT_RUN for r in rules)
    body = client.get("/api/catalog/tables/SLV_SALES/rules").json()
    assert body["tests_run_at"] is None and all(r["result"] == NOT_RUN for r in body["rules"])


def test_docs_generate_run_results_means_not_run(client):
    write_run_results(client.target, fake_test_run())
    assert client.get("/api/catalog/tables/SLV_SALES").json()["tests_run_at"] is not None
    # `dbt docs generate` overwrites run_results.json with model nodes only -> reloaded, nothing was tested
    write_run_results(client.target, [run_result("model.demo.slv_sales", "success", None, "OK"),
                                      run_result("model.demo.fct_sales", "success", None, "OK")])
    t = client.get("/api/catalog/tables/SLV_SALES").json()
    assert t["tests_run_at"] is None
    rules = [r for c in t["columns"] for r in c["rules"]] + t["table_rules"]
    assert all(r["result"] == NOT_RUN for r in rules)
    # and run_results.json removed again -> still not run
    (client.target / "run_results.json").unlink()
    assert client.get("/api/catalog/tables/SLV_SALES").json()["tests_run_at"] is None


def test_unreadable_run_results_keeps_working(client):
    (client.target / "run_results.json").write_text("{ half written", encoding="utf-8")
    t = client.get("/api/catalog/tables/SLV_SALES").json()
    assert t["tests_run_at"] is None
    assert t["table_rules"][0]["result"] == NOT_RUN


# ---------------------------------------------------------------- data preview (fake runner, no Oracle)

class FakePreviewer:
    def __init__(self, columns=None, rows=None, error=None, ordered=True):
        self.columns = columns or [("ORDER_ID", "VARCHAR2"), ("QTY", "NUMBER")]
        self.rows = rows if rows is not None else [(f"SO{i:03d}", i) for i in range(1, 31)]
        self.error, self.ordered, self.calls = error, ordered, []

    def fetch(self, table, limit):
        self.calls.append((table, limit))
        if self.error:
            raise self.error
        return self.columns, self.rows[:limit], self.ordered


def test_preview_happy_path(client):
    fake = client.app.state.catalog.previewer = FakePreviewer()
    res = client.get("/api/catalog/tables/slv_sales/preview")          # case-insensitive, default 10
    assert res.status_code == 200
    body = res.json()
    assert body == {"table": "SLV_SALES",
                    "columns": [{"name": "order_id", "type": "VARCHAR2"}, {"name": "qty", "type": "NUMBER"}],
                    "rows": [[f"SO{i:03d}", i] for i in range(1, 11)],
                    "row_count_shown": 10, "total_rows": 42, "ordered_by": "order_id"}
    assert fake.calls == [("SLV_SALES", 10)]
    small = client.get("/api/catalog/tables/FCT_SALES/preview?limit=50").json()
    assert (small["row_count_shown"], small["total_rows"]) == (30, None)
    fake.ordered = False
    assert client.get("/api/catalog/tables/SLV_SALES/preview?limit=1").json()["ordered_by"] is None


def test_preview_unknown_table_404_never_reaches_the_database(client):
    fake = client.app.state.catalog.previewer = FakePreviewer()
    for name in ("NOPE", "APP_USERS", "INT_SALES_CHECKED", "EXT", 'SLV_SALES" WHERE 1=1 --', "SLV_SALES;DROP"):
        assert client.get(f"/api/catalog/tables/{name}/preview").status_code == 404, name
    assert fake.calls == []


def test_preview_limit_bounds(client):
    fake = client.app.state.catalog.previewer = FakePreviewer()
    for bad in ("0", "51", "-1", "abc"):
        assert client.get(f"/api/catalog/tables/SLV_SALES/preview?limit={bad}").status_code == 422, bad
    assert client.get("/api/catalog/tables/SLV_SALES/preview?limit=1").json()["row_count_shown"] == 1
    assert client.get("/api/catalog/tables/SLV_SALES/preview?limit=50").json()["row_count_shown"] == 30
    assert fake.calls == [("SLV_SALES", 1), ("SLV_SALES", 50)]


def test_preview_value_conversion(client):
    from datetime import date, datetime
    from decimal import Decimal

    class Lob:
        def read(self):
            raise AssertionError("a LOB must not be read for the preview")

    columns = [("D", "DATE"), ("D_TIME", "DATE"), ("TS", "TIMESTAMP"), ("N_INT", "NUMBER"),
               ("N_DEC", "NUMBER"), ("TXT", "VARCHAR2"), ("BIG", "CLOB"), ("EMPTY", "VARCHAR2"),
               ("PY_DATE", "DATE"), ("RAW_COL", "RAW")]
    row = (datetime(2026, 3, 9), datetime(2026, 3, 9, 14, 5), datetime(2026, 3, 9, 0, 0, 0, 120000),
           Decimal("42"), Decimal("12.50"), "x" * 500, Lob(), None, date(2026, 1, 2), b"\x00\x01")
    client.app.state.catalog.previewer = FakePreviewer(columns, [row])
    body = client.get("/api/catalog/tables/SLV_SALES/preview").json()
    assert [c["type"] for c in body["columns"]][:3] == ["DATE", "DATE", "TIMESTAMP"]
    d, d_time, ts, n_int, n_dec, txt, big, empty, py_date, raw = body["rows"][0]
    assert (d, d_time, ts) == ("2026-03-09", "2026-03-09T14:05:00", "2026-03-09T00:00:00.120000")
    assert (n_int, n_dec) == (42, 12.5) and isinstance(n_int, int)
    assert txt == "x" * 200 + "\u2026"
    assert (big, empty, py_date, raw) == ("(large text)", None, "2026-01-02", "(binary)")


def test_preview_login_required(tmp_path):
    target = tmp_path / "target"
    write_artifacts(target)
    c, _ = make_client(tmp_path, target)
    with c:
        fake = c.app.state.catalog.previewer = FakePreviewer()
        assert c.get("/api/catalog/tables/SLV_SALES/preview").status_code == 401
        assert fake.calls == []


def test_preview_database_down_503_and_not_built_404(client):
    from backend.catalog import PreviewUnavailable, TableNotBuilt

    client.app.state.catalog.previewer = FakePreviewer(error=PreviewUnavailable("DPY-6005: cannot connect"))
    res = client.get("/api/catalog/tables/SLV_SALES/preview")
    assert (res.status_code, res.json()) == (
        503, {"detail": "The database could not be reached. Try again in a moment."})
    client.app.state.catalog.previewer = FakePreviewer(error=TableNotBuilt("SLV_SALES"))
    res = client.get("/api/catalog/tables/SLV_SALES/preview")
    assert (res.status_code, res.json()) == (
        404, {"detail": "This table is not built yet. Run the pipeline first."})
    client.app.state.catalog.previewer = None            # app without a database
    assert client.get("/api/catalog/tables/SLV_SALES/preview").status_code == 503


def test_oracle_previewer_refuses_unsafe_names():
    from backend.catalog import OraclePreviewer, TableNotBuilt

    with pytest.raises(TableNotBuilt):
        OraclePreviewer().fetch('X" UNION SELECT', 10)
