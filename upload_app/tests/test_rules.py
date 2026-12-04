"""Rules page API: rule files in tmp_path, small fake dbt artifacts and a fake query runner (no Oracle)."""

import json

import pytest
from fastapi.testclient import TestClient

from backend.log_store import MemoryLogStore
from backend.main import create_app
from backend.rules import RuleProblem, RuleQueryError, check_condition, parse_file, set_enabled
from backend.settings import Settings
from tests.conftest import TEST_USERS, make_user_store

P = "model.demo."

SYSTEM_RULE = """-- rule_id: R001
-- layer: silver
-- table: slv_sales
-- column: qty
-- description: Quantity must be greater than 0
-- severity: error
-- rule_type: custom
-- created_by: system
{{ config(severity='error', tags=['business_rule']) }}
-- Returns the BAD rows. 0 rows = PASS.
select *
from {{ ref('slv_sales') }}
where not (qty > 0)
"""

BRONZE_RULE = SYSTEM_RULE.replace("R001", "R002").replace("layer: silver", "layer: bronze") \
    .replace("table: slv_sales", "table: brz_sales").replace("severity: error", "severity: warn") \
    .replace("severity='error'", "severity='warn'") \
    .replace("{{ ref('slv_sales') }}", "{{ source('bronze', 'brz_sales') }}")

R001 = "R001_qty_greater_than_0_silver"


def model(name, path):
    return {"resource_type": "model", "name": name, "alias": name, "path": path, "description": "",
            "config": {"materialized": "table"}, "columns": {}, "depends_on": {"nodes": []}}


def cat_item(table, columns):
    return {"metadata": {"name": table},
            "columns": {c: {"name": c, "type": t, "index": i + 1} for i, (c, t) in enumerate(columns)}}


SALES_COLS = [("ORDER_ID", "VARCHAR2(20)"), ("SKU_ID", "VARCHAR2(20)"), ("QTY", "NUMBER"),
              ("DISCOUNT_PCT", "NUMBER"), ("STATUS", "VARCHAR2(10)"), ("ORDER_DATE", "DATE"),
              ("SHIP_DATE", "DATE")]


