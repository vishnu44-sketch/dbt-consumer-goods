"""Sends the latest dbt results (models, lineage, test results) to OpenMetadata.
(Python version of push_to_openmetadata.ps1, also for Linux / Docker.)
Run it after dbt (the Airflow flow and run_dbt.py do this).

Usage:  python openmetadata/push_to_openmetadata.py            normal run: fast way, only the test results (about 1.5 minutes)
        python openmetadata/push_to_openmetadata.py --full     full way: models, lineage, tests and results (about 3-4 minutes)
        python openmetadata/push_to_openmetadata.py --refresh  full way, and also read the table list / columns from Oracle again

The fast way (push_results_fast.py) is used when nothing but the results changed. When it is
not possible (new or deleted dbt test, new table) or fails, the full way is done automatically.
OM_RUN_RESULTS = another run_results.json to send (set by the flows that test one layer only).
After a change in the dbt models or descriptions run it once with --full.

When OpenMetadata (or Docker) is not running, it prints
"OpenMetadata is not running - skipped" and ends without an error.
OpenMetadata address: OM_URL (default http://localhost:8591).
"""

import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
TARGET = ROOT / "dbt_project" / "target"
TOOLS = HERE / "om_tools.py"
PYTHON = sys.executable
OM_URL = os.getenv("OM_URL", "http://localhost:8591").rstrip("/")
CONTAINER = "openmetadata_ingestion"


def say(text=""):
    print(text, flush=True)


def run(*cmd, quiet=False):
    """Runs a program; its output goes straight to this output (quiet: only its errors). Returns the exit code."""
    sys.stdout.flush()
    return subprocess.run(list(cmd), stdout=subprocess.DEVNULL if quiet else None).returncode


def py(script, *args):
    return run(PYTHON, "-u", str(script), *args)


def skip_run(why):
    say(f"OpenMetadata is not running - skipped ({why}).")
    say("To start it:  cd D:\\vishnu\\openmetadata ; docker compose up -d   (then wait a few minutes)")
    sys.exit(0)


def options(args):
    refresh = full = False
    for a in args:
        name = a.lstrip("-").lower()
        if name == "refresh":
            refresh = True
        elif name == "full":
            full = True
        else:
            say(f"Unknown option: {a}")
            say("Usage: python openmetadata/push_to_openmetadata.py [--full] [--refresh]")
            sys.exit(1)
    return refresh, full


