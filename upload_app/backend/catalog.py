"""Read-only data catalog: which tables exist per layer, their columns, types and rules.

Everything comes from the dbt artifacts in dbt_project\\target\\ (written by `dbt docs generate`):
  manifest.json - models, sources, descriptions and the tests (= rules)
  catalog.json  - the real Oracle column names, types and column order
  run_results.json - the result of the last `dbt test` (pass / warn / fail per rule); optional
All files are read again whenever they change on disk. Row counts come live from Oracle
(SELECT COUNT(*), cached about a minute); if Oracle cannot be reached the count is simply null.
BRZ_ tables that exist in Oracle but not yet in dbt are listed in the Bronze layer too, with their
columns and types from the Oracle data dictionary (via the upload sources registry).
"""

from __future__ import annotations

import json
import logging
import re
import math
import threading
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Query, Request

from .auth import current_user

log = logging.getLogger("upload_app.catalog")

NEW_TABLE = "New table - not yet modelled in dbt"
NOT_READY = ("The data catalog is not available yet. "
             "Run .\\run_demo.ps1 once (it runs dbt docs generate).")

LAYERS = [
    {"id": "bronze", "name": "Bronze",
     "description": "Raw Excel data as received, bad rows included."},
    {"id": "silver_clean", "name": "Silver - clean",
     "description": "Checked rows that passed every rule, ready to use."},
    {"id": "silver_rejected", "name": "Silver - rejected",
     "description": "Rows that broke a rule, kept with the reason they were rejected."},
    {"id": "gold", "name": "Gold",
     "description": "Business-ready dimensions, facts and reports built from the clean data."},
]
LAYER_NAMES = {layer["id"]: layer["name"] for layer in LAYERS}
GROUP_ORDER = {"dims": 0, "facts": 1, "reports": 2}

RULE_ID = re.compile(r"^(R\d{3})(?!\d)")
REF = re.compile(r"""ref\(\s*(?:['"][^'"]+['"]\s*,\s*)?['"]([^'"]+)['"]\s*\)""")
SOURCE = re.compile(r"""source\(\s*['"]([^'"]+)['"]\s*,\s*['"]([^'"]+)['"]\s*\)""")
HEADER_LINE = re.compile(r"^--[ \t]*(\w+)[ \t]*:[ \t]*(.*)$")
SAFE_TABLE = re.compile(r"^[A-Z][A-Z0-9_$#]{0,127}$")
TEST_STATUSES = {"pass", "fail", "warn", "error", "skipped"}
NOT_RUN = {"status": "not_run", "failures": None, "message": None}
DB_DOWN = "The database could not be reached. Try again in a moment."
NOT_BUILT = "This table is not built yet. Run the pipeline first."
PREVIEW_TEXT_MAX = 200
LARGE_TEXT = "(large text)"


# ---------------------------------------------------------------- row counts

class NoRowCounter:
    """Used when there is no database (UPLOAD_LOG_STORE=memory): every count is unknown."""

    def counts(self, tables: list[str]) -> dict[str, int | None]:
        return {t: None for t in tables}


class OracleRowCounter:
    """SELECT COUNT(*) per table in the user's own schema, cached for `ttl` seconds."""

    def __init__(self, env_file=None, ttl: float = 60.0):
        from .log_store import OracleLogStore   # reuse its .env loading + connect/retry logic

        self._db = OracleLogStore(env_file=env_file)
        self._db.CONNECT_TRIES = 1               # a catalog page should not wait for retries
        self.ttl = ttl
        self._cache: dict[str, tuple[float, int | None]] = {}
        self._down_until = 0.0
        self._lock = threading.Lock()

    def counts(self, tables: list[str]) -> dict[str, int | None]:
        with self._lock:
            now = time.monotonic()
            stale = [t for t in tables if t not in self._cache or now - self._cache[t][0] > self.ttl]
            if stale and now >= self._down_until:
                try:
                    with self._db._connect() as conn, conn.cursor() as cur:
                        for table in stale:
                            self._cache[table] = (now, self._count(cur, table))
                except Exception as exc:   # Oracle unreachable: no counts, try again in a minute
                    log.warning("Row counts not available: %s", (str(exc).splitlines() or [""])[0][:200])
                    self._down_until = now + self.ttl
            return {t: self._cache[t][1] if t in self._cache else None for t in tables}

    @staticmethod
    def _count(cur, table: str) -> int | None:
        if not SAFE_TABLE.match(table):
            return None
        try:
            cur.execute(f'SELECT COUNT(*) FROM "{table}"')
            return int(cur.fetchone()[0])
        except Exception as exc:   # e.g. ORA-00942: table not built yet
            log.info("Could not count %s: %s", table, (str(exc).splitlines() or [""])[0][:200])
            return None