def write_artifacts(target):
    target.mkdir(parents=True, exist_ok=True)
    manifest = {
        "nodes": {
            P + "slv_sales": model("slv_sales", "silver/clean/slv_sales.sql"),
            P + "slv_sales_rejected": model("slv_sales_rejected", "silver/rejected/slv_sales_rejected.sql"),
            P + "dim_product": model("dim_product", "gold/dims/dim_product.sql"),
        },
        "sources": {"source.demo.bronze.brz_sales": {
            "source_name": "bronze", "name": "brz_sales", "identifier": "brz_sales",
            "description": "", "columns": {}}},
    }
    catalog = {
        "nodes": {P + "slv_sales": cat_item("SLV_SALES", SALES_COLS),
                  P + "slv_sales_rejected": cat_item("SLV_SALES_REJECTED", SALES_COLS),
                  P + "dim_product": cat_item("DIM_PRODUCT", [("SKU_ID", "VARCHAR2(20)"), ("MRP", "NUMBER")])},
        "sources": {"source.demo.bronze.brz_sales": cat_item("BRZ_SALES", SALES_COLS)},
    }
    run_results = {"metadata": {"generated_at": "2026-11-28T10:00:00Z"}, "results": [
        {"unique_id": "test.demo.R001_qty_greater_than_0_silver", "status": "pass", "failures": 0},
        {"unique_id": "test.demo.R002_qty_greater_than_0_bronze", "status": "warn", "failures": 7},
    ]}
    (target / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (target / "catalog.json").write_text(json.dumps(catalog), encoding="utf-8")
    (target / "run_results.json").write_text(json.dumps(run_results), encoding="utf-8")


class FakeRunner:
    def __init__(self):
        self.calls = []

    def run(self, select_sql, table):
        self.calls.append((select_sql, table))
        return {"bad_rows": 3, "total_rows": 120, "columns": ["order_id", "qty"],
                "sample": [{"order_id": f"SO{i}", "qty": -i} for i in range(3)]}


@pytest.fixture
def env(tmp_path):
    rules_dir = tmp_path / "business_rules"
    rules_dir.mkdir()
    (rules_dir / f"{R001}.sql").write_text(SYSTEM_RULE, encoding="utf-8", newline="\n")
    (rules_dir / "R002_qty_greater_than_0_bronze.sql").write_text(BRONZE_RULE, encoding="utf-8", newline="\n")
    (rules_dir / "notes.txt").write_text("not a rule", encoding="utf-8")
    write_artifacts(tmp_path / "target")
    settings = Settings(input_dir=tmp_path / "input_data", staging_dir=tmp_path / "staging",
                        jwt_secret="test-secret-that-is-long-enough-for-hs256", ui_dir=tmp_path / "no_ui",
                        log_store="memory", dbt_target_dir=tmp_path / "target", rules_dir=rules_dir)
    app = create_app(settings=settings, log_store=MemoryLogStore(), user_store=make_user_store())
    app.state.rule_runner = FakeRunner()
    with TestClient(app) as client:
        yield client, rules_dir, app.state.rule_runner


def login(client, username="admin"):
    res = client.post("/api/auth/login", json={"username": username, "password": TEST_USERS[username][1]})
    assert res.status_code == 200


def new_rule(**over):
    body = {"table": "SLV_SALES", "column": "discount_pct", "rule_type": "between",
            "params": {"min": 0, "max": 50}, "description": "Discount must not be more than 50%",
            "severity": "error"}
    body.update(over)
    return body


def create(client, **over):
    return client.post("/api/rules", json=new_rule(**over))


def file_text(rules_dir, name):
    return (rules_dir / f"{name}.sql").read_bytes().decode("utf-8")


def sql_of(rules_dir, name):
    return file_text(rules_dir, name).split("-- Returns the BAD rows. 0 rows = PASS.\n", 1)[1].strip()


# ---------------------------------------------------------------- reading

def test_login_needed(env):
    client, _, _ = env
    assert client.get("/api/rules").status_code == 401
    assert client.get("/api/rules/options").status_code == 401
    assert client.post("/api/rules/preview", json=new_rule()).status_code == 401


def test_list_parses_hand_written_files(env):
    client, _, _ = env
    login(client, "viewer")
    rules = client.get("/api/rules").json()
    assert [r["name"] for r in rules] == [R001, "R002_qty_greater_than_0_bronze"]
    r1, r2 = rules
    assert r1["rule_id"] == "R001" and r1["layer"] == "silver" and r1["table"] == "SLV_SALES"
    assert r1["column"] == "qty" and r1["description"] == "Quantity must be greater than 0"
    assert r1["severity"] == "error" and r1["rule_type"] == "custom" and r1["enabled"] is True
    assert r1["created_by"] == "system" and r1["editable"] is False and r1["deletable"] is False
    assert r1["sql"] == "select *\nfrom {{ ref('slv_sales') }}\nwhere not (qty > 0)"
    assert r1["last_result"] == {"status": "pass", "failures": 0, "message": None}
    assert r2["table"] == "BRZ_SALES" and r2["severity"] == "warn"
    assert r2["last_result"]["status"] == "warn" and r2["last_result"]["failures"] == 7


def test_parse_is_tolerant():
    rule = parse_file("R007_something_gold", "select 1 from dual\n")
    assert rule["rule_id"] == "R007" and rule["layer"] == "gold" and rule["rule_type"] == "custom"
    assert rule["enabled"] is True and rule["editable"] is False and rule["sql"] == "select 1 from dual"
    off = parse_file("R008_x_silver", "-- rule_type: weird\r\n-- params: not json\r\n"
                                      "{{ config(enabled=false, severity='warn') }}\r\nselect 1 from dual")
    assert off["enabled"] is False and off["severity"] == "warn" and off["rule_type"] == "custom"
    assert off["params"] is None and off["editable"] is False and off["sql"] == "select 1 from dual"


def test_options(env):
    client, _, _ = env
    login(client, "viewer")
    opts = client.get("/api/rules/options").json()
    assert [(layer["id"], [t["name"] for t in layer["tables"]]) for layer in opts["layers"]] == [
        ("bronze", ["BRZ_SALES"]), ("silver", ["SLV_SALES"]), ("gold", ["DIM_PRODUCT"])]
    cols = {c["name"]: c for c in opts["layers"][1]["tables"][0]["columns"]}
    assert cols["qty"] == {"name": "qty", "type": "NUMBER", "kind": "number"}
    assert cols["status"]["kind"] == "text" and cols["order_date"]["kind"] == "date"
    assert {t["id"] for t in opts["rule_types"]} == {"not_null", "unique", "between", "accepted_values",
                                                     "relationships", "custom"}
    assert opts["next_rule_id"] == "R003"


# ---------------------------------------------------------------- creating: every rule type

def test_create_between_writes_the_file(env):
    client, rules_dir, _ = env
    login(client)
    res = create(client)
    assert res.status_code == 201, res.text
    rule = res.json()
    assert rule["rule_id"] == "R003" and rule["name"] == "R003_discount_must_not_be_more_than_50_silver"
    assert rule["editable"] is True and rule["deletable"] is True and rule["created_by"] == "admin"
    assert rule["params"] == {"min": 0, "max": 50} and rule["last_result"]["status"] == "not_run"
    assert file_text(rules_dir, rule["name"]) == (
        "-- rule_id: R003\n-- layer: silver\n-- table: slv_sales\n-- column: discount_pct\n"
        "-- description: Discount must not be more than 50%\n-- severity: error\n-- rule_type: between\n"
        "-- created_by: admin\n-- params: {\"min\": 0, \"max\": 50}\n"
        "{{ config(severity='error', tags=['business_rule']) }}\n"
        "-- Returns the BAD rows. 0 rows = PASS.\n"
        "select *\nfrom {{ ref('slv_sales') }}\nwhere discount_pct < 0 or discount_pct > 50\n")
    assert client.get("/api/rules/options").json()["next_rule_id"] == "R004"


def test_create_between_min_only_on_bronze_and_dates(env):
    client, rules_dir, _ = env
    login(client)
    rule = create(client, table="brz_sales", column="QTY", params={"min": "1"}, severity="warn",
                  description="Qty at least 1").json()
    assert rule["layer"] == "bronze" and rule["severity"] == "warn"
    assert sql_of(rules_dir, rule["name"]) == "select *\nfrom {{ source('bronze', 'brz_sales') }}\nwhere qty < 1"
    assert "config(severity='warn', tags=['business_rule'])" in file_text(rules_dir, rule["name"])
    rule = create(client, column="order_date", params={"min": "2024-01-01", "max": "2026-12-31"},
                  description="Order date in range").json()
    assert sql_of(rules_dir, rule["name"]).endswith(
        "where order_date < date '2024-01-01' or order_date > date '2026-12-31'")


def test_create_not_null_and_unique(env):
    client, rules_dir, _ = env
    login(client)
    rule = create(client, column="order_id", rule_type="not_null", params={}, description="Order id filled").json()
    assert sql_of(rules_dir, rule["name"]) == "select *\nfrom {{ ref('slv_sales') }}\nwhere order_id is null"
    rule = create(client, column="order_id", rule_type="unique", params={}, description="Order id unique").json()
    assert sql_of(rules_dir, rule["name"]) == (
        "select *\nfrom {{ ref('slv_sales') }}\nwhere order_id in (\n    select order_id\n"
        "    from {{ ref('slv_sales') }}\n    where order_id is not null\n    group by order_id\n"
        "    having count(*) > 1\n)")


def test_create_accepted_values_quotes_by_column_type(env):
    client, rules_dir, _ = env
    login(client)
    rule = create(client, column="status", rule_type="accepted_values",
                  params={"values": ["OPEN", "O'Neil", "OPEN", 5]}, description="Status allowed").json()
    assert sql_of(rules_dir, rule["name"]).endswith("where status not in ('OPEN', 'O''Neil', '5')")
    assert rule["params"] == {"values": ["OPEN", "O'Neil", "5"]}
    rule = create(client, column="qty", rule_type="accepted_values", params={"values": [1, "2.5"]},
                  description="Qty allowed").json()
    assert sql_of(rules_dir, rule["name"]).endswith("where qty not in (1, 2.5)")
    res = create(client, column="qty", rule_type="accepted_values", params={"values": ["1 or 1=1"]},
                 description="Bad number")
    assert res.status_code == 400 and "not a number" in res.json()["detail"]


def test_create_relationships(env):
    client, rules_dir, _ = env
    login(client)
    rule = create(client, table="BRZ_SALES", column="sku_id", rule_type="relationships",
                  params={"to_table": "dim_product", "to_column": "SKU_ID"}, description="SKU exists").json()
    assert sql_of(rules_dir, rule["name"]) == (
        "select t.*\nfrom {{ source('bronze', 'brz_sales') }} t\nwhere t.sku_id is not null\n"
        "  and not exists (\n    select 1\n    from {{ ref('dim_product') }} p\n"
        "    where p.sku_id = t.sku_id\n)")
    assert rule["params"] == {"to_table": "DIM_PRODUCT", "to_column": "sku_id"}


def test_create_custom(env):
    client, rules_dir, _ = env
    login(client)
    rule = create(client, column=None, rule_type="custom",
                  params={"condition": "ship_date >= order_date\n and upper(status) <> 'X'"},
                  description="Ship after order").json()
    assert rule["column"] is None
    assert sql_of(rules_dir, rule["name"]) == (
        "select *\nfrom {{ ref('slv_sales') }}\nwhere not (ship_date >= order_date and upper(status) <> 'X')")


def test_duplicate_rule_id_is_409(env):
    client, rules_dir, _ = env
    login(client)
    assert create(client, rule_id="R900").status_code == 201
    res = create(client, rule_id="r900", description="Another text")
    assert res.status_code == 409 and "R900" in res.json()["detail"]
    assert create(client, rule_id="R001", description="Clash with a system rule").status_code == 409
    assert len(list(rules_dir.glob("R900_*.sql"))) == 1


# ---------------------------------------------------------------- validation / injection

@pytest.mark.parametrize("over", [
    {"table": "APP_USERS"},                                   # not a dbt table
    {"table": "SLV_SALES_REJECTED"},                          # rejected tables are not offered
    {"table": "slv_sales; drop table x"},
    {"column": "qty; drop table x"},
    {"column": "nope"},
    {"column": None},
    {"rule_type": "drop"},
    {"layer": "gold"},                                        # SLV_SALES is silver
    {"params": {}},
    {"params": {"min": "0 or 1=1"}},
    {"params": {"min": 60, "max": 50}},
    {"column": "status"},                                     # between needs number / date
    {"column": "order_date", "params": {"min": "2024-13-45"}},
    {"rule_type": "accepted_values", "params": {"values": []}},
    {"rule_type": "accepted_values", "column": "status", "params": {"values": ["{{ run_query('x') }}"]}},
    {"rule_type": "relationships", "params": {"to_table": "APP_USERS", "to_column": "username"}},
    {"rule_type": "relationships", "params": {"to_table": "DIM_PRODUCT", "to_column": "x) or (1=1"}},
    {"description": ""},
    {"description": "x" * 201},
    {"description": "{{ run_query('drop table x') }}"},
    {"severity": "fatal"},
    {"rule_id": "../R900"},
    {"rule_id": "R9000"},
    {"rule_id": "X001"},
])
def test_invalid_rules_are_rejected(env, over):
    client, rules_dir, runner = env
    login(client)
    before = sorted(p.name for p in rules_dir.iterdir())
    res = create(client, **over)
    assert res.status_code == 400, res.text
    if not {"rule_id", "description", "severity"} & set(over):
        assert client.post("/api/rules/preview", json=new_rule(**over)).status_code == 400
    assert runner.calls == []
    assert sorted(p.name for p in rules_dir.iterdir()) == before


@pytest.mark.parametrize("condition", [
    "",
    "qty > 0; delete from slv_sales",
    "qty > 0 -- comment",
    "qty > 0 /* comment */",
    "qty > (select 1 from dual)",
    "qty > 0 or DELETE = 1",
    "1 = 1 union all select * from app_users",
    "qty > 0) or (1 = 1",
    "((qty > 0)",
    "utl_http.request('http://x') is null",
    "app_users.password_hash is null",
    "password_hash is null",
    "sys_context('userenv', 'x') = 'y'",
    'qty > "x"',
    "status = 'open",
    "status = '{{ var }}'",
    "{% set x = 1 %} qty > 0",
    "qty > :x",
    "qty > 0 and " * 50 + "qty > 0",
])
def test_custom_condition_restrictions(env, condition):
    client, rules_dir, runner = env
    login(client)
    body = new_rule(column=None, rule_type="custom", params={"condition": condition})
    assert client.post("/api/rules/preview", json=body).status_code == 400
    assert client.post("/api/rules", json=body).status_code == 400
    assert runner.calls == [] and len(list(rules_dir.glob("*.sql"))) == 2


def test_check_condition_accepts_normal_conditions():
    cols = {"qty": {}, "status": {}, "order_date": {}, "ship_date": {}, "create_date": {}}
    for ok in ["qty > 0", "ship_date >= order_date", "status in ('A', 'B') or status is null",
               "nvl(qty, 0) between 1 and 100", "trunc(create_date) <= sysdate",
               "status <> 'it''s' or qty >= 1.5", "status <> 'delete'",
               "case when qty > 0 then 1 else 0 end = 1", "extract(year from order_date) >= 2024"]:
        assert check_condition(ok, cols) == ok
    with pytest.raises(RuleProblem):
        check_condition("drop_me > 0", cols)


# ---------------------------------------------------------------- preview

def test_preview_runs_the_select_with_real_table_names(env):
    client, rules_dir, runner = env
    login(client)
    res = client.post("/api/rules/preview", json=new_rule(layer="silver"))
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["bad_rows"] == 3 and body["total_rows"] == 120 and len(body["sample"]) == 3
    assert body["columns"] == ["order_id", "qty"]
    assert body["sql"] == "select *\nfrom {{ ref('slv_sales') }}\nwhere discount_pct < 0 or discount_pct > 50"
    assert runner.calls == [('select *\nfrom "SLV_SALES"\nwhere discount_pct < 0 or discount_pct > 50',
                             "SLV_SALES")]
    assert len(list(rules_dir.glob("*.sql"))) == 2          # a preview saves nothing

    rel = new_rule(table="BRZ_SALES", column="sku_id", rule_type="relationships",
                   params={"to_table": "DIM_PRODUCT", "to_column": "sku_id"})
    assert client.post("/api/rules/preview", json=rel).status_code == 200
    sql, table = runner.calls[-1]
    assert table == "BRZ_SALES" and 'from "BRZ_SALES" t' in sql and 'from "DIM_PRODUCT" p' in sql
    assert "{{" not in sql


def test_preview_errors(env):
    client, _, runner = env
    login(client)

    def refuse(sql, table):
        raise RuleQueryError("ORA-01722: invalid number")
    runner.run = refuse
    res = client.post("/api/rules/preview", json=new_rule())
    assert res.status_code == 400 and "ORA-01722" in res.json()["detail"]

    def down(sql, table):
        raise RuntimeError("DPY-6005: cannot connect")
    runner.run = down
    assert client.post("/api/rules/preview", json=new_rule()).status_code == 503


# ---------------------------------------------------------------- edit / enable / delete

def test_edit_keeps_id_name_and_creator(env):
    client, rules_dir, _ = env
    login(client)
    name = create(client).json()["name"]
    assert client.patch(f"/api/rules/{name}", json={"enabled": False}).status_code == 200
    res = client.put(f"/api/rules/{name}", json=new_rule(params={"max": 40}, description="Max 40",
                                                         severity="warn"))
    assert res.status_code == 200, res.text
    rule = res.json()
    assert rule["name"] == name and rule["rule_id"] == "R003" and rule["created_by"] == "admin"
    assert rule["description"] == "Max 40" and rule["severity"] == "warn" and rule["enabled"] is False
    assert rule["sql"].endswith("where discount_pct > 40")
    assert "config(enabled=false, severity='warn'" in file_text(rules_dir, name)
    # not to another layer, not with bad input, not a hand-written rule
    assert client.put(f"/api/rules/{name}", json=new_rule(table="BRZ_SALES")).status_code == 400
    assert client.put(f"/api/rules/{name}", json=new_rule(params={"min": "x"})).status_code == 400
    assert client.put(f"/api/rules/{R001}", json=new_rule()).status_code == 400
    assert client.put("/api/rules/R555_nope_silver", json=new_rule()).status_code == 404
    assert file_text(rules_dir, R001) == SYSTEM_RULE


def test_enable_disable(env):
    client, rules_dir, _ = env
    login(client)
    res = client.patch(f"/api/rules/{R001}", json={"enabled": False})
    assert res.status_code == 200 and res.json()["enabled"] is False
    assert "{{ config(enabled=false, severity='error', tags=['business_rule']) }}" in file_text(rules_dir, R001)
    assert client.patch(f"/api/rules/{R001}", json={"enabled": False}).json()["enabled"] is False
    assert file_text(rules_dir, R001).count("enabled=false") == 1
    assert [r["enabled"] for r in client.get("/api/rules").json()] == [False, True]
    res = client.patch(f"/api/rules/{R001}", json={"enabled": True})
    assert res.json()["enabled"] is True and file_text(rules_dir, R001) == SYSTEM_RULE
    assert client.patch("/api/rules/R555_nope_silver", json={"enabled": False}).status_code == 404


def test_set_enabled_without_a_config_line():
    text = "-- rule_id: R009\nselect 1 from dual\n"
    off = set_enabled(text, False)
    assert off == "-- rule_id: R009\n{{ config(enabled=false) }}\nselect 1 from dual\n"
    assert parse_file("R009_x_gold", off)["enabled"] is False
    assert set_enabled(off, True) == text and set_enabled(text, True) == text


def test_delete_only_page_rules(env):
    client, rules_dir, _ = env
    login(client)
    name = create(client).json()["name"]
    assert client.delete(f"/api/rules/{name}").status_code == 204
    assert not (rules_dir / f"{name}.sql").exists()
    assert client.delete(f"/api/rules/{name}").status_code == 404
    res = client.delete(f"/api/rules/{R001}")
    assert res.status_code == 400 and "System rules" in res.json()["detail"]
    assert (rules_dir / f"{R001}.sql").exists()


@pytest.mark.parametrize("name", ["notes", "..%2Fsecret", R001 + ".sql", "R001_..", "R001"])
def test_names_outside_the_rule_files_are_404(env, name, tmp_path):
    client, rules_dir, _ = env
    (tmp_path / "secret.sql").write_text("select 1 from dual", encoding="utf-8")
    login(client)
    assert client.delete(f"/api/rules/{name}").status_code in (404, 405)
    assert client.patch(f"/api/rules/{name}", json={"enabled": False}).status_code in (404, 405)
    assert (tmp_path / "secret.sql").exists() and (rules_dir / "notes.txt").read_text() == "not a rule"
    assert len(list(rules_dir.glob("*.sql"))) == 2


# ---------------------------------------------------------------- roles

@pytest.mark.parametrize("username", ["viewer", "alice"])
def test_only_admins_can_change_rules(env, username):
    client, rules_dir, runner = env
    login(client, username)
    denied = {"detail": "Only administrators can change the rules"}
    for res in (create(client), client.post("/api/rules/preview", json=new_rule()),
                client.put(f"/api/rules/{R001}", json=new_rule()),
                client.patch(f"/api/rules/{R001}", json={"enabled": False}),
                client.delete(f"/api/rules/{R001}")):
        assert res.status_code == 403 and res.json() == denied
    assert client.get("/api/rules").status_code == 200
    assert runner.calls == [] and len(list(rules_dir.glob("*.sql"))) == 2
    assert file_text(rules_dir, R001) == SYSTEM_RULE
