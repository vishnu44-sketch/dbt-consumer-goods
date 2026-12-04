"""Upload sources = the BRZ_* tables in Oracle (own schema). Nothing is hard-coded.

Every table whose name starts with BRZ_ is a source: BRZ_SALES_ORDERS -> id "sales_orders",
name "Sales orders", file input_data\\sales_orders.xlsx. Its columns (in COLUMN_ID order, without
the loader's LOADED_AT) are the columns the Excel file must have. A new BRZ_ table shows up in the
app by itself within about a minute (the list is cached), no code change needed.

Descriptions: the dbt source description (bronze source brz_<id> in dbt_project\\target\\manifest.json)
if there is one, else the Oracle table / column comment, else a default text.

Only data dictionary views are read here (USER_TABLES, USER_TAB_COLUMNS, USER_*_COMMENTS);
no table is created, changed or dropped.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from pathlib import Path

log = logging.getLogger("upload_app.sources")

PREFIX = "BRZ_"
LOADER_COLUMNS = {"LOADED_AT"}          # filled by the loader, never in the Excel file
SAFE_ID = re.compile(r"^[a-z0-9_]+$")    # the id becomes a file name: input_data\<id>.xlsx
DEFAULT_FORMAT = "xlsx"
# description dbt gets for a table registered by auto_sources.py (says nothing about the table)
AUTO_DESCRIPTION = "New table - registered automatically (not yet modelled in dbt)"

TEXT_TYPES = {"VARCHAR2", "VARCHAR", "CHAR", "NVARCHAR2", "NCHAR"}
LONG_TEXT_TYPES = {"CLOB", "NCLOB", "LONG"}
NUMBER_TYPES = {"NUMBER", "FLOAT", "INTEGER", "BINARY_FLOAT", "BINARY_DOUBLE"}

METADATA_SQL = """
SELECT c.TABLE_NAME, c.COLUMN_NAME, c.DATA_TYPE, c.DATA_LENGTH, c.CHAR_LENGTH, c.CHAR_USED,
       c.DATA_PRECISION, c.DATA_SCALE, tc.COMMENTS, cc.COMMENTS
