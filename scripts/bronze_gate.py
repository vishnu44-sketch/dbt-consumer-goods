"""BRONZE GATE: test the BRONZE tables after the load and hold back what depends on a bad one.

After the Excel files are loaded into BRZ_*, the dbt tests on the BRONZE tables are run.
For every BRONZE table with a test that finds bad rows, the SILVER / GOLD tables that are
built from it (its dbt descendants) are NOT built in this run. All other tables are built
normally. One mail says what failed, why, what was not loaded and what was loaded.

Usage (from the project folder):
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py check
        Runs "dbt test --select source:bronze" through run_dbt.py and writes the decision to
        logs\\bronze_gate\\last_check.json. A BRONZE table has FAILED when one of its tests is
        not "pass" (a warning with bad rows counts as failed).
        Exit code 0 = the check was made (also when tables failed); other = the check could not run.
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py run --select silver
        Runs "run_dbt.py run <the same arguments>" and leaves out everything that depends on a
        failed BRONZE table (--exclude "source:bronze.<table>+"). Returns dbt's exit code.
        Refuses to run when there is no last_check.json.
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py build
        ONE "dbt run" for all tables, with the same gate as "run", and the result of every table
        (status, seconds, rows, dbt's message; and the tables left out because of the BRONZE check)
        in logs\\bronze_gate\\last_build.json. The old file is deleted first.
        Exit code 0 = dbt ran (also when a table failed: its own box shows that); other = dbt could not run.
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py table-result slv_products
        ONE table of the last build (one Airflow box per table): exit code 0 with one line when it
        was built OK, 1 with dbt's error when it failed, 1 when it was not built. dbt is not started.
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py mail
        Sends ONE alert mail (scripts\\mailer.py, recipients of the "failure" event) when a table
        failed. Nothing failed: prints one line and ends with exit code 99 (Airflow: skipped).
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py result
        Exit code 1 with one line when the last check had failed tables, else 0.
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py result --table BRZ_PRODUCTS
        The same for ONE BRONZE table (one Airflow box per table): exit code 1 when that table
        failed the last check, else 0. dbt is not started.
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py deps
        Writes airflow\\table_dependencies.json from dbt's manifest.json: every real table (model),
        its group (silver / gold / reports) and the tables it is built from. The Airflow flow draws
        one box per table from that file. "check" refreshes it too. The file is only rewritten
        when something changed.
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py docs [--force]
        "dbt docs generate" only when needed: target\\catalog.json is missing, or a file in
        dbt_project\\models, dbt_project\\macros or dbt_project.yml is newer than it. Else one line.
  .venv\\Scripts\\python.exe scripts\\bronze_gate.py test [--dry-run]
        The last "dbt test" of the flow. When every rule reads BRONZE tables only, "check" already
        ran them all: dbt is not started again and the results of the check (kept in
        logs\\bronze_gate\\check_run_results.json) are handed to the push as push_run_results.json.
        With any other rule (SILVER / GOLD) it runs "dbt test" as before. --dry-run only says which.
        The Airflow flow gives "check" and "test" its run id (--run-id <id>): the results of the check
        are reused only when both carry the same id (by hand, without it, they also match).

For try-outs (nothing of this is used by the pipeline):
  * BRONZE_GATE_MANIFEST = path of another manifest.json ("test" only).
  * BRONZE_GATE_FILE = path of another last_check.json (read and written by all commands).
  * BRONZE_GATE_BUILD_FILE = path of another last_build.json (build / table-result).
  * check --from-results <run_results.json>   decide from that file instead of running dbt.
  * mail --print                              only show the mail text; nothing is sent or saved.
"""

