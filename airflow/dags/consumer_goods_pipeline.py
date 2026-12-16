"""
Airflow flow: consumer_goods_pipeline   ("Consumer Goods Pipeline")

The whole pipeline from the beginning, one box per step:

    make sure the dbt pool exists
      -> source files (one box per file in input_data) -> check Oracle -> check columns -> load BRONZE (BRZ_*)
      -> rules from OpenMetadata (rules added on its screen become dbt rule files, also for BRZ_ tables)
      -> check BRONZE (the dbt tests on the BRZ_ tables)   [side box: alert mail when a table failed]
      -> one box per BRONZE table (test result: red = bad rows)
      -> build tables: ONE "dbt run" for all tables (tables of a failed BRONZE table are left out)
      -> one box per table: SILVER (SLV_) -> GOLD (DIM_/FCT_) -> REPORTS (RPT_); each only shows the
         result of that table in the one dbt run (green = built, red = dbt error, orange = not built)
      -> update lineage info (new tables and columns, dbt docs) -> dbt test -> send test results to OpenMetadata
      -> update Excel file lineage -> update Power BI lineage -> report this run

BRONZE gate: when a BRZ_ table fails its test, its box is red and the SILVER / GOLD tables built
from it are orange (NOT built in this run); all other tables are built normally (green). A mail says
what failed, why, what was not loaded and what was loaded. The run itself still ends as "success":
the red and orange boxes and the mail are the signal.

The table boxes and their arrows come from dbt: scripts/bronze_gate.py writes them to
airflow/table_dependencies.json (the box "Check BRONZE" refreshes it, so a new dbt model shows
from the following run). Without that file the flow has three steps instead (dbt SILVER / GOLD /
REPORTS), with the same gate.

Only ONE box runs at a time. (Starting several Windows programs from WSL at the same moment failed
in a test, so nothing runs in parallel.) The dbt / Oracle steps are also in the Airflow pool
consumer_goods_dbt (1 slot): dbt must never run twice at once, also not when a box is cleared by hand.
Speed: "dbt docs" runs only when a model changed; the last "dbt test" is skipped when all rules
are BRONZE rules (the BRONZE check already ran them).

The last box starts the second, small flow in this file (consumer_goods_to_openmetadata),
which sends the finished run to OpenMetadata.

Airflow runs in a Linux Docker container (project mounted at CG_PROJECT_DIR = /opt/project).
Every step starts the project's own Python (CG_PYTHON = /opt/cg-venv/bin/python -u); dbt is
run through run_dbt.py. Without CG_PYTHON (the old setup: Airflow in WSL, project on Windows)
the Windows Python .venv\\Scripts\\python.exe is used.

Runs only when you click Trigger (no timer).
Settings: CG_PROJECT_DIR = project folder as Airflow sees it (default below: the WSL path);
CG_PYTHON = the Python command of the steps (default: the Windows .venv Python);
CG_DEPENDENCY_FILE = another table list file (only for try-outs).
"""
import json
import os
import re
import shlex
from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.providers.standard.operators.trigger_dagrun import TriggerDagRunOperator
from airflow.sdk import DAG, TaskGroup

PROJECT_DIR = os.environ.get("CG_PROJECT_DIR", "/mnt/d/vishnu/dbt-consumer-goods")
# Docker: CG_PYTHON = "/opt/cg-venv/bin/python -u". Default: the Windows Python (Airflow in WSL).
PYTHON = os.environ.get("CG_PYTHON", ".venv/Scripts/python.exe -u")
# The 1-slot pool of the dbt / Oracle steps.
POOL = "consumer_goods_dbt"
POOL_TEXT = "Consumer Goods: one dbt / Oracle step at a time"
# The id of this run, so the last "dbt test" only reuses the BRONZE check of the SAME run.
RUN_ID = "--run-id '{{ run_id }}'"
GATE = f"{PYTHON} scripts/bronze_gate.py"      # the BRONZE gate (check / build / table-result / mail / ...)
# The table list of the flow. Written from dbt by "bronze_gate.py deps" and by the box "Check BRONZE".
# (dbt's own manifest.json is not read here: dbt rewrites it during every run.)
DEPENDENCY_FILE = os.environ.get("CG_DEPENDENCY_FILE",
                                 os.path.join(PROJECT_DIR, "airflow", "table_dependencies.json"))

# Bootstrap list, used only when input_data/ cannot be read.
DEFAULT_FILES = ["products.xlsx", "distributors.xlsx", "production_batches.xlsx",
                 "inventory.xlsx", "sales_orders.xlsx"]
IGNORED_FILES = {"planted_issues.csv"}      # the same helper file the loader ignores


