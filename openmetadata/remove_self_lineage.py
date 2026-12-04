"""Remove lineage arrows from a table to the SAME table on this project's tables in OpenMetadata.

Why: the dbt models are incremental, so their compiled SQL reads the model's own table ({{ this }}).
The dbt ingestion parses that SQL ("create table X as select ... from X ...") and adds an arrow
X -> X (lineage source DbtLineage). That arrow means nothing, so it is removed after every dbt push.
All other arrows are kept.

    python remove_self_lineage.py             remove the self-arrows
    python remove_self_lineage.py --dry-run   only list them

It never stops the push: on any problem it prints one line and exits with code 0.
The ingestion-bot token is read by om_tools.py and never printed.
"""

import argparse
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor

import om_tools as om


def self_edge(table):
    """True when OpenMetadata has an arrow from this table to itself."""
    lin = om.get(f"/lineage/table/{table['id']}?upstreamDepth=1&downstreamDepth=1")
    edges = lin.get("upstreamEdges", []) + lin.get("downstreamEdges", [])
    return any(e["fromEntity"] == e["toEntity"] == table["id"] for e in edges)


def delete(table_id):
    req = urllib.request.Request(f"{om.OM}/lineage/table/{table_id}/table/{table_id}", method="DELETE",
                                 headers={"Authorization": f"Bearer {om.token()}"})
    with urllib.request.urlopen(req, timeout=60) as r:
        r.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dry-run", action="store_true", help="only list the self-arrows")
    args = parser.parse_args()

    names = set(om.project_tables())
    tables = [t for t in om.om_tables() if t["name"].upper() in names]
    with ThreadPoolExecutor(max_workers=4) as pool:
        found = [t for t, has in zip(tables, pool.map(self_edge, tables)) if has]
    if not found:
        print("     No self-lineage arrows (table -> same table).")
        return

    removed = 0
    for t in sorted(found, key=lambda t: t["name"]):
        if args.dry_run:
            print(f"     Self-lineage arrow (would be removed): {t['name']} -> {t['name']}")
            continue
        try:
            delete(t["id"])
            removed += 1
        except urllib.error.HTTPError as e:
            print(f"     Could not remove the self-lineage arrow of {t['name']}: HTTP {e.code}")
            if e.code in (401, 403):
                break
    if not args.dry_run:
        print(f"     {removed} of {len(found)} self-lineage arrow(s) removed "
              f"({', '.join(t['name'] for t in sorted(found, key=lambda t: t['name']))}).")


if __name__ == "__main__":
    try:
        main()
    except SystemExit as e:
        if e.code not in (0, None):
            print(f"     Self-lineage arrows not removed: {e.code}" if isinstance(e.code, str) else "")
    except Exception as e:  # cleaning up must never break the push
        print(f"     Self-lineage arrows not removed: {type(e).__name__}: {e}")
    sys.exit(0)
