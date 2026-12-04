"""Business rules as dbt test files: /api/rules.

One rule = one file in dbt_project\\tests\\business_rules\\ named <RULE_ID>_<slug>_<layer>.sql:

    -- rule_id: R013
    -- layer: silver
    -- table: slv_sales_orders
    -- column: discount_pct
    -- description: Discount must not be more than 50%
    -- severity: error
    -- rule_type: between
    -- created_by: vishnu
    -- params: {"min": 0, "max": 50}          (only rules made on the Rules page have this line)
    {{ config(severity='error', tags=['business_rule']) }}
    -- Returns the BAD rows. 0 rows = PASS.
    select * from {{ ref('slv_sales_orders') }} where discount_pct < 0 or discount_pct > 50

Everybody who is logged in may read the rules; only admins can preview, add, change or delete.
The SQL is always built here from a template: table and column names must be in the dbt metadata
(the data catalog; new BRZ_ tables are registered as dbt sources by auto_sources.py and offered at
once), values become escaped SQL literals, and a custom condition may only use the
table's columns, literals, operators and a short list of harmless SQL words.
The preview runs the generated SELECT read-only against Oracle; nothing else is ever executed.
"""

from __future__ import annotations

import json
import logging
import os
import re
import threading
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel

from .auth import DB_DOWN, User, current_user, short_error

log = logging.getLogger("upload_app.rules")

NOT_ADMIN = "Only administrators can change the rules"
SYSTEM_USER = "system"
PREVIEW_ROWS = 10
PREVIEW_TIMEOUT_MS = 20_000
MAX_CONDITION = 500
MAX_DESCRIPTION = 200
MAX_VALUES = 100
MAX_VALUE_LENGTH = 200

LAYERS = [("bronze", "Bronze"), ("silver", "Silver"), ("gold", "Gold")]
CATALOG_LAYER = {"bronze": "bronze", "silver_clean": "silver", "gold": "gold"}   # catalog id -> rule layer
SEVERITIES = [
    {"id": "error", "label": "Error", "help": "Must pass: a bad row fails the dbt test run."},
    {"id": "warn", "label": "Warning", "help": "Bad rows are reported, the run still succeeds."},
]
RULE_TYPES = [
    {"id": "not_null", "label": "Not empty", "needs_column": True,
     "help": "The column must have a value in every row."},
    {"id": "unique", "label": "Unique", "needs_column": True,
     "help": "No value of the column may occur more than once."},
    {"id": "between", "label": "Between (min / max)", "needs_column": True,
     "help": "The value must lie between a minimum and a maximum (one of the two is enough). "
             "Empty values are not flagged."},
    {"id": "accepted_values", "label": "Allowed values", "needs_column": True,
     "help": "The value must be one of a fixed list. Empty values are not flagged."},
    {"id": "relationships", "label": "Must exist in another table", "needs_column": True,
     "help": "Every value must also exist in a column of another table (e.g. a product id)."},
    {"id": "custom", "label": "Custom condition", "needs_column": False,
     "help": "A condition that must be TRUE for a good row, e.g. ship_date >= order_date."},
]
TYPE_IDS = {t["id"] for t in RULE_TYPES}

RULE_ID = re.compile(r"^R\d{3}$")
FILE_STEM = re.compile(r"^(R\d{3})_[A-Za-z0-9_]{1,120}$")
IDENT = re.compile(r"^[a-z][a-z0-9_$#]{0,127}$")
SAFE_TABLE = re.compile(r"^[A-Z][A-Z0-9_$#]{0,127}$")
HEADER = re.compile(r"^--\s*([a-z_]+)\s*:\s?(.*)$")
CONFIG = re.compile(r"\{\{-?\s*config\((.*?)\)\s*-?\}\}", re.S)
ENABLED_ARG = re.compile(r"\benabled\s*=\s*(true|false)\s*,?\s*", re.I)
SEVERITY_ARG = re.compile(r"""\bseverity\s*=\s*['"](\w+)['"]""", re.I)
NUMBER = re.compile(r"^-?\d{1,30}(\.\d{1,15})?$")
ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}$")

NUMBER_TYPES = ("NUMBER", "FLOAT", "INTEGER", "DECIMAL", "BINARY_FLOAT", "BINARY_DOUBLE")
TEXT_TYPES = ("VARCHAR2", "NVARCHAR2", "CHAR", "NCHAR", "VARCHAR")