import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TARGET = ROOT / "dbt_project" / "target"
CHECK_FILE = Path(os.getenv("BRONZE_GATE_FILE") or ROOT / "logs" / "bronze_gate" / "last_check.json")
BUILD_FILE = Path(os.getenv("BRONZE_GATE_BUILD_FILE") or ROOT / "logs" / "bronze_gate" / "last_build.json")
DEPS_FILE = ROOT / "airflow" / "table_dependencies.json"      # read by the Airflow flow
MANIFEST_FILE = Path(os.getenv("BRONZE_GATE_MANIFEST") or TARGET / "manifest.json")    # "test": which rules exist
# The dbt results of the BRONZE check, kept for the push to OpenMetadata when the last "dbt test" is not needed.
CHECK_RESULTS = ROOT / "logs" / "bronze_gate" / "check_run_results.json"
PUSH_RESULTS = ROOT / "logs" / "bronze_gate" / "push_run_results.json"    # read by push_to_openmetadata.py
SOURCE = "bronze"                       # the dbt source name of the BRZ_ tables
SKIP_CODE = 99                          # "mail": nothing to send
RUN_ID = None                           # --run-id <id>: the Airflow run ("check" notes it, "test" compares it)


def run_dbt(arguments, summary=True):
    """run_dbt.py (same Python as this script) with its OpenMetadata part off. Returns dbt's exit code."""
    env = dict(os.environ, DBT_NO_OPENMETADATA="1")
    if not summary:
        env["DBT_NO_SUMMARY"] = "1"
    sys.stdout.flush()
    return subprocess.run([sys.executable, "-u", str(ROOT / "run_dbt.py"), *arguments],
                          cwd=ROOT, env=env).returncode


