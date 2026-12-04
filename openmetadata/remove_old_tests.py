"""Remove OpenMetadata test cases of dbt tests that no longer exist.

When a dbt test is deleted or renamed, its test case stays in OpenMetadata with an old result.
This script deletes the test cases of service oracle_consumer_goods that
  - were created from dbt (test platform "dbt"), and
  - have a name that is no longer a test in dbt_project/target/manifest.json.
Test cases added in OpenMetadata itself are kept.

    python remove_old_tests.py                     delete the old test cases
    python remove_old_tests.py --dry-run           only list them
    python remove_old_tests.py --target-dir PATH   folder with manifest.json (default: dbt_project/target)

It never stops the push: on any problem it prints one line and exits with code 0.
The ingestion-bot token is read by om_tools.py and never printed.
"""

import argparse
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

import om_tools as om

PROJECT_NAME = "consumer_goods"         # name in dbt_project.yml

def dbt_test_names(manifest_file):
    """Names of all tests in manifest.json (the node name and the name inside the unique id).
    Switched-off tests ({{ config(enabled=false) }}, kept in the "disabled" part) count too: their
    test case stays in OpenMetadata, so the rule can be switched on again there."""
    manifest = json.loads(manifest_file.read_text(encoding="utf-8"))
    entries = list(manifest.get("nodes", {}).items())
    for uid, versions in (manifest.get("disabled") or {}).items():
        entries += [(uid, node) for node in versions if isinstance(node, dict)]
    names = set()
    for uid, node in entries:
        if node.get("resource_type") == "test":
            names.add(node.get("name", ""))
            names.add(uid.split(".")[2])
    names.discard("")
    return names


def delete(path):
    req = urllib.request.Request(om.OM + path, method="DELETE",
                                 headers={"Authorization": f"Bearer {om.token()}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        r.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--target-dir", default=str(om.TARGET), help="folder with manifest.json")
    parser.add_argument("--dry-run", action="store_true", help="only list the old test cases")
    args = parser.parse_args()

    manifest_file = Path(args.target_dir) / "manifest.json"
    if not manifest_file.exists():
        print(f"     Old test cases not checked: {manifest_file} does not exist.")
        return
    dbt_tests = dbt_test_names(manifest_file)
    if not dbt_tests:
        # dbt has no tests at all (every rule was removed): then every dbt test case is old.
        # Only for this project's own manifest, so a wrong folder can never empty OpenMetadata.
        metadata = json.loads(manifest_file.read_text(encoding="utf-8")).get("metadata", {})
        if metadata.get("project_name") != PROJECT_NAME:
            print("     Old test cases not checked: manifest.json has no tests.")
            return

    dbt_definitions = {d["name"] for d in om.get_all("/dataQuality/testDefinitions?limit=200&testPlatform=dbt")}
    cases = om.get_all("/dataQuality/testCases?limit=200&fields=testDefinition")
    cases = [c for c in cases if f"::{om.SERVICE}." in c["entityLink"]
             and (c.get("testDefinition") or {}).get("name") in dbt_definitions]
    old = sorted((c for c in cases if c["name"] not in dbt_tests), key=lambda c: c["name"])
    if not old:
        print("     No old test cases in OpenMetadata.")
        return
    if dbt_tests and len(old) == len(cases):      # nothing matches: this manifest is not the one that was sent
        print("     Old test cases not removed: no test case matches manifest.json (wrong dbt project?).")
        return

    removed = 0
    for c in old:
        if args.dry_run:
            print(f"     Old test case (would be removed): {c['name']}")
            continue
        try:
            delete(f"/dataQuality/testCases/{c['id']}?hardDelete=true&recursive=true")
            removed += 1
            print(f"     Removed old test case: {c['name']}")
        except urllib.error.HTTPError as e:
            hint = " (the ingestion-bot is not allowed to delete test cases)" if e.code == 403 else ""
            print(f"     Could not remove old test case {c['name']}: HTTP {e.code}{hint}")
            if e.code in (401, 403):
                break
    if not args.dry_run:
        print(f"     {removed} of {len(old)} old test case(s) removed.")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (0, None):
            print(f"     Old test cases not removed: {e.code}" if isinstance(e.code, str) else "")
    except Exception as e:  # cleaning up must never break the push
        print(f"     Old test cases not removed: {type(e).__name__}: {e}")
    sys.exit(0)