# ---------------------------------------------------------------- data preview

class PreviewUnavailable(Exception):
    """The database could not be reached (or did not answer in time)."""


class TableNotBuilt(Exception):
    """The table is in the catalog but does not exist in Oracle yet."""


class OraclePreviewer:
    """Reads the first rows of one table (read-only). The table name must come from the catalog."""

    CALL_TIMEOUT_MS = 20_000

    def __init__(self, env_file=None):
        from .log_store import OracleLogStore   # reuse its .env loading + connect/retry logic

        self._db = OracleLogStore(env_file=env_file)
        self._db.CONNECT_TRIES = 2               # one quick retry: the AWS server is sometimes slow
        self._db.RETRY_SECONDS = 1

    def fetch(self, table: str, limit: int) -> tuple[list[tuple[str, str]], list[tuple], bool]:
        """-> ([(column name, type name)], rows, ordered by the first column?)."""
        if not SAFE_TABLE.match(table):          # catalog names only; never free text
            raise TableNotBuilt(table)
        try:
            conn = self._db._connect()
        except Exception as exc:
            raise PreviewUnavailable(_first_line(exc)) from exc
        try:
            with conn, conn.cursor() as cur:
                conn.call_timeout = self.CALL_TIMEOUT_MS
                base = f'SELECT * FROM "{table}"'
                tail = " FETCH FIRST :n ROWS ONLY"
                ordered = True
                try:
                    cur.execute(base + " ORDER BY 1" + tail, n=limit)
                except Exception as exc:
                    if not _is_ora(exc, 932, 22848):   # first column cannot be sorted (LOB)
                        raise
                    ordered = False
                    cur.execute(base + tail, n=limit)
                columns = [(d[0], _db_type_name(d[1])) for d in cur.description]
                return columns, cur.fetchall(), ordered
        except Exception as exc:
            if _is_ora(exc, 942):
                raise TableNotBuilt(table) from exc
            raise PreviewUnavailable(_first_line(exc)) from exc


def _first_line(exc: Exception) -> str:
    return (str(exc).splitlines() or [""])[0][:200]


def _is_ora(exc: Exception, *codes: int) -> bool:
    text = str(exc)
    return any(f"ORA-{code:05d}" in text for code in codes)


def _db_type_name(db_type) -> str:
    """oracledb DB_TYPE_VARCHAR -> VARCHAR2, DB_TYPE_TIMESTAMP_TZ -> TIMESTAMP WITH TIME ZONE ..."""
    name = str(getattr(db_type, "name", db_type) or "").upper().removeprefix("DB_TYPE_")
    return {"VARCHAR": "VARCHAR2", "NVARCHAR": "NVARCHAR2", "TIMESTAMP_TZ": "TIMESTAMP WITH TIME ZONE",
            "TIMESTAMP_LTZ": "TIMESTAMP WITH LOCAL TIME ZONE", "BINARY_DOUBLE": "BINARY_DOUBLE",
            "BINARY_FLOAT": "BINARY_FLOAT"}.get(name, name.replace("_", " "))


def _is_lob_type(type_name: str | None) -> bool:
    return (type_name or "").upper() in {"CLOB", "NCLOB", "BLOB", "BFILE", "LONG", "LONG RAW"}