# words a custom condition may use besides the table's own column names
CONDITION_WORDS = frozenset("""
    and or not is null in between like escape case when then else end
    upper lower initcap trim ltrim rtrim length substr instr replace lpad rpad
    nvl nvl2 coalesce nullif decode abs round trunc mod floor ceil sign power greatest least
    to_char to_date to_number sysdate current_date add_months months_between last_day
    extract year month day from date regexp_like
""".split())
FORBIDDEN_WORDS = frozenset("""
    select insert update delete merge drop alter create truncate grant revoke execute exec
    begin declare call commit rollback union into
""".split())
TOKEN = re.compile(r"""
      (?P<space>\s+)
    | (?P<string>'(?:[^']|'')*')
    | (?P<number>\d+(?:\.\d+)?)
    | (?P<word>[A-Za-z_][A-Za-z0-9_$\#]*)
    | (?P<op><=|>=|<>|!=|\|\||[=<>+\-*/(),])
""", re.X)


class RuleProblem(ValueError):
    """The rule is not valid; the message is shown to the admin (HTTP 400)."""


# ---------------------------------------------------------------- metadata (from the data catalog)

def _kind(col_type: str | None) -> str:
    """number / text / date / other - decides how a value is written into the SQL."""
    t = (col_type or "").upper()
    if t.startswith(NUMBER_TYPES):
        return "number"
    if t.startswith(("DATE", "TIMESTAMP")):
        return "date"
    if t.startswith(TEXT_TYPES):
        return "text"
    return "other"


def known_tables(catalog, auto_sources=None) -> dict[str, dict]:
    """ORACLE TABLE NAME -> {name, model, layer, columns: {name: {name, type, kind}}}.

    Only tables dbt knows (bronze sources, clean silver models, gold models) whose names are
    plain identifiers - nothing else can ever get into a rule's SQL.

    With `auto_sources` (backend.auto_sources.AutoSources) the bronze tables follow the source yml
    files, which may be newer than dbt's manifest: a new BRZ_ table that was just registered in
    _auto_sources.yml is offered at once (columns and types from Oracle), and a table whose source
    is gone from the yml files is not offered any more.
    """
    declared = auto_sources.declared() if auto_sources is not None else None
    bronze = (declared[0] | declared[1]) if declared is not None else None
    out: dict[str, dict] = {}
    for name, entry in catalog.index().tables.items():
        layer = CATALOG_LAYER.get(entry["layer"])
        model = str(entry.get("model") or "")
        if layer is None or not SAFE_TABLE.match(name) or not IDENT.match(model):
            continue
        if layer == "bronze" and bronze is not None and model not in bronze:
            continue          # still in the manifest, but dbt will not know it on its next run
        columns = {c["name"]: {"name": c["name"], "type": c.get("type"), "kind": _kind(c.get("type"))}
                   for c in entry["columns"] if IDENT.match(c["name"])}
        out[name] = {"name": name, "model": model, "layer": layer, "columns": columns}
    if declared is not None and declared[1]:
        # Oracle describes these tables best: dbt has no column types for them before the next
        # `dbt docs generate` (and does not know them at all before its next run)
        out.update(_auto_registered(auto_sources.registry, declared[1]))
    return out


def _auto_registered(registry, names: set[str]) -> dict[str, dict]:
    """The tables of _auto_sources.yml as rule tables, described by the Oracle data dictionary."""
    from .catalog import _clean_type

    try:
        raw_tables = registry.tables()
    except Exception as exc:      # Oracle unreachable: only the tables dbt already knows
        log.warning("New BRZ_ tables not available for the rules: %s", short_error(exc))
        return {}
    out: dict[str, dict] = {}
    for raw in raw_tables:
        name = str(raw.get("table") or "").upper()
        model = name.lower()
        if model not in names or not SAFE_TABLE.match(name) or not IDENT.match(model):
            continue
        columns = {}
        for col in raw["columns"]:
            col_name, col_type = col["name"].lower(), _clean_type(col.get("data_type"))
            if IDENT.match(col_name):
                columns[col_name] = {"name": col_name, "type": col_type, "kind": _kind(col_type)}
        out[name] = {"name": name, "model": model, "layer": "bronze", "columns": columns}
    return out


