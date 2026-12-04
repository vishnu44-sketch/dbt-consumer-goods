"""Small read-only helper for the OpenMetadata side of the consumer goods demo.

    python om_tools.py filter       print the table filter (regex) built from dbt's manifest.json
    python om_tools.py registered   exit 0 when all project tables are in OpenMetadata, else 1
    python om_tools.py rules        print the business rule results (R001, R002, ...)
    python om_tools.py check        print counts: tables, lineage, test cases by status

Nothing is changed in OpenMetadata. The ingestion-bot token is taken from the OM_JWT_TOKEN variable,
else read from the file OM_ENV_FILE (default D:\\vishnu\\openmetadata\\.env); it is never printed.
OpenMetadata address: OM_URL (default http://localhost:8591; in Docker http://openmetadata_server:8585).
"""

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

SERVICE = "oracle_consumer_goods"
OM = os.getenv("OM_URL", "http://localhost:8591").rstrip("/") + "/api/v1"
ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "dbt_project" / "target"
OM_ENV = Path(os.getenv("OM_ENV_FILE", r"D:\vishnu\openmetadata\.env"))

# Used only when manifest.json does not exist yet.
DEFAULT_TABLES = """BRZ_PRODUCTS BRZ_DISTRIBUTORS BRZ_PRODUCTION_BATCHES BRZ_INVENTORY BRZ_SALES_ORDERS
SLV_PRODUCTS SLV_DISTRIBUTORS SLV_PRODUCTION_BATCHES SLV_INVENTORY SLV_SALES_ORDERS
SLV_PRODUCTS_REJECTED SLV_DISTRIBUTORS_REJECTED SLV_PRODUCTION_BATCHES_REJECTED SLV_INVENTORY_REJECTED
SLV_SALES_ORDERS_REJECTED DIM_DATE DIM_PRODUCT DIM_DISTRIBUTOR FCT_SALES FCT_PRODUCTION FCT_INVENTORY
RPT_MONTHLY_SALES RPT_PRODUCTION_YIELD RPT_NEAR_EXPIRY_STOCK RPT_TOP_PRODUCTS""".split()


def project_tables():
    """Table names of this dbt project: sources + models that become real tables."""
    path = TARGET / "manifest.json"
    if not path.exists():
        return sorted(DEFAULT_TABLES)
    m = json.loads(path.read_text(encoding="utf-8"))
    names = {s["identifier"].upper() for s in m.get("sources", {}).values()}
    for n in m.get("nodes", {}).values():
        if n["resource_type"] in ("model", "seed", "snapshot") and n["config"].get("materialized") != "ephemeral":
            names.add((n.get("alias") or n["name"]).upper())
    return sorted(names)


def token_source():
    """Where the token comes from (for messages; never the token itself)."""
    return "the variable OM_JWT_TOKEN" if os.getenv("OM_JWT_TOKEN") else str(OM_ENV)


