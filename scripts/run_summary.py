"""Print an easy-to-read summary of the last `dbt run` / `dbt build`.

Reads dbt_project/target/run_results.json and manifest.json and shows one row per table:
layer, table, load type, result and what changed in Oracle in this run:
  merge (incremental) tables : New / Changed / Removed / Same rows
  rebuilt (full) tables      : number of rows (rejected tables: error rows)

Usage:
  python scripts/run_summary.py --mark                 print the current Oracle time (before dbt runs)
  python scripts/run_summary.py --since "<db time>"    summary, counting changes made after <db time>
  python scripts/run_summary.py                        summary with totals only (no New/Changed/Removed)

Times always come from Oracle (select systimestamp from dual), never from this computer:
the database clock is in another time zone. This is a report only: the summary always exits with 0.
"""

import argparse
import json
import os
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "dbt_project" / "target"

LAYERS = ["Silver - clean", "Silver - errors", "Gold - dims", "Gold - facts", "Gold - reports"]
LAYER_BY_FOLDER = {
    "silver/clean": "Silver - clean",
    "silver/rejected": "Silver - errors",
    "gold/dims": "Gold - dims",
    "gold/facts": "Gold - facts",
    "gold/reports": "Gold - reports",
}
RESULT_TEXT = {"success": "OK", "error": "FAILED", "skipped": "SKIPPED"}
TS_FORMAT = "YYYY-MM-DD HH24:MI:SS.FF"
SINCE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}(\.\d{1,9})?$")
IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_$#]*$")


# ---------------------------------------------------------------------------
# Oracle
# ---------------------------------------------------------------------------
def connect():
    """One Oracle connection from the .env login. Tries 3 times (the AWS server sometimes times out)."""
    import oracledb
    from dotenv import load_dotenv

    load_dotenv(ROOT / ".env")
    dsn = f"{os.environ['ORACLE_HOST']}:{os.environ['ORACLE_PORT']}/{os.environ['ORACLE_SERVICE']}"
    last_error = None
    for attempt in range(3):
        try:
            return oracledb.connect(user=os.environ["ORACLE_USER"], password=os.environ["ORACLE_PASSWORD"],
                                    dsn=dsn, tcp_connect_timeout=15)
        except oracledb.Error as e:
            last_error = e
            if attempt < 2:
                time.sleep(5)
    raise last_error


def db_now(cur):
    # Same expression the models use for inserted_at / updated_at.
    cur.execute(f"select to_char(cast(systimestamp as timestamp), '{TS_FORMAT}6') from dual")
    return cur.fetchone()[0]


def mark():
    """Print the current Oracle time and nothing else. Exit 1 (no output) if Oracle cannot be reached."""
    try:
        with connect() as conn, conn.cursor() as cur:
            print(db_now(cur))
        return 0
    except Exception:
        return 1


# ---------------------------------------------------------------------------
# dbt result files
# ---------------------------------------------------------------------------
def layer_of(node):
    path = (node.get("path") or node.get("original_file_path") or "").replace("\\", "/").lower()
    for folder, layer in LAYER_BY_FOLDER.items():
        if path.startswith(folder + "/") or f"/{folder}/" in path:
            return layer
    return "Other"


def first_error_line(message):
    """The most useful line of a dbt error: the ORA-/DPY- line if there is one, else the first line."""
    lines = [l.strip() for l in (message or "").splitlines() if l.strip()]
    if not lines:
        return "no error message"
    for l in lines:
        if re.search(r"\b(ORA|DPY|PLS)-\d+", l):
            return l
    return lines[0]


