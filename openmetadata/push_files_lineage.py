"""
Puts the beginning of the pipeline into OpenMetadata's lineage picture:

  1. the source files in input_data/ (service consumer_goods_files), with their columns
  2. an arrow  file -> BRZ_ table  (with column arrows), marked with the Airflow flow
  3. the Airflow flow name taken off the dbt arrows (bronze -> silver -> gold -> reports)
     when it is still there; the flow name stays only on the file arrows and
     the dbt arrows themselves are not changed
  4. the files and the Airflow flow in the Consumer Goods domain

Sends only when something changed. After a send it remembers the files and their columns
in openmetadata/files_lineage_state.json. The next run compares:
  - same files, same columns, same BRZ_ tables, and OpenMetadata still has the files,
    their columns, the arrows and the domain  -> "No change ... - skipped" (about 1 second)
  - anything different, or no saved state     -> sends as before and saves the new state
The header of a file is only read again when the file's size or time changed.

Usage:  .venv\\Scripts\\python.exe openmetadata\\push_files_lineage.py           send only when changed
        .venv\\Scripts\\python.exe openmetadata\\push_files_lineage.py --force   always send
Setting: CG_INPUT_DIR = another folder with the files (only for try-outs; default input_data).
When OpenMetadata is not running it prints one line and ends without an error.
"""
import argparse
import hashlib
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import om_tools as t  # noqa: E402

FILES_SERVICE = "consumer_goods_files"
PIPELINE_SERVICE = "airflow_consumer_goods"
PIPELINE = f"{PIPELINE_SERVICE}.consumer_goods_pipeline"
DOMAIN = "ConsumerGoods"
INPUT_DIR = Path(os.getenv("CG_INPUT_DIR") or (t.ROOT / "input_data"))
STATE_FILE = Path(__file__).resolve().parent / "files_lineage_state.json"
# Change this when what is sent changes: the next run then sends once.
STATE_VERSION = 1


def quote(text):
    return urllib.parse.quote(text, safe="")


def send(method, path, body, content_type="application/json"):
    req = urllib.request.Request(
        t.OM + path, data=json.dumps(body).encode(), method=method,
        headers={"Authorization": f"Bearer {t.token()}", "Content-Type": content_type})
    with urllib.request.urlopen(req, timeout=60) as r:
        raw = r.read()
        return json.loads(raw) if raw else {}


def get_or_none(path):
    try:
        return t.get(path)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def find_file(table_name):
    """BRZ_SALES_ORDERS -> input_data/sales_orders.xlsx (or .csv); the loader's own rule."""
    file_id = table_name[len("BRZ_"):].lower()
    for ext in (".xlsx", ".csv"):
        path = INPUT_DIR / (file_id + ext)
        if path.exists():
            return path
    return None


def header(path):
    """The column names in the first row of the file."""
    if path.suffix == ".csv":
        import csv
        with open(path, newline="", encoding="utf-8-sig") as f:
            row = next(csv.reader(f), [])
    else:
        import openpyxl
        book = openpyxl.load_workbook(path, read_only=True)
        try:
            row = next(book.worksheets[0].iter_rows(min_row=1, max_row=1, values_only=True), [])
        finally:
            book.close()
    return [str(c).strip() for c in row if c is not None and str(c).strip()]


def file_columns(names, table):
    """File columns in OpenMetadata's format; the data type is taken from the BRZ_ column of the same name."""
    by_name = {c["name"].upper(): c for c in table["columns"]}
    cols = []
    for name in names:
        twin = by_name.get(name.upper())
        col = {"name": name, "dataType": twin["dataType"] if twin else "STRING"}
        if twin and twin.get("dataLength") is not None:
            col["dataLength"] = twin["dataLength"]
        elif col["dataType"] in ("VARCHAR", "CHAR", "BINARY", "VARBINARY"):
            col["dataLength"] = 1
        if twin and twin.get("dataTypeDisplay"):
            col["dataTypeDisplay"] = twin["dataTypeDisplay"]
        cols.append(col)
    return cols


def arrow_count(names, table):
    """How many column arrows file -> BRZ_ table there are (BRZ_ columns that are also in the file)."""
    upper = {n.upper() for n in names}
    return sum(1 for c in table["columns"] if c["name"].upper() in upper)


def put_edge(from_ref, to_ref, details):
    send("PUT", "/lineage", {"edge": {"fromEntity": from_ref, "toEntity": to_ref, "lineageDetails": details}})


def set_domain(kind_path, entity, domain):
    """Adds the domain to a service when it is not there yet."""
    if not domain or any(d.get("id") == domain["id"] for d in (entity.get("domains") or [])):
        return False
    ref = [{"id": domain["id"], "type": "domain"}]
    send("PATCH", f"{kind_path}/{entity['id']}", [{"op": "add", "path": "/domains", "value": ref}],
         content_type="application/json-patch+json")
    return True


# --- the skip decision --------------------------------------------------------------------

def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2), encoding="utf-8")
    tmp.replace(STATE_FILE)