def _dbt_relation(table: dict) -> str:
    if table["layer"] == "bronze":
        return "{{ source('bronze', '%s') }}" % table["model"]
    return "{{ ref('%s') }}" % table["model"]


def _oracle_relation(table: dict) -> str:
    return '"%s"' % table["name"]


# ---------------------------------------------------------------- building the SQL

def _one_line(text, limit: int, what: str, required: bool = True) -> str:
    text = " ".join(str(text or "").split())
    if required and not text:
        raise RuleProblem(f"Enter {what}.")
    if len(text) > limit:
        raise RuleProblem(f"{what.capitalize()} can be at most {limit} characters.")
    if "{" in text or "}" in text:
        raise RuleProblem(f"{what.capitalize()} must not contain curly brackets.")
    return text


def _literal(value, kind: str, what: str) -> str:
    """A checked SQL literal for a column of this kind (never the raw text)."""
    if isinstance(value, bool) or value is None or isinstance(value, (list, dict)):
        raise RuleProblem(f"{what}: enter a value.")
    text = str(value).strip()
    if text == "":
        raise RuleProblem(f"{what}: enter a value.")
    if kind == "number":
        if not NUMBER.match(text):
            raise RuleProblem(f"{what}: '{text[:40]}' is not a number.")
        return text
    if kind == "date":
        if not ISO_DATE.match(text):
            raise RuleProblem(f"{what}: write the date as YYYY-MM-DD.")
        from datetime import date
        try:
            date.fromisoformat(text)
        except ValueError:
            raise RuleProblem(f"{what}: '{text}' is not a real date.")
        return f"date '{text}'"
    if len(text) > MAX_VALUE_LENGTH:
        raise RuleProblem(f"{what}: at most {MAX_VALUE_LENGTH} characters.")
    if "{" in text or "}" in text or any(ord(ch) < 32 for ch in text):
        raise RuleProblem(f"{what}: curly brackets and control characters are not allowed.")
    return "'" + text.replace("'", "''") + "'"


def check_condition(condition, columns: dict) -> str:
    """The custom condition as one clean line, or RuleProblem. Only columns of the table,
    literals, operators and the words in CONDITION_WORDS are accepted."""
    text = " ".join(str(condition or "").split())
    if not text:
        raise RuleProblem("Enter the condition, e.g. ship_date >= order_date.")
    if len(text) > MAX_CONDITION:
        raise RuleProblem(f"The condition can be at most {MAX_CONDITION} characters.")
    if ";" in text:
        raise RuleProblem("The condition must not contain a semicolon (;).")
    if "--" in text or "/*" in text or "*/" in text:
        raise RuleProblem("The condition must not contain SQL comments (-- or /* */).")
    if "{" in text or "}" in text:
        raise RuleProblem("The condition must not contain curly brackets.")
    depth, pos = 0, 0
    while pos < len(text):
        m = TOKEN.match(text, pos)
        if m is None:
            raise RuleProblem(f"The condition has a character that is not allowed: {text[pos]!r}")
        pos = m.end()
        if m.lastgroup == "word":
            word = m.group().lower()
            if word in FORBIDDEN_WORDS:
                raise RuleProblem(f"The word '{word}' is not allowed in a condition.")
            if word not in columns and word not in CONDITION_WORDS:
                raise RuleProblem(f"'{m.group()}' is not a column of this table "
                                  "(or not a word a condition may use).")
        elif m.group() == "(":
            depth += 1
        elif m.group() == ")":
            depth -= 1
            if depth < 0:
                raise RuleProblem("The brackets ( ) of the condition do not match.")
    if depth != 0:
        raise RuleProblem("The brackets ( ) of the condition do not match.")
    return text


