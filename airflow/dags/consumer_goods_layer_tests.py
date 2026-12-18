"""
Airflow flows: consumer_goods_test_silver, consumer_goods_test_gold   ("Consumer Goods: test SILVER / GOLD")

Only the data-quality rules of ONE layer, on the tables as they are in Oracle right now:

    rules from OpenMetadata -> dbt test (the rules of that layer only) -> send the results to OpenMetadata

Nothing is loaded and nothing is built: no Excel file is read, there is no "dbt run", no table row is
changed. So a value changed by hand in a SILVER / GOLD table is tested as it is (the next run of
consumer_goods_pipeline puts the value of the Excel file back).

Both flows are made by the one function below; the layer is the only difference. The rules of a
layer are the rule files dbt_project/tests/business_rules/R00N_<slug>_<layer>.sql (the layer is the
end of the file name, written by the rule writer). A switched-off rule is not run and shows Aborted,
like in the main flow. The rules of the other layers keep their last result in OpenMetadata.

The three boxes are in the same Airflow pool as the dbt / Oracle steps of consumer_goods_pipeline
(consumer_goods_dbt, 1 slot): dbt never runs twice at once. The box "dbt test" keeps its results in
logs/layer_tests/<layer>_run_results.json and the last box sends exactly that file, so a flow always
sends its own results, also when the other flow ran dbt in between (both write dbt_project/target).

Runs only when you click Trigger (no timer). Settings: CG_PROJECT_DIR, CG_PYTHON (see consumer_goods_pipeline.py).
"""
import os
import shlex
from datetime import timedelta

import pendulum
from airflow.providers.standard.operators.bash import BashOperator
from airflow.sdk import DAG

# The same settings as consumer_goods_pipeline.py (not imported: that would make its flows a second time).
PROJECT_DIR = os.environ.get("CG_PROJECT_DIR", "/mnt/d/vishnu/dbt-consumer-goods")
PYTHON = os.environ.get("CG_PYTHON", ".venv/Scripts/python.exe -u")
POOL = "consumer_goods_dbt"             # the 1-slot pool of the dbt / Oracle steps (made by the main flow)
LAYERS = ("silver", "gold")
DBT_RESULTS = "dbt_project/target/run_results.json"     # what dbt writes (shared by every flow)


def rules_of(layer):
    """The dbt selection of the rules of one layer: the rule files whose name ends with _<layer>."""
    return f"fqn:*.business_rules.*_{layer}"


def layer_test_dag(layer):
    """The flow that tests the rules of one layer and sends the results to OpenMetadata."""
    name = layer.upper()
    results = os.path.join(PROJECT_DIR, "logs", "layer_tests", f"{layer}_run_results.json")
    kept = shlex.quote(results)
    with DAG(
        dag_id=f"consumer_goods_test_{layer}",
        dag_display_name=f"Consumer Goods: test {name} rules",
        description=f"Only the {name} rules: rules from OpenMetadata -> dbt test -> results to OpenMetadata "
                    "(no load, no dbt run)",
        doc_md=f"Runs only the **{name}** rules on the tables as they are in Oracle now and sends the "
               "results to OpenMetadata. No Excel file is loaded and no table is built or changed.\n\n"
               "A red **dbt test** box = a rule failed; its result and failed records are still sent.",
        schedule=None,
        start_date=pendulum.datetime(2026, 11, 1, tz="Asia/Kolkata"),
        catchup=False,
        max_active_runs=1,
        max_active_tasks=1,
        is_paused_upon_creation=False,
        default_args={"owner": "consumer_goods", "retries": 0, "execution_timeout": timedelta(minutes=30),
                      "cwd": PROJECT_DIR, "pool": POOL},
        tags=["consumer-goods", "dbt", "test-only"],
    ) as dag:
        # "|| true": this box can never stop the flow (the script itself also always ends with code 0).
        rules_from_om = BashOperator(
            task_id="rules_from_openmetadata", task_display_name="Read the rules from OpenMetadata",
            bash_command=f"{PYTHON} openmetadata/sync_rules_from_openmetadata.py || true",
            doc_md="The same step as in the main flow: a rule added in OpenMetadata becomes a dbt rule file, "
                   "a rule switched off there is not run. Does nothing when OpenMetadata is not running.")

        # DBT_NO_OPENMETADATA=1: run_dbt.py only runs dbt here; the boxes before and after do the rest.
        # The results dbt wrote in this box are kept for the last box (an old file is removed first, and
        # nothing is kept when dbt wrote no new results). The box ends with dbt's own exit code.
        dbt_test = BashOperator(
            task_id="dbt_test", task_display_name=f"dbt test: {name} rules only",
            bash_command=f"mkdir -p {shlex.quote(os.path.dirname(results))} && rm -f {kept} && touch {kept}.start; "
                         f"DBT_NO_OPENMETADATA=1 {PYTHON} run_dbt.py test --select '{rules_of(layer)}'; code=$?; "
                         f"[ {DBT_RESULTS} -nt {kept}.start ] && cp {DBT_RESULTS} {kept}; "
                         f"rm -f {kept}.start; exit $code",
            doc_md=f"Runs `dbt test` for the {name} rules only (`{rules_of(layer)}`). Red = a rule failed. "
                   "No table is loaded or changed.")

        # Runs also when dbt test is red: failed results and their failed records must reach OpenMetadata.
        send_to_om = BashOperator(
            task_id="send_to_openmetadata", task_display_name="Send results and failed records to OpenMetadata",
            bash_command=f"OM_RUN_RESULTS={kept} {PYTHON} openmetadata/push_to_openmetadata.py",
            trigger_rule="all_done",
            doc_md="The same step as in the main flow. Only the results of this run are sent: the rules of "
                   "the other layers keep their last result. Does nothing when OpenMetadata is not running.")

        rules_from_om >> dbt_test >> send_to_om
    return dag


for _layer in LAYERS:
    globals()[f"test_{_layer}_dag"] = layer_test_dag(_layer)
