"""Send the failed RECORDS of the failed dbt tests to OpenMetadata.

The push stores Failed and a count on a test case. This script adds the records themselves:
for every dbt test that failed in the last run (dbt status fail or warn) its SQL is run again on
Oracle, the first MAX_ROWS rows are read and stored on its test case. In the tool: open the table ->
Data Observability -> click the test case -> the failed rows are shown under its result.

    python push_failed_rows.py

* Works for every dbt test of the run: the business rules (R001_...) on BRONZE, SILVER and GOLD
  tables and the other dbt tests. Nothing is listed here per rule or table.
* A rule that checks ONE value of a table (row count, column count, sum, ...) returns one summary
  row, not records. That row is sent as it is.
* Only what changed is sent: the same rows as stored already are not sent again.
* No stale rows stay on the screen: OpenMetadata drops the rows of a test case itself when it gets
  the result Success. This script removes what is still there for a test that passes, and for a rule
  that is switched off (Aborted). Removing needs the right "DeleteTestCaseFailedRowsSample" for the
  ingestion-bot; without it one line says so and the old rows of a switched-off rule stay.
* The results come from dbt_project/target/run_results.json, or from the file in OM_RUN_RESULTS
  (push_to_openmetadata.py sets it when the results of the BRONZE check are sent).

push_to_openmetadata.py calls this after the results are sent (OpenMetadata takes failed rows only
on a test case whose last result is Failed). It never fails: on any problem it prints one line and
exits with code 0. The Oracle login comes from .env (scripts/run_summary.py), the ingestion-bot
token from om_tools.py; neither is printed.
"""

import datetime
import decimal
import json
import os
import sys
import urllib.error
from pathlib import Path

import om_tools as om
from sync_rules_from_openmetadata import call, get_all, send

MAX_ROWS = int(os.getenv("OM_FAILED_ROWS") or 50)      # rows shown per test case
MAX_COLUMNS = 30                                       # a wider result is cut after this many columns
MAX_TEXT = 500                                         # longer text in one cell is cut
FAILED = ("fail", "warn")                              # dbt status of a test that found bad rows
OM_FAILED = "Failed"


def short(name):
    """R003_price_above_mrp_gold -> R003; another dbt test keeps its name."""
    return name.split("_", 1)[0] if om.is_rule(name) else name


def plain(value):
    """One cell as a value JSON can hold: dates, decimals, LOBs and bytes become text, long text is cut."""
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and abs(value) != float("inf") else str(value)
    if isinstance(value, decimal.Decimal):
        return int(value) if value == value.to_integral_value() else str(value)
    if isinstance(value, datetime.datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (datetime.date, datetime.time)):
        return value.isoformat()
    if hasattr(value, "read"):                         # CLOB / BLOB
        value = value.read()
    if isinstance(value, (bytes, bytearray)):
        value = bytes(value[:MAX_TEXT]).hex()
    text = str(value)
    return text if len(text) <= MAX_TEXT else text[:MAX_TEXT] + "..."


def limited(sql):
    """The test's SQL with a row limit around it (without a ; at its end)."""
    sql = sql.strip().rstrip(";").rstrip()
    return f"select * from (\n{sql}\n) fetch first {MAX_ROWS} rows only"


def failed_rows(cur, sql):
    """{"columns": [...], "rows": [[...], ...]}: the first MAX_ROWS rows the test's SQL returns."""
    try:
        cur.execute(limited(sql))
    except Exception:                                  # e.g. two columns with the same name: no wrapper
        cur.execute(sql.strip().rstrip(";"))
    columns = [d[0] for d in cur.description][:MAX_COLUMNS]
    rows = [[plain(v) for v in row[:MAX_COLUMNS]] for row in cur.fetchmany(MAX_ROWS)]
    return {"columns": columns, "rows": rows}


def stored_rows(case_id, token):
    """The failed rows OpenMetadata has for this test case, or None."""
    try:
        return call("GET", f"/dataQuality/testCases/{case_id}/failedRowsSample", token)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def same(stored, new):
    return (stored is not None and stored.get("columns") == new["columns"]
            and json.dumps(stored.get("rows")) == json.dumps(new["rows"]))