class RuleSpec:
    """A validated rule: every name comes from the metadata, every value is a checked literal."""

    def __init__(self, tables: dict[str, dict], table, column, rule_type, params, layer=None):
        self.table = tables.get(str(table or "").strip().upper())
        if self.table is None:
            raise RuleProblem(f"Unknown table '{str(table or '')[:60]}'. Choose one from the list.")
        if layer and str(layer).lower() != self.table["layer"]:
            raise RuleProblem(f"{self.table['name']} is not a {layer} table.")
        self.rule_type = str(rule_type or "").strip().lower()
        if self.rule_type not in TYPE_IDS:
            raise RuleProblem(f"Unknown rule type '{str(rule_type or '')[:40]}'.")
        params = params if isinstance(params, dict) else {}
        col_name = str(column or "").strip().lower()
        self.column = self.table["columns"].get(col_name) if col_name else None
        if col_name and self.column is None:
            raise RuleProblem(f"{self.table['name']} has no column '{col_name[:60]}'.")
        if self.column is None and self.rule_type != "custom":
            raise RuleProblem("Choose the column the rule checks.")
        self.other: dict | None = None
        self.params: dict = {}
        self._where = getattr(self, "_" + self.rule_type)(params, tables)

    # each returns a function relation -> the full SELECT of the bad rows

    def _not_null(self, params, tables):
        col = self.column["name"]
        return lambda rel, other: f"select *\nfrom {rel}\nwhere {col} is null"

    def _unique(self, params, tables):
        col = self.column["name"]
        return lambda rel, other: (
            f"select *\nfrom {rel}\nwhere {col} in (\n"
            f"    select {col}\n    from {rel}\n    where {col} is not null\n"
            f"    group by {col}\n    having count(*) > 1\n)")

    def _between(self, params, tables):
        col, kind = self.column["name"], self.column["kind"]
        if kind not in ("number", "date"):
            raise RuleProblem("A min / max rule needs a number or date column.")
        parts = []
        for key, op, label in (("min", "<", "Minimum"), ("max", ">", "Maximum")):
            raw = params.get(key)
            if raw is None or str(raw).strip() == "":
                continue
            parts.append(f"{col} {op} {_literal(raw, kind, label)}")
            self.params[key] = raw if isinstance(raw, (int, float)) and not isinstance(raw, bool) \
                else str(raw).strip()
        if not parts:
            raise RuleProblem("Enter a minimum, a maximum or both.")
        if len(parts) == 2 and kind == "number" and float(self.params["min"]) > float(self.params["max"]):
            raise RuleProblem("The minimum must not be greater than the maximum.")
        if len(parts) == 2 and kind == "date" and self.params["min"] > self.params["max"]:
            raise RuleProblem("The minimum must not be after the maximum.")
        where = " or ".join(parts)
        return lambda rel, other: f"select *\nfrom {rel}\nwhere {where}"

    def _accepted_values(self, params, tables):
        col, kind = self.column["name"], self.column["kind"]
        values = params.get("values")
        if not isinstance(values, list) or not values:
            raise RuleProblem("Enter at least one allowed value.")
        if len(values) > MAX_VALUES:
            raise RuleProblem(f"At most {MAX_VALUES} allowed values.")
        kind = kind if kind in ("number", "date") else "text"
        literals, kept = [], []
        for value in values:
            lit = _literal(value, kind, "Allowed value")
            if lit not in literals:
                literals.append(lit)
                kept.append(value if kind == "number" and isinstance(value, (int, float))
                            else str(value).strip())
        self.params["values"] = kept
        in_list = ", ".join(literals)
        return lambda rel, other: f"select *\nfrom {rel}\nwhere {col} not in ({in_list})"

    def _relationships(self, params, tables):
        col = self.column["name"]
        self.other = tables.get(str(params.get("to_table") or "").strip().upper())
        if self.other is None:
            raise RuleProblem("Choose the other table from the list.")
        to_col = self.other["columns"].get(str(params.get("to_column") or "").strip().lower())
        if to_col is None:
            raise RuleProblem(f"Choose a column of {self.other['name']}.")
        self.params = {"to_table": self.other["name"], "to_column": to_col["name"]}
        return lambda rel, other: (
            f"select t.*\nfrom {rel} t\nwhere t.{col} is not null\n"
            f"  and not exists (\n    select 1\n    from {other} p\n"
            f"    where p.{to_col['name']} = t.{col}\n)")

    def _custom(self, params, tables):
        condition = check_condition(params.get("condition"), self.table["columns"])
        self.params = {"condition": condition}
        return lambda rel, other: f"select *\nfrom {rel}\nwhere not ({condition})"

    def dbt_sql(self) -> str:
        """The SELECT as saved in the test file (with ref / source)."""
        return self._where(_dbt_relation(self.table), _dbt_relation(self.other) if self.other else None)

    def oracle_sql(self) -> str:
        """The same SELECT with the real table names, for the preview."""
        return self._where(_oracle_relation(self.table),
                           _oracle_relation(self.other) if self.other else None)


