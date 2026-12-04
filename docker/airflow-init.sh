#!/usr/bin/env bash
# One-time setup, run by the "airflow-init" service before the other Airflow parts start.
# Safe to run again: it keeps what already exists.
#  1. makes the shared secrets file (fernet key, JWT secret, API secret key) - only the first time
#  2. creates / upgrades Airflow's own tables in Postgres
#  3. creates the pool consumer_goods_dbt with 1 slot
#  4. makes the admin password file of the simple auth manager - only the first time
# No secret or password is ever printed.
set -euo pipefail

SHARED=/opt/airflow/shared
SECRETS_FILE="$SHARED/cg_secrets.env"
umask 007

if [ ! -s "$SECRETS_FILE" ]; then
  echo "Making the secrets file $SECRETS_FILE (first start)."
  python - "$SECRETS_FILE" <<'EOF'
import secrets, sys
from cryptography.fernet import Fernet
with open(sys.argv[1], "w", encoding="utf-8") as f:
    f.write(f"AIRFLOW__CORE__FERNET_KEY={Fernet.generate_key().decode()}\n")
    f.write(f"AIRFLOW__API_AUTH__JWT_SECRET={secrets.token_urlsafe(48)}\n")
    f.write(f"AIRFLOW__API__SECRET_KEY={secrets.token_urlsafe(48)}\n")
EOF
else
  echo "Secrets file already there: kept."
fi
set -a
. "$SECRETS_FILE"
set +a

echo "Creating / upgrading Airflow's tables..."
airflow db migrate

echo "Pool consumer_goods_dbt with 1 slot..."
airflow pools set consumer_goods_dbt 1 "dbt / Oracle steps of consumer_goods_pipeline: one at a time"

echo "Admin password file $AIRFLOW_PASSWORDS_FILE ..."
python - <<'EOF'
from airflow.api_fastapi.auth.managers.simple.simple_auth_manager import SimpleAuthManager
import contextlib, io, json, os
path = os.environ["AIRFLOW_PASSWORDS_FILE"]
# init() writes a random password for every user that has none in the file yet.
# Its printed output may hold the password, so it is swallowed.
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    SimpleAuthManager().init()
with open(path, encoding="utf-8") as f:
    users = sorted(json.load(f))
print(f"Password file ready for user(s): {', '.join(users)} (password not shown).")
EOF

echo "airflow-init finished."