def load_models():
    """Model results of the last dbt command, or (None, reason) if there are none."""
    run_results_file, manifest_file = TARGET / "run_results.json", TARGET / "manifest.json"
    for f in (run_results_file, manifest_file):
        if not f.exists():
            return None, f"{f} does not exist - run dbt first:  .\\run_dbt.ps1 run"
    run_results = json.loads(run_results_file.read_text(encoding="utf-8"))
    nodes = json.loads(manifest_file.read_text(encoding="utf-8"))["nodes"]
    args = run_results.get("args") or {}
    full_refresh = bool(args.get("full_refresh"))

    models = []
    for r in run_results.get("results", []):
        uid = r.get("unique_id", "")
        if not uid.startswith("model."):
            continue                      # tests (dbt build) have their own summary
        node = nodes.get(uid, {})
        materialized = (node.get("config") or {}).get("materialized", "table")
        if materialized not in ("table", "incremental"):
            continue                      # ephemeral / views: no table in Oracle
        layer = layer_of(node)
        if materialized == "incremental":
            load_type = "full refresh" if full_refresh else "merge"
        else:
            load_type = "rebuilt"
        models.append({
            "layer": layer,
            "table": (node.get("alias") or node.get("name") or uid.split(".")[-1]).upper(),
            "schema": (node.get("schema") or "").upper(),
            "incremental": materialized == "incremental",
            "rejected": layer == "Silver - errors",
            "load_type": load_type,
            "status": r.get("status", ""),
            "result": RESULT_TEXT.get(r.get("status", ""), str(r.get("status", "")).upper()),
            "message": r.get("message") or "",
        })
    if not models:
        which = args.get("which") or "unknown"
        if which in ("run", "build"):
            return None, f"the last dbt {which} built no tables (nothing matched the selection)."
        return None, f"run_results.json has no model results (the last dbt command was '{which}', not 'run' or 'build')."
    order = {layer: i for i, layer in enumerate(LAYERS)}
    models.sort(key=lambda m: (order.get(m["layer"], len(LAYERS)), m["table"]))
    return {"models": models, "elapsed": run_results.get("elapsed_time"), "which": args.get("which")}, None


# ---------------------------------------------------------------------------
# Counts
# ---------------------------------------------------------------------------
INCREMENTAL_SQL = """
with p as (select to_timestamp(:since, '{fmt}') s from dual)
select
    sum(case when t.inserted_at >= p.s then 1 else 0 end),
    sum(case when t.inserted_at < p.s and t.updated_at >= p.s and t.is_deleted = 'N' then 1 else 0 end),
    sum(case when t.inserted_at < p.s and t.updated_at >= p.s and t.is_deleted = 'Y' then 1 else 0 end),
    sum(case when t.inserted_at < p.s and (t.updated_at is null or t.updated_at < p.s)
              and t.is_deleted = 'N' then 1 else 0 end)
from {table} t cross join p
"""


def table_ref(m):
    names = [n for n in (m["schema"], m["table"]) if n]
    if not all(IDENT_RE.match(n) for n in names):
        raise ValueError(f"unexpected table name {'.'.join(names)}")
    return ".".join(names)


def fill_counts(models, since, conn=None):
    """Adds m['counts'] to every table that ran OK. Returns a note when Oracle could not be used.
    conn = an open connection to use (it is left open); None = open one here and close it."""
    if conn is not None:
        with conn.cursor() as cur:
            _count(cur, models, since)
        return None
    try:
        conn = connect()
    except Exception as e:
        return f"Oracle could not be reached to count the rows ({type(e).__name__}) - counts are shown as '-'."
    with conn, conn.cursor() as cur:
        _count(cur, models, since)
    return None