# ---------------------------------------------------------------- the rule files

def _slug(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40].strip("_")
    return slug or "rule"


def _config_line(severity: str, enabled: bool) -> str:
    off = "" if enabled else "enabled=false, "
    return "{{ config(%sseverity='%s', tags=['business_rule']) }}" % (off, severity)


def render_file(*, rule_id, spec: RuleSpec, description, severity, created_by, enabled=True) -> str:
    header = [
        f"-- rule_id: {rule_id}",
        f"-- layer: {spec.table['layer']}",
        f"-- table: {spec.table['model']}",
        f"-- column: {spec.column['name'] if spec.column else ''}".rstrip(),
        f"-- description: {description}",
        f"-- severity: {severity}",
        f"-- rule_type: {spec.rule_type}",
        f"-- created_by: {created_by}",
        f"-- params: {json.dumps(spec.params, ensure_ascii=True)}",
    ]
    sql = spec.dbt_sql()
    # last line of defence: the only Jinja in the file is our own config() and ref()/source()
    if any("{{" in line or "{%" in line or "{#" in line or "}}" in line for line in header) \
            or "{%" in sql or "{#" in sql or sql.count("{{") != sql.count("{{ ref(") + sql.count("{{ source("):
        raise RuleProblem("The rule contains text that is not allowed ({{ or {%).")
    return "\n".join(header + [_config_line(severity, enabled),
                               "-- Returns the BAD rows. 0 rows = PASS.", sql]) + "\n"


def parse_file(name: str, text: str) -> dict:
    """A rule file as a dict. Tolerant: files written by hand may miss header lines."""
    lines = text.replace("\r\n", "\n").split("\n")
    head: dict[str, str] = {}
    i = 0
    while i < len(lines):
        m = HEADER.match(lines[i].strip())
        if not m:
            if lines[i].strip() == "":
                i += 1
                continue
            break
        head.setdefault(m.group(1), m.group(2).strip())
        i += 1
    body = "\n".join(lines[i:])
    config = CONFIG.search(body)
    args = config.group(1) if config else ""
    if config:
        body = body[:config.start()] + body[config.end():]
    sql_lines = body.strip().split("\n")
    while sql_lines and (sql_lines[0].strip() == "" or sql_lines[0].lstrip().startswith("--")):
        sql_lines.pop(0)

    params = None
    if "params" in head:
        try:
            loaded = json.loads(head["params"])
            params = loaded if isinstance(loaded, dict) else None
        except ValueError:
            params = None
    stem = FILE_STEM.match(name)
    enabled_arg = ENABLED_ARG.search(args)
    sev = SEVERITY_ARG.search(args)
    severity = (head.get("severity") or (sev.group(1) if sev else "") or "error").lower()
    layer = (head.get("layer") or "").lower()
    if layer not in CATALOG_LAYER.values():
        tail = name.rsplit("_", 1)[-1].lower()
        layer = tail if tail in CATALOG_LAYER.values() else ""
    rule_type = (head.get("rule_type") or "custom").lower()
    created_by = head.get("created_by") or SYSTEM_USER
    return {
        "rule_id": head.get("rule_id") or (stem.group(1) if stem else ""),
        "name": name,
        "layer": layer,
        "table": (head.get("table") or "").strip(),
        "column": (head.get("column") or "").strip().lower() or None,
        "description": head.get("description") or "",
        "severity": "warn" if severity.startswith("warn") else "error",
        "rule_type": rule_type if rule_type in TYPE_IDS else "custom",
        "enabled": not (enabled_arg and enabled_arg.group(1).lower() == "false"),
        "created_by": created_by,
        "params": params,
        "sql": "\n".join(sql_lines).strip(),
        "file": text.replace("\r\n", "\n"),
        "editable": params is not None and created_by.lower() != SYSTEM_USER,
        "deletable": created_by.lower() != SYSTEM_USER,
    }


def set_enabled(text: str, enabled: bool) -> str:
    """The file text with enabled=false added to (or removed from) its config() line."""
    config = CONFIG.search(text)
    if config is None:
        if enabled:
            return text
        lines = text.split("\n")
        at = next((i for i, line in enumerate(lines) if line.strip() and not line.lstrip().startswith("--")),
                  len(lines))
        return "\n".join(lines[:at] + ["{{ config(enabled=false) }}"] + lines[at:])
    args = ENABLED_ARG.sub("", config.group(1)).strip().rstrip(",").strip()
    if not enabled:
        args = "enabled=false" + (", " + args if args else "")
    if not args:   # config() with nothing left: drop the line
        return text[:config.start()] + text[config.end():].lstrip("\n")
    return text[:config.start()] + "{{ config(" + args + ") }}" + text[config.end():]


