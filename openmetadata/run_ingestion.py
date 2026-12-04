"""Runs one OpenMetadata ingestion workflow inside the openmetadata_ingestion container.
(Python version of run_ingestion.ps1, also for Linux / Docker.)
Usage:  python openmetadata/run_ingestion.py oracle_metadata.yml
        python openmetadata/run_ingestion.py dbt_metadata.yml

Secrets are passed as environment variables only (never on the command line):
  Oracle login     from ../.env  (the same file run_dbt.py uses)
  OM bot token     from D:\\vishnu\\openmetadata\\.env, or the file in OM_ENV_FILE
                   (not needed when the variable OM_JWT_TOKEN is set already, e.g. in Docker)
A variable that is set already is kept; the files only fill in the missing ones.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
PYTHON = sys.executable
CONTAINER = "openmetadata_ingestion"
ENV_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def say(text=""):
    print(text, flush=True)


def load_env(path):
    """NAME=value lines -> environment (already set variables are kept). Returns the names. Values are never printed."""
    names = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        m = ENV_LINE.match(line)
        if m:
            names.append(m.group(1))
            if m.group(1) not in os.environ:
                os.environ[m.group(1)] = m.group(2).strip()
    return names


def main(args):
    if len(args) != 1 or not args[0]:
        say("Usage: python openmetadata/run_ingestion.py <config.yml>   (for example oracle_metadata.yml)")
        return 1
    config = args[0]
    om_env = Path(os.getenv("OM_ENV_FILE") or r"D:\vishnu\openmetadata\.env")

    names = []
    for f in (ROOT / ".env", om_env):
        if not f.is_file():
            if f == om_env and os.getenv("OM_JWT_TOKEN"):
                continue            # the token is set already (Docker): the file is not needed
            say(f"Missing file: {f}")
            return 1
        names += load_env(f)
    if os.getenv("OM_JWT_TOKEN"):
        names.append("OM_JWT_TOKEN")

    # Only this project's tables: the list comes from dbt's manifest.json.
    out = subprocess.run([PYTHON, str(HERE / "om_tools.py"), "filter"], stdout=subprocess.PIPE,
                         text=True, encoding="utf-8", errors="replace").stdout
    table_filter = (out.splitlines() or [""])[0].strip()
    if not table_filter:
        say("Could not build the table filter.")
        return 1
    os.environ["CG_TABLE_FILTER"] = table_filter
    names.append("CG_TABLE_FILTER")

    # Airflow login (only set by airflow/send_run_to_openmetadata.sh, for airflow_metadata.yml).
    for n in ("AIRFLOW_USER", "AIRFLOW_PASSWORD"):
        if os.getenv(n):
            names.append(n)

    remote = f"/tmp/cg_{config}"
    sys.stdout.flush()
    subprocess.run(["docker", "cp", str(HERE / config), f"{CONTAINER}:{remote}"], stdout=subprocess.DEVNULL)

    # "-e NAME" without a value passes the variable from this process, so the
    # values never appear on the command line.
    env_args = []
    for n in sorted(set(names)):
        env_args += ["-e", n]
    code = subprocess.run(["docker", "exec", *env_args, CONTAINER, "metadata", "ingest", "-c", remote]).returncode
    # docker cp creates the file as root, so remove it as root.
    subprocess.run(["docker", "exec", "-u", "root", CONTAINER, "rm", "-f", remote], stdout=subprocess.DEVNULL)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
