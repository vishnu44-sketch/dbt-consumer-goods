"""Fast way: send only the dbt test results to OpenMetadata (about 1.5 minutes for 229 tests).

The full push (dbt connector) sends all models, lineage and test definitions again.
Between normal test runs only the results change, so this script posts just the results
of dbt_project/target/run_results.json to the test cases that are already in OpenMetadata.
It stores the same as the connector: pass = Success, warn / fail / error = Failed,
the time dbt ran the test, and dbt's message.

    python push_results_fast.py

Exit code:
    0   all results sent
    2   fast way not possible - use the full push (a dbt test has no test case in
        OpenMetadata yet, or OpenMetadata still has a test case of a deleted / renamed dbt test)
    1   a problem while sending

For a try-out, OM_RUN_RESULTS can point to another run_results.json.
The ingestion-bot token is read by om_tools.py and never printed.
"""

import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import om_tools as om
import remove_old_tests
from remove_old_tests import dbt_test_names

THREADS = 4      # more threads are not faster: OpenMetadata stores about 3 results per second
TRIES = 3
NOT_POSSIBLE = 2
STATUS = {"pass": ("Success", "1"), "success": ("Success", "1"),
          "fail": ("Failed", "0"), "failure": ("Failed", "0"), "error": ("Failed", "0"), "warn": ("Failed", "0")}


def millis(text):
    """'2026-11-28T14:15:28.357342Z' -> milliseconds since 1970."""
    text = text.rstrip("Z")
    if "." in text:
        head, frac = text.split(".")
        text = head + "." + frac[:6]
    else:
        text += ".0"
    when = datetime.strptime(text, "%Y-%m-%dT%H:%M:%S.%f").replace(tzinfo=timezone.utc)
    return int(when.timestamp() * 1000)


def payload(result, generated_at):
    """One dbt result in the form OpenMetadata stores it."""
    when = generated_at
    for t in result.get("timing") or []:
        if t.get("name") == "execute" and t.get("completed_at"):
            when = t["completed_at"]
    status, value = STATUS.get(result["status"], ("Aborted", "0"))
    body = {"timestamp": millis(when), "testCaseStatus": status,
            "testResultValue": [{"name": result["unique_id"], "value": value}]}
    if result.get("message"):
        body["result"] = result["message"]
    return body


def post(fqn, body, token):
    """Send one result. Returns None (stored), "there" (already stored) or the error text.
    A short retry when OpenMetadata is busy or does not answer."""
    url = om.OM + "/dataQuality/testCases/testCaseResults/" + urllib.parse.quote(fqn, safe="")
    data = json.dumps(body).encode("utf-8")
    for attempt in range(1, TRIES + 1):
        req = urllib.request.Request(url, data=data, method="POST", headers={
            "Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                r.read()
            return None
        except urllib.error.HTTPError as e:
            if e.code == 409:       # a result with this time is already stored (same run sent twice)
                return "there"
            error = f"HTTP {e.code}"
            if e.code < 500 and e.code != 429:      # our mistake: trying again does not help
                return error
        except (urllib.error.URLError, OSError) as e:
            error = f"{type(e).__name__}: {getattr(e, 'reason', e)}"
        if attempt < TRIES:
            time.sleep(attempt)
    return error


def main():
    results_file = Path(os.getenv("OM_RUN_RESULTS") or om.TARGET / "run_results.json")
    run = json.loads(results_file.read_text(encoding="utf-8"))
    generated_at = run["metadata"]["generated_at"]
    results = {r["unique_id"].split(".")[2]: r for r in run.get("results", [])
               if r["unique_id"].startswith("test.")}
    if not results:
        print("     run_results.json has no test results - nothing to send.")
        if not dbt_test_names(om.TARGET / "manifest.json"):
            try:                        # dbt has no tests any more: their old test cases go too
                remove_old_tests.main()
            except Exception as e:      # cleaning up must never break the push
                print(f"     Old test cases not removed: {type(e).__name__}: {e}")
        return 0
    manifest_tests = dbt_test_names(om.TARGET / "manifest.json")

    # Test cases of this service that came from dbt (the same choice as remove_old_tests.py).
    dbt_definitions = {d["name"] for d in om.get_all("/dataQuality/testDefinitions?limit=200&testPlatform=dbt")}
    cases = om.get_all("/dataQuality/testCases?limit=200&fields=testDefinition")
    cases = {c["name"]: c["fullyQualifiedName"] for c in cases if f"::{om.SERVICE}." in c["entityLink"]
             and (c.get("testDefinition") or {}).get("name") in dbt_definitions}

    new = sorted(n for n in results if n not in cases)
    old = sorted(n for n in cases if n not in manifest_tests)
    if new:
        print(f"     {len(new)} dbt test(s) not in OpenMetadata yet (for example {new[0]}).")
    if old:
        print(f"     {len(old)} test case(s) in OpenMetadata of dbt tests that no longer exist (for example {old[0]}).")
    if new or old:
        return NOT_POSSIBLE

    start = time.time()
    token = om.token()
    names = sorted(results)
    with ThreadPoolExecutor(max_workers=THREADS) as pool:
        answers = list(pool.map(lambda n: post(cases[n], payload(results[n], generated_at), token), names))
    there = answers.count("there")
    failed = [(n, a) for n, a in zip(names, answers) if a and a != "there"]
    note = f" ({there} were already there)" if there else ""
    print(f"     {len(names) - len(failed)} of {len(names)} test results sent in {time.time() - start:.0f} s{note}.")
    for n, e in failed[:5]:
        print(f"     Not sent: {n} ({e})")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.HTTPError as e:
        print(f"     OpenMetadata answered HTTP {e.code}")
    except Exception as e:
        print(f"     {type(e).__name__}: {e}")
    sys.exit(1)