_write_lock = threading.Lock()


class RuleFiles:
    """The .sql files of the rules directory. Names are only ever taken from a directory listing
    or built from a checked rule id + slug, so nothing can be read or written outside it."""

    def __init__(self, directory: Path):
        self.dir = Path(directory)
        self.lock = _write_lock          # one change at a time (two admins, same rule id)

    def names(self) -> list[str]:
        try:
            return sorted(p.stem for p in self.dir.iterdir()
                          if p.is_file() and p.suffix.lower() == ".sql" and FILE_STEM.match(p.stem))
        except OSError:
            return []

    def path(self, name: str) -> Path:
        """Path of an existing rule; 404 for anything that is not one of the listed files."""
        if not FILE_STEM.match(name or "") or name not in self.names():
            raise HTTPException(404, f"Rule '{str(name)[:80]}' not found")
        return self.dir / f"{name}.sql"

    def read(self, name: str) -> str:
        return self.path(name).read_text(encoding="utf-8")

    def write(self, name: str, text: str) -> None:
        if not FILE_STEM.match(name):
            raise RuleProblem("Invalid rule name.")
        self.dir.mkdir(parents=True, exist_ok=True)
        target = self.dir / f"{name}.sql"
        if target.resolve().parent != self.dir.resolve():
            raise RuleProblem("Invalid rule name.")
        tmp = self.dir / f"{name}.sql.tmp"          # not *.sql, so dbt never sees a half-written file
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.replace(tmp, target)

    def all(self) -> list[dict]:
        rules = []
        for name in self.names():
            try:
                rules.append(parse_file(name, (self.dir / f"{name}.sql").read_text(encoding="utf-8")))
            except (OSError, UnicodeDecodeError) as exc:
                log.warning("Could not read rule file %s: %s", name, exc)
        return rules

    def next_rule_id(self) -> str:
        numbers = [int(n[1:4]) for n in self.names()]
        return f"R{(max(numbers) + 1 if numbers else 1):03d}"


# ---------------------------------------------------------------- preview (read-only SQL)

class NoRuleRunner:
    """Used when the app runs without a database (UPLOAD_LOG_STORE=memory)."""

    def run(self, select_sql: str, table: str) -> dict:
        raise RuntimeError("no database in this mode")


class OracleRuleRunner:
    """Runs the generated SELECT in a read-only transaction and returns counts + a small sample."""

    def __init__(self, env_file=None):
        from .log_store import OracleLogStore   # reuse its .env loading + connect/retry logic

        self._db = OracleLogStore(env_file=env_file)
        self._db.CONNECT_TRIES = 2

    def run(self, select_sql: str, table: str) -> dict:
        if not SAFE_TABLE.match(table) or not select_sql.lstrip().lower().startswith("select"):
            raise RuleProblem("Only a SELECT on a known table can be previewed.")
        with self._db._connect() as conn:
            conn.call_timeout = PREVIEW_TIMEOUT_MS
            with conn.cursor() as cur:
                try:
                    cur.execute("set transaction read only")
                    cur.execute(f"select count(*) from (\n{select_sql}\n)")
                    bad = int(cur.fetchone()[0])
                    cur.execute(f"select * from (\n{select_sql}\n) fetch first {PREVIEW_ROWS} rows only")
                    columns = [d[0].lower() for d in cur.description]
                    sample = [dict(zip(columns, (_cell(v) for v in row))) for row in cur.fetchall()]
                    cur.execute(f'select count(*) from "{table}"')
                    total = int(cur.fetchone()[0])
                except Exception as exc:
                    raise RuleQueryError(short_error(exc)) from exc
                finally:
                    try:
                        conn.rollback()
                    except Exception:
                        pass
        return {"bad_rows": bad, "total_rows": total, "columns": columns, "sample": sample}


class RuleQueryError(Exception):
    """Oracle refused the generated SELECT (e.g. a condition comparing a date with text)."""