def preview_value(value, type_name: str | None = None):
    """One cell as JSON-safe data (see the preview endpoint)."""
    if value is None:
        return None
    if _is_lob_type(type_name) or (hasattr(value, "read") and not isinstance(value, (str, bytes))):
        return LARGE_TEXT
    if isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        if not value.is_finite():
            return None
        return int(value) if value == value.to_integral_value() else float(value)
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if isinstance(value, datetime):
        if (type_name or "").upper() == "DATE" and value.time() == datetime.min.time():
            return value.date().isoformat()
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, timedelta):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return "(binary)"
    text = value if isinstance(value, str) else str(value)
    return text if len(text) <= PREVIEW_TEXT_MAX else text[:PREVIEW_TEXT_MAX] + "\u2026"


# ---------------------------------------------------------------- reading the dbt artifacts

def _clean_type(raw: str | None) -> str | None:
    """VARCHAR2(20) -> VARCHAR2, TIMESTAMP(6) WITH TIME ZONE -> TIMESTAMP WITH TIME ZONE."""
    if not raw:
        return None
    return " ".join(re.sub(r"\([^)]*\)", " ", raw).split()).upper() or None


def _layer_of_model(path: str) -> tuple[str | None, str | None]:
    parts = path.replace("\\", "/").lower().split("/")
    if parts[:2] == ["silver", "clean"]:
        return "silver_clean", None
    if parts[:2] == ["silver", "rejected"]:
        return "silver_rejected", None
    if parts[0] == "gold":
        return "gold", parts[1] if len(parts) > 2 else None
    return None, None


def _test_header(test: dict) -> dict[str, str]:
    """The "-- key: value" lines at the top of a singular test file (tests\\business_rules\\*.sql)."""
    header: dict[str, str] = {}
    for line in (test.get("raw_code") or "").splitlines():
        m = HEADER_LINE.match(line.strip())
        if not m:
            if line.strip():
                break
            continue
        header.setdefault(m.group(1).lower(), m.group(2).strip())
    return header


def _short_text(text: str) -> str:
    """One line, no '(...)' asides, no trailing period."""
    text = " ".join((text or "").split())
    text = re.sub(r"\s*\([^)]*\)", "", text).strip()
    return text.rstrip(".").strip()