def token():
    if os.getenv("OM_JWT_TOKEN"):
        return os.environ["OM_JWT_TOKEN"].strip()
    if not OM_ENV.is_file():
        raise SystemExit(f"OM_JWT_TOKEN not found: the variable is not set and there is no file {OM_ENV} "
                         "(set OM_JWT_TOKEN or OM_ENV_FILE)")
    for line in OM_ENV.read_text(encoding="utf-8-sig").splitlines():
        if line.startswith("OM_JWT_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise SystemExit(f"OM_JWT_TOKEN not found in {OM_ENV}")


def get(path):
    req = urllib.request.Request(OM + path, headers={"Authorization": f"Bearer {token()}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())


def get_all(path):
    """All pages of a list call."""
    rows, after = [], None
    while True:
        page = get(path + (f"&after={urllib.parse.quote(after)}" if after else ""))
        rows += page.get("data", [])
        after = (page.get("paging") or {}).get("after")
        if not after:
            return rows


def om_tables():
    try:
        return get_all(f"/tables?limit=200&include=non-deleted&database={SERVICE}.ORCL")
    except urllib.error.HTTPError as e:
        if e.code in (400, 404):      # service / database not created yet
            return []
        raise


def table_of(case):
    """Table name from an entity link like <#E::table::svc.db.schema.TABLE::columns::COL>."""
    return case["entityLink"].split("::")[2].split(">")[0].split(".")[-1]


def om_cases():
    cases = get_all("/dataQuality/testCases?limit=200&fields=testCaseResult")
    return [c for c in cases if f"::{SERVICE}." in c["entityLink"]]


def is_rule(name):
    return re.match(r"^R\d+", name) is not None


def dbt_status():
    """dbt's own status per test name (pass / warn / fail / error) from run_results.json."""
    path = TARGET / "run_results.json"
    if not path.exists():
        return {}
    out = {}
    for r in json.loads(path.read_text(encoding="utf-8")).get("results", []):
        parts = r["unique_id"].split(".")
        if parts[0] == "test":
            out[parts[2]] = r["status"]
    return out


def cmd_filter():
    print("(?i)^(" + "|".join(project_tables()) + ")$")


def cmd_registered():
    have = {t["name"].upper() for t in om_tables()}
    missing = [t for t in project_tables() if t not in have]
    if missing:
        more = " ..." if len(missing) > 6 else ""
        print(f"     {len(missing)} project table(s) not in OpenMetadata yet: {', '.join(missing[:6])}{more}")
        sys.exit(1)
    print(f"     All {len(project_tables())} project tables are registered in OpenMetadata.")


def status_text(case, dbt):
    res = case.get("testCaseResult") or {}
    status = res.get("testCaseStatus", "no result")
    text = {"Success": "PASS", "Failed": "FAIL"}.get(status, status.upper())
    if dbt.get(case["name"]) == "warn" and text != "PASS":
        text += " (dbt: warn)"
    return text


def cmd_rules():
    cases = om_cases()
    dbt = dbt_status()
    rules = sorted((c for c in cases if is_rule(c["name"])), key=lambda c: c["name"])
    print(f"Business rules in OpenMetadata ({len(rules)}):")
    if rules:
        w = max(len(c["name"]) for c in rules)
        print(f"  {'Rule':<{w}}  {'Table':<32} Status")
        print(f"  {'-' * w}  {'-' * 32} ------")
        for c in rules:
            print(f"  {c['name']:<{w}}  {table_of(c):<32} {status_text(c, dbt)}")
        if any(not c.get("testCaseResult") for c in rules):
            print("  NO RESULT = run_results.json has no result for this test yet (it is older than the test).")
            print("              Run .\\run_dbt.ps1 test (or .\\run_demo.ps1) and push again.")
    else:
        print("  none yet - run the demo (dbt test) and push again.")
    print(f"\n(+ {len(cases) - len(rules)} other dbt tests - open a table at http://localhost:8591 -> Data Observability tab)")


def cmd_check():
    tables = om_tables()
    print(f"Tables in service {SERVICE}: {len(tables)} (expected {len(project_tables())})")
    with_dbt = 0
    edges = set()
    for t in tables:
        fqn = urllib.parse.quote(t["fullyQualifiedName"], safe="")
        lin = get(f"/lineage/table/name/{fqn}?upstreamDepth=1&downstreamDepth=1")
        names = {n["id"]: n["fullyQualifiedName"].split(".")[-1] for n in lin.get("nodes", [])}
        names[lin["entity"]["id"]] = t["name"]
        for e in lin.get("upstreamEdges", []) + lin.get("downstreamEdges", []):
            edges.add((names.get(e["fromEntity"], "?"), names.get(e["toEntity"], "?")))
        try:
            dm = get(f"/tables/name/{fqn}?fields=dataModel").get("dataModel")
        except urllib.error.HTTPError:
            dm = None
        with_dbt += 1 if dm else 0
    print(f"Tables with a dbt model attached: {with_dbt}")
    print(f"Lineage edges (table -> table): {len(edges)}")
    for a, b in sorted(e for e in edges if e[1].upper().startswith("RPT_")):
        print(f"  {a:<28} -> {b}")
    cases = om_cases()
    status = Counter((c.get("testCaseResult") or {}).get("testCaseStatus", "no result") for c in cases)
    print(f"Test cases: {len(cases)}  ->  {dict(status)}")
    rules = [c for c in cases if is_rule(c["name"])]
    print(f"  of which business rules (R...): {len(rules)}")
    by_table = Counter(table_of(c) for c in cases)
    for name, n in sorted(by_table.items()):
        print(f"  {name:<32} {n:>3} tests")


if __name__ == "__main__":
    commands = {"filter": cmd_filter, "registered": cmd_registered, "rules": cmd_rules, "check": cmd_check}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        raise SystemExit("Usage: python om_tools.py filter | registered | rules | check")
    try:
        commands[sys.argv[1]]()
    except urllib.error.HTTPError as e:
        hint = f" - the token in {token_source()} is no longer valid" if e.code == 401 else ""
        raise SystemExit(f"OpenMetadata answered HTTP {e.code}{hint}")
    except urllib.error.URLError as e:
        raise SystemExit(f"OpenMetadata is not reachable at {OM}: {e.reason}")