def source_files():
    """The .xlsx / .csv files that are in input_data/ right now (the loader's own rule),
    so a new file gets its own box without a change here. Airflow reads this file
    again every few minutes."""
    try:
        names = sorted(n for n in os.listdir(os.path.join(PROJECT_DIR, "input_data"))
                       if n.lower().endswith((".xlsx", ".csv")) and not n.startswith("~$")
                       and n.lower() not in IGNORED_FILES
                       and os.path.isfile(os.path.join(PROJECT_DIR, "input_data", n)))
    except OSError:
        names = []
    return names or DEFAULT_FILES


def bronze_table(file_name):
    """sales_orders.xlsx -> BRZ_SALES_ORDERS (the loader's rule)."""
    return "BRZ_" + os.path.splitext(file_name)[0].upper()


def table_dependencies():
    """The tables and what each is built from, as scripts/bronze_gate.py wrote them
    (airflow/table_dependencies.json). None when the file is missing or not usable:
    the flow then has the three steps dbt_silver / dbt_gold / dbt_reports instead."""
    try:
        with open(DEPENDENCY_FILE, encoding="utf-8") as f:
            data = json.load(f)
        sources, models = data["sources"], data["models"]
        names = list(sources) + list(models)
        ok = (models and all(re.fullmatch(r"[A-Za-z0-9_]+", n) for n in names)
              and all(re.fullmatch(r"[A-Za-z0-9_$#]+", t) for t in sources.values())
              and all(re.fullmatch(r"[A-Za-z0-9_$#]+", m["table"]) and re.fullmatch(r"[A-Za-z0-9_]+", m["group"])
                      and set(m["sources"]) <= set(sources) and set(m["models"]) <= set(models)
                      for m in models.values()))
        return data if ok else None
    except Exception:
        return None


def group_order(group):
    """silver, gold, reports first; any other folder after them."""
    known = ["silver", "gold", "reports"]
    return (known.index(group) if group in known else len(known), group)


TABLES = table_dependencies()

HELP = """
### Consumer Goods Pipeline - from the Excel files to OpenMetadata
| Colour | Meaning |
|---|---|
| Green | done |
| Red | failed - click the box and read its **Logs** |
| Orange | did not run because a step before it failed |

Fix the cause, then **Clear** the red box: it and every step after it run again.

A red **Test result: BRZ_...** box = that BRONZE table has bad rows. The tables built from it are
orange (not loaded in this run), all other tables are green, and an alert mail is sent.
The run as a whole still shows success.

**Load tables** runs dbt once for all tables (incremental: only new and changed rows); each table box shows the result of its own table
(a red table box = dbt could not build that table, the tables built from it are orange).
"""


def bash(task_id, display, command, **kw):
    return BashOperator(task_id=task_id, task_display_name=display, cwd=PROJECT_DIR,
                        bash_command=command, **kw)


def heavy(task_id, display, command, **kw):
    """A step that uses dbt or works in Oracle: only ONE of these runs at a time (pool with 1 slot),
    because two dbt commands share dbt_project/target. The light boxes are not in the pool."""
    return bash(task_id, display, command, pool=POOL, **kw)