def summary_module():
    """scripts\\run_summary.py: its Oracle connection (login from .env, 3 tries) and the run summary."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import run_summary
    return run_summary


def rows(n):
    return f"{n} row" + ("" if n == 1 else "s")


def reason(node, result):
    """Why the test failed, in plain words."""
    n = result.get("failures") or 0
    if result.get("status") in ("error", "skipped"):
        message = " ".join(str(result.get("message") or "").split())[:200]
        return f"the test {node['name']} could not run ({result.get('status')}): {message}"
    meta = node.get("test_metadata") or {}
    kwargs = meta.get("kwargs") or {}
    column = node.get("column_name") or kwargs.get("column_name")
    if meta.get("name") == "not_null" and column:
        return f"{column} is empty in {rows(n)}"
    if meta.get("name") == "expression_is_true" and kwargs.get("expression"):
        return f"{rows(n)} where this is not true: {kwargs['expression']}"
    # A rule file (tests\business_rules\*.sql) says what it checks in its "-- description:" header line.
    for line in str(node.get("raw_code") or "").splitlines():
        if line.lower().startswith("-- description:") and line.split(":", 1)[1].strip():
            return f"{rows(n)} break the rule \"{line.split(':', 1)[1].strip()}\" ({node['name']})"
    return f"test {node['name']}: {rows(n)} with bad data"


def table_name(node):
    return (node.get("identifier") or node.get("alias") or node["name"]).upper()


def descendants(manifest, source_id):
    """Names of the real tables built (directly or not) from this source; ephemeral models are not tables."""
    seen, todo = set(), [source_id]
    while todo:
        for child in manifest["child_map"].get(todo.pop(), []):
            if child.startswith("model.") and child not in seen:
                seen.add(child)
                todo.append(child)
    return sorted(table_name(manifest["nodes"][m]) for m in seen
                  if manifest["nodes"][m]["config"].get("materialized") != "ephemeral")


def decide(manifest, run_results):
    """The decision as a dict: failed BRONZE tables, blocked tables, tables that still load."""
    sources = {k: s for k, s in manifest["sources"].items() if s["source_name"] == SOURCE}
    failed, tested = {}, set()
    for result in run_results.get("results", []):
        node = manifest["nodes"].get(result["unique_id"])
        if node is None or node["resource_type"] != "test":
            continue
        for source_id in node["depends_on"]["nodes"]:
            if source_id not in sources:
                continue
            tested.add(source_id)
            if result["status"] == "pass":
                continue
            failed.setdefault(source_id, []).append({
                "test": node["name"],
                "status": result["status"],
                "bad_rows": result.get("failures") or 0,
                "reason": reason(node, result),
                "sql": (result.get("compiled_code") or "").strip(),
            })
    all_tables = sorted(table_name(n) for n in manifest["nodes"].values()
                        if n["resource_type"] == "model" and n["config"].get("materialized") != "ephemeral")
    failed_list, blocked = [], set()
    for source_id in sorted(failed):
        not_loaded = descendants(manifest, source_id)
        blocked.update(not_loaded)
        failed_list.append({"table": table_name(sources[source_id]), "source": sources[source_id]["name"],
                            "tests": failed[source_id], "not_loaded": not_loaded})
    return {
        "checked_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "tests_run": len(run_results.get("results", [])),
        "failed": failed_list,
        "passed": sorted(table_name(sources[s]) for s in tested if s not in failed),
        "not_tested": sorted(table_name(s) for k, s in sources.items() if k not in tested),
        "blocked": sorted(blocked),
        "loaded": [t for t in all_tables if t not in blocked],
    }


def dependencies(manifest):
    """{"sources": {name: TABLE}, "models": {name: {table, group, sources, models}}} for the Airflow flow.

    Only real tables are listed. The parents of a table are its nearest real parents:
    an ephemeral model (int_*) is not a table, so its own parents are taken instead.
    """
    nodes = manifest["nodes"]

    def is_table(node_id):
        node = nodes.get(node_id)
        return (node is not None and node["resource_type"] == "model"
                and node["config"].get("materialized") != "ephemeral")

    def parents(node_id, found, seen):
        for parent in nodes[node_id]["depends_on"]["nodes"]:
            if parent in seen:
                continue
            seen.add(parent)
            if parent in sources or is_table(parent):
                found.add(parent)
            elif parent in nodes and nodes[parent]["resource_type"] == "model":
                parents(parent, found, seen)            # ephemeral: look through it
        return found

    sources = {k: s for k, s in manifest["sources"].items() if s["source_name"] == SOURCE}
    models = {}
    for node_id in sorted(n for n in nodes if is_table(n)):
        node = nodes[node_id]
        found = parents(node_id, set(), set())
        folders = node["fqn"][1:-1]                     # e.g. ["gold", "reports"]
        group = "reports" if "reports" in folders else (folders[0] if folders else "models")
        models[node["name"]] = {
            "table": table_name(node),
            "group": group,
            "sources": sorted(sources[p]["name"] for p in found if p in sources),
            "models": sorted(nodes[p]["name"] for p in found if p in nodes),
        }
    return {"sources": {s["name"]: table_name(s) for s in sorted(sources.values(), key=lambda s: s["name"])},
            "models": models}


def write_dependencies(manifest):
    """Write DEPS_FILE (temp file + replace, so a reader never sees half a file). True when it changed."""
    text = json.dumps(dependencies(manifest), indent=2) + "\n"
    try:
        if DEPS_FILE.read_text(encoding="utf-8") == text:
            return False
    except OSError:
        pass
    tmp = DEPS_FILE.with_name(DEPS_FILE.name + ".tmp")
    tmp.write_text(text, encoding="utf-8", newline="\n")
    os.replace(tmp, DEPS_FILE)
    return True


def print_decision(d):
    print(f"\nBRONZE CHECK  {d['checked_at']}  ({d['tests_run']} test(s) run)\n")
    print(f"  {'BRONZE table':<28} {'Result':<8} Reason")
    print(f"  {'-' * 28} {'-' * 8} {'-' * 40}")
    for f in d["failed"]:
        for i, t in enumerate(f["tests"]):
            print(f"  {(f['table'] if i == 0 else ''):<28} {'FAILED':<8} {t['reason']}")
    for name in d["passed"]:
        print(f"  {name:<28} {'OK':<8}")
    for name in d["not_tested"]:
        print(f"  {name:<28} {'OK':<8} (no test)")
    print()
    for f in d["failed"]:
        print(f"  NOT loaded because of {f['table']} ({len(f['not_loaded'])}): {', '.join(f['not_loaded']) or '-'}")
    if d["failed"]:
        print(f"\n  NOT loaded in this run ({len(d['blocked'])}): {', '.join(d['blocked']) or '-'}")
    print(f"  Loaded normally ({len(d['loaded'])}): {', '.join(d['loaded']) or '-'}\n")


def read_decision():
    if not CHECK_FILE.exists():
        print(f"No BRONZE check found ({CHECK_FILE}). Run first:  scripts\\bronze_gate.py check")
        sys.exit(2)
    return json.loads(CHECK_FILE.read_text(encoding="utf-8"))


# ---------------------------------------------------------------- commands

def cmd_check(args):
    results_file = TARGET / "run_results.json"
    if CHECK_FILE.exists():
        CHECK_FILE.unlink()             # an old decision must never be used when this check cannot run
    if args[:1] == ["--from-results"] and len(args) == 2:
        results_file = Path(args[1])
        print(f"Try-out: deciding from {results_file} (dbt is not run).")
    elif args:
        print("Usage: bronze_gate.py check [--from-results <run_results.json>]")
        return 2
    else:
        for old in (CHECK_RESULTS, PUSH_RESULTS):       # results of an earlier check must never be sent
            if old.exists():
                old.unlink()
        stamp = results_file.stat().st_mtime_ns if results_file.exists() else None
        code = run_dbt(["test", "--select", f"source:{SOURCE}"], summary=False)
        new = results_file.exists() and results_file.stat().st_mtime_ns != stamp
        if code not in (0, 1) or not new:
            print(f"\nThe BRONZE check could not run (dbt exit code {code}, "
                  f"{'new' if new else 'no new'} results) - see the dbt messages above.")
            return code if code not in (0, 1) else 2
    try:
        manifest = json.loads((TARGET / "manifest.json").read_text(encoding="utf-8"))
        run_results = json.loads(results_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"The BRONZE check could not run: dbt's result files cannot be read ({exc}).")
        return 2
    if not args:                        # real check: keep the table list of the Airflow flow up to date
        CHECK_RESULTS.parent.mkdir(parents=True, exist_ok=True)
        CHECK_RESULTS.write_text(json.dumps(run_results), encoding="utf-8")     # for "test" (see there)
        try:
            if write_dependencies(manifest):
                print(f"Table list for Airflow updated: {DEPS_FILE} (new boxes show from the next run).")
        except Exception as exc:        # never stops the check
            print(f"Table list for Airflow not updated: {type(exc).__name__}: {exc}")
    decision = decide(manifest, run_results)
    decision["run_id"] = RUN_ID
    CHECK_FILE.parent.mkdir(parents=True, exist_ok=True)
    CHECK_FILE.write_text(json.dumps(decision, indent=2), encoding="utf-8")
    print_decision(decision)
    n = len(decision["failed"])
    if n:
        print(f"RESULT: {n} BRONZE table(s) failed - {len(decision['blocked'])} table(s) will NOT be loaded, "
              f"{len(decision['loaded'])} will be loaded. (decision saved: {CHECK_FILE})")
    else:
        print(f"RESULT: all BRONZE tables are OK - every table will be loaded. (decision saved: {CHECK_FILE})")
    return 0


def gated_arguments(decision, args):
    """The "dbt run" arguments without everything that depends on a failed BRONZE table."""
    excluded = [f"source:{SOURCE}.{f['source']}+" for f in decision["failed"]]
    arguments = ["run"] + list(args)
    if excluded:
        print(f"BRONZE check of {decision['checked_at']}: not built in this run - everything that depends on "
              + ", ".join(f["table"] for f in decision["failed"]))
        if "--exclude" in arguments:
            at = arguments.index("--exclude") + 1
            arguments[at:at] = excluded
        else:
            arguments += ["--exclude"] + excluded
    else:
        print(f"BRONZE check of {decision['checked_at']}: all BRONZE tables are OK - nothing is left out.")
    print("dbt " + " ".join(arguments))
    return arguments


def cmd_run(args):
    return run_dbt(gated_arguments(read_decision(), args))


def summary_and_counts(summary, conn, since, tables):
    """Print the RUN SUMMARY (the same text run_dbt.py prints) and return {TABLE: rows} for the table
    boxes - both on the ONE Oracle connection opened before dbt started. Never stops the build."""
    counts = {}
    try:
        data, why = summary.load_models()
        if data is None:
            print("RUN SUMMARY: " + why)
            return counts
        try:
            conn.ping()
        except Exception:               # no connection, or it was closed while dbt ran: one new one
            conn = summary.connect()
        note = summary.fill_counts(data["models"], since, conn)
        summary.print_summary(data, since, note)
        with conn.cursor() as cur:
            # Incremental tables keep soft-deleted rows (is_deleted = 'Y'): count the current rows only.
            cur.execute("select table_name from user_tab_columns where column_name = 'IS_DELETED'")
            soft_delete = {r[0] for r in cur.fetchall()}
            for table in tables:
                if table.replace("_", "").replace("$", "").replace("#", "").isalnum():
                    try:
                        where = " where is_deleted = 'N'" if table in soft_delete else ""
                        cur.execute(f"select count(*) from {table}{where}")
                        counts[table] = int(cur.fetchone()[0])
                    except Exception:
                        pass
    except Exception as exc:
        print(f"Run summary / row counts not read ({type(exc).__name__}) - the table boxes show no row count.")
    finally:
        try:
            conn.close()
        except Exception:
            pass
    return counts


def cmd_build(args):
    """ONE dbt run for all tables (through the gate) + the result of every table in BUILD_FILE."""
    decision = read_decision()
    results_file = TARGET / "run_results.json"
    if BUILD_FILE.exists():
        BUILD_FILE.unlink()             # an old result must never be read when this build cannot run
    stamp = results_file.stat().st_mtime_ns if results_file.exists() else None
    # ONE Oracle connection for the whole step: the Oracle time before dbt starts (for the summary's
    # New / Changed / Removed), then the run summary and the row counts after it.
    summary = summary_module()
    conn, since = None, None
    try:
        conn = summary.connect()
        with conn.cursor() as cur:
            since = summary.db_now(cur)
    except Exception:
        conn = None
    code = run_dbt(gated_arguments(decision, args), summary=False)
    new = results_file.exists() and results_file.stat().st_mtime_ns != stamp
    try:
        if not new:
            raise ValueError("dbt wrote no new results")
        manifest = json.loads((TARGET / "manifest.json").read_text(encoding="utf-8"))
        run_results = json.loads(results_file.read_text(encoding="utf-8"))
        if (run_results.get("args") or {}).get("which") != "run":
            raise ValueError("the results are not those of a dbt run")
    except (OSError, ValueError) as exc:
        print(f"\nThe build could not run (dbt exit code {code}): {exc} - see the dbt messages above.")
        return code if code not in (0, 1) else 2
    models = {}
    for r in run_results.get("results", []):
        node = manifest["nodes"].get(r["unique_id"])
        if node is None or node["resource_type"] != "model":
            continue
        models[node["name"]] = {"table": table_name(node), "status": r.get("status"),
                                "seconds": round(r.get("execution_time") or 0, 1),
                                "message": " ".join(str(r.get("message") or "").split())[:1000]}
    counts = summary_and_counts(summary, conn, since,
                                [m["table"] for m in models.values() if m["status"] == "success"])
    for m in models.values():
        m["rows"] = counts.get(m["table"])
    left_out = {}                       # model -> the failed BRONZE tables it depends on
    for f in decision["failed"]:
        for node in manifest["nodes"].values():
            if node["resource_type"] == "model" and table_name(node) in f["not_loaded"]:
                left_out.setdefault(node["name"], []).append(f["table"])
    build = {"built_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"), "check_of": decision["checked_at"],
             "dbt_exit_code": code, "dbt_seconds": round(run_results.get("elapsed_time") or 0, 1),
             "models": models, "left_out": left_out}
    BUILD_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = BUILD_FILE.with_name(BUILD_FILE.name + ".tmp")
    tmp.write_text(json.dumps(build, indent=2), encoding="utf-8")
    os.replace(tmp, BUILD_FILE)
    ok = sum(1 for m in models.values() if m["status"] == "success")
    print(f"\nBUILD: {ok} table(s) built OK, {len(models) - ok} with an error or skipped, "
          f"{len(left_out)} left out because of the BRONZE check. (saved: {BUILD_FILE})")
    return 0                            # dbt ran: the box of each table shows its own result


def cmd_table_result(args):
    """One table of the last build (one Airflow box per table): exit code 0 = built OK, 1 = not."""
    if len(args) != 1:
        print("Usage: bronze_gate.py table-result <model name>")
        return 2
    name = args[0].lower()
    try:
        build = json.loads(BUILD_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        print(f"{name.upper()}: no build result found ({BUILD_FILE}) - the build did not run.")
        return 1
    model = build["models"].get(name)
    if model is None:
        if name in build.get("left_out", {}):
            print(f"{name.upper()}: NOT built in this run - it depends on "
                  f"{', '.join(build['left_out'][name])}, which failed the BRONZE check.")
        else:
            print(f"{name.upper()}: NOT built - it was not part of the build of {build['built_at']}.")
        return 1
    if model["status"] == "success":
        rows_text = f", {rows(model['rows'])} in the table" if model.get("rows") is not None else ""
        print(f"{model['table']}: built OK in {model['seconds']} s{rows_text}. (build of {build['built_at']})")
        return 0
    if model["status"] == "skipped":
        print(f"{model['table']}: NOT built - a table it needs failed in this build.")
    else:
        print(f"{model['table']}: FAILED ({model['status']}) - {model['message'] or 'no message from dbt'}")
    return 1


def mail_text(d):
    n = len(d["failed"])
    subject = f"Consumer Goods pipeline: BRONZE check failed - {n} table(s)"
    lines = [f"BRONZE check after the load - {d['checked_at']}", "",
             f"{n} BRONZE table(s) have bad data. The tables built from them were NOT loaded in this run.", ""]
    html = ['<html><body style="font-family:Segoe UI,Arial,sans-serif;font-size:14px">',
            f"<p>BRONZE check after the load - {d['checked_at']}</p>",
            f"<p><b>{n} BRONZE table(s) have bad data.</b> The tables built from them were NOT loaded in this run.</p>"]
    for f in d["failed"]:
        why = "; ".join(t["reason"] for t in f["tests"])
        not_loaded = ", ".join(f["not_loaded"]) or "-"
        lines += [f"{f['table']}: {why}", f"  NOT loaded because of it ({len(f['not_loaded'])}): {not_loaded}", ""]
        html.append(f'<p style="background:#FFC7CE;color:#9C0006;padding:6px 10px"><b>{esc(f["table"])}</b>: '
                    f"{esc(why)}<br>NOT loaded because of it ({len(f['not_loaded'])}): {esc(not_loaded)}</p>")
    loaded = ", ".join(d["loaded"]) or "-"
    lines += [f"Loaded normally ({len(d['loaded'])}): {loaded}", "",
              "What to do: correct the rows in the Excel file(s) and run the pipeline again."]
    html += [f'<p style="background:#C6EFCE;color:#006100;padding:6px 10px">Loaded normally ({len(d["loaded"])}): '
             f"{esc(loaded)}</p>",
             "<p><b>What to do:</b> correct the rows in the Excel file(s) and run the pipeline again.</p>",
             "</body></html>"]
    return subject, "\n".join(html), "\n".join(lines) + "\n"


def esc(text):
    return str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def cmd_mail(args):
    decision = read_decision()
    if not decision["failed"]:
        print("All BRONZE tables are OK - no alert mail.")
        return SKIP_CODE
    subject, body_html, body_text = mail_text(decision)
    if args == ["--print"]:
        print(f"Try-out, nothing sent or saved.\n\nSubject: {subject}\n\n{body_text}")
        return 0
    connect = summary_module().connect      # not load_excel_to_bronze: that one loads pandas (slow)
    import mailer
    try:
        with connect() as conn:
            mailer.ensure_tables(conn)
            to = mailer.get_recipients(conn, "failure")
            res = mailer.send_mail(conn, subject, body_html, body_text, [], to)
    except Exception as exc:
        print(f"Mail: NOT sent - {type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}")
        return 1
    print(f"Subject: {subject}")
    print(f"Mail: {res['status'].upper()} - {res['detail']}")
    if res.get("eml_path"):
        print(f"Copy: {res['eml_path']}")
    return 1 if res["status"] == "failed" else 0


def cmd_docs(args):
    """"dbt docs generate" only when something changed since catalog.json was written."""
    if args not in ([], ["--force"]):
        print("Usage: bronze_gate.py docs [--force]")
        return 2
    catalog = TARGET / "catalog.json"
    project = ROOT / "dbt_project"
    why = None
    if args or os.getenv("CG_FORCE_DOCS") == "1":
        why = "asked for (--force)"
    elif not catalog.exists():
        why = "catalog.json does not exist yet"
    else:
        made = catalog.stat().st_mtime
        files = [project / "dbt_project.yml"] + [p for folder in ("models", "macros")
                                                 for p in (project / folder).rglob("*") if p.is_file()]
        newer = [p for p in files if p.exists() and p.stat().st_mtime > made]
        if newer:
            why = f"{len(newer)} file(s) changed since the last time, for example {newer[0].relative_to(project)}"
    if why is None:
        print(f"dbt docs: nothing changed since {datetime.fromtimestamp(made):%Y-%m-%d %H:%M:%S} - catalog kept.")
        print("(models, macros and dbt_project.yml are all older than target\\catalog.json; "
              "to make it again anyway:  scripts\\bronze_gate.py docs --force)")
        return 0
    print(f"dbt docs generate: {why}.")
    return run_dbt(["docs", "generate"], summary=False)


def bronze_rules_only(manifest, check_results):
    """(True, text) when every dbt test reads BRONZE tables only and was run by the BRONZE check."""
    sources = {k for k, s in manifest["sources"].items() if s["source_name"] == SOURCE}
    tests = [n for n in manifest["nodes"].values() if n["resource_type"] == "test"]
    if check_results is None:
        return False, "there are no saved results of the BRONZE check"
    covered = {r["unique_id"] for r in check_results.get("results", [])}
    for test in tests:
        parents = test["depends_on"]["nodes"]
        if not parents or any(p not in sources for p in parents):
            return False, f"{test['name']} is not a rule on BRONZE tables only"
        if test["unique_id"] not in covered:
            return False, f"{test['name']} was not run by the BRONZE check"
    if not tests:
        return True, "there are no rules"
    return True, f"all {len(tests)} rule(s) are BRONZE rules"


def cmd_test(args):
    """The last "dbt test" of the flow - skipped when the BRONZE check already ran every rule."""
    if args not in ([], ["--dry-run"]):
        print("Usage: bronze_gate.py test [--dry-run]")
        return 2
    try:
        manifest = json.loads(MANIFEST_FILE.read_text(encoding="utf-8"))
        check_results = json.loads(CHECK_RESULTS.read_text(encoding="utf-8")) if CHECK_RESULTS.exists() else None
        checked_in = json.loads(CHECK_FILE.read_text(encoding="utf-8")).get("run_id") if CHECK_FILE.exists() else None
        if check_results is not None and checked_in != RUN_ID:
            # e.g. "Check BRONZE" did not run in this Airflow run: its saved results are of an earlier run
            skip, why = False, "the saved BRONZE check is not the one of this run"
        else:
            skip, why = bronze_rules_only(manifest, check_results)
    except (OSError, ValueError, KeyError) as exc:
        skip, why = False, f"dbt's files cannot be read ({type(exc).__name__})"
    if args:
        print(f"Try-out: dbt test would {'be SKIPPED' if skip else 'RUN'} - {why}.")
        return 0
    if PUSH_RESULTS.exists():
        PUSH_RESULTS.unlink()
    if not skip:
        print(f"dbt test runs: {why}.")
        return run_dbt(["test"], summary=False)
    # A new file (new time stamp): push_to_openmetadata.py sends it only while it is newer than
    # target\run_results.json, so a later dbt test by hand always wins.
    PUSH_RESULTS.write_text(CHECK_RESULTS.read_text(encoding="utf-8"), encoding="utf-8")
    print(f"dbt test skipped: {why} - their results from the BRONZE check are used.")
    print(f"(saved for the step 'Send test results to OpenMetadata': {PUSH_RESULTS})")
    return 0


def cmd_deps(args):
    try:
        manifest = json.loads((TARGET / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"dbt's manifest.json cannot be read ({exc}). Run first:  .\\run_dbt.ps1 parse")
        return 2
    changed = write_dependencies(manifest)
    d = dependencies(manifest)
    print(f"{DEPS_FILE}: {len(d['models'])} tables, {len(d['sources'])} BRONZE tables - "
          + ("written." if changed else "no change, file kept."))
    return 0


def result_of_table(decision, table):
    """One BRONZE table of the last check: exit code 1 when it failed, else 0."""
    table = table.upper()
    for f in decision["failed"]:
        if f["table"] == table:
            print(f"{table}: FAILED - " + "; ".join(t["reason"] for t in f["tests"]))
            print(f"NOT loaded because of it ({len(f['not_loaded'])}): {', '.join(f['not_loaded']) or '-'}")
            return 1
    if table in decision["passed"]:
        print(f"{table}: OK - its test(s) passed.")
    else:
        print(f"{table}: OK - no test on this table.")
    return 0


def cmd_result(args):
    decision = read_decision()
    if args[:1] == ["--table"] and len(args) == 2:
        return result_of_table(decision, args[1])
    if args:
        print("Usage: bronze_gate.py result [--table BRZ_NAME]")
        return 2
    if decision["failed"]:
        print(f"BRONZE check FAILED: {', '.join(f['table'] for f in decision['failed'])} have bad data - "
              f"{len(decision['blocked'])} table(s) were NOT loaded, {len(decision['loaded'])} were loaded.")
        return 1
    print("BRONZE check OK: every table was loaded.")
    return 0


if __name__ == "__main__":
    commands = {"check": cmd_check, "run": cmd_run, "build": cmd_build, "table-result": cmd_table_result,
                "mail": cmd_mail, "result": cmd_result, "deps": cmd_deps, "docs": cmd_docs, "test": cmd_test}
    arguments = sys.argv[2:]
    if "--run-id" in arguments[:-1]:                    # given by the Airflow flow to "check" and "test"
        at = arguments.index("--run-id")
        RUN_ID = arguments[at + 1]
        del arguments[at:at + 2]
    if len(sys.argv) < 2 or sys.argv[1] not in commands:
        sys.exit("Usage: bronze_gate.py check | build | table-result <model> | run <dbt run arguments> | mail | "
                 "result [--table BRZ_NAME] | deps | docs [--force] | test [--dry-run]")
    sys.exit(commands[sys.argv[1]](arguments))
