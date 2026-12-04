#!/bin/bash
# Sends the Airflow flow "consumer_goods_pipeline" (its steps and the result of
# its last runs) to OpenMetadata. Started by the Airflow flow
# "consumer_goods_to_openmetadata"; run from the project folder.
#
# The Airflow password is read from Airflow's own file and handed to the
# ingestion script as an environment variable - it is never printed.
#
# Docker (CG_PYTHON set): password file AIRFLOW_PASSWORDS_FILE, OpenMetadata at OM_URL,
#   the ingestion runs with openmetadata/run_ingestion.py.
# WSL (CG_PYTHON not set): password file in $AIRFLOW_HOME, OpenMetadata at http://localhost:8585,
#   the ingestion runs with the Windows script openmetadata/run_ingestion.ps1 (WSLENV).

AIRFLOW_HOME="${AIRFLOW_HOME:-$HOME/airflow}"
PASSWORDS="${AIRFLOW_PASSWORDS_FILE:-$AIRFLOW_HOME/simple_auth_manager_passwords.json.generated}"
OM_BASE="${OM_URL:-http://localhost:8585}"
export AIRFLOW_USER="${CG_AIRFLOW_USER:-admin}"

if [ ! -f "$PASSWORDS" ]; then
    echo "Airflow password file not found: $PASSWORDS"
    exit 1
fi
AIRFLOW_PASSWORD="$(python3 -c 'import json, sys; print(json.load(open(sys.argv[1], encoding="utf-8"))[sys.argv[2]])' "$PASSWORDS" "$AIRFLOW_USER")" || exit 1
export AIRFLOW_PASSWORD
export WSLENV="AIRFLOW_USER:AIRFLOW_PASSWORD${WSLENV:+:$WSLENV}"

# OpenMetadata not running: nothing to do, not an error. (Any HTTP answer counts as running.)
if ! python3 -c '
import sys, urllib.error, urllib.request
try:
    urllib.request.urlopen(sys.argv[1], timeout=10).close()
except urllib.error.HTTPError:
    pass
except Exception:
    sys.exit(1)
' "${OM_BASE%/}/"; then
    echo "OpenMetadata is not running - skipped."
    exit 0
fi

if [ -n "$CG_PYTHON" ]; then
    $CG_PYTHON openmetadata/run_ingestion.py airflow_metadata.yml
else
    powershell.exe -NoProfile -ExecutionPolicy Bypass -File openmetadata/run_ingestion.ps1 airflow_metadata.yml
fi
