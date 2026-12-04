#!/usr/bin/env bash
# Start wrapper of every Airflow container.
# Loads the secrets made once by airflow-init (fernet key, JWT secret, API secret key), so all
# Airflow parts use the SAME values. The values are never printed. Then starts Airflow as usual.
SECRETS_FILE=/opt/airflow/shared/cg_secrets.env
if [ -f "$SECRETS_FILE" ]; then
  set -a
  # shellcheck disable=SC1090
  . "$SECRETS_FILE"
  set +a
fi
exec /entrypoint "$@"
