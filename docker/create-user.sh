#!/usr/bin/env bash
# Short command inside the upload app container:  create-user --username NAME --role admin
# (same options as upload_app/create_user.py; the password is asked, never given on the command line)
cd /opt/project/upload_app
exec /opt/cg-venv/bin/python /opt/project/upload_app/create_user.py "$@"
