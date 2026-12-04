"""Print a readable summary of the last `dbt test` run.

Reads dbt_project/target/run_results.json and manifest.json and shows:
  1. test totals per layer (BRONZE / SILVER / GOLD)
  2. the business rules R001, R002, ...: the bronze test (bad rows found in the raw data),
     rejected rows (counted in the SLV_*_REJECTED tables in Oracle) and the result of the silver test
  3. every other test that did not pass
  4. the row balance per table (bronze rows = good rows + rejected rows)

This is a report only: it always exits with code 0.
Usage:  python scripts/test_summary.py [--target-dir PATH]
"""

import argparse
import csv
import json
import os
import re
import sys
import time
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_TARGET = ROOT / "dbt_project" / "target"
PLANTED_CSV = ROOT / "input_data" / "planted_issues.csv"
LAYERS = ["BRONZE", "SILVER", "GOLD"]
REJECTED_TABLES = ["SLV_PRODUCTS_REJECTED", "SLV_DISTRIBUTORS_REJECTED", "SLV_PRODUCTION_BATCHES_REJECTED",
                   "SLV_INVENTORY_REJECTED", "SLV_SALES_ORDERS_REJECTED"]
# Rules that have no test file of their own: they only show up in the rejected tables.
RULE_TEXT = {"R000": "The key (ID) is missing",
             "R007": "Duplicate row (one copy is kept, the extra copies are rejected)",
             "R010": "Negative stock",
             "R011": "Unknown distributor",
             "R012": "Inventory row of a batch that was rejected or does not exist"}
RULE_RE = re.compile(r"^(R\d{3})", re.IGNORECASE)
HEADER_RE = re.compile(r"^--[ \t]*(\w+)[ \t]*:[ \t]*(.*)$")


def header_of(test_node):
    """The "-- key: value" lines at the top of a singular test file (tests/business_rules/*.sql)."""
    header = {}
    for line in (test_node.get("raw_code") or "").splitlines():
        m = HEADER_RE.match(line.strip())
        if not m:
            if line.strip():
                break
            continue
        header.setdefault(m.group(1).lower(), m.group(2).strip())
    return header


def layer_of(test_node, nodes):
    """Layer of a test.

    A test defined in a yml file under models/bronze, models/silver or models/gold belongs to that
    layer (so rows_balance and the tests on the *_rejected models count as SILVER, even though
    rows_balance also reads the bronze source). A singular test (one SQL file per business rule in
    tests/business_rules) says its layer in its "-- layer:" header line or its name suffix
    (_bronze / _silver / _gold). Otherwise: BRONZE if the test reads a source,
    SILVER if it reads a silver model, else GOLD.
    """
    path = test_node.get("original_file_path", "").replace("\\", "/").lower()
    for layer in LAYERS:
        if f"models/{layer.lower()}/" in path:
            return layer
    if not test_node.get("test_metadata"):   # singular test
        stated = header_of(test_node).get("layer", "").upper()
        if stated in LAYERS:
            return stated
        suffix = (test_node.get("name") or "").rsplit("_", 1)[-1].upper()
        if suffix in LAYERS:
            return suffix
    deps = test_node.get("depends_on", {}).get("nodes", [])
    if any(d.startswith("source.") for d in deps):
        return "BRONZE"
    for d in deps:
        if not d.startswith("model."):
            continue
        model = nodes.get(d, {})
        path = model.get("path", "").replace("\\", "/")
        name = model.get("name") or d.split(".")[-1]
        if path.startswith("silver/") or "/silver/" in model.get("original_file_path", "").replace("\\", "/") \
                or name.lower().startswith("slv_"):
            return "SILVER"
    return "GOLD"


def failures_of(result):
    return result.get("failures") or 0


def cell(results):
    """Text for one test cell of the business rules table: "PASS", "FAIL 3", ..."""
    if not results:
        return "-"
    statuses = {r["status"] for r in results}
    bad = sum(failures_of(r) for r in results)
    if "error" in statuses:
        return "ERROR"
    if "fail" in statuses:
        return f"FAIL {bad}"
    if "warn" in statuses:
        return f"WARN {bad} bad rows"
    if statuses <= {"pass"}:
        return "PASS"
    return "/".join(sorted(s.upper() for s in statuses))