class CatalogIndex:
    """Everything the API needs, built once per version of manifest.json + catalog.json."""

    def __init__(self, manifest: dict, catalog: dict):
        self.tables: dict[str, dict] = {}        # ORACLE TABLE NAME -> entry
        self._by_uid: dict[str, str] = {}        # dbt unique_id -> ORACLE TABLE NAME
        self._model_tables: dict[str, str] = {}  # dbt model name -> ORACLE TABLE NAME
        self._source_tables: dict[tuple[str, str], str] = {}
        nodes = manifest.get("nodes", {})
        cat_items = {**catalog.get("sources", {}), **catalog.get("nodes", {})}

        for uid, src in manifest.get("sources", {}).items():
            if src.get("source_name") != "bronze":
                continue
            name = self._table_name(cat_items.get(uid), src.get("identifier") or src["name"])
            self._source_tables[(src["source_name"], src["name"])] = name
            self._add(uid, name, src["name"], "bronze", None, src, cat_items.get(uid), [])

        for uid, node in nodes.items():
            if node.get("resource_type") != "model":
                continue
            if (node.get("config") or {}).get("materialized") == "ephemeral":
                continue
            layer, group = _layer_of_model(node.get("path", ""))
            if layer is None:
                continue
            name = self._table_name(cat_items.get(uid), node.get("alias") or node["name"])
            self._model_tables[node["name"]] = name
            self._add(uid, name, node["name"], layer, group, node, cat_items.get(uid),
                      (node.get("depends_on") or {}).get("nodes", []))

        # names of every other model/source too, so rule labels can mention them
        for node in nodes.values():
            if node.get("resource_type") == "model":
                self._model_tables.setdefault(node["name"], (node.get("alias") or node["name"]).upper())
        for src in manifest.get("sources", {}).values():
            self._source_tables.setdefault((src["source_name"], src["name"]),
                                           (src.get("identifier") or src["name"]).upper())

        for entry in self.tables.values():
            entry["depends_on"] = self._upstream_tables(entry.pop("_deps"), nodes)

        for uid, test in nodes.items():
            if test.get("resource_type") == "test":
                self._attach_test({**test, "unique_id": test.get("unique_id") or uid})

    # ---- building

    @staticmethod
    def _table_name(cat_item: dict | None, fallback: str) -> str:
        meta = (cat_item or {}).get("metadata") or {}
        return (meta.get("name") or fallback).upper()

    def _add(self, uid, name, model, layer, group, node, cat_item, deps):
        described = {c.lower(): (info or {}).get("description") or ""
                     for c, info in (node.get("columns") or {}).items()}
        columns: list[dict] = []
        if cat_item and cat_item.get("columns"):
            ordered = sorted(cat_item["columns"].values(), key=lambda c: c.get("index") or 0)
            for col in ordered:
                columns.append({"name": col["name"].lower(), "type": _clean_type(col.get("type")),
                                "description": described.get(col["name"].lower(), ""), "rules": []})
        seen = {c["name"] for c in columns}
        for col_name, desc in described.items():
            if col_name not in seen:
                columns.append({"name": col_name, "type": None, "description": desc, "rules": []})
        self._by_uid[uid] = name
        self.tables[name] = {
            "name": name, "model": model, "layer": layer, "layer_name": LAYER_NAMES[layer],
            "group": group if layer == "gold" else None,
            "description": " ".join((node.get("description") or "").split()),
            "columns": columns, "table_rules": [], "_deps": deps,
        }

    def _upstream_tables(self, deps: list[str], nodes: dict, _seen=None) -> list[str]:
        """Oracle tables a model reads; ephemeral models in between are looked through."""
        seen = _seen if _seen is not None else set()
        out: list[str] = []
        for uid in deps:
            if uid in seen:
                continue
            seen.add(uid)
            if uid in self._by_uid:
                names = [self._by_uid[uid]]
            elif uid in nodes and (nodes[uid].get("config") or {}).get("materialized") == "ephemeral":
                names = self._upstream_tables((nodes[uid].get("depends_on") or {}).get("nodes", []),
                                              nodes, seen)
            else:
                continue
            out.extend(n for n in names if n not in out)
        return out

    def _resolve(self, text: str | None) -> str | None:
        """"ref('dim_product')" / "source('bronze', 'brz_products')" -> Oracle table name."""
        if not text:
            return None
        m = SOURCE.search(text)
        if m:
            return self._source_tables.get((m.group(1), m.group(2)), m.group(2).upper())
        m = REF.search(text)
        if m:
            return self._model_tables.get(m.group(1), m.group(1).upper())
        return None

    def _attach_test(self, test: dict) -> None:
        meta = test.get("test_metadata") or {}
        kwargs = meta.get("kwargs") or {}
        if not meta:
            self._attach_singular_test(test)
            return
        table = self._by_uid.get(test.get("attached_node") or "") or self._resolve(kwargs.get("model"))
        if table is None:
            nodes = (test.get("depends_on") or {}).get("nodes", [])
            table = self._by_uid.get(nodes[-1]) if len(nodes) == 1 else None
        entry = self.tables.get(table or "")
        if entry is None:
            return
        column = (test.get("column_name") or kwargs.get("column_name") or "").lower()
        target = next((c for c in entry["columns"] if c["name"] == column), None) if column else None
        rule = self._rule(test, meta.get("name"), kwargs, target["name"] if target is not None else None)
        (target["rules"] if target is not None else entry["table_rules"]).append(rule)

    def _attach_singular_test(self, test: dict) -> None:
        """A singular test (one SQL file per business rule): the table is the one it selects from.

        With several dependencies the "-- table:" header line decides, else the first dependency.
        The column comes from the "-- column:" header line, the label from the description
        (manifest, else the "-- description:" header line).
        """
        header = _test_header(test)
        deps = [self._by_uid[d] for d in (test.get("depends_on") or {}).get("nodes", [])
                if d in self._by_uid]
        table = deps[0] if len(deps) == 1 else None
        if table is None:
            stated = header.get("table", "").lower()
            named = self._model_tables.get(stated) or next(
                (t for (_, src), t in self._source_tables.items() if src.lower() == stated), None)
            if named in self.tables and (named in deps or not deps):
                table = named
            elif deps:
                table = deps[0]
        entry = self.tables.get(table or "")
        if entry is None:
            return
        column = header.get("column", "").lower()
        target = next((c for c in entry["columns"] if c["name"] == column), None) if column else None
        if not test.get("description") and header.get("description"):
            test = {**test, "description": header["description"]}
        rule = self._rule(test, None, {}, target["name"] if target is not None else None)
        (target["rules"] if target is not None else entry["table_rules"]).append(rule)

    def _rule(self, test: dict, kind: str | None, kwargs: dict, column: str | None) -> dict:
        name = test.get("name", "")
        m = RULE_ID.match(name)
        rule_id = m.group(1) if m else None
        severity = str((test.get("config") or {}).get("severity") or "error").lower()
        # "_uid" (the test's unique_id) links the rule to run_results.json; it is not sent out
        return {"test": name, "rule_id": rule_id,
                "label": self._label(test, kind, kwargs, rule_id), "severity": severity,
                "column": column, "_uid": test.get("unique_id")}

    def _label(self, test: dict, kind: str | None, kwargs: dict, rule_id: str | None) -> str:
        desc = _short_text(test.get("description") or "")
        if desc:
            if rule_id:
                desc = re.sub(rf"^{rule_id}\s*[-:]*\s*", "", desc)
                return f"{rule_id} {desc}".strip()
            return desc
        if kind == "not_null":
            label = "not blank"
        elif kind == "unique":
            label = "unique"
        elif kind == "relationships":
            label = f"must exist in {self._resolve(kwargs.get('to')) or kwargs.get('to')}"
        elif kind == "accepted_values":
            label = "allowed: " + ", ".join(str(v) for v in kwargs.get("values") or [])
        elif kind == "expression_is_true":
            label = f"must be true: {' '.join(str(kwargs.get('expression', '')).split())}"
        elif kind == "unique_combination":
            label = "unique together: " + ", ".join(str(c) for c in kwargs.get("columns") or [])
        elif kind == "rows_balance":
            label = "bronze rows = clean rows + rejected rows"
        else:
            label = (kind or test.get("name", "custom check")).replace("_", " ")
        return f"{rule_id} {label}" if rule_id else label


