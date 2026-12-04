"""
Puts the Power BI report(s) into OpenMetadata straight from the .pbit template file(s) in powerbi/
- no Power BI login, no Azure app. Every *.pbit in that folder is read (zipfile + json only;
nothing in the file is run).

Per .pbit file it makes, in the dashboard service powerbi_pbit_consumer_goods:
  1. a data model per Power BI table, with its columns and its measures (DAX in the description)
  2. a chart per visual (title, chart type, the fields it uses)
  3. a dashboard (the report) holding the charts and data models; its pages are in the description
  4. arrows  Oracle table -> data model (with column arrows)  and  data model -> chart -> dashboard
     The Oracle table is found from the Power Query (M) source (Schema=..., Name=...),
     else by the same table name. Tables that cannot be matched are printed.
     A chart's data models are the Power BI tables its fields come from (a measure belongs to the
     table it is defined in). A data model that no chart uses gets a direct arrow to the dashboard;
     for the others an old direct arrow data model -> dashboard is removed (the chart shows the way).
  5. the service in the Consumer Goods domain

Why its own service name: powerbi_metadata.yml (the official connector, needs Azure) uses
powerbi_consumer_goods. That connector deletes dashboards it does not find in Power BI Online,
so it would remove these. With a separate name both can live side by side.

Sends only when something changed. After a send it remembers a fingerprint
(.pbit name, size, sha256 + the matched Oracle tables) in openmetadata/powerbi_pbit_state.json.
Same fingerprint and OpenMetadata still has the dashboards, data models and arrows -> skipped.
A .pbit removed from the folder: its dashboard stays in OpenMetadata (printed; delete it in the UI).

Usage:  .venv\\Scripts\\python.exe openmetadata\\push_powerbi_pbit.py           send only when changed
        .venv\\Scripts\\python.exe openmetadata\\push_powerbi_pbit.py --force   always send
Setting: CG_PBIT_DIR = another folder with .pbit files (only for try-outs; default powerbi).
Always ends with exit code 0 (the pipeline must not stop for this); a problem is printed in one line.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import om_tools as t  # noqa: E402

SERVICE = "powerbi_pbit_consumer_goods"
SCHEMA = "VISHNU_AROHA26"
DOMAIN = "ConsumerGoods"
PBIT_DIR = Path(os.getenv("CG_PBIT_DIR") or (t.ROOT / "powerbi"))
STATE_FILE = Path(__file__).resolve().parent / "powerbi_pbit_state.json"
STATE_VERSION = 2                # change when what is sent changes: the next run then sends once
MAX_PART = 50 * 1024 * 1024       # a .pbit is untrusted: do not unpack parts bigger than this

# Power BI column type -> OpenMetadata column type
DATA_TYPES = {"string": "STRING", "int64": "BIGINT", "double": "DOUBLE", "decimal": "DECIMAL",
              "datetime": "DATETIME", "boolean": "BOOLEAN", "binary": "BLOB"}
# Power BI visual type -> OpenMetadata chart type
CHART_TYPES = [("table", "Table"), ("pivot", "Table"), ("matrix", "Table"), ("card", "Text"),
               ("kpi", "Text"), ("textbox", "Text"), ("line", "Line"), ("area", "Area"),
               ("bar", "Bar"), ("column", "Bar"), ("waterfall", "Bar"), ("pie", "Pie"),
               ("donut", "Pie"), ("scatter", "Scatter"), ("map", "Map"), ("gauge", "Gauge"),
               ("histogram", "Histogram"), ("box", "BoxPlot"), ("sankey", "SanKey")]


def quote(text):
    return urllib.parse.quote(text, safe="")


def send(method, path, body=None, content_type="application/json"):
    req = urllib.request.Request(
        t.OM + path, data=None if body is None else json.dumps(body).encode(), method=method,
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


# --- reading a .pbit (zip + json only) ----------------------------------------------------

def load_part(z, name):
    info = z.getinfo(name)
    if info.file_size > MAX_PART:
        raise ValueError(f"part {name} is too big ({info.file_size} bytes)")
    raw = z.read(name)
    for enc in ("utf-16-le", "utf-8-sig", "utf-8"):
        try:
            return json.loads(raw.decode(enc))
        except (UnicodeDecodeError, ValueError):
            continue
    raise ValueError(f"part {name} is not JSON")


def text_of(expr):
    return "\n".join(expr) if isinstance(expr, list) else str(expr or "")


def literal(obj):
    """'Gross Amount' out of {"expr": {"Literal": {"Value": "'Gross Amount'"}}}."""
    value = (((obj or {}).get("expr") or {}).get("Literal") or {}).get("Value")
    if isinstance(value, str) and len(value) >= 2 and value[0] == value[-1] == "'":
        return value[1:-1].replace("''", "'")
    return None


def m_source(expr):
    """(schema, table) named in a Power Query M source, e.g. Source{[Schema="X"]}, X{[Name="T"]}."""
    schema = re.search(r'\[\s*Schema\s*=\s*"([^"]+)"', expr)
    item = None
    for item in re.findall(r'\[\s*(?:Name|Item)\s*=\s*"([^"]+)"', expr):
        pass                                   # the last one is the table
    return (schema.group(1) if schema else None), item


def read_tables(model):
    out = []
    for tb in model.get("model", {}).get("tables", []):
        name = tb.get("name", "")
        if tb.get("isHidden") or tb.get("isPrivate") or name.startswith(("DateTableTemplate", "LocalDateTable")):
            continue
        expr = ""
        for p in tb.get("partitions", []):
            expr = text_of((p.get("source") or {}).get("expression"))
        expr = re.sub(r'(?i)(password|pwd)\s*=\s*[^;"\s]+', r"\1=***", expr)
        cols = [{"name": c["name"], "type": str(c.get("dataType", "string")),
                 "dax": text_of(c.get("expression")).strip() if c.get("type") == "calculated" else ""}
                for c in tb.get("columns", []) if c.get("type") != "rowNumber" and not c.get("isHidden")]
        measures = [{"name": m["name"], "dax": text_of(m.get("expression")).strip()} for m in tb.get("measures", [])]
        out.append({"name": name, "columns": cols, "measures": measures, "m": expr.strip(), "source": m_source(expr)})
    return out


def field_ref(field):
    """'TABLE.Column' of a field in a visual query."""
    for kind in ("Column", "Measure", "Hierarchy"):
        if kind in field:
            entity = ((field[kind].get("Expression") or {}).get("SourceRef") or {}).get("Entity", "?")
            return f"{entity}.{field[kind].get('Property', '?')}", kind == "Measure"
    if "Aggregation" in field:
        inner = field["Aggregation"].get("Expression") or {}
        ref, _ = field_ref(inner)
        return ref, True
    return None, False


def visual_of(name, visual, objects):
    """{id, type, title, roles {role: [fields]}} of one visual (new PBIR format)."""
    roles = {}
    for role, part in ((visual.get("query") or {}).get("queryState") or {}).items():
        for p in part.get("projections", []):
            ref, _ = field_ref(p.get("field") or {})
            ref = ref or p.get("queryRef")
            if ref:
                roles.setdefault(role, []).append(ref)
    title = None
    for item in (objects or {}).get("title", []):
        title = literal((item.get("properties") or {}).get("text")) or title
    return {"id": name, "type": visual.get("visualType", "unknown"), "title": title, "roles": roles}


def read_report(z, names):
    """[(page name, [visuals])] in page order, for the new (Report/definition) and the old (Report/Layout) format."""
    pages = []
    base = "Report/definition/pages/"
    if any(n.startswith(base) for n in names):
        order = load_part(z, base + "pages.json").get("pageOrder", []) if base + "pages.json" in names else []
        folders = sorted({n[len(base):].split("/")[0] for n in names if n.startswith(base) and n.count("/") >= 4})
        folders = [f for f in order if f in folders] + [f for f in folders if f not in order]
        for f in folders:
            page = load_part(z, f"{base}{f}/page.json") if f"{base}{f}/page.json" in names else {}
            visuals = []
            for n in sorted(names):
                if n.startswith(f"{base}{f}/visuals/") and n.endswith("/visual.json"):
                    v = load_part(z, n)
                    if "visual" in v:
                        visuals.append(visual_of(v.get("name", n.split("/")[-2]), v["visual"],
                                                 v["visual"].get("visualContainerObjects")))
            pages.append((page.get("displayName") or f, visuals))
    elif "Report/Layout" in names:
        layout = load_part(z, "Report/Layout")
        for s in sorted(layout.get("sections", []), key=lambda s: s.get("ordinal", 0)):
            visuals = []
            for vc in s.get("visualContainers", []):
                try:
                    cfg = json.loads(vc.get("config") or "{}")
                except ValueError:
                    continue
                sv = cfg.get("singleVisual") or {}
                v = {"id": cfg.get("name", "?"), "type": sv.get("visualType", "unknown"), "roles": {}, "title": None}
                for role, items in (sv.get("projections") or {}).items():
                    v["roles"][role] = [i.get("queryRef") for i in items if i.get("queryRef")]
                for item in (sv.get("vcObjects") or {}).get("title", []):
                    v["title"] = literal((item.get("properties") or {}).get("text")) or v["title"]
                visuals.append(v)
            pages.append((s.get("displayName") or s.get("name", "?"), visuals))
    return pages


def read_pbit(path):
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        if "DataModelSchema" not in names:
            raise ValueError("no DataModelSchema inside (is it a .pbit template, not a .pbix?)")
        return {"tables": read_tables(load_part(z, "DataModelSchema")), "pages": read_report(z, names)}


# --- what goes into OpenMetadata ----------------------------------------------------------

def slug(text):
    return re.sub(r"[^A-Za-z0-9_]+", "_", text).strip("_") or "x"


def nice(stem):
    return " ".join(w.capitalize() for w in re.split(r"[_\-\s]+", stem) if w)


def chart_type(visual_type):
    low = visual_type.lower()
    return next((ct for key, ct in CHART_TYPES if key in low), "Other")


def short(ref):
    return ref.split(".", 1)[-1].rstrip(")")


def visual_title(v):
    if v["title"]:
        return v["title"]
    roles = v["roles"]
    values = [short(r) for k in ("Values", "Y", "Data", "Size") for r in roles.get(k, [])]
    cats = [short(r) for k in ("Category", "Rows", "Axis", "X", "Columns", "Legend") for r in roles.get(k, [])]
    if values and cats:
        return f"{', '.join(values)} by {', '.join(cats)}"
    return ", ".join(values or cats) or v["type"]


def chart_tables(v, tables):
    """Power BI tables (each has a data model) the fields of a visual come from, in order of use.
    'TABLE.Field' or 'Sum(TABLE.Field)': TABLE when it has that column or measure, else the table
    that defines a measure of that name, else TABLE itself; tables not in the model are left out."""
    fields = {tb["name"]: {c["name"] for c in tb["columns"]} | {m["name"] for m in tb["measures"]} for tb in tables}
    homes = {m["name"]: tb["name"] for tb in tables for m in tb["measures"]}
    out = []
    for refs in v["roles"].values():
        for ref in refs:
            entity, _, prop = re.sub(r"^\w+\((.*)\)$", r"\1", ref).partition(".")
            hit = entity if prop in fields.get(entity, ()) else homes.get(prop) or (entity if entity in fields else None)
            if hit and hit not in out:
                out.append(hit)
    return out


def match_tables(pb_tables, oracle):
    """{Power BI table name: (Oracle table, how)}; unmatched ones are left out."""
    by_full = {(x["fullyQualifiedName"].split(".")[2].upper(), x["name"].upper()): x for x in oracle}
    by_name = {}
    for x in oracle:
        by_name.setdefault(x["name"].upper(), x)
    out = {}
    for tb in pb_tables:
        schema, item = tb["source"]
        hit = None
        if item and schema and (schema.upper(), item.upper()) in by_full:
            hit = (by_full[(schema.upper(), item.upper())], f"M source {schema}.{item}")
        elif item and item.upper() in by_name:
            hit = (by_name[item.upper()], f"M source item {item}")
        elif tb["name"].upper() in by_name:
            hit = (by_name[tb["name"].upper()], "same name")
        if hit:
            out[tb["name"]] = hit
    return out


def col_arrow_count(tb, table):
    names = {c["name"].upper() for c in tb["columns"]}
    return sum(1 for c in table["columns"] if c["name"].upper() in names)


def plan(files, oracle):
    """Everything to send, per file: data models, charts, dashboard, matched tables."""
    out = []
    for path, rep in files:
        stem = path.stem
        matched = match_tables(rep["tables"], oracle)
        charts = []
        for page, visuals in rep["pages"]:
            for v in visuals:
                if v["roles"]:                         # text boxes, shapes, images have no fields
                    charts.append((page, v))
        out.append({"path": path, "stem": stem, "dash": slug(stem), "rep": rep, "matched": matched, "charts": charts})
    return out


def model_name(item, tb):
    return f"{item['dash']}_{slug(tb['name'])}"


def chart_name(item, v):
    return f"{item['dash']}_{slug(v['id'])}"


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


def file_facts(paths):
    out = []
    for p in paths:
        h = hashlib.sha256()
        with open(p, "rb") as f:
            for block in iter(lambda: f.read(1 << 20), b""):
                h.update(block)
        out.append({"name": p.name, "size": p.stat().st_size, "sha256": h.hexdigest()})
    return out


def fingerprint(facts, items):
    data = {"version": STATE_VERSION, "files": facts,
            "matched": {item["stem"]: {pb: [tb["id"], [c["name"] for c in tb["columns"]]]
                                       for pb, (tb, _) in sorted(item["matched"].items())} for item in items}}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def missing_in_om(items):
    """None when OpenMetadata still has every dashboard, data model and arrow, else what is missing."""
    service = get_or_none(f"/services/dashboardServices/name/{quote(SERVICE)}?fields=domains")
    if not service:
        return f"dashboard service {SERVICE} not in OpenMetadata"
    domain = get_or_none("/domains/name/" + quote(DOMAIN))
    if domain and not any(d.get("id") == domain["id"] for d in service.get("domains") or []):
        return f"{SERVICE} not in the {DOMAIN} domain"
    for item in items:
        fqn = f"{SERVICE}.{item['dash']}"
        dash = get_or_none(f"/dashboards/name/{quote(fqn)}?fields=charts,dataModels")
        if not dash:
            return f"dashboard {item['dash']} not in OpenMetadata"
        if len(dash.get("charts") or []) != len(item["charts"]):
            return f"charts of {item['dash']} differ"
        if len(dash.get("dataModels") or []) != len(item["rep"]["tables"]):
            return f"data models of {item['dash']} differ"
        models = {m["id"]: m["name"] for m in dash["dataModels"]}
        lin = t.get(f"/lineage/dashboard/name/{quote(fqn)}?upstreamDepth=3&downstreamDepth=0")
        edges = {(e["fromEntity"], e["toEntity"]): e for e in lin.get("upstreamEdges", [])}
        model_ids = {n: i for i, n in models.items()}
        chart_ids = {c["name"]: c["id"] for c in dash.get("charts") or []}
        used = set()
        for _, v in item["charts"]:
            cid = chart_ids.get(chart_name(item, v))
            if not cid:
                return f"chart {visual_title(v)} not in OpenMetadata"
            if (cid, dash["id"]) not in edges:
                return f"arrow chart {visual_title(v)} -> {item['dash']} not in OpenMetadata"
            for tb_name in chart_tables(v, item["rep"]["tables"]):
                used.add(tb_name)
                if (model_ids.get(model_name(item, {"name": tb_name})), cid) not in edges:
                    return f"arrow {tb_name} -> chart {visual_title(v)} not in OpenMetadata"
        for tb in item["rep"]["tables"]:
            direct = (model_ids.get(model_name(item, tb)), dash["id"]) in edges
            if tb["name"] in used and direct:
                return f"old direct arrow {tb['name']} -> {item['dash']} still in OpenMetadata"
            if tb["name"] not in used and not direct:
                return f"arrow {tb['name']} -> {item['dash']} not in OpenMetadata"
        for tb in item["rep"]["tables"]:
            if tb["name"] not in item["matched"]:
                continue
            table = item["matched"][tb["name"]][0]
            edge = edges.get((table["id"], model_ids.get(model_name(item, tb))))
            if not edge:
                return f"arrow Oracle {table['name']} -> data model {tb['name']} ({item['dash']}) not in OpenMetadata"
            if len((edge.get("lineageDetails") or {}).get("columnsLineage") or []) != col_arrow_count(tb, table):
                return f"column arrows {table['name']} -> {tb['name']} differ"
    return None


# --- the send -----------------------------------------------------------------------------

def ensure_service():
    """The dashboard service: PowerBI type (Power BI icon) without a connection; CustomDashboard if refused."""
    service = get_or_none(f"/services/dashboardServices/name/{quote(SERVICE)}?fields=domains")
    if service:
        return service
    body = {"name": SERVICE, "displayName": "Power BI (from .pbit files)",
            "description": "Power BI reports read offline from the .pbit templates in the project folder powerbi/ "
                           "by openmetadata/push_powerbi_pbit.py. No Power BI or Azure login is used."}
    try:
        service = send("PUT", "/services/dashboardServices", dict(body, serviceType="PowerBI"))
        print(f"  dashboard service {SERVICE} created (type PowerBI, no connection - nothing is tested or ingested).")
    except urllib.error.HTTPError as e:
        print(f"  OpenMetadata refused a PowerBI service without a connection (HTTP {e.code}) - "
              "using type CustomDashboard instead.")
        service = send("PUT", "/services/dashboardServices",
                       dict(body, serviceType="CustomDashboard", connection={"config": {"type": "CustomDashboard"}}))
    return service


def model_columns(tb, table):
    """Data model columns: the Power BI columns, then the measures (type MEASURE, DAX in the description)."""
    twins = {c["name"].upper(): c for c in (table["columns"] if table else [])}
    cols = []
    for c in tb["columns"]:
        col = {"name": c["name"], "dataType": DATA_TYPES.get(c["type"].lower(), "UNKNOWN"),
               "dataTypeDisplay": f"{c['type']} (Power BI)"}
        twin = twins.get(c["name"].upper())
        desc = [f"Calculated column (DAX): `{c['dax']}`" if c["dax"] else ""]
        if twin:
            desc.append(f"From Oracle column {twin['name']} ({twin.get('dataTypeDisplay') or twin['dataType']}).")
            if twin.get("description"):
                desc.append(twin["description"])
        col["description"] = " ".join(d for d in desc if d)
        cols.append(col)
    for m in tb["measures"]:
        cols.append({"name": m["name"], "dataType": "MEASURE", "dataTypeDisplay": "measure (DAX)",
                     "description": f"Power BI measure. DAX: `{' '.join(m['dax'].split())}`"})
    return cols


def push(items, domain):
    service = ensure_service()
    totals = {"dashboards": 0, "charts": 0, "models": 0, "edges": 0, "col_edges": 0, "chart_edges": 0, "removed": 0}
    for item in items:
        rep, stem = item["rep"], item["stem"]
        print(f"  {item['path'].name}:")
        model_fqns, model_ids = [], {}
        for tb in rep["tables"]:
            hit = item["matched"].get(tb["name"])
            table = hit[0] if hit else None
            src = f"Oracle table {table['fullyQualifiedName']} ({hit[1]})" if hit else "no matching Oracle table found"
            dm = send("PUT", "/dashboard/datamodels", {
                "name": model_name(item, tb), "displayName": tb["name"], "service": SERVICE,
                "dataModelType": "PowerBIDataModel", "project": item["path"].name,
                "description": f"Power BI table **{tb['name']}** of {item['path'].name}. Reads {src}.\n\n"
                               f"{len(tb['columns'])} columns, {len(tb['measures'])} measures.\n\n"
                               f"Power Query (M) source:\n```\n{tb['m']}\n```",
                "columns": model_columns(tb, table)})
            model_fqns.append(dm["fullyQualifiedName"])
            model_ids[tb["name"]] = dm["id"]
            totals["models"] += 1
            if table:
                dm_cols = {c["name"].upper(): c["fullyQualifiedName"] for c in dm["columns"]}
                arrows = [{"fromColumns": [c["fullyQualifiedName"]], "toColumn": dm_cols[c["name"].upper()]}
                          for c in table["columns"] if c["name"].upper() in dm_cols]
                send("PUT", "/lineage", {"edge": {
                    "fromEntity": {"id": table["id"], "type": "table"},
                    "toEntity": {"id": dm["id"], "type": "dashboardDataModel"},
                    "lineageDetails": {"source": "DashboardLineage", "columnsLineage": arrows,
                                       "description": f"Power BI table {tb['name']} reads this Oracle table ({hit[1]})."}}})
                totals["edges"] += 1
                totals["col_edges"] += len(arrows)
                print(f"    {table['name']:<16} -> data model {tb['name']:<16} {len(arrows)} column arrows ({hit[1]})")
            else:
                print(f"    NOT MATCHED: Power BI table {tb['name']} - no Oracle table in {SCHEMA} "
                      f"(M source {tb['source'][0]}.{tb['source'][1]}); data model made without an arrow")

        chart_fqns, chart_uses = [], []
        for page, v in item["charts"]:
            fields = "; ".join(f"{role}: {', '.join(refs)}" for role, refs in v["roles"].items())
            ch = send("PUT", "/charts", {
                "name": chart_name(item, v), "displayName": visual_title(v), "service": SERVICE,
                "chartType": chart_type(v["type"]),
                "description": f"Power BI visual `{v['type']}` on page **{page}** of {item['path'].name}.\n\n"
                               f"Fields used: {fields}"})
            chart_fqns.append(ch["fullyQualifiedName"])
            chart_uses.append((ch, visual_title(v), chart_tables(v, rep["tables"])))
            totals["charts"] += 1

        pages = "\n".join(f"{i}. **{p}** - {len(vs)} visual(s)" for i, (p, vs) in enumerate(rep["pages"], 1))
        matched = ", ".join(sorted(f"{n} <- {h[0]['name']}" for n, h in item["matched"].items())) or "none"
        dash = send("PUT", "/dashboards", {
            "name": item["dash"], "displayName": nice(stem), "service": SERVICE, "dashboardType": "Report",
            "project": item["path"].name,
            "description": f"Power BI report from the template powerbi/{item['path'].name} "
                           f"(read offline from the .pbit, no Power BI login).\n\n**Pages**\n\n{pages or 'none'}\n\n"
                           f"**Tables** ({len(rep['tables'])}): {matched}",
            "charts": chart_fqns, "dataModels": model_fqns})
        totals["dashboards"] += 1
        used = set()
        for ch, title, tb_names in chart_uses:
            for tb_name in tb_names:
                send("PUT", "/lineage", {"edge": {
                    "fromEntity": {"id": model_ids[tb_name], "type": "dashboardDataModel"},
                    "toEntity": {"id": ch["id"], "type": "chart"},
                    "lineageDetails": {"source": "DashboardLineage",
                                       "description": f"The chart {title} uses fields of the Power BI table {tb_name}."}}})
            send("PUT", "/lineage", {"edge": {
                "fromEntity": {"id": ch["id"], "type": "chart"},
                "toEntity": {"id": dash["id"], "type": "dashboard"},
                "lineageDetails": {"source": "DashboardLineage", "description": f"The report shows the chart {title}."}}})
            totals["edges"] += len(tb_names) + 1
            totals["chart_edges"] += len(tb_names) + 1
            used.update(tb_names)
            print(f"    chart {title:<32} <- data model(s) {', '.join(tb_names) or 'none found'}")
        lin = t.get(f"/lineage/dashboard/{dash['id']}?upstreamDepth=1&downstreamDepth=0")
        direct = {e["fromEntity"] for e in lin.get("upstreamEdges", []) if e["toEntity"] == dash["id"]}
        for tb_name, mid in model_ids.items():
            if tb_name in used:                        # the way now goes through the chart(s)
                if mid in direct:
                    send("DELETE", f"/lineage/dashboardDataModel/{mid}/dashboard/{dash['id']}")
                    totals["removed"] += 1
                continue
            send("PUT", "/lineage", {"edge": {
                "fromEntity": {"id": mid, "type": "dashboardDataModel"},
                "toEntity": {"id": dash["id"], "type": "dashboard"},
                "lineageDetails": {"source": "DashboardLineage",
                                   "description": f"The report uses the Power BI table {tb_name} (no chart uses it)."}}})
            totals["edges"] += 1
        print(f"    dashboard {nice(stem)}: {len(chart_fqns)} charts, {len(model_fqns)} data models "
              f"({len(model_ids) - len(used)} without a chart: direct arrow), "
              f"pages: {', '.join(p for p, _ in rep['pages'])}")

    service = t.get(f"/services/dashboardServices/{service['id']}?fields=domains")
    added = False
    if domain and not any(d.get("id") == domain["id"] for d in service.get("domains") or []):
        send("PATCH", f"/services/dashboardServices/{service['id']}",
             [{"op": "add", "path": "/domains", "value": [{"id": domain["id"], "type": "domain"}]}],
             content_type="application/json-patch+json")
        added = True
    print(f"Power BI: {totals['dashboards']} dashboard(s), {totals['charts']} charts, {totals['models']} data models, "
          f"{totals['edges']} lineage edges ({totals['chart_edges']} chart arrows, {totals['col_edges']} column arrows)"
          + (f"; {totals['removed']} old direct arrow(s) data model -> dashboard removed" if totals["removed"] else "")
          + (f"; {SERVICE} added to the {DOMAIN} domain" if added else "") + ".")


def report_removed(items):
    """Dashboards of .pbit files that are no longer in the folder: they stay, but say so."""
    listing = get_or_none(f"/dashboards?service={quote(SERVICE)}&limit=1000") or {}
    now = {item["dash"] for item in items}
    gone = sorted(d["name"] for d in listing.get("data", []) if d["name"] not in now)
    if gone:
        print(f"Note: kept in OpenMetadata although its .pbit is no longer in {PBIT_DIR.name}/: "
              f"{', '.join(gone)} (delete it in the UI if it is not wanted).")


def main():
    parser = argparse.ArgumentParser(description="Power BI .pbit reports into OpenMetadata.")
    parser.add_argument("--force", action="store_true", help="send even when nothing changed")
    force = parser.parse_args().force

    paths = sorted(PBIT_DIR.glob("*.pbit")) if PBIT_DIR.is_dir() else []
    if not paths:
        print(f"No .pbit files in {PBIT_DIR} - nothing done (Power BI).")
        return 0
    try:
        oracle = t.om_tables()
    except (urllib.error.URLError, OSError) as e:
        if isinstance(e, urllib.error.HTTPError):
            raise
        print("OpenMetadata is not running - skipped (Power BI report).")
        return 0
    oracle = [x for x in oracle if x["fullyQualifiedName"].split(".")[2].upper() == SCHEMA]
    if not oracle:
        print(f"No tables of {t.SERVICE}.{SCHEMA} in OpenMetadata yet - nothing done (Power BI).")
        return 0

    files = []
    for p in paths:
        try:
            files.append((p, read_pbit(p)))
        except (zipfile.BadZipFile, ValueError, KeyError) as e:
            print(f"  {p.name}: cannot be read - skipped ({e})")
    items = plan(files, oracle)
    if not items:
        print("No readable .pbit files - nothing done (Power BI).")
        return 0
    for item in items:
        bad = [tb["name"] for tb in item["rep"]["tables"] if tb["name"] not in item["matched"]]
        if bad:
            print(f"  {item['path'].name}: Power BI table(s) with no matching Oracle table: {', '.join(bad)}")

    facts = file_facts([item["path"] for item in items])
    new_print = fingerprint(facts, items)
    state = load_state()
    if force:
        print("Sending: --force.")
    else:
        if not state:
            reason = "first run (no saved state yet)"
        elif state.get("fingerprint") != new_print:
            old = {f["name"]: f["sha256"] for f in state.get("files", [])}
            new = {f["name"]: f["sha256"] for f in facts}
            diff = [f"new {n}" for n in new if n not in old] + [f"{n} changed" for n in new if n in old and old[n] != new[n]] \
                + [f"{n} gone" for n in old if n not in new]
            reason = "; ".join(diff) or "the matched Oracle tables in OpenMetadata changed"
        else:
            reason = missing_in_om(items)
        if reason is None:
            print(f"No change in the .pbit files - skipped ({len(items)} report(s), already in OpenMetadata).")
            report_removed(items)
            return 0
        print(f"Sending: {reason}.")

    push(items, get_or_none("/domains/name/" + quote(DOMAIN)))
    save_state({"fingerprint": new_print, "sent_at": datetime.now().isoformat(timespec="seconds"),
                "pbit_dir": str(PBIT_DIR), "files": facts,
                "matched": {item["path"].name: {pb: h[0]["fullyQualifiedName"] for pb, h in item["matched"].items()}
                            for item in items}})
    report_removed(items)
    return 0


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        print(f"OpenMetadata refused a request (HTTP {e.code}): {e.read()[:300].decode(errors='replace')} - Power BI skipped.")
    except Exception as e:  # noqa: BLE001 - this step must never stop the pipeline
        print(f"Power BI step failed - skipped ({type(e).__name__}: {e}).")
    sys.exit(0)