def _cell(value):
    if value is None or isinstance(value, (int, float, str, bool)):
        return value
    if hasattr(value, "isoformat"):
        if not hasattr(value, "hour"):
            return value.isoformat()
        if (value.hour, value.minute, value.second, value.microsecond) == (0, 0, 0, 0):
            return value.date().isoformat()          # an Oracle DATE without a time
        return value.isoformat(sep=" ", timespec="seconds")
    try:
        from decimal import Decimal
        if isinstance(value, Decimal):
            return int(value) if value == value.to_integral_value() else float(value)
    except Exception:
        pass
    return str(value)[:500]


def make_rule_runner(settings, env_file=None):
    return NoRuleRunner() if settings.log_store == "memory" else OracleRuleRunner(env_file=env_file)


# ---------------------------------------------------------------- API

router = APIRouter(prefix="/rules", tags=["rules"])


def require_rules_admin(user: User = Depends(current_user)) -> User:
    if user.role != "admin":
        raise HTTPException(403, NOT_ADMIN)
    return user


class RuleIn(BaseModel):
    rule_id: str | None = None
    layer: str | None = None
    table: str = ""
    column: str | None = None
    rule_type: str = ""
    params: dict = {}
    description: str = ""
    severity: str = "error"


class RuleToggle(BaseModel):
    enabled: bool


def _files(request: Request) -> RuleFiles:
    return RuleFiles(request.app.state.settings.rules_dir)


def _tables(request: Request) -> dict[str, dict]:
    return known_tables(request.app.state.catalog, getattr(request.app.state, "auto_sources", None))


def _spec(request: Request, body: RuleIn) -> RuleSpec:
    try:
        return RuleSpec(_tables(request), body.table, body.column, body.rule_type, body.params, body.layer)
    except RuleProblem as exc:
        raise HTTPException(400, str(exc))


def _text_fields(body: RuleIn) -> tuple[str, str]:
    try:
        description = _one_line(body.description, MAX_DESCRIPTION, "a description")
    except RuleProblem as exc:
        raise HTTPException(400, str(exc))
    severity = (body.severity or "").strip().lower()
    if severity not in ("error", "warn"):
        raise HTTPException(400, "Severity must be 'error' or 'warn'.")
    return description, severity


def _last_results(request: Request) -> dict[str, dict]:
    """Rule file name -> last dbt test result (unique_id test.<project>.<name>)."""
    out: dict[str, dict] = {}
    try:
        by_uid = request.app.state.catalog.test_results().by_uid
    except Exception as exc:
        log.warning("Test results not available: %s", short_error(exc))
        return out
    for uid, res in by_uid.items():
        parts = uid.split(".")
        if len(parts) >= 3:
            out[parts[2]] = res
    return out


def _public(rule: dict, results: dict[str, dict], tables: dict[str, dict] | None) -> dict:
    out = dict(rule)
    model = rule["table"].lower()
    oracle = next((t["name"] for t in (tables or {}).values() if t["model"] == model), None)
    out["table"] = oracle or rule["table"].upper()
    res = results.get(rule["name"])
    status = (res or {}).get("status", "not_run")
    out["last_result"] = {"status": status if status in ("pass", "warn", "fail", "error") else "not_run",
                          "failures": (res or {}).get("failures"),
                          "message": (res or {}).get("message")}
    return out


def _safe_tables(request: Request) -> dict[str, dict] | None:
    try:
        return _tables(request)
    except HTTPException:      # catalog not built yet: the rules are still listed
        return None


def _one(request: Request, name: str) -> dict:
    files = _files(request)
    rule = parse_file(name, files.read(name))
    return _public(rule, _last_results(request), _safe_tables(request))


@router.get("")
def list_rules(request: Request, user: User = Depends(current_user)):
    results, tables = _last_results(request), _safe_tables(request)
    rules = [_public(r, results, tables) for r in _files(request).all()]
    return sorted(rules, key=lambda r: (r["rule_id"], r["name"]))