def _count(cur, models, since):
    for m in models:
        if m["status"] != "success":
            continue
        try:
            if m["incremental"] and since:
                cur.execute(INCREMENTAL_SQL.format(fmt=TS_FORMAT, table=table_ref(m)), since=since)
                m["counts"] = [int(v or 0) for v in cur.fetchone()]
            elif m["incremental"]:
                cur.execute(f"select count(*) from {table_ref(m)} where is_deleted = 'N'")
                m["counts"] = [int(cur.fetchone()[0])]
            else:
                cur.execute(f"select count(*) from {table_ref(m)}")
                m["counts"] = [int(cur.fetchone()[0])]
        except Exception as e:
            m["count_error"] = type(e).__name__


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------
def print_summary(data, since, note):
    models = data["models"]
    which = data.get("which") or "run"
    title = f"RUN SUMMARY - dbt {which}"
    if since:
        title += f" (changes since {since[:19]}, Oracle time)"
    print()
    print("=" * 78)
    print(" " + title)
    print("=" * 78)

    headers = ["Layer", "Table", "Load type", "Result"]
    nums = ["New", "Changed", "Removed", "Same"] if since else ["Rows"]
    rows = []
    for m in models:
        base = [m["layer"], m["table"], m["load_type"], m["result"]]
        counts = m.get("counts")
        if counts is None:
            if m["incremental"] and since:
                rows.append((base, ["-", "-", "-", "-"], None))
            else:
                rows.append((base, None, "-"))
        elif m["incremental"] and since:
            rows.append((base, [str(c) for c in counts], None))
        elif m["incremental"]:
            rows.append((base, None, f"{counts[0]} current row{'' if counts[0] == 1 else 's'}"))
        else:
            word = "error row" if m["rejected"] else "row"
            rows.append((base, None, f"{counts[0]} {word}{'' if counts[0] == 1 else 's'}"))

    widths = [max([len(h)] + [len(r[0][i]) for r in rows]) for i, h in enumerate(headers)]
    num_w = [max([len(h)] + [len(r[1][i]) for r in rows if r[1]]) for i, h in enumerate(nums)]

    def line(base, numbers=None, text=None):
        s = "  ".join(v.ljust(w) for v, w in zip(base, widths))
        if numbers is not None:
            s += "  " + "  ".join(v.rjust(w) for v, w in zip(numbers, num_w))
        elif text is not None:
            s += "  " + text
        return "  " + s.rstrip()

    if since:
        print(line(headers, nums))
        print(line(["-" * w for w in widths], ["-" * w for w in num_w]))
    else:
        print(line(headers, text="Rows"))
        print(line(["-" * w for w in widths], text="-" * 16))
    prev_layer = None
    for base, numbers, text in rows:
        if prev_layer is not None and base[0] != prev_layer:
            print()
        prev_layer = base[0]
        print(line(base, numbers, text))

    print()
    if since:
        print("  New = rows added | Changed = rows updated | Removed = rows marked deleted (is_deleted = 'Y')")
        print("  Same = current rows left untouched by this run (the merge skipped them)")
    else:
        print("  No start time given (--since), so New / Changed / Removed cannot be shown - totals only.")
    if note:
        print("  Note: " + note)
    missing = [m["table"] for m in models if m.get("count_error")]
    if missing:
        print("  Note: could not count the rows of " + ", ".join(missing))

    took = data.get("elapsed")
    took_text = f"took {took:.1f} s" if isinstance(took, (int, float)) else "time unknown"
    failed = [m for m in models if m["status"] == "error"]
    skipped = [m for m in models if m["status"] == "skipped"]
    print()
    if not failed and not skipped:
        print(f"  RESULT: All {len(models)} table{'' if len(models) == 1 else 's'} OK | {took_text}")
    else:
        if failed:
            print(f"  RESULT: {len(failed)} FAILED, {len(models) - len(failed) - len(skipped)} OK"
                  + (f", {len(skipped)} SKIPPED" if skipped else "") + f" | {took_text}")
            for m in failed:
                print(f"    FAILED: {m['table']} - {first_error_line(m['message'])}")
        else:
            print(f"  RESULT: {len(skipped)} SKIPPED, {len(models) - len(skipped)} OK | {took_text}")
        if skipped:
            print("    SKIPPED (not built because a table they need failed): "
                  + ", ".join(m["table"] for m in skipped))
    print("=" * 78)


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--mark", action="store_true", help="only print the current Oracle time")
    parser.add_argument("--since", help='Oracle time captured before dbt ran, "YYYY-MM-DD HH24:MI:SS.FF"')
    a = parser.parse_args()

    if a.mark:
        return mark()

    since = (a.since or "").strip() or None
    if since and not SINCE_RE.match(since):
        print(f"Ignoring --since '{since}': expected YYYY-MM-DD HH24:MI:SS.FF - totals only.")
        since = None

    data, reason = load_models()
    if data is None:
        print("RUN SUMMARY: " + reason)
        return 0
    note = fill_counts(data["models"], since)
    print_summary(data, since, note)
    return 0


if __name__ == "__main__":
    code = 0
    try:
        code = main()
    except Exception as e:  # a report must never break the run
        print(f"run_summary.py could not finish: {type(e).__name__}: {e}")
    sys.exit(code or 0)