FROM USER_TAB_COLUMNS c
JOIN USER_TABLES t ON t.TABLE_NAME = c.TABLE_NAME
LEFT JOIN USER_TAB_COMMENTS tc ON tc.TABLE_NAME = c.TABLE_NAME
LEFT JOIN USER_COL_COMMENTS cc ON cc.TABLE_NAME = c.TABLE_NAME AND cc.COLUMN_NAME = c.COLUMN_NAME
WHERE SUBSTR(c.TABLE_NAME, 1, 4) = 'BRZ_'
ORDER BY c.TABLE_NAME, c.COLUMN_ID"""


class SourcesUnavailable(Exception):
    """The BRZ_ tables could not be read from Oracle and there is no earlier list to fall back on."""


def _short(exc: Exception) -> str:
    return (str(exc).splitlines() or [type(exc).__name__])[0][:200]


# ---------------------------------------------------------------- raw metadata (one dict per table)

def column_meta(name: str, data_type: str, length: int | None = None, precision: int | None = None,
                scale: int | None = None, comment: str | None = None, char_used: str | None = "B") -> dict:
    """One column as read from USER_TAB_COLUMNS (also used by the tests to describe fake tables)."""
    return {"name": name.upper(), "data_type": data_type.upper(), "char_length": length,
            "char_used": char_used, "precision": precision, "scale": scale, "comment": comment}


def table_meta(name: str, columns: list[dict], comment: str | None = None) -> dict:
    return {"table": name.upper(), "comment": comment, "columns": list(columns)}


class OracleMetadataProvider:
    """Reads the BRZ_ tables of the own schema from the Oracle data dictionary."""

    def __init__(self, env_file=None, tries: int = 2, retry_seconds: float = 2):
        if env_file is not None:
            from dotenv import load_dotenv
            load_dotenv(env_file)          # does not override variables already set
        self.tries = tries
        self.retry_seconds = retry_seconds

    def tables(self) -> list[dict]:
        from .log_store import oracle_connect   # shared login + retry (DPY-6005 on a slow AWS server)

        out: dict[str, dict] = {}
        with oracle_connect(self.tries, self.retry_seconds) as conn, conn.cursor() as cur:
            cur.execute(METADATA_SQL)
            for (table, column, dtype, _data_len, char_len, char_used, precision, scale,
                 table_comment, col_comment) in cur.fetchall():
                entry = out.setdefault(table, table_meta(table, [], table_comment))
                entry["columns"].append(column_meta(
                    column, dtype, length=int(char_len) if char_len else None,
                    precision=None if precision is None else int(precision),
                    scale=None if scale is None else int(scale), comment=col_comment, char_used=char_used))
        return list(out.values())


class MemoryMetadataProvider:
    """Fake data dictionary for the tests: a list of table_meta() dicts (change it any time)."""

    def __init__(self, tables: list[dict] | None = None):
        self.table_list = list(tables or [])
        self.down = False      # True = behave like an unreachable Oracle
        self.calls = 0

    def add(self, table: dict) -> None:
        self.table_list = [t for t in self.table_list if t["table"] != table["table"]] + [table]

    def drop(self, name: str) -> None:
        self.table_list = [t for t in self.table_list if t["table"] != name.upper()]

    def tables(self) -> list[dict]:
        self.calls += 1
        if self.down:
            raise ConnectionError("DPY-6005: cannot connect to database (fake)")
        return [dict(t, columns=list(t["columns"])) for t in self.table_list]


# ---------------------------------------------------------------- dbt descriptions (manifest.json)

class DbtDescriptions:
    """Bronze source descriptions from dbt's manifest.json, read again when the file changes."""

    def __init__(self, manifest_path: Path | None):
        self.path = Path(manifest_path) if manifest_path else None
        self._stamp = None
        self._data: dict[str, dict] = {}
        self._lock = threading.Lock()

    def get(self) -> dict[str, dict]:
        """{"BRZ_PRODUCTS": {"description": ..., "columns": {"sku_id": ...}, "order": 0}, ...}"""
        if self.path is None:
            return {}
        try:
            st = self.path.stat()
            stamp = (st.st_mtime_ns, st.st_size)
        except OSError:
            return {}
        with self._lock:
            if stamp != self._stamp:
                try:
                    manifest = json.loads(self.path.read_text(encoding="utf-8"))
                except (OSError, ValueError) as exc:   # e.g. dbt is writing it right now
                    log.warning("Could not read %s: %s", self.path, exc)
                    return self._data
                data = {}
                for src in manifest.get("sources", {}).values():
                    if src.get("source_name") != "bronze":
                        continue
                    table = (src.get("identifier") or src.get("name") or "").upper()
                    data[table] = {
                        "description": " ".join((src.get("description") or "").split()),
                        "columns": {c.lower(): " ".join(((info or {}).get("description") or "").split())
                                    for c, info in (src.get("columns") or {}).items()},
                        "order": len(data),
                    }
                self._data, self._stamp = data, stamp
            return self._data


# ---------------------------------------------------------------- metadata -> source definitions

def source_id(table: str) -> str:
    return table[len(PREFIX):].lower()


def display_name(sid: str) -> str:
    return sid.replace("_", " ").strip().capitalize()


def map_column(raw: dict, description: str = "") -> dict:
    """USER_TAB_COLUMNS row -> the column as the app shows and checks it."""
    dtype = raw["data_type"]
    base = re.sub(r"\(.*", "", dtype).strip()
    col = {"name": raw["name"].lower(), "type": "text", "required": True, "description": description}
    if base in TEXT_TYPES:
        if raw.get("char_length"):
            col["max_length"] = int(raw["char_length"])
            # VARCHAR2(n BYTE) (the default) counts bytes, VARCHAR2(n CHAR) / NVARCHAR2 count characters
            col["length_unit"] = "byte" if (raw.get("char_used") or "B") == "B" and not base.startswith("N") \
                else "char"
    elif base in NUMBER_TYPES:
        col["type"] = "number"
        if base == "NUMBER" and raw.get("precision") is not None:
            col["precision"] = int(raw["precision"])
        if base in ("NUMBER", "INTEGER") and raw.get("scale") is not None:
            col["scale"] = int(raw["scale"])
    elif base == "DATE" or base.startswith("TIMESTAMP"):
        col["type"] = "date"
    # CLOB and anything else: text without a length limit
    return col