def main(args):
    refresh, full = options(args)
    os.environ["PYTHONUNBUFFERED"] = "1"

    # --- Is OpenMetadata there? -------------------------------------------------
    if not shutil.which("docker"):
        skip_run("Docker is not installed")
    try:
        with urllib.request.urlopen(OM_URL + "/api/v1/system/version", timeout=8) as resp:
            status = resp.status
    except Exception:
        skip_run(f"{OM_URL} does not answer")
    if status != 200:
        skip_run(f"{OM_URL} answered {status}")
    try:
        running = subprocess.run(["docker", "inspect", "-f", "{{.State.Running}}", CONTAINER],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True).stdout
        running = (running.splitlines() or [""])[0]
    except OSError:
        running = ""
    if running.strip() != "true":
        skip_run(f"the container {CONTAINER} is not running")

    for f in ("manifest.json", "catalog.json", "run_results.json"):
        if not (TARGET / f).exists():
            say(f"Missing {TARGET / f} - run dbt first (.\\run_demo.ps1).")
            sys.exit(1)

    # The test results to send. Normally dbt_project/target/run_results.json. When the flow skipped its last
    # "dbt test" (all rules are BRONZE rules, scripts/bronze_gate.py test), the results of the BRONZE check
    # were saved for this step. They are used only while they are NEWER than target/run_results.json,
    # so a dbt test run by hand afterwards always wins.
    # A flow that tests one layer only (airflow/dags/consumer_goods_layer_tests.py) keeps the results of its
    # own "dbt test" in a file and names it in OM_RUN_RESULTS: then exactly those are sent, also when another
    # flow ran dbt in between. No such file = its dbt test wrote no results: nothing is sent.
    results_file = TARGET / "run_results.json"
    saved_results = ROOT / "logs" / "bronze_gate" / "push_run_results.json"
    if os.getenv("OM_RUN_RESULTS"):
        results_file = Path(os.environ["OM_RUN_RESULTS"]).resolve()
        if not results_file.exists():
            say(f"No test results of this run ({results_file}) - nothing is sent to OpenMetadata.")
            sys.exit(0)
        os.environ["OM_RUN_RESULTS"] = str(results_file)
        say(f"Test results: those of this run only ({results_file}).")
    elif saved_results.exists() and saved_results.stat().st_mtime_ns > results_file.stat().st_mtime_ns:
        results_file = saved_results
        os.environ["OM_RUN_RESULTS"] = str(saved_results)
        say(f"Test results: those of the BRONZE check of this run ({saved_results}).")

    # --- 1. Tables from Oracle (only when needed) -------------------------------
    say("1/3  Tables in OpenMetadata")
    need = refresh
    if not need:
        if py(TOOLS, "registered") != 0:
            need = True
    if need:
        say("     Reading the table list and columns from Oracle ...")
        if py(HERE / "run_ingestion.py", "oracle_metadata.yml") != 0:
            say("The Oracle ingestion failed (see above).")
            sys.exit(1)

    # --- 2. Fast way: only the test results --------------------------------------
    sent = False
    if not full and not need:
        say()
        say("2/3  Sending the test results (fast way)")
        code = py(HERE / "push_results_fast.py")
        if code == 0:
            sent = True
        elif code == 2:
            say("     The fast way is not possible this time - doing the full push instead.")
        else:
            say("     The fast way did not work - doing the full push instead.")

    # --- 2. Full way: dbt files -> OpenMetadata ----------------------------------
    if not sent:
        say()
        say("2/3  Sending dbt models, lineage and test results")
        run("docker", "exec", "-u", "root", CONTAINER, "rm", "-rf", "/tmp/dbt_cg", quiet=True)
        run("docker", "exec", CONTAINER, "mkdir", "-p", "/tmp/dbt_cg", quiet=True)
        # A rule on one column is sent with its column, so OpenMetadata hangs it on that column: a COPY
        # of manifest.json with the column names (dbt's own file is not changed). No copy = the file as it is.
        manifest = TARGET / "manifest.json"
        with_columns = TARGET / "manifest_openmetadata.json"
        try:
            with_columns.unlink(missing_ok=True)
            py(HERE / "manifest_with_columns.py", str(with_columns))
            if with_columns.exists():
                manifest = with_columns
        except OSError as e:
            say(f"     Rules on one column are sent on their table this time: {e}")
        run("docker", "cp", str(manifest), f"{CONTAINER}:/tmp/dbt_cg/manifest.json", quiet=True)
        run("docker", "cp", str(TARGET / "catalog.json"), f"{CONTAINER}:/tmp/dbt_cg/catalog.json", quiet=True)
        try:
            with_columns.unlink(missing_ok=True)
        except OSError:
            pass
        run("docker", "cp", str(results_file), f"{CONTAINER}:/tmp/dbt_cg/run_results.json", quiet=True)
        code = py(HERE / "run_ingestion.py", "dbt_metadata.yml")
        run("docker", "exec", "-u", "root", CONTAINER, "rm", "-rf", "/tmp/dbt_cg", quiet=True)
        if code != 0:
            say("The dbt ingestion failed (see above).")
            sys.exit(1)

        # The incremental models read their own table ({{ this }}), so the dbt ingestion adds an arrow
        # from a table to the same table. Those arrows are removed here. This never stops the push.
        try:
            py(HERE / "remove_self_lineage.py")
        except OSError as e:
            say(f"     Self-lineage arrows not checked: {e}")

        # Test cases of dbt tests that no longer exist (deleted or renamed) are removed. This never stops the push.
        try:
            py(HERE / "remove_old_tests.py")
        except OSError as e:
            say(f"     Old test cases not checked: {e}")

    # The rules that are in OpenMetadata now are remembered (rules_seen_in_openmetadata.json): only a rule
    # that was seen there can later count as "deleted in OpenMetadata". This never stops the push.
    try:
        py(HERE / "sync_rules_from_openmetadata.py", "--seen")
    except OSError as e:
        say(f"     Rules in OpenMetadata not remembered: {e}")

    # The failed RECORDS of the failed tests (the first 50 per test) go to their test cases, so the tool shows
    # them and not only a count. After the results: OpenMetadata takes failed rows only on a test case whose
    # last result is Failed. This never stops the push.
    try:
        py(HERE / "push_failed_rows.py")
    except OSError as e:
        say(f"     Failed rows not sent: {e}")

    # --- 3. Result table --------------------------------------------------------
    say()
    say("3/3  Business rule results as OpenMetadata shows them")
    if py(TOOLS, "rules") != 0:
        sys.exit(1)
    say()
    say("Done. Open http://localhost:8591 -> Explore -> service oracle_consumer_goods -> a table -> Data Observability.")
    sys.exit(0)


if __name__ == "__main__":
    main(sys.argv[1:])
