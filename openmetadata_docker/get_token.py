"""Gets the token of OpenMetadata's "ingestion-bot" and saves it in openmetadata_docker/.env
(OM_JWT_TOKEN=...), so the pipeline can talk to OpenMetadata. The token is never printed.

Run once after a fresh OpenMetadata install (Airflow containers must be running):
    docker exec cg_airflow_scheduler python /opt/project/openmetadata_docker/get_token.py
With your own admin login (when you changed the default one):
    docker exec cg_airflow_scheduler python /opt/project/openmetadata_docker/get_token.py EMAIL PASSWORD
"""
import base64
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

OM = os.getenv("OM_URL", "http://localhost:8591").rstrip("/") + "/api/v1"
OUT = Path(__file__).resolve().parent / ".env"
# The login of a FRESH OpenMetadata install (its documented default).
EMAIL = sys.argv[1] if len(sys.argv) > 1 else "admin@open-metadata.org"
PASSWORD = sys.argv[2] if len(sys.argv) > 2 else "admin"


def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    req = urllib.request.Request(OM + path, method=method, headers=headers,
                                 data=json.dumps(body).encode() if body is not None else None)
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read() or b"{}")


def main():
    try:
        login = call("POST", "/users/login",
                     {"email": EMAIL, "password": base64.b64encode(PASSWORD.encode()).decode()})
        admin = login["accessToken"]
        bot = call("GET", "/bots/name/ingestion-bot", token=admin)
        auth = call("GET", f"/users/auth-mechanism/{bot['botUser']['id']}", token=admin)
        token = auth["config"]["JWTToken"]
    except urllib.error.HTTPError as e:
        print(f"OpenMetadata refused (HTTP {e.code}) at {OM}. Wrong admin login? Give EMAIL PASSWORD as arguments.")
        return 1
    except (urllib.error.URLError, OSError) as e:
        print(f"OpenMetadata is not reachable at {OM} ({e}). Start it first and wait until it is healthy.")
        return 1
    except (KeyError, TypeError) as e:
        print(f"The token was not found in OpenMetadata's answer ({e}).")
        return 1
    OUT.write_text(f"OM_JWT_TOKEN={token}\n", encoding="utf-8")
    print(f"Token saved in {OUT} (not shown). The pipeline can now talk to OpenMetadata.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