def build_sources(raw_tables: list[dict], dbt: dict[str, dict] | None = None) -> list[dict]:
    """Raw BRZ_ table metadata -> source definitions. Tables known to dbt come first (in the dbt
    order), new tables after them alphabetically."""
    dbt = dbt or {}
    sources = []
    for raw in raw_tables:
        table = raw["table"].upper()
        if not table.startswith(PREFIX):
            continue
        sid = source_id(table)
        if not SAFE_ID.match(sid):
            log.warning("Table %s skipped: its name cannot be used as a file name", table)
            continue
        info = dbt.get(table) or {}
        col_desc = info.get("columns") or {}
        columns = [map_column(c, col_desc.get(c["name"].lower()) or (c.get("comment") or "").strip())
                   for c in raw["columns"] if c["name"].upper() not in LOADER_COLUMNS]
        if not columns:
            continue
        dbt_text = info.get("description") or ""
        if dbt_text == AUTO_DESCRIPTION:      # auto-registered: the Oracle comment says more
            dbt_text = ""
        description = (dbt_text or (raw.get("comment") or "").strip()
                       or f"Upload file for table {table}")
        sources.append({"id": sid, "name": display_name(sid), "description": description,
                        "format": DEFAULT_FORMAT, "table": table, "columns": columns,
                        "_order": (0, info["order"], "") if info else (1, 0, sid)})
    sources.sort(key=lambda s: s.pop("_order"))
    return sources


# ---------------------------------------------------------------- cached registry

class SourceRegistry:
    """The current list of sources, cached for `ttl` seconds. If Oracle cannot be reached the last
    good list is used; without one, SourcesUnavailable is raised (the API answers 503)."""

    RETRY_AFTER_FAILURE = 15.0    # seconds: do not make every request wait for a dead database

    def __init__(self, provider, manifest_path: Path | None = None, ttl: float = 60.0):
        self.provider = provider
        self.dbt = DbtDescriptions(manifest_path)
        self.ttl = ttl
        self._tables: list[dict] | None = None
        self._loaded_at = 0.0
        self._next_try = 0.0
        self._error = ""
        self._lock = threading.Lock()

    def tables(self, refresh: bool = False) -> list[dict]:
        """Raw metadata of every BRZ_ table (all columns, LOADED_AT included)."""
        with self._lock:
            now = time.monotonic()
            fresh = self._tables is not None and now - self._loaded_at < self.ttl
            # refresh=True skips the cache, but not the short pause after a failed attempt
            if (refresh or not fresh) and now >= self._next_try:
                try:
                    self._tables = self.provider.tables()
                    self._loaded_at = now
                    self._error = ""
                except Exception as exc:
                    self._error = _short(exc)
                    self._next_try = now + self.RETRY_AFTER_FAILURE
                    if self._tables is None:
                        log.error("Could not read the BRZ_ tables: %s", self._error)
                    else:
                        log.warning("Could not refresh the BRZ_ tables (using the last list): %s", self._error)
            if self._tables is None:
                raise SourcesUnavailable(
                    "Could not read the upload sources (BRZ_ tables) from the database"
                    f"{' (' + self._error + ')' if self._error else ''}. Please try again in a minute.")
            return self._tables

    def age(self) -> float:
        return time.monotonic() - self._loaded_at

    def sources(self, refresh: bool = False) -> list[dict]:
        return build_sources(self.tables(refresh), self.dbt.get())

    def get(self, sid: str, refresh: bool = False) -> dict | None:
        found = next((s for s in self.sources(refresh) if s["id"] == sid), None)
        if found is None and not refresh and self.age() > 5:
            # maybe the table was created a moment ago: look once more
            found = next((s for s in self.sources(refresh=True) if s["id"] == sid), None)
        return found


def public_source(source: dict) -> dict:
    """The source as GET /api/sources returns it."""
    return {k: source[k] for k in ("id", "name", "description", "format", "table", "columns")}


def make_registry(settings, env_file=None) -> SourceRegistry:
    """The app's registry: Oracle data dictionary + the dbt manifest for descriptions."""
    return SourceRegistry(OracleMetadataProvider(env_file=env_file),
                          manifest_path=Path(settings.dbt_target_dir) / "manifest.json")