def read_files(brz_tables, cache):
    """{BRZ_ table name: (file path, column names) or None}, and the new header cache.
    A header is read again only when the file's size or time changed (reading takes seconds)."""
    files, new_cache = {}, {}
    for table in brz_tables:
        path = find_file(table["name"])
        if not path:
            files[table["name"]] = None
            continue
        st = path.stat()
        old = cache.get(str(path)) or {}
        if old.get("size") == st.st_size and old.get("mtime_ns") == st.st_mtime_ns:
            names = old["columns"]
        else:
            names = header(path)
        new_cache[str(path)] = {"size": st.st_size, "mtime_ns": st.st_mtime_ns, "columns": names}
        files[table["name"]] = (path, names)
    return files, new_cache


def fingerprint(brz_tables, files, pipe_ref):
    """Everything the send depends on: the files, their columns, the BRZ_ tables and the flow."""
    data = {"version": STATE_VERSION, "pipeline": pipe_ref["id"] if pipe_ref else None, "tables": {}}
    for table in brz_tables:
        f = files[table["name"]]
        data["tables"][table["name"]] = {
            "id": table["id"],
            "columns": [[c["fullyQualifiedName"], c["dataType"], c.get("dataLength"), c.get("dataTypeDisplay")]
                        for c in table["columns"]],
            "file": None if f is None else {"name": f[0].name, "columns": file_columns(f[1], table)}}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def file_list(files):
    """{file name: [columns]} - the readable part of the state file."""
    return {f[0].name: f[1] for f in files.values() if f}


def what_changed(old, new):
    """A short text: which files / columns are new or gone since the last send."""
    out = []
    for name in sorted(set(old) | set(new)):
        if name not in old:
            out.append(f"new file {name}")
        elif name not in new:
            out.append(f"file {name} gone")
        elif old[name] != new[name]:
            added = [c for c in new[name] if c not in old[name]]
            gone = [c for c in old[name] if c not in new[name]]
            parts = [f"+{c}" for c in added] + [f"-{c}" for c in gone]
            out.append(f"columns of {name} changed" + (f" ({', '.join(parts)})" if parts else " (order)"))
    return "; ".join(out) or "the BRZ_ tables or the Airflow flow in OpenMetadata changed"


def missing_in_om(brz_tables, files, pipe_ref):
    """None when OpenMetadata still has everything a send would make, else what is missing.
    A few GET calls only (no change)."""
    listing = get_or_none(f"/containers?service={quote(FILES_SERVICE)}&limit=1000&fields=dataModel")
    if listing is None:
        return f"storage service {FILES_SERVICE} not in OpenMetadata"
    containers = {c["name"]: c for c in listing.get("data", [])}
    for table in brz_tables:
        f = files[table["name"]]
        if not f:
            continue
        path, names = f
        container = containers.get(path.name)
        if not container:
            return f"file {path.name} not in OpenMetadata"
        have = [(c["name"], c["dataType"]) for c in (container.get("dataModel") or {}).get("columns") or []]
        want = [(c["name"], c["dataType"]) for c in file_columns(names, table)]
        if have != want:
            return f"the columns of {path.name} in OpenMetadata differ"
        lin = t.get("/lineage/table/name/" + quote(table["fullyQualifiedName"]) + "?upstreamDepth=1&downstreamDepth=0")
        edge = next((e for e in lin.get("upstreamEdges", []) if e["fromEntity"] == container["id"]), None)
        if not edge:
            return f"arrow {path.name} -> {table['name']} not in OpenMetadata"
        details = edge.get("lineageDetails") or {}
        if (details.get("pipeline") or {}).get("id") != (pipe_ref["id"] if pipe_ref else None):
            return f"flow name on the arrow {path.name} -> {table['name']} differs"
        if len(details.get("columnsLineage") or []) != arrow_count(names, table):
            return f"column arrows {path.name} -> {table['name']} differ"
    domain = get_or_none("/domains/name/" + quote(DOMAIN))
    if domain:
        for kind, name in (("storageServices", FILES_SERVICE), ("pipelineServices", PIPELINE_SERVICE)):
            service = get_or_none(f"/services/{kind}/name/{quote(name)}?fields=domains")
            if service and not any(d.get("id") == domain["id"] for d in (service.get("domains") or [])):
                return f"{name} not in the {DOMAIN} domain"
    return None


# --- the send (unchanged) -----------------------------------------------------------------