class Catalog:
    """Loads the dbt artifacts (again when they change) and adds live row counts."""

    def __init__(self, target_dir: Path, row_counter=None, source_registry=None, previewer=None):
        self.target_dir = Path(target_dir)
        self.row_counter = row_counter if row_counter is not None else NoRowCounter()
        self.previewer = previewer               # reads sample rows (None = no database)
        self.source_registry = source_registry   # Oracle BRZ_ tables (None = dbt artifacts only)
        self._index: CatalogIndex | None = None
        self._stamp = None
        self._results: RunResults = RunResults.empty()
        self._results_stamp = None
        self._lock = threading.Lock()

    def index(self) -> CatalogIndex:
        manifest, catalog = self.target_dir / "manifest.json", self.target_dir / "catalog.json"
        try:
            stamp = tuple((p.stat().st_mtime_ns, p.stat().st_size) for p in (manifest, catalog))
        except OSError:
            raise HTTPException(503, NOT_READY)
        with self._lock:
            if self._index is None or stamp != self._stamp:
                try:
                    self._index = CatalogIndex(json.loads(manifest.read_text(encoding="utf-8")),
                                               json.loads(catalog.read_text(encoding="utf-8")))
                    self._stamp = stamp
                except (OSError, ValueError) as exc:   # e.g. dbt is writing the file right now
                    log.warning("Could not read the dbt artifacts: %s", exc)
                    if self._index is None:
                        raise HTTPException(503, NOT_READY)
            return self._index

    def test_results(self) -> "RunResults":
        """The last `dbt test` results; empty when run_results.json is missing or has no tests."""
        path = self.target_dir / "run_results.json"
        try:
            stamp = (path.stat().st_mtime_ns, path.stat().st_size)
        except OSError:
            stamp = None
        with self._lock:
            if stamp != self._results_stamp:
                if stamp is None:
                    self._results = RunResults.empty()
                else:
                    try:
                        self._results = RunResults(json.loads(path.read_text(encoding="utf-8")))
                    except (OSError, ValueError) as exc:   # e.g. dbt is writing the file right now
                        log.warning("Could not read run_results.json: %s", exc)
                        return self._results              # keep the last good one, try again later
                self._results_stamp = stamp
            return self._results

    def tables(self) -> dict[str, dict]:
        """Every table of the catalog: the dbt ones + BRZ_ tables in Oracle that dbt does not know."""
        known = self.index().tables
        extra = {}
        for raw in self._oracle_bronze_tables():
            name = raw["table"].upper()
            if name not in known:
                extra[name] = _new_bronze_entry(raw)
            elif known[name]["layer"] == "bronze" and not any(c["type"] for c in known[name]["columns"]):
                # an auto-registered source dbt has parsed but not yet catalogued (`dbt docs
                # generate`): the manifest has no column types, the Oracle data dictionary has
                extra[name] = _with_oracle_columns(known[name], raw)
        return {**known, **extra} if extra else known

    def _oracle_bronze_tables(self) -> list[dict]:
        if self.source_registry is None:
            return []
        try:
            return self.source_registry.tables()
        except Exception as exc:   # Oracle unreachable: show the dbt tables only
            log.warning("BRZ_ tables from Oracle not available: %s", exc)
            return []

    def row_counts(self, tables: list[str]) -> dict[str, int | None]:
        try:
            return self.row_counter.counts(tables)
        except Exception as exc:   # never fail a catalog request because of the counts
            log.warning("Row counts failed: %s", exc)
            return {t: None for t in tables}