def planted_per_rule():
    if not PLANTED_CSV.exists():
        return {}
    counts = defaultdict(int)
    with PLANTED_CSV.open(newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            counts[(row.get("rule") or "").strip().upper()] += 1
    return counts


def split_list(text):
    """'R001; R004' -> ['R001', 'R004']"""
    return [part.strip() for part in re.split(r"[;,]", text or "") if part.strip()]


def short_error(e):
    """First line of an error message (never contains the password)."""
    text = str(e).strip()
    return text.splitlines()[0][:120] if text else type(e).__name__


def rejected_per_rule():
    """Rejected rows per rule id, counted in the SLV_*_REJECTED tables in Oracle.

    Returns (counts, examples, note): counts = {rule: rows} or None when Oracle cannot be reached,
    examples = {rule: example reject reason}, note = text to print under the table (or "").
    A row with rule id 'R001; R004' counts once for each rule. The password is never printed.
    """
    try:
        import oracledb
        from dotenv import load_dotenv
    except ImportError as e:
        return None, {}, f"Rejected rows not counted: Python package missing ({e.name})."
    load_dotenv(ROOT / ".env")
    required = ["ORACLE_HOST", "ORACLE_PORT", "ORACLE_SERVICE", "ORACLE_USER", "ORACLE_PASSWORD"]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        return None, {}, f"Rejected rows not counted: missing in .env: {', '.join(missing)}."
    dsn = f"{os.environ['ORACLE_HOST']}:{os.environ['ORACLE_PORT']}/{os.environ['ORACLE_SERVICE']}"
    conn = None
    for attempt in range(1, 4):
        try:
            conn = oracledb.connect(user=os.environ["ORACLE_USER"], password=os.environ["ORACLE_PASSWORD"],
                                    dsn=dsn, tcp_connect_timeout=15)
            break
        except Exception as e:
            if "DPY-6005" in str(e) and attempt < 3:
                time.sleep(5)
                continue
            return None, {}, f"Rejected rows not counted: Oracle could not be reached ({short_error(e)})."
    counts, examples, not_built = defaultdict(int), {}, []
    try:
        cur = conn.cursor()
        for table in REJECTED_TABLES:
            try:
                # current rejected rows only: is_deleted = 'Y' = fixed since (kept for history)
                cur.execute(f"SELECT rule_id, reject_reason, COUNT(*) FROM {table} WHERE is_deleted = 'N' "
                            "GROUP BY rule_id, reject_reason")
                rows = cur.fetchall()
            except Exception as e:
                if "ORA-00942" in str(e):      # table or view does not exist
                    not_built.append(table)
                    continue
                raise
            for rule_text, reason_text, cnt in rows:
                rules = [r.upper() for r in split_list(rule_text)]
                reasons = split_list(reason_text)
                for i, rule in enumerate(dict.fromkeys(rules)):
                    counts[rule] += cnt
                    # rule ids and reasons are joined in the same order: take the matching reason if possible
                    examples.setdefault(rule, reasons[i] if len(reasons) == len(rules) else (reason_text or ""))
    except Exception as e:
        return None, {}, f"Rejected rows not counted: the rejected tables could not be read ({short_error(e)})."
    finally:
        try:
            conn.close()
        except Exception:
            pass
    note = f"Not built yet (not counted): {', '.join(not_built)}." if not_built else ""
    return counts, examples, note


def print_table(headers, rows, indent="  "):
    widths = [max(len(str(h)), *(len(str(r[i])) for r in rows)) if rows else len(str(h))
              for i, h in enumerate(headers)]
    print(indent + "  ".join(str(h).ljust(w) for h, w in zip(headers, widths)).rstrip())
    print(indent + "  ".join("-" * w for w in widths))
    for r in rows:
        print(indent + "  ".join(str(v).ljust(w) for v, w in zip(r, widths)).rstrip())


def short_name(node, uid):
    name = node.get("name") or uid.split(".")[2]
    if name.startswith("source_"):
        name = name[len("source_"):]
    return name if len(name) <= 70 else name[:67] + "..."


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target-dir", default=str(DEFAULT_TARGET),
                        help="folder with run_results.json and manifest.json (default: dbt_project/target)")
    target = Path(parser.parse_args().target_dir)

    run_results_file, manifest_file = target / "run_results.json", target / "manifest.json"
    for f in (run_results_file, manifest_file):
        if not f.exists():
            print(f"No test results found: {f} does not exist.")
            print("Run the tests first:  .\\run_dbt.ps1 test")
            return
    try:
        results = json.loads(run_results_file.read_text(encoding="utf-8"))["results"]
        nodes = json.loads(manifest_file.read_text(encoding="utf-8"))["nodes"]
    except (ValueError, KeyError) as e:
        print(f"Could not read the dbt result files in {target}: {e}")
        return

    tests = [r for r in results if r.get("unique_id", "").startswith("test.")]
    if not tests:
        print(f"{run_results_file.name} has no test results (the last dbt command was not 'dbt test').")
        print("Run the tests first:  .\\run_dbt.ps1 test")
        return

    # Enrich every result with its layer, name and rule id.
    for r in tests:
        node = nodes.get(r["unique_id"], {})
        r["_layer"] = layer_of(node, nodes)
        r["_name"] = short_name(node, r["unique_id"])
        m = RULE_RE.match(node.get("name", ""))
        r["_rule"] = m.group(1).upper() if m else None
        desc = re.sub(r"^\s*R\d{3}\s*[-:]\s*", "", node.get("description") or header_of(node).get("description", ""))
        desc = re.sub(r"\s*\([^)]*\)", "", desc).strip().rstrip(".")   # drop "(...)" notes to keep it short
        r["_desc"] = desc if len(desc) <= 75 else desc[:72] + "..."

    # 1. Totals per layer
    print("dbt test results per layer")
    print("(BRONZE = raw Excel data, warnings only.  SILVER and GOLD = clean data, must pass.)\n")
    rows = []
    total = defaultdict(int)
    for layer in LAYERS:
        lt = [r for r in tests if r["_layer"] == layer]
        c = defaultdict(int)
        for r in lt:
            c[r["status"]] += 1
        row = [layer, len(lt), c["pass"], c["warn"], c["fail"], c["error"], c["skipped"]]
        for k, v in zip(["tests", "pass", "warn", "fail", "error", "skipped"], row[1:]):
            total[k] += v
        rows.append(row)
    rows.append(["TOTAL", total["tests"], total["pass"], total["warn"], total["fail"], total["error"],
                 total["skipped"]])
    print_table(["Layer", "Tests", "Pass", "Warn", "Fail", "Error", "Skipped"], rows)

    # 2. Business rules: the bronze test + rejected rows (from Oracle) + the silver test
    rule_tests = defaultdict(lambda: defaultdict(list))
    descriptions = {}
    for r in sorted(tests, key=lambda r: r["_layer"] != "SILVER"):
        if r["_rule"]:
            rule_tests[r["_rule"]][r["_layer"]].append(r)
            if r["_desc"] and r["_rule"] not in descriptions:
                descriptions[r["_rule"]] = r["_desc"]
    rejected, examples, note = rejected_per_rule()
    rule_ids = sorted(set(rule_tests) | {k for k in (rejected or {}) if RULE_RE.match(k)})
    print("\nBusiness rules (BRONZE test = warning only; in SILVER a row that breaks a rule goes to a "
          "SLV_*_REJECTED table)\n")
    if not rule_ids:
        print("  No business rule tests (names starting with R001, R002, ...) in this run.")
    else:
        planted = planted_per_rule()
        has_gold = any(rule_tests[k]["GOLD"] for k in rule_tests)
        headers = ["Rule", "Description", "Bronze test", "Rejected rows", "Silver test"] \
            + (["Gold test"] if has_gold else [])
        if planted:
            headers.append("Planted")
        rows = []
        for rule in rule_ids:
            desc = descriptions.get(rule) or RULE_TEXT.get(rule) or examples.get(rule, "")
            desc = desc if len(desc) <= 75 else desc[:72] + "..."
            row = [rule, desc, cell(rule_tests[rule]["BRONZE"]),
                   "-" if rejected is None else rejected.get(rule, 0), cell(rule_tests[rule]["SILVER"])]
            if has_gold:
                row.append(cell(rule_tests[rule]["GOLD"]))
            if planted:
                row.append(planted.get(rule, 0))
            rows.append(row)
        print_table(headers, rows)
        print("\n  Bronze test = bad rows found in the raw data; Rejected rows = rows set aside by silver;")
        print("  Silver test = clean data must pass.")
        print("  Bronze test   = dbt test on the raw BRZ_* table: it only warns (WARN n bad rows).")
        print("  Rejected rows = bad rows that arrived and were set aside in the SLV_*_REJECTED tables")
        print("                  (a row that breaks 2 rules is counted once for each rule).")
        print("  Silver test   = dbt test on the clean SLV_* table: PASS = no bad row is left.")
        print("  \"-\"           = no test file for this rule in that layer (it is checked while the rows are split).")
        if planted:
            print("  Planted       = bad rows put into the Excel files on purpose (input_data/planted_issues.csv).")
    if note:
        print(f"\n  Note: {note}")

    # 3. Other tests that did not pass
    others = [r for r in tests if not r["_rule"] and r["status"] != "pass"]
    print("\nOther tests that did not pass\n")
    if not others:
        print("  None - all other tests passed.")
    else:
        order = {layer: i for i, layer in enumerate(LAYERS)}
        others.sort(key=lambda r: (order[r["_layer"]], -failures_of(r), r["_name"]))
        print_table(["Layer", "Status", "Bad rows", "Test"],
                    [[r["_layer"], r["status"].upper(), "-" if r["status"] == "error" else failures_of(r), r["_name"]]
                     for r in others])

    # 4. Row balance per table: bronze rows = good rows + rejected rows
    balance = []
    for r in tests:
        node = nodes.get(r["unique_id"], {})
        if (node.get("test_metadata") or {}).get("name") != "rows_balance":
            continue
        model = node.get("attached_node") or next(
            (d for d in node.get("depends_on", {}).get("nodes", [])
             if d.startswith("model.") and not d.endswith("_rejected")), "")
        table = model.split(".")[-1].upper() or r["_name"]
        balance.append(f"{table} {'PASS' if r['status'] == 'pass' else r['status'].upper()}")
    if balance:
        print("\nRow balance (bronze rows = good rows + rejected rows): " + ", ".join(sorted(balance)))

    bad_clean = [r for r in tests if r["_layer"] != "BRONZE" and r["status"] in ("fail", "error")]
    print()
    if bad_clean:
        print(f"RESULT: {len(bad_clean)} SILVER/GOLD test(s) failed - the clean data needs a look.")
    else:
        print("RESULT: all SILVER and GOLD tests passed - the clean data can be trusted.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # a report must never break the demo
        print(f"test_summary.py could not finish: {type(e).__name__}: {e}")
    sys.exit(0)
