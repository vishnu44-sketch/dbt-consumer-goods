"""Make sure an Airflow pool exists with the wanted number of slots (creates it or corrects the slots).

Used by the first box of the flow consumer_goods_pipeline: a task whose pool is missing is never
started, so the pool must be there before the dbt / Oracle steps.

    python3 airflow/ensure_pool.py <pool name> <slots> "<description>"

It talks to Airflow's own REST API (a task may not use the "airflow pools" command: Airflow blocks
its database for task code). Runs in WSL with plain python3, nothing to install.
The Airflow password is read from Airflow's own file and never printed.
Settings: AIRFLOW_API_URL or CG_AIRFLOW_URL (default http://localhost:8081), CG_AIRFLOW_USER (default admin),
AIRFLOW_PASSWORDS_FILE (default $AIRFLOW_HOME/simple_auth_manager_passwords.json.generated).
In Docker: AIRFLOW_API_URL=http://cg_airflow_apiserver:8080 and AIRFLOW_PASSWORDS_FILE are set.
Exit code 0 = the pool is there with the wanted slots; 1 = it could not be made sure.
"""
import json
import os
import sys
import urllib.error
import urllib.request

URL = (os.environ.get("AIRFLOW_API_URL") or os.environ.get("CG_AIRFLOW_URL") or "http://localhost:8081").rstrip("/")
USER = os.environ.get("CG_AIRFLOW_USER", "admin")
PASSWORDS = os.environ.get("AIRFLOW_PASSWORDS_FILE") or os.path.join(
    os.environ.get("AIRFLOW_HOME") or os.path.expanduser("~/airflow"), "simple_auth_manager_passwords.json.generated")


def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json", "Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(URL + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read()
    return json.loads(text) if text else {}


def main():
    if len(sys.argv) != 4 or not sys.argv[2].isdigit():
        print('Usage: python3 airflow/ensure_pool.py <pool name> <slots> "<description>"')
        return 1
    name, slots, description = sys.argv[1], int(sys.argv[2]), sys.argv[3]
    with open(PASSWORDS, encoding="utf-8") as f:
        password = json.load(f)[USER]
    token = call("POST", "/auth/token", {"username": USER, "password": password})["access_token"]
    try:
        pool = call("GET", f"/api/v2/pools/{name}", token=token)
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
        call("POST", "/api/v2/pools", {"name": name, "slots": slots, "description": description,
                                       "include_deferred": False}, token=token)
        print(f"Pool {name} was missing: created with {slots} slot(s).")
        return 0
    if pool.get("slots") != slots:
        call("PATCH", f"/api/v2/pools/{name}?update_mask=slots",
             {"pool": name, "slots": slots, "include_deferred": bool(pool.get("include_deferred"))}, token=token)
        print(f"Pool {name} had {pool.get('slots')} slot(s): set to {slots}.")
    else:
        print(f"Pool {name} is there with {slots} slot(s).")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.HTTPError as e:
        print(f"Pool not checked: Airflow answered HTTP {e.code} at {URL}: "
              + e.read()[:300].decode(errors="replace"))
    except Exception as e:
        print(f"Pool not checked: {type(e).__name__}: {e}")
    sys.exit(1)