class RunResults:
    """Test outcomes from run_results.json, by test unique_id.

    `dbt docs generate` also writes run_results.json (with model nodes only); such a file
    counts as "no test results", so every rule is then "not_run".
    """

    def __init__(self, run_results: dict):
        self.by_uid: dict[str, dict] = {}
        for res in run_results.get("results") or []:
            uid = str(res.get("unique_id") or "")
            if not uid.startswith("test."):
                continue
            status = str(res.get("status") or "").lower()
            failures = res.get("failures")
            self.by_uid[uid] = {
                "status": status if status in TEST_STATUSES else "error",
                "failures": int(failures) if isinstance(failures, (int, float)) else None,
                "message": res.get("message") or None,
            }
        generated = (run_results.get("metadata") or {}).get("generated_at")
        self.run_at: str | None = str(generated) if self.by_uid and generated else None

    @classmethod
    def empty(cls) -> "RunResults":
        return cls({})

    def rule(self, rule: dict) -> dict:
        """A rule as sent to the browser: internal keys removed, last result added."""
        out = {k: v for k, v in rule.items() if not k.startswith("_")}
        out["result"] = dict(self.by_uid.get(rule.get("_uid") or "", NOT_RUN))
        return out


def _new_bronze_entry(raw: dict) -> dict:
    name = raw["table"].upper()
    columns = [{"name": c["name"].lower(), "type": _clean_type(c.get("data_type")),
                "description": (c.get("comment") or "").strip(), "rules": []} for c in raw["columns"]]
    return {"name": name, "model": name.lower(), "layer": "bronze", "layer_name": LAYER_NAMES["bronze"],
            "group": None, "description": NEW_TABLE, "columns": columns, "table_rules": [],
            "depends_on": []}


def _with_oracle_columns(entry: dict, raw: dict) -> dict:
    """The dbt entry with the columns (order + types) of the Oracle table; descriptions and rules stay."""
    by_name = {c["name"]: c for c in entry["columns"]}
    columns = []
    for col in _new_bronze_entry(raw)["columns"]:
        old = by_name.pop(col["name"], None)
        columns.append({**col, "description": (old or col)["description"] or col["description"],
                        "rules": old["rules"] if old else []})
    return {**entry, "columns": columns + list(by_name.values())}


# ---------------------------------------------------------------- API

router = APIRouter(prefix="/catalog", tags=["catalog"], dependencies=[Depends(current_user)])


def get_catalog(request: Request) -> Catalog:
    return request.app.state.catalog


def _sort_key(entry: dict):
    return (GROUP_ORDER.get(entry["group"] or "", 9), entry["group"] or "", entry["name"])