def push(tables, brz_tables, files, pipe_ref):
    # 1 + 2: the files, their columns and the arrows file -> BRZ_ table
    service = send("PUT", "/services/storageServices", {
        "name": FILES_SERVICE, "displayName": "Consumer Goods source files",
        "serviceType": "CustomStorage",
        "description": "The Excel files in input_data that are loaded into the BRONZE tables.",
        "connection": {"config": {"type": "CustomStorage"}}})
    count = 0
    for table in brz_tables:
        f = files[table["name"]]
        if not f:
            print(f"  {table['name']}: no file in input_data - skipped")
            continue
        path, names = f
        container = send("PUT", "/containers", {
            "name": path.name, "service": FILES_SERVICE,
            "description": f"Source file input_data/{path.name}. Loaded into {table['name']}.",
            "dataModel": {"isPartitioned": False, "columns": file_columns(names, table)}})
        file_cols = {c["name"].upper(): c["fullyQualifiedName"] for c in container["dataModel"]["columns"]}
        col_arrows = [{"fromColumns": [file_cols[c["name"].upper()]], "toColumn": c["fullyQualifiedName"]}
                      for c in table["columns"] if c["name"].upper() in file_cols]
        details = {"source": "PipelineLineage", "columnsLineage": col_arrows,
                   "description": "Loaded by the Airflow step load_bronze (scripts/load_excel_to_bronze.py)."}
        if pipe_ref:
            details["pipeline"] = pipe_ref
        put_edge({"id": container["id"], "type": "container"}, {"id": table["id"], "type": "table"}, details)
        count += 1
        print(f"  {path.name} -> {table['name']}: {len(names)} columns, {len(col_arrows)} column arrows")

    # 3: the flow name off the dbt arrows (everything else of the arrow is kept)
    cleared = 0
    if pipe_ref:
        ids = {x["id"] for x in tables}
        seen = set()
        for table in tables:
            lin = t.get("/lineage/table/name/" + quote(table["fullyQualifiedName"]) + "?upstreamDepth=1&downstreamDepth=0")
            for edge in lin.get("upstreamEdges", []):
                key = (edge["fromEntity"], edge["toEntity"])
                details = dict(edge.get("lineageDetails") or {})
                if key in seen or edge["fromEntity"] not in ids or edge["toEntity"] != table["id"]:
                    continue
                seen.add(key)
                if (details.get("pipeline") or {}).get("id") != pipe_ref["id"]:
                    continue
                for extra in ("pipeline", "createdAt", "createdBy", "updatedAt", "updatedBy", "assetEdges"):
                    details.pop(extra, None)
                put_edge({"id": edge["fromEntity"], "type": "table"}, {"id": table["id"], "type": "table"}, details)
                cleared += 1

    # 4: the Consumer Goods domain
    domain = get_or_none("/domains/name/" + quote(DOMAIN))
    in_domain = []
    if set_domain("/services/storageServices", t.get(f"/services/storageServices/{service['id']}?fields=domains"), domain):
        in_domain.append("files")
    pipe_service = get_or_none("/services/pipelineServices/name/" + quote(PIPELINE_SERVICE) + "?fields=domains")
    if pipe_service and set_domain("/services/pipelineServices", pipe_service, domain):
        in_domain.append("Airflow flow")

    print(f"Lineage: {count} source files with arrows to BRONZE; flow name removed from {cleared} dbt arrows"
          + (f"; added to the Consumer Goods domain: {', '.join(in_domain)}" if in_domain else "") + ".")


def main():
    parser = argparse.ArgumentParser(description="Source files on the OpenMetadata lineage.")
    parser.add_argument("--force", action="store_true", help="send even when nothing changed")
    force = parser.parse_args().force

    try:
        tables = t.om_tables()
    except (urllib.error.URLError, OSError) as e:
        if isinstance(e, urllib.error.HTTPError):
            raise
        print("OpenMetadata is not running - skipped (files and flow name on the lineage).")
        return 0
    if not tables:
        print("No tables of this project in OpenMetadata yet - nothing done.")
        return 0

    pipeline = get_or_none("/pipelines/name/" + quote(PIPELINE))
    pipe_ref = {"id": pipeline["id"], "type": "pipeline"} if pipeline else None
    if not pipeline:
        print("Airflow flow not in OpenMetadata yet - arrows are added without the flow name.")

    brz_tables = sorted((x for x in tables if x["name"].startswith("BRZ_")), key=lambda x: x["name"])
    state = load_state()
    files, cache = read_files(brz_tables, state.get("header_cache") or {})
    new_print = fingerprint(brz_tables, files, pipe_ref)

    if force:
        print("Sending: --force.")
    else:
        if not state:
            reason = "first run (no saved state yet)"
        elif state.get("fingerprint") != new_print:
            reason = what_changed(state.get("files") or {}, file_list(files))
        else:
            reason = missing_in_om(brz_tables, files, pipe_ref)
        if reason is None:
            if cache != state.get("header_cache"):      # a file was saved again with the same columns
                state["header_cache"] = cache
                save_state(state)
            print(f"No change in files/columns - skipped ({len(file_list(files))} files, "
                  "already in OpenMetadata).")
            return 0
        print(f"Sending: {reason}.")

    push(tables, brz_tables, files, pipe_ref)
    save_state({"fingerprint": new_print, "sent_at": datetime.now().isoformat(timespec="seconds"),
                "input_dir": str(INPUT_DIR), "files": file_list(files), "header_cache": cache})
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except urllib.error.HTTPError as e:
        print(f"OpenMetadata refused a request (HTTP {e.code}): {e.read()[:300].decode(errors='replace')}")
        sys.exit(1)
