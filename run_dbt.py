"""Runs any dbt command with the Oracle login from .env.  (Python version of run_dbt.ps1, also for Linux / Docker.)
Usage:  python run_dbt.py run      python run_dbt.py test      python run_dbt.py docs generate

After "run" or "build" a RUN SUMMARY is printed (scripts/run_summary.py): one row per table
with New / Changed / Removed / Same rows. To switch it off:  DBT_NO_SUMMARY=1

After "test" or "build" the test results are sent to OpenMetadata automatically
(openmetadata/push_to_openmetadata.py). When OpenMetadata is not running this is only skipped.
It never changes the dbt exit code. To switch it off:  DBT_NO_OPENMETADATA=1

Before "test" or "build" the rules added in the OpenMetadata UI are turned into dbt rule files
(openmetadata/sync_rules_from_openmetadata.py). It never stops dbt; the same switch turns it off.

The .env values are only used when the variable is not set already (in Docker they are set).
dbt program: CG_DBT, else dbt next to this Python, else "dbt" on the PATH.
"""

import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHON = sys.executable
SUMMARY_SCRIPT = ROOT / "scripts" / "run_summary.py"
RUN_RESULTS = ROOT / "dbt_project" / "target" / "run_results.json"
PUSH_SCRIPT = ROOT / "openmetadata" / "push_to_openmetadata.py"
SYNC_RULES_SCRIPT = ROOT / "openmetadata" / "sync_rules_from_openmetadata.py"
ENV_LINE = re.compile(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(.*)$")


def say(text=""):
    print(text, flush=True)


def load_env(path):
    """NAME=value lines of the file -> environment (a variable that is already set is kept).
    Returns the names found. Values are never printed."""
    names = []
    try:
        lines = path.read_text(encoding="utf-8-sig").splitlines()
    except OSError:
        return names
    for line in lines:
        m = ENV_LINE.match(line)
        if m:
            names.append(m.group(1))
            if m.group(1) not in os.environ:
                os.environ[m.group(1)] = m.group(2).strip()
    return names


def dbt_program():
    if os.getenv("CG_DBT"):
        return os.environ["CG_DBT"]
    here = Path(PYTHON).parent
    for name in ("dbt.exe", "dbt") if os.name == "nt" else ("dbt",):
        if (here / name).is_file():
            return str(here / name)
    return shutil.which("dbt") or "dbt"


def stamp(path):
    return path.stat().st_mtime_ns


def main(args):
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    load_env(ROOT / ".env")

    # The dbt command is the first argument that is not a flag (run, build, test, docs, ...).
    command = next((a for a in args if not a.startswith("-")), None)
    with_summary = command in ("run", "build") and os.getenv("DBT_NO_SUMMARY") != "1"
    with_push = command in ("test", "build") and os.getenv("DBT_NO_OPENMETADATA") != "1"

    since = None
    old_stamp = None
    if with_summary:
        # Oracle time when the run starts (the Oracle clock is not the local clock).
        try:
            mark = subprocess.run([PYTHON, str(SUMMARY_SCRIPT), "--mark"], stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, text=True, encoding="utf-8", errors="replace")
            text = " ".join(mark.stdout.split())
            if mark.returncode == 0 and re.match(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}", text):
                since = text.strip()
        except OSError:
            since = None
    # To notice when dbt stops before writing new results (then there is nothing to summarise or send).
    had_results = RUN_RESULTS.exists()
    if had_results:
        old_stamp = stamp(RUN_RESULTS)

    # Before "test" / "build": rules added in the OpenMetadata UI become dbt rule files, so this run tests them.
    # Nothing here can stop dbt (the script prints one line when OpenMetadata is not running).
    if with_push and SYNC_RULES_SCRIPT.exists():
        try:
            sys.stdout.flush()
            subprocess.run([PYTHON, str(SYNC_RULES_SCRIPT)])
        except OSError as e:
            say(f"Rules from OpenMetadata not read: {e}")

    sys.stdout.flush()
    # Without a command (only --version / --help) dbt does not accept --profiles-dir.
    extra = ["--profiles-dir", "."] if command else []
    try:
        code = subprocess.run([dbt_program(), *args, *extra], cwd=ROOT / "dbt_project").returncode
    except OSError as e:
        say(f"dbt could not be started ({dbt_program()}): {e}")
        code = 1

    # Did dbt write a new run_results.json in dbt_project/target?
    new_results = False
    if RUN_RESULTS.exists():
        new_results = (not had_results) or (stamp(RUN_RESULTS) != old_stamp)

    if with_summary and had_results and not new_results:
        say()
        say("RUN SUMMARY: dbt stopped before running any table (no new results) - see the message above.")
        with_summary = False
    if with_summary:
        try:
            sys.stdout.flush()
            if since:
                subprocess.run([PYTHON, str(SUMMARY_SCRIPT), "--since", since])
            else:
                subprocess.run([PYTHON, str(SUMMARY_SCRIPT)])
        except OSError as e:
            say(f"Run summary could not be shown: {e}")

    # After "test" / "build": send the new test results to OpenMetadata (pass, warn or fail - all are sent).
    # Nothing here can change the dbt exit code.
    if with_push and new_results:
        say()
        say("=" * 72)
        say(" Sending test results to OpenMetadata ...")
        say("=" * 72)
        push_result = "NOT sent - see the messages above"
        try:
            if not PUSH_SCRIPT.exists():
                push_result = f"skipped (not found: {PUSH_SCRIPT})"
            else:
                push_skipped = False
                env = dict(os.environ, PYTHONUNBUFFERED="1")
                with subprocess.Popen([PYTHON, "-u", str(PUSH_SCRIPT)], stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT, text=True, encoding="utf-8",
                                      errors="replace", env=env) as proc:
                    for line in proc.stdout:
                        line = line.rstrip("\r\n")
                        if "OpenMetadata is not running - skipped" in line:
                            push_skipped = True
                        say(line)
                push_code = proc.returncode
                if push_skipped:
                    push_result = "skipped (OpenMetadata is not running)"
                elif push_code == 0:
                    push_result = "sent - see http://localhost:8591"
        except Exception as e:
            say(f"Could not send to OpenMetadata: {e}")
        say()
        say(f"OpenMetadata: test results {push_result}. (dbt exit code {code} is not changed by this.)")
    elif with_push:
        say()
        say("OpenMetadata: nothing sent - dbt wrote no new results in dbt_project\\target.")
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