@router.get("/layers")
def layers(catalog: Catalog = Depends(get_catalog)):
    tables = catalog.tables()
    return [{**layer, "table_count": sum(1 for t in tables.values() if t["layer"] == layer["id"])}
            for layer in LAYERS]


@router.get("/layers/{layer_id}/tables")
def layer_tables(layer_id: str, catalog: Catalog = Depends(get_catalog)):
    if layer_id not in LAYER_NAMES:
        raise HTTPException(404, f"Unknown layer '{layer_id}'.")
    entries = sorted((t for t in catalog.tables().values() if t["layer"] == layer_id), key=_sort_key)
    counts = catalog.row_counts([t["name"] for t in entries])
    return [{"name": t["name"], "model": t["model"], "layer": t["layer"], "group": t["group"],
             "description": t["description"], "row_count": counts.get(t["name"]),
             "column_count": len(t["columns"])} for t in entries]


def _table_entry(catalog: Catalog, table_name: str) -> dict:
    entry = catalog.tables().get(table_name.strip().upper())
    if entry is None:
        raise HTTPException(404, f"Unknown table '{table_name}'.")
    return entry


@router.get("/tables/{table_name}")
def table_detail(table_name: str, catalog: Catalog = Depends(get_catalog)):
    entry = _table_entry(catalog, table_name)
    results = catalog.test_results()
    count = catalog.row_counts([entry["name"]]).get(entry["name"])
    columns = [{**c, "rules": [results.rule(r) for r in c["rules"]]} for c in entry["columns"]]
    return {"name": entry["name"], "model": entry["model"], "layer": entry["layer"],
            "layer_name": entry["layer_name"], "group": entry["group"],
            "description": entry["description"], "row_count": count,
            "columns": columns, "table_rules": [results.rule(r) for r in entry["table_rules"]],
            "depends_on": entry["depends_on"], "tests_run_at": results.run_at}


@router.get("/tables/{table_name}/rules")
def table_rules(table_name: str, catalog: Catalog = Depends(get_catalog)):
    """Every rule of one table (column rules in column order, then table rules) with its last result."""
    entry = _table_entry(catalog, table_name)
    results = catalog.test_results()
    rules = [r for c in entry["columns"] for r in c["rules"]] + entry["table_rules"]
    return {"table": entry["name"], "tests_run_at": results.run_at,
            "rules": [results.rule(r) for r in rules]}


@router.get("/tables/{table_name}/preview")
def table_preview(table_name: str, limit: int = Query(10, ge=1, le=50),
                  catalog: Catalog = Depends(get_catalog)):
    """The first rows of one catalog table, read live from Oracle (read-only)."""
    entry = _table_entry(catalog, table_name)        # 404 unless the catalog knows the table
    if catalog.previewer is None:
        raise HTTPException(503, DB_DOWN)
    try:
        described, raw_rows, ordered = catalog.previewer.fetch(entry["name"], limit)
    except TableNotBuilt:
        raise HTTPException(404, NOT_BUILT)
    except PreviewUnavailable as exc:
        log.warning("Preview of %s not available: %s", entry["name"], exc)
        raise HTTPException(503, DB_DOWN)
    known = {c["name"]: c["type"] for c in entry["columns"]}
    columns = [{"name": name.lower(), "type": _clean_type(db_type) or known.get(name.lower())}
               for name, db_type in described]
    types = [c["type"] for c in columns]
    rows = [[preview_value(v, t) for v, t in zip(row, types)] for row in raw_rows[:limit]]
    return {"table": entry["name"], "columns": columns, "rows": rows, "row_count_shown": len(rows),
            "total_rows": catalog.row_counts([entry["name"]]).get(entry["name"]),
            "ordered_by": columns[0]["name"] if ordered and columns else None}


def make_catalog(settings, env_file=None, source_registry=None) -> Catalog:
    """The app's catalog: Oracle row counts + data preview unless the app runs without a database."""
    if settings.log_store == "memory":
        return Catalog(settings.dbt_target_dir, source_registry=source_registry)
    return Catalog(settings.dbt_target_dir, row_counter=OracleRowCounter(env_file=env_file),
                   source_registry=source_registry, previewer=OraclePreviewer(env_file=env_file))