def why_not(e):
    """One short reason for a line in the log."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code == 403:
            return "HTTP 403 - the ingestion-bot is not allowed to do this in OpenMetadata"
        try:
            text = json.loads(e.read()).get("message") or ""
        except Exception:
            text = ""
        return f"OpenMetadata answered HTTP {e.code}" + (f": {text[:200]}" if text else "")
    return f"{type(e).__name__}: {(str(e).splitlines() or [''])[0][:200]}"


def remove_rows(name, case, why, token):
    """Take the old failed rows of a test case away (only when it has some)."""
    if stored_rows(case["id"], token) is None:
        return
    try:
        call("DELETE", f"/dataQuality/testCases/{case['id']}/failedRowsSample", token)
        print(f"     {short(name)}: {why}, old failed rows removed")
    except Exception as e:
        print(f"     {short(name)}: {why}, but its old failed rows could not be removed ({why_not(e)})")


def main():
    results_file = Path(os.getenv("OM_RUN_RESULTS") or om.TARGET / "run_results.json")
    run = json.loads(results_file.read_text(encoding="utf-8"))
    results = {r["unique_id"].split(".")[2]: r for r in run.get("results", [])
               if r["unique_id"].startswith("test.")}

    # The test cases of this service that came from dbt (the same choice as push_results_fast.py).
    token = om.token()
    dbt_definitions = {d["name"] for d in get_all("/dataQuality/testDefinitions?limit=200&testPlatform=dbt", token)}
    cases = {c["name"]: c for c in get_all("/dataQuality/testCases?limit=200&fields=testDefinition,testCaseResult",
                                           token)
             if f"::{om.SERVICE}." in c["entityLink"]
             and (c.get("testDefinition") or {}).get("name") in dbt_definitions}

    conn = None
    try:
        for name in sorted(cases):
            case, result = cases[name], results.get(name)
            status = (result or {}).get("status")
            om_status = (case.get("testCaseResult") or {}).get("testCaseStatus")
            try:
                if status in FAILED:
                    sql = (result.get("compiled_code") or "").strip()
                    if not sql:
                        print(f"     {short(name)}: failed, but dbt kept no SQL for it - no failed rows sent")
                        continue
                    if conn is None:                   # Oracle is needed only when a test failed
                        sys.path.insert(0, str(om.ROOT / "scripts"))
                        import run_summary
                        conn = run_summary.connect()
                    with conn.cursor() as cur:
                        sample = failed_rows(cur, sql)
                    if not sample["rows"]:             # the data changed since dbt ran the test
                        remove_rows(name, case, "no failed rows any more", token)
                        continue
                    n, total = len(sample["rows"]), result.get("failures") or 0
                    count = f"{n} failed row(s)" if total <= n else f"the first {n} of {total} failed row(s)"
                    if same(stored_rows(case["id"], token), sample):
                        print(f"     {short(name)}: {count} already in OpenMetadata - not sent again")
                        continue
                    send("PUT", f"/dataQuality/testCases/{case['id']}/failedRowsSample?validate=false", token, sample)
                    print(f"     {short(name)}: {count} sent to OpenMetadata")
                elif status in ("pass", "success"):
                    remove_rows(name, case, "passes", token)
                elif om_status != OM_FAILED:           # not run: switched off (Aborted), or no result
                    remove_rows(name, case, f"not run ({om_status or 'no result'})", token)
            except Exception as e:                     # one test must never stop the others
                print(f"     {short(name)}: failed rows not sent ({why_not(e)})")
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:
                pass


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        print(f"     Failed rows not sent: OpenMetadata answered HTTP {e.code}.")
    except SystemExit as e:
        if isinstance(e.code, str):
            print(f"     Failed rows not sent: {e.code}")
    except Exception as e:      # must never stop the push
        print(f"     Failed rows not sent: {type(e).__name__}: {e}")
    sys.exit(0)