@router.get("/options")
def options(request: Request, user: User = Depends(current_user)):
    # a BRZ_ table created a moment ago is registered as a dbt source here (at most once a minute)
    auto_sources = getattr(request.app.state, "auto_sources", None)
    if auto_sources is not None:
        auto_sources.sync()
    tables = _tables(request)
    layers = []
    for layer_id, label in LAYERS:
        items = sorted((t for t in tables.values() if t["layer"] == layer_id), key=lambda t: t["name"])
        layers.append({"id": layer_id, "name": label,
                       "tables": [{"name": t["name"], "model": t["model"],
                                   "columns": list(t["columns"].values())} for t in items]})
    return {"layers": layers, "rule_types": RULE_TYPES, "severities": SEVERITIES,
            "next_rule_id": _files(request).next_rule_id()}


@router.post("/preview")
def preview(body: RuleIn, request: Request, admin: User = Depends(require_rules_admin)):
    spec = _spec(request, body)
    try:
        result = request.app.state.rule_runner.run(spec.oracle_sql(), spec.table["name"])
    except RuleProblem as exc:
        raise HTTPException(400, str(exc))
    except RuleQueryError as exc:
        raise HTTPException(400, f"The rule could not run: {exc}")
    except Exception as exc:
        log.error("Rule preview failed: %s", short_error(exc))
        raise HTTPException(503, DB_DOWN.format(short_error(exc)))
    return {"sql": spec.dbt_sql(), "bad_rows": result["bad_rows"], "total_rows": result["total_rows"],
            "columns": result.get("columns", []), "sample": result.get("sample", [])[:PREVIEW_ROWS]}


@router.post("", status_code=201)
def create_rule(body: RuleIn, request: Request, admin: User = Depends(require_rules_admin)):
    files = _files(request)
    spec = _spec(request, body)
    description, severity = _text_fields(body)
    with files.lock:
        rule_id = (body.rule_id or "").strip().upper() or files.next_rule_id()
        if not RULE_ID.match(rule_id):
            raise HTTPException(400, "The rule id must look like R013 (R + 3 digits).")
        if any(n.startswith(rule_id + "_") for n in files.names()):
            raise HTTPException(409, f"Rule {rule_id} already exists")
        name = f"{rule_id}_{_slug(description)}_{spec.table['layer']}"
        try:
            files.write(name, render_file(rule_id=rule_id, spec=spec, description=description,
                                          severity=severity, created_by=_created_by(admin)))
        except RuleProblem as exc:
            raise HTTPException(400, str(exc))
    log.info("%s added rule %s (%s)", admin.username, name, spec.rule_type)
    return _one(request, name)


def _created_by(user: User) -> str:
    name = re.sub(r"[^A-Za-z0-9._-]", "", user.username)[:50]
    return name if name and name.lower() != SYSTEM_USER else "admin"


@router.put("/{name}")
def change_rule(name: str, body: RuleIn, request: Request, admin: User = Depends(require_rules_admin)):
    files = _files(request)
    with files.lock:
        current = parse_file(name, files.read(name))
        if not current["editable"]:
            raise HTTPException(400, "This rule was not made on the Rules page and cannot be edited here.")
        spec = _spec(request, body)
        if spec.table["layer"] != current["layer"]:
            raise HTTPException(400, f"A rule cannot move to another layer. Add a new rule for "
                                     f"{spec.table['name']} instead.")
        description, severity = _text_fields(body)
        try:
            files.write(name, render_file(rule_id=current["rule_id"], spec=spec, description=description,
                                          severity=severity, created_by=current["created_by"],
                                          enabled=current["enabled"]))
        except RuleProblem as exc:
            raise HTTPException(400, str(exc))
    log.info("%s changed rule %s", admin.username, name)
    return _one(request, name)


@router.patch("/{name}")
def toggle_rule(name: str, body: RuleToggle, request: Request, admin: User = Depends(require_rules_admin)):
    files = _files(request)
    with files.lock:
        text = files.read(name)
        try:
            files.write(name, set_enabled(text, body.enabled))
        except RuleProblem as exc:
            raise HTTPException(400, str(exc))
    log.info("%s %s rule %s", admin.username, "enabled" if body.enabled else "disabled", name)
    return _one(request, name)


@router.delete("/{name}", status_code=204)
def delete_rule(name: str, request: Request, admin: User = Depends(require_rules_admin)):
    files = _files(request)
    with files.lock:
        path = files.path(name)
        if not parse_file(name, path.read_text(encoding="utf-8"))["deletable"]:
            raise HTTPException(400, "System rules cannot be deleted. Switch the rule off instead.")
        path.unlink()
    log.info("%s deleted rule %s", admin.username, name)
    return Response(status_code=204)