with DAG(
    dag_id="consumer_goods_pipeline",
    dag_display_name="Consumer Goods Pipeline",
    description="Excel files -> BRONZE -> dbt SILVER -> dbt GOLD -> reports -> tests -> OpenMetadata",
    doc_md=HELP,
    schedule=None,
    start_date=pendulum.datetime(2026, 11, 1, tz="Asia/Kolkata"),
    catchup=False,
    max_active_runs=1,
    # One box at a time: starting several Windows programs from WSL at the same moment failed.
    # The dbt / Oracle steps are also in the pool POOL (1 slot): never two of those at the same time.
    max_active_tasks=1,
    is_paused_upon_creation=False,
    # One more try after 1 minute: Oracle sometimes does not answer a new connection.
    default_args={"owner": "consumer_goods", "retries": 1, "retry_delay": timedelta(minutes=1),
                  "execution_timeout": timedelta(minutes=30)},
    tags=["consumer-goods", "dbt"],
) as dag:

    with TaskGroup("source_files", tooltip="the source files in input_data", prefix_group_id=False):
        files = [
            bash("file_" + re.sub(r"[^A-Za-z0-9_]", "_", os.path.splitext(name)[0]), f"File: {name}",
                 f"ls -l {shlex.quote('input_data/' + name)}",
                 retries=0,
                 doc_md=f"Checks that `input_data/{name}` is there. It fills `{bronze_table(name)}`.")
            for name in source_files()
        ]

    # The pool must exist: a task whose pool is missing is never started (the run would hang).
    ensure_pool = bash("ensure_pool", "Make sure the dbt pool exists",
                       # Through Airflow's REST API: a task may not use the "airflow pools" command
                       # (Airflow blocks its database for task code).
                       f"python3 airflow/ensure_pool.py {POOL} 1 {shlex.quote(POOL_TEXT)}",
                       doc_md=f"Creates / resets the Airflow pool `{POOL}` with 1 slot (the dbt and Oracle "
                              "steps run one at a time in it). Does nothing new when it is already there.")

    check_oracle = heavy("check_oracle", "Check the Oracle connection",
                        f"{PYTHON} scripts/test_connection.py")

    check_columns = heavy("check_columns", "Check the file columns",
                         f"{PYTHON} scripts/precheck_files.py", retries=0,
                         doc_md="Compares the columns of every file with the BRZ_ tables. "
                                "Red = a column is missing; nothing is loaded.")

    # After the load, new BRZ_ tables are registered as dbt sources (never stops the flow).
    load_bronze = heavy("load_bronze", "Load Excel files into BRONZE (BRZ_*)",
                       f"{PYTHON} scripts/load_excel_to_bronze.py && "
                       f"({PYTHON} scripts/sync_bronze_sources.py || true)")

    # Before the BRONZE check, so a rule added in OpenMetadata on a BRZ_ table is tested in this same run.
    # "|| true": this box can never stop the flow (the script itself also always ends with code 0).
    rules_from_om = heavy("rules_from_openmetadata", "Rules added in OpenMetadata -> dbt",
                         f"{PYTHON} openmetadata/sync_rules_from_openmetadata.py || true", retries=0,
                         doc_md="Rules added on the OpenMetadata screen become dbt rule files. A rule on a "
                                "BRONZE table is tested by the next box (Check BRONZE) in this same run. "
                                "Does nothing when OpenMetadata is not running.")

    # BRONZE gate: test the BRZ_ tables; what depends on a failed one is left out of the dbt runs below.
    check_bronze = heavy("check_bronze", "Check BRONZE (tests on BRZ_*)",
                        f"{GATE} check {RUN_ID}", retries=0,
                        doc_md="Runs the dbt tests on the BRONZE tables and decides what can be loaded. "
                               "Green also when a table has bad rows (see its Logs and the alert mail). "
                               "Red = the check itself could not run; nothing is built.")

    mail_alert = bash("mail_alert", "Alert mail: BRONZE check failed",
                      f"{GATE} mail", retries=0, skip_on_exit_code=99,
                      # Only one box runs at a time: this one goes first, so the mail is not late.
                      priority_weight=1000, weight_rule="absolute",
                      doc_md="One mail: which BRONZE table failed and why, which tables were NOT loaded "
                             "and which were loaded. Skipped (pink) when every BRONZE table is OK.")

    if TABLES:
        # dbt runs ONCE for all tables (starting dbt for every table took about 20 s per table).
        # The box of each table then only reports what that one run did with it.
        build_tables = heavy("build_tables", "Load tables (incremental, one dbt run)", f"{GATE} build",
                            doc_md="ONE `dbt run` for all tables, incremental: new rows are added, changed rows "
                                   "updated, no table is created again. Tables that depend on a BRONZE table with bad "
                                   "rows are left out. Green = dbt ran: look at the table boxes for the result "
                                   "of each table. Red = dbt could not run at all.")
        check_bronze >> build_tables
        tests = {
            source: bash("test_" + source, f"Test result: {table}",
                         f"{GATE} result --table {table}", retries=0,
                         doc_md=f"Red = `{table}` has bad rows (see the Logs and the alert mail). "
                                "The tables built from it turn orange and are not loaded in this run.")
            for source, table in TABLES["sources"].items()
        }
        check_bronze >> list(tests.values())
        groups, models = {}, {}
        for name, info in sorted(TABLES["models"].items(), key=lambda m: (group_order(m[1]["group"]), m[0])):
            if info["group"] not in groups:
                groups[info["group"]] = TaskGroup(info["group"], prefix_group_id=False,
                                                  tooltip=f"the {info['group'].upper()} tables, one box per table")
            models[name] = bash(name, info["table"], f"{GATE} table-result {name}",
                                task_group=groups[info["group"]], retries=0,
                                execution_timeout=timedelta(minutes=5),
                                doc_md=f"Result of `{info['table']}` in the box 'Load tables': green = loaded "
                                       "(its Logs show seconds and rows), red = dbt could not build it "
                                       "(its Logs show the error). Orange = not built, because a table "
                                       "before it is red or orange.")
        # A table box waits for the build and for the tables it is built from: a red BRONZE test or a
        # red table makes everything built from it orange.
        for name, info in TABLES["models"].items():
            parents = [tests[s] for s in info["sources"]] + [models[m] for m in info["models"]]
            [build_tables] + parents >> models[name]
        # The last tables (nothing is built from them): when they are done, every table is done.
        used = {m for info in TABLES["models"].values() for m in info["models"]}
        last_tables = [models[name] for name in models if name not in used]
        after_tables = "all_done"       # the steps below run also when tables are orange
    else:
        # No table list (airflow/table_dependencies.json): three steps as before.
        # scripts/bronze_gate.py leaves out everything that depends on a failed BRZ_ table.
        dbt_silver = heavy("dbt_silver", "dbt run: SILVER (SLV_*)", f"{GATE} run --select silver")
        dbt_gold = heavy("dbt_gold", "dbt run: GOLD (DIM_ / FCT_)", f"{GATE} run --select gold.dims gold.facts")
        dbt_reports = heavy("dbt_reports", "dbt run: REPORTS (RPT_*)", f"{GATE} run --select gold.reports")
        check_bronze >> dbt_silver >> dbt_gold >> dbt_reports
        last_tables = [dbt_reports]
        after_tables = "all_success"

    # "docs generate" rewrites run_results.json, so it runs BEFORE "dbt test".
    dbt_docs = heavy("dbt_docs", "Update lineage (new columns)", f"{GATE} docs",
                     trigger_rule=after_tables,
                     doc_md="Runs `dbt docs generate` only when a model, a macro or dbt_project.yml changed "
                            "since the last time (or catalog.json is missing). Else it only says so.")

    dbt_test = heavy("dbt_test", "dbt test: all rules", f"{GATE} test {RUN_ID}", retries=0, trigger_rule=after_tables,
                     doc_md="Red = a SILVER / GOLD rule failed. BRONZE rules only warn (stay green). "
                            "When all rules are BRONZE rules, 'Check BRONZE' already ran them: dbt is not "
                            "started again and those results go to OpenMetadata.")

    # Runs also when dbt test is red: failed results must reach OpenMetadata too.
    send_to_om = heavy("send_to_openmetadata", "Send test results to OpenMetadata (only if changed)",
                      f"{PYTHON} openmetadata/push_to_openmetadata.py",
                      trigger_rule="all_done", retries=0,
                      doc_md="Does nothing when OpenMetadata is not running.")

    # After the dbt push: puts the files in front of BRONZE; the flow name is only on the file arrows.
    lineage_to_om = heavy("lineage_to_openmetadata", "Update Excel file lineage (only if changed)",
                         f"{PYTHON} openmetadata/push_files_lineage.py",
                         trigger_rule="all_done", retries=0,
                         doc_md="Adds the 5 Excel files in front of the BRONZE tables and this flow's name "
                                "on the file arrows only. Does nothing when OpenMetadata is not running.")

    # After the file lineage: the Power BI report (.pbit) and its arrows from the Oracle tables.
    # "|| true": this box can never stop the flow (the script itself also always ends with code 0).
    powerbi_to_om = heavy("powerbi_to_openmetadata", "Update Power BI lineage (only if changed)",
                         f"{PYTHON} openmetadata/push_powerbi_pbit.py || true",
                         trigger_rule="all_done", retries=0,
                         doc_md="Reads every .pbit in the `powerbi` folder and sends the dashboard, charts, "
                                "data model and the arrows from the Oracle tables to OpenMetadata. "
                                "Skips when no .pbit changed. Does nothing when OpenMetadata is not running.")

    # This run is only finished after its last box, so a second small flow sends it.
    report_run = TriggerDagRunOperator(
        task_id="report_run", task_display_name="Report this run to OpenMetadata",
        trigger_dag_id="consumer_goods_to_openmetadata", trigger_rule="all_done", retries=0,
        doc_md="Starts the small flow 'Consumer Goods: run -> OpenMetadata'.")

    ensure_pool >> files >> check_oracle >> check_columns >> load_bronze >> rules_from_om >> check_bronze
    check_bronze >> mail_alert                      # side box: never holds up the load
    last_tables >> dbt_docs >> dbt_test >> send_to_om >> lineage_to_om >> powerbi_to_om >> report_run


with DAG(
    dag_id="consumer_goods_to_openmetadata",
    dag_display_name="Consumer Goods: run -> OpenMetadata",
    description="Sends the result of the Consumer Goods Pipeline runs to OpenMetadata (started by that flow)",
    schedule=None,
    start_date=pendulum.datetime(2026, 11, 1, tz="Asia/Kolkata"),
    catchup=False,
    max_active_runs=1,
    is_paused_upon_creation=False,
    default_args={"owner": "consumer_goods", "retries": 0, "execution_timeout": timedelta(minutes=15)},
    tags=["consumer-goods", "openmetadata"],
) as report_dag:

    # Waits a little so the run that started this flow is finished, then sends it.
    # (the space after .sh matters: without it Airflow would read the file as a template)
    bash("send_run", "Send the pipeline run to OpenMetadata",
         "sleep 30; bash airflow/send_run_to_openmetadata.sh ")
