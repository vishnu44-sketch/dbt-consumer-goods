"""Write a COPY of dbt's manifest.json in which a rule on one column names that column.

OpenMetadata hangs a dbt test on a column only when the test has a column name in manifest.json.
A business rule is a dbt test in its own file (a "singular" test), and dbt gives those no column.
So the push sends this copy: every rule that checks one column of one table (rule file with a
"-- column:" line, see column_rules() in sync_rules_from_openmetadata.py) gets its column there.
The lineage of the tool then shows the result of the rule on that column.
dbt's own dbt_project/target/manifest.json is never changed.

    python manifest_with_columns.py <file to write>

A rule keeps the place it has in OpenMetadata: one that still hangs on the table there gets no column
(sync_rules_from_openmetadata.py moves it first), so there are never two test cases of one rule.
No rule on one column: no file is written and the push sends manifest.json as it is.
It never stops the push: on any problem it prints one line, writes no file and exits with code 0.
The ingestion-bot token is read by om_tools.py and never printed.
"""

import json
import sys
from pathlib import Path

import om_tools as om
from sync_rules_from_openmetadata import column_rules, link_column, live_cases


def table_of_test(manifest, node):
    """The Oracle table name of a test that reads ONE table, else None."""
    parents = (node.get("depends_on") or {}).get("nodes") or []
    if len(parents) != 1:
        return None
    parent = (manifest.get("sources") or {}).get(parents[0]) or (manifest.get("nodes") or {}).get(parents[0]) or {}
    name = parent.get("identifier") or parent.get("alias") or parent.get("name")
    return name.upper() if name else None


def main(out_file):
    wanted = column_rules()
    if not wanted:
        return
    manifest = json.loads((om.TARGET / "manifest.json").read_text(encoding="utf-8"))
    cases = live_cases(om.token())
    columns = {t["name"].upper(): [c["name"] for c in t.get("columns") or []] for t in om.om_tables()}
    done = 0
    for node in manifest.get("nodes", {}).values():
        name = node.get("name")
        if node.get("resource_type") != "test" or name not in wanted or node.get("column_name"):
            continue
        table = table_of_test(manifest, node)
        there = cases.get(name, [])
        if table is None or any(link_column(c) is None for c in there):
            continue                         # two tables, or it still hangs on the table in OpenMetadata
        column = next((link_column(c) for c in there), None) \
            or next((c for c in columns.get(table, []) if c.lower() == wanted[name].lower()), None)
        if column:                           # spelled as OpenMetadata spells it
            node["column_name"] = column
            done += 1
    if not done:
        return
    Path(out_file).write_text(json.dumps(manifest), encoding="utf-8")
    print(f"     {done} rule(s) on one column are sent with their column (the lineage shows them on the column).")


if __name__ == "__main__":
    try:
        if len(sys.argv) != 2:
            raise SystemExit("Usage: python manifest_with_columns.py <file to write>")
        main(sys.argv[1])
    except SystemExit as e:
        if isinstance(e.code, str):
            print(f"     Rules on one column are sent on their table this time: {e.code}")
    except Exception as e:      # must never stop the push
        print(f"     Rules on one column are sent on their table this time: {type(e).__name__}: {e}")
    sys.exit(0)
