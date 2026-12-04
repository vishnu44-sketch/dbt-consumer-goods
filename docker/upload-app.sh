#!/usr/bin/env bash
# Start script of the upload app container (cg_upload_app).
#  1. makes the login secret of the app (UPLOAD_JWT_SECRET) - only the first time - and keeps it in
#     the shared Docker volume, so logins stay valid after a restart. The value is never printed.
#  2. starts the FastAPI backend, which serves the API (/api/...) and the built web page on one port.
# The backend code is read live from /opt/project/upload_app; the web page was built into the image.
set -euo pipefail

SECRET_FILE=/opt/airflow/shared/upload_app_secret.env
if [ -z "${UPLOAD_JWT_SECRET:-}" ]; then
  if [ ! -s "$SECRET_FILE" ]; then
    echo "Making the upload app secret file $SECRET_FILE (first start)."
    ( umask 077
      /opt/cg-venv/bin/python -c 'import secrets; print("UPLOAD_JWT_SECRET=" + secrets.token_urlsafe(48))' > "$SECRET_FILE.tmp"
      mv "$SECRET_FILE.tmp" "$SECRET_FILE" )
  fi
  set -a
  # shellcheck disable=SC1090
  . "$SECRET_FILE"
  set +a
fi

cd /opt/project/upload_app
echo "Upload app: http://localhost:${UPLOAD_APP_PORT:-8096} (web page from ${UPLOAD_UI_DIR:-?})"
# One worker only: the app keeps a lock in memory so that two people cannot send a file at once.
exec /opt/cg-venv/bin/python -m uvicorn backend.main:app --app-dir /opt/project/upload_app \
     --host 0.0.0.0 --port "${UPLOAD_APP_PORT:-8096}" --workers 1
