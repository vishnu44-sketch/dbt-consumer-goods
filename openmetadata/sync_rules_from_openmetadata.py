"""Turn test cases added in the OpenMetadata UI into dbt business rules.

A rule added in OpenMetadata (table -> Data Observability -> Add Test Case) becomes one file in
dbt_project\\tests\\business_rules\\ (same format as the Rules page of the upload app writes).
Then the original test case is deleted in OpenMetadata: after the next push the dbt rule shows
up there instead, with dbt's results.

    python sync_rules_from_openmetadata.py

Supported test types of service oracle_consumer_goods:
    Column Values To Be Not Null     -> not_null
    Column Values To Be Unique       -> unique
    Column Values To Be Between      -> between           (Min / Max)
    Column Values To Be In Set       -> accepted_values   (Allowed Values)
    Custom SQL Query                 -> custom            (one SELECT that returns the BAD rows;
                                                           Strategy ROWS, Threshold 0)
the other built-in test types of the tool (see OM_RULES below; each becomes one SELECT with the same
meaning as OpenMetadata's own check):
    Table Row Count To Equal / To Be Between, Table Row Inserted Count To be Between,
    Table Column Count To Equal / To Be Between, Table Column Name To Exist,
    Table Column Names To Match Set                        (the column checks read Oracle's ALL_TAB_COLUMNS),
    Column Value Max. / Min. / Mean / Median / Std Dev To Be Between, Column Values Sum To Be Between,
    Column Value Lengths To Be Between, Column Values Missing Count,
    Column Values To Be Not In Set, Column Values To Match Regex Pattern, Column Values To Not Match Regex
    (not supported, with the reason in one line: see NOT_SUPPORTED below)
and the project's own test definitions of the Test Library (names cg..., see CG_RULES below:
not blank, positive, e-mail, pattern, Y/N flag, row count, exists in table, price <= MRP, ...)
and the Bronze / Silver / Gold rules of the Test Library (names layer..., see LAYER_RULES below).
A NEW test definition made in the tool (Test Library -> Add Test Definition) works too, with no code:
its field "SQL Query" holds one SELECT that returns the BAD rows, with the placeholders
{{ table_name }}, {{ column_name }} and {{ parameter name }}. They are filled in from the test case and
the result is checked like a Custom SQL Query (see library_sql below).
Everything else stays in OpenMetadata untouched and is reported in one line.
Table / column parameters must be plain names of this dbt project's tables, numbers must be
numbers; anything else is refused with one line (no rule file). On SILVER / GOLD tables with an
is_deleted column only the current rows (is_deleted = 'N') are checked.

SWITCHING a rule OFF (the rule file stays, dbt does not run it: {{ config(enabled=false ...) }}):
    * ONE rule: the switch of its own row in the Test Library (the row named like the rule: R00N_... for a
      rule on one column, R00N_..._table for a rule on the whole table).
      The dbt push makes that row with Test Platform "dbt" only, and the tool greys out the switch of such
      a row. So after every push the row also gets the platform "OpenMetadata" (unlock_switch below);
    * all rules of one type: that test definition is switched off in the Test Library (enabled = false);
    * or the description of its test case starts with the word DISABLE.
A switched-off rule gets the result "Aborted" with the reason on its test case, so the tool shows it is off.
Switched on / word removed again: the rule runs again at the next run. The sync only switches on
what it switched off itself (header line "-- disabled_by: openmetadata"); a rule switched off on
the Rules page of the upload app stays off. A NEW test case whose description starts with DISABLE
is left in OpenMetadata and becomes a rule when the word is removed.

DELETING a rule in OpenMetadata removes its rule file too (only rule files that came from
OpenMetadata, header "-- created_by: openmetadata"; rules from the upload app are never touched):
    * OpenMetadata's own Delete button refuses a test case that has results ("testCase is not empty").
      So: edit the test case and put the word DELETE at the start of its description. At the next run
      the rule file is removed and the test case is deleted in OpenMetadata.
    * A test case that was deleted there anyway (soft-deleted, or gone after it had been there) counts too.
    * A rule whose results were never sent to OpenMetadata is kept: the file
      rules_seen_in_openmetadata.json (next to this script) remembers which rules were seen there.
      "python sync_rules_from_openmetadata.py --seen" only updates that file (done after every push).

A RULE ON ONE COLUMN belongs to that column in OpenMetadata (its test case hangs on the column, so the
lineage shows its result there): push_to_openmetadata.py sends such a rule with its column
(manifest_with_columns.py). A rule that was sent earlier, when every rule hung on the table, is moved to
its column at the next run (move_rules_to_columns below); the results of before the move are not kept.

run_dbt.py calls this before "test" and "build". It never fails: on any problem it prints one
line and exits with code 0. The ingestion-bot token is read by om_tools.py and never printed.
"""

import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

import om_tools as om

STATE_FILE = Path(__file__).resolve().parent / "synced_rules.json"   # only there while a delete failed
# Which rules (rule files from OpenMetadata) had their dbt test case in OpenMetadata at least once.
SEEN_FILE = Path(__file__).resolve().parent / "rules_seen_in_openmetadata.json"
RULES_DIR = om.ROOT / "dbt_project" / "tests" / "business_rules"
RESULT_FILES = [om.TARGET / "run_results.json",
                om.ROOT / "logs" / "bronze_gate" / "check_run_results.json",
                om.ROOT / "logs" / "bronze_gate" / "push_run_results.json"]
DELETE_WORD = "DELETE"                  # first word of a test case description = "remove this rule"
DISABLE_WORD = re.compile(r"^DISABLED?\b", re.I)      # first word = "switch this rule off"
PING_SECONDS = 1
CREATED_BY = "openmetadata"

# OpenMetadata test definition -> rule type of upload_app\backend\rules.py
COLUMN_TYPES = {
    "columnValuesToBeNotNull": "not_null",
    "columnValuesToBeUnique": "unique",
    "columnValuesToBeBetween": "between",
    "columnValuesToBeInSet": "accepted_values",
}
CUSTOM_SQL = "tableCustomSQLQuery"
# Older rule files have no "-- test_definition:" line: their definition follows from the rule type.
DEFINITION_OF_TYPE = {**{v: k for k, v in COLUMN_TYPES.items()}, "custom": CUSTOM_SQL}

# --- custom SQL: one read-only SELECT ------------------------------------------------------
SQL_TOKEN = re.compile(r"""
      (?P<space>\s+)
    | (?P<string>'(?:[^']|'')*')
    | (?P<number>\d+(?:\.\d+)?)
    | (?P<word>[A-Za-z_][A-Za-z0-9_$\#]*)
    | (?P<op><=|>=|<>|!=|\|\||[=<>+\-*/(),.])
""", re.X)
SQL_FORBIDDEN = frozenset("""
    insert update delete merge drop alter create truncate grant revoke execute exec
    begin declare call commit rollback into lock rename purge flashback
""".split())
FROM_IN_FUNCTION = ("extract", "trim", "substring")      # extract(year from d): not a table
END_OF_FROM = frozenset("where group order having union minus intersect fetch connect start on".split())
MAX_SQL = 4000


class Skip(Exception):
    """This test case is not converted; the text says why (one plain line)."""


def call(method, path, token, timeout=60):
    req = urllib.request.Request(om.OM + path, method=method, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        text = r.read()
    return json.loads(text) if text else {}


def get_all(path, token):
    rows, after = [], None
    while True:
        page = call("GET", path + (f"&after={urllib.parse.quote(after)}" if after else ""), token)
        rows += page.get("data", [])
        after = (page.get("paging") or {}).get("after")
        if not after:
            return rows


def send(method, path, token, body, content_type="application/json"):
    """Like call(), with a JSON body (PATCH wants content type application/json-patch+json)."""
    req = urllib.request.Request(om.OM + path, data=json.dumps(body).encode("utf-8"), method=method,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": content_type})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read()
    return json.loads(text) if text else {}


def link_parts(case):
    """(schema, TABLE, column or None) from <#E::table::svc.db.schema.TABLE::columns::col>."""
    parts = case["entityLink"].strip("<>").split("::")
    fqn = parts[2].split(".")
    column = parts[4].strip('"').lower() if len(parts) > 4 and parts[3] == "columns" else None
    return fqn[-2], fqn[-1].upper(), column


def link_column(case):
    """The column of the entity link as OpenMetadata writes it, or None (a test case on the table)."""
    parts = case["entityLink"].strip("<>").split("::")
    return parts[4].strip('"') if len(parts) > 4 and parts[3] == "columns" else None


def params_of(case):
    return {p.get("name"): p.get("value") for p in case.get("parameterValues") or []}


def description_of(case, rules):
    """One clean line (the web app's limits): the description, else the display name, else the name."""
    for text in (case.get("description"), case.get("displayName"), case.get("name")):
        text = re.sub(r"<[^>]+>", " ", str(text or ""))            # the editor may store HTML
        text = " ".join(text.replace("{", "(").replace("}", ")").replace("*", "").split())
        if text:
            return text[:rules.MAX_DESCRIPTION].strip()
    return "Rule from OpenMetadata"


def value_list(raw):
    """The Allowed Values as a list: the UI stores a JSON array in a string."""
    if isinstance(raw, list):
        return raw
    text = str(raw or "").strip()
    try:
        loaded = json.loads(text)
        return loaded if isinstance(loaded, list) else [loaded]
    except ValueError:
        pass
    return [v.strip().strip("'\"") for v in text.strip("[]").split(",") if v.strip()]


def custom_sql(sql, table, schema, tables, rules):
    """The user's SELECT with the project tables as ref() / source(), or Skip."""
    text = str(sql or "").replace("\r\n", "\n").strip()
    if not text:
        raise Skip("the SQL query is empty")
    if len(text) > MAX_SQL:
        raise Skip(f"the SQL query is longer than {MAX_SQL} characters")
    if ";" in text:
        raise Skip("the SQL query must not contain a semicolon (;)")
    if "--" in text or "/*" in text or "*/" in text:
        raise Skip("the SQL query must not contain comments (-- or /* */)")
    if "{" in text or "}" in text:
        raise Skip("the SQL query must not contain curly brackets")
    tokens, pos = [], 0
    while pos < len(text):
        m = SQL_TOKEN.match(text, pos)
        if m is None:
            raise Skip(f"the SQL query has a character that is not allowed: {text[pos]!r}")
        tokens.append([m.lastgroup, m.group()])
        pos = m.end()
    real = [i for i, t in enumerate(tokens) if t[0] != "space"]      # positions without the spaces
    if not real or tokens[real[0]][1].lower() != "select":
        raise Skip("the SQL query must be one SELECT that returns the bad rows")

    def tok(k):          # k-th real token [kind, text], or [None, ""] past the end
        return tokens[real[k]] if 0 <= k < len(real) else [None, ""]

    used = set()
    expect_table = False
    from_depths, opened_by, depth = set(), [], 0
    k = 0
    while k < len(real):
        kind, value = tok(k)
        low = value.lower()
        if kind == "op":
            if value == "(":
                prev = tok(k - 1)
                opened_by.append(prev[1].lower() if prev[0] == "word" else "")
                depth += 1
                expect_table = False          # a sub-query in the FROM list
            elif value == ")":
                from_depths.discard(depth)
                depth -= 1
                if opened_by:
                    opened_by.pop()
                if depth < 0:
                    raise Skip("the brackets ( ) of the SQL query do not match")
            elif value == "," and depth in from_depths:
                expect_table = True
        elif kind == "word":
            if low in SQL_FORBIDDEN:
                raise Skip(f"the word '{low}' is not allowed in the SQL query (only a SELECT)")
            if low.startswith(("dbms_", "utl_")):
                raise Skip(f"'{value}' is not allowed in the SQL query")
            if expect_table:
                expect_table = False
                name_at, prefix = k, None
                if tok(k + 1)[1] == "." and tok(k + 2)[0] == "word":      # schema.table
                    prefix, name_at = value, k + 2
                name = tok(name_at)[1]
                known = tables.get(name.upper())
                if known is None or (prefix is not None and prefix.lower() != schema.lower()) \
                        or tok(name_at + 1)[1] == ".":
                    full = name if prefix is None else f"{prefix}.{name}"
                    raise Skip(f"the SQL query reads {full}, which is not a table of this dbt project")
                if prefix is not None:           # drop "schema."
                    for j in range(real[k], real[name_at]):
                        tokens[j][1] = ""
                tokens[real[name_at]][1] = rules._dbt_relation(known)
                used.add(known["name"])
                k = name_at
            elif low == "from" and not (opened_by and opened_by[-1] in FROM_IN_FUNCTION):
                from_depths.add(depth)
                expect_table = True
            elif low == "join":
                expect_table = True
            elif low in END_OF_FROM:
                from_depths.discard(depth)
            elif value.upper() in tables and tok(k + 1)[1] == ".":
                raise Skip(f"give the table a short name in the SQL query and use it for the columns "
                           f"(for example:  from {value} t where t.{tok(k + 2)[1] or 'column'} ...)")
        k += 1
    if depth != 0:
        raise Skip("the brackets ( ) of the SQL query do not match")
    if table["name"] not in used:
        raise Skip(f"the SQL query must read {table['name']} (the table the test was added on)")
    lines = [line.rstrip() for line in "".join(t[1] for t in tokens).split("\n")]
    return "\n".join(line for line in lines if line.strip())


# --- test definitions made in the tool (Test Library -> Add Test Definition, field "SQL Query") ----
# The SQL is written there: one SELECT of the BAD rows with {{ table_name }}, {{ column_name }} and
# {{ parameter name }} (one or two curly brackets). The filled-in text then goes through custom_sql().
PLACEHOLDER = re.compile(r"\{\{?\s*([A-Za-z_][A-Za-z0-9_]*)\s*\}\}?")
TABLE_WORDS, COLUMN_WORDS = ("table", "table_name"), ("column", "column_name")
NOT_IN_A_VALUE = re.compile(r"['\"{}\x00-\x1f]")


def library_sql(template, table, column, params, rules):
    """The SQL Query of a tool-made test definition with its placeholders filled in, or Skip."""
    values = {str(k or "").strip().lower(): v for k, v in params.items()}

    def fill(m):
        word = m.group(1)
        if word.lower() in TABLE_WORDS:
            return table["name"]
        if word.lower() in COLUMN_WORDS:
            if not column:
                raise Skip("this test must be added on a column (its SQL uses the column placeholder)")
            if column not in table["columns"]:
                raise Skip(f"{table['name']} has no column '{column}'")
            return column
        if word.lower() not in values:
            raise Skip(f"its SQL uses the placeholder {word}, which is not a parameter of the test case")
        text = "" if values[word.lower()] is None else str(values[word.lower()]).strip()
        if not text:
            raise Skip(f"the parameter {word} is empty")
        if len(text) > rules.MAX_VALUE_LENGTH or NOT_IN_A_VALUE.search(text):
            raise Skip(f"the parameter {word} ('{text[:40]}') has a quote, a curly bracket or is too long - refused")
        return text
    return PLACEHOLDER.sub(fill, str(template or ""))


# --- the project's own test definitions (Test Library, names cg...) ---------------------------
# Each builder gets a CgCase and returns the SELECT of the BAD rows (0 rows = PASS). Every table and
# column name comes from dbt's metadata (checked here), every value is a checked literal.
PLAIN_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_$#]*$")
WHOLE_NUMBER = re.compile(r"^\d{1,12}$")
TEXT, NUMBER, DATE = ("text",), ("number",), ("date",)


class CgCase:
    """The table, column and parameters of one test case of a cg... definition."""

    def __init__(self, tables, table, column, params, rules):
        self.tables, self.table, self.link_column, self.rules = tables, table, column, rules
        self.params = {str(k or "").strip().lower(): v for k, v in params.items()}

    # --- checked parts
    def raw(self, param):
        value = self.params.get(param.lower())
        return "" if value is None else str(value).strip()

    def plain_name(self, param):
        text = self.raw(param)
        if not text:
            raise Skip(f"the parameter {param} is empty")
        if len(text) > 128 or not PLAIN_NAME.match(text):
            raise Skip(f"the parameter {param} ('{text[:40]}') is not a plain table or column name - refused")
        return text

    def _checked(self, name, table, kinds, what):
        column = table["columns"].get(name)
        if column is None:
            raise Skip(f"{what}: {table['name']} has no column '{name}'")
        if kinds and column["kind"] not in kinds:
            raise Skip(f"{what}: {table['name']}.{name} is a {column['type']} column, "
                       f"this test needs a {' or '.join(kinds)} column")
        return name

    def column(self, kinds=None):
        """The column the test case was added on."""
        if not self.link_column:
            raise Skip("this test must be added on a column (Data Observability of the column)")
        return self._checked(self.link_column, self.table, kinds, "the column of the test")

    def column_param(self, param, kinds=None, table=None):
        return self._checked(self.plain_name(param).lower(), table or self.table, kinds, f"the parameter {param}")

    def table_param(self, param):
        name = self.plain_name(param).upper()
        other = self.tables.get(name)
        if other is None:
            raise Skip(f"the parameter {param}: {name} is not a bronze, silver or gold table of this dbt project")
        bronze = self.table["layer"] == "bronze"
        if (other["layer"] == "bronze") != bronze:     # else a BRONZE check would test SILVER / GOLD data
            raise Skip(f"the parameter {param}: a rule on a {self.table['layer']} table may only read "
                       f"{'bronze' if bronze else 'silver / gold'} tables, not {name}")
        return other

    def number(self, param, required=True, whole=False):
        text = self.raw(param)
        if not text:
            if required:
                raise Skip(f"the parameter {param} is empty")
            return None
        if not (WHOLE_NUMBER if whole else self.rules.NUMBER).match(text):
            raise Skip(f"the parameter {param} ('{text[:40]}') is not a "
                       f"{'whole number (0 or more)' if whole else 'number'} - refused")
        return text

    def bounds(self, low_param, high_param, whole=False):
        low = self.number(low_param, required=False, whole=whole)
        high = self.number(high_param, required=False, whole=whole)
        if low is None and high is None:
            raise Skip(f"enter {low_param}, {high_param} or both")
        if low is not None and high is not None and float(low) > float(high):
            raise Skip(f"{low_param} must not be greater than {high_param}")
        return low, high

    def text_literal(self, param):
        try:
            return self.rules._literal(self.raw(param), "text", f"the parameter {param}")
        except self.rules.RuleProblem as exc:
            raise Skip(str(exc).rstrip("."))

    # --- SQL parts
    def rel(self, table=None):
        return self.rules._dbt_relation(table or self.table)

    def current(self, table, alias):
        """[alias.is_deleted = 'N'] for SILVER / GOLD tables that keep removed rows, else []."""
        if table["layer"] != "bronze" and "is_deleted" in table["columns"]:
            return [f"{alias}.is_deleted = 'N'"]
        return []

    def rows(self, condition):
        """All columns of the bad rows of the tested table."""
        where = self.current(self.table, "t")
        where = where + [f"({condition})" if " or " in condition else condition] if where else [condition]
        return f"select t.*\nfrom {self.rel()} t\nwhere " + "\n  and ".join(where)

    def lookup(self, table, condition):
        """exists ( a row of the other table with this condition ), its alias is p."""
        lines = [condition] + self.current(table, "p")
        return (f"exists (\n    select 1\n    from {self.rel(table)} p\n    where "
                + "\n      and ".join(lines) + "\n)")


def _cg_no_blank_text(c):
    col = c.column(TEXT)
    return c.rows(f"t.{col} is null or trim(t.{col}) is null")


def _cg_value_positive(c):
    return c.rows(f"t.{c.column(NUMBER)} <= 0")


def _cg_value_not_negative(c):
    return c.rows(f"t.{c.column(NUMBER)} < 0")


def _cg_valid_email(c):
    col = c.column(TEXT)
    return c.rows(f"t.{col} is not null and not regexp_like(t.{col}, '^[^@ ]+@[^@ ]+\\.[^@ ]+$')")


def _cg_text_length_between(c):
    col = c.column(TEXT)
    low, high = c.bounds("minLength", "maxLength", whole=True)
    parts = ([f"length(t.{col}) < {low}"] if low is not None else []) \
        + ([f"length(t.{col}) > {high}"] if high is not None else [])
    return c.rows(f"t.{col} is not null and ({' or '.join(parts)})")


def _cg_matches_pattern(c):
    col = c.column(TEXT)
    return c.rows(f"t.{col} is not null and t.{col} not like {c.text_literal('pattern')}")


def _cg_flag_yn(c):
    return c.rows(f"t.{c.column(TEXT)} not in ('Y', 'N')")


def _cg_date_not_in_future(c):
    return c.rows(f"t.{c.column(DATE)} > sysdate")


def _cg_unique_combination(c):
    a, b = c.column_param("columnA"), c.column_param("columnB")
    where = c.current(c.table, "t")
    return (f"select t.{a}, t.{b}, count(*) as duplicate_rows\nfrom {c.rel()} t\n"
            + (f"where {where[0]}\n" if where else "")
            + f"group by t.{a}, t.{b}\nhaving count(*) > 1")


def _cg_row_count_between(c):
    low, high = c.bounds("minRows", "maxRows", whole=True)
    where = c.current(c.table, "t")
    parts = ([f"n.row_count < {low}"] if low is not None else []) \
        + ([f"n.row_count > {high}"] if high is not None else [])
    return ("select n.row_count\nfrom (\n    select count(*) as row_count\n"
            f"    from {c.rel()} t\n" + (f"    where {where[0]}\n" if where else "")
            + ") n\nwhere " + " or ".join(parts))


def _cg_value_exists_in_table(c):
    col = c.column()
    ref = c.table_param("refTable")
    ref_col = c.column_param("refColumn", table=ref)
    return c.rows(f"t.{col} is not null\n  and not " + c.lookup(ref, f"p.{ref_col} = t.{col}"))


def _cg_column_a_less_or_equal_b(c):
    a, b = c.column_param("columnA", NUMBER + DATE), c.column_param("columnB", NUMBER + DATE)
    if c.table["columns"][a]["kind"] != c.table["columns"][b]["kind"]:
        raise Skip(f"columnA ({a}) and columnB ({b}) must both be numbers or both be dates")
    return c.rows(f"t.{a} is not null and t.{b} is not null and t.{a} > t.{b}")


def _cg_percent_between_0_and_100(c):
    col = c.column(NUMBER)
    return c.rows(f"t.{col} < 0 or t.{col} > 100")


def _cg_price_not_above_mrp(c):
    price, key = c.column_param("priceColumn", NUMBER), c.column_param("keyColumn")
    product = c.table_param("productTable")
    c.column_param("keyColumn", table=product)
    mrp = c.column_param("mrpColumn", NUMBER, table=product)
    return c.rows(c.lookup(product, f"p.{key} = t.{key}\n      and t.{price} > p.{mrp}"))


def _tolerance(c):
    tol = c.number("tolerance", required=False) or "0"
    if float(tol) < 0:
        raise Skip("the parameter tolerance must not be negative")
    return tol


def _cg_gross_equals_qty_times_price(c):
    gross = c.column_param("grossColumn", NUMBER)
    qty, price = c.column_param("qtyColumn", NUMBER), c.column_param("priceColumn", NUMBER)
    tol = _tolerance(c)
    return c.rows(f"t.{gross} is not null and t.{qty} is not null and t.{price} is not null\n"
                  f"       and abs(t.{gross} - t.{qty} * t.{price}) > {tol}")


def _cg_net_equals_gross_minus_discount(c):
    net, gross = c.column_param("netColumn", NUMBER), c.column_param("grossColumn", NUMBER)
    pct = c.column_param("discountPctColumn", NUMBER)
    tol = _tolerance(c)
    return c.rows(f"t.{net} is not null and t.{gross} is not null\n"
                  f"       and abs(t.{net} - t.{gross} * (1 - nvl(t.{pct}, 0) / 100)) > {tol}")


def _cg_good_equals_produced_minus_rejected(c):
    good, produced = c.column_param("goodColumn", NUMBER), c.column_param("producedColumn", NUMBER)
    rejected = c.column_param("rejectedColumn", NUMBER)
    return c.rows(f"t.{good} is not null and t.{produced} is not null\n"
                  f"       and t.{good} <> t.{produced} - nvl(t.{rejected}, 0)")


def _cg_no_sales_for_inactive_product(c):
    key = c.column_param("keyColumn")
    product = c.table_param("productTable")
    c.column_param("keyColumn", table=product)
    active = c.column_param("activeColumn", TEXT, table=product)
    return c.rows(c.lookup(product, f"p.{key} = t.{key}\n      and p.{active} = 'N'"))


def _cg_stock_not_expired(c):
    return c.rows(f"t.{c.column(NUMBER)} < 0")


def _cg_shipped_within_days(c):
    return c.rows(f"t.{c.column(NUMBER)} > {c.number('maxDays')}")


CG_RULES = {
    "cgNoBlankText": _cg_no_blank_text,
    "cgValuePositive": _cg_value_positive,
    "cgValueNotNegative": _cg_value_not_negative,
    "cgValidEmail": _cg_valid_email,
    "cgTextLengthBetween": _cg_text_length_between,
    "cgMatchesPattern": _cg_matches_pattern,
    "cgFlagYN": _cg_flag_yn,
    "cgDateNotInFuture": _cg_date_not_in_future,
    "cgUniqueCombination": _cg_unique_combination,
    "cgRowCountBetween": _cg_row_count_between,
    "cgValueExistsInTable": _cg_value_exists_in_table,
    "cgColumnALessOrEqualB": _cg_column_a_less_or_equal_b,
    "cgPercentBetween0And100": _cg_percent_between_0_and_100,
    "cgPriceNotAboveMrp": _cg_price_not_above_mrp,
    "cgGrossEqualsQtyTimesPrice": _cg_gross_equals_qty_times_price,
    "cgNetEqualsGrossMinusDiscount": _cg_net_equals_gross_minus_discount,
    "cgGoodEqualsProducedMinusRejected": _cg_good_equals_produced_minus_rejected,
    "cgNoSalesForInactiveProduct": _cg_no_sales_for_inactive_product,
    "cgStockNotExpired": _cg_stock_not_expired,
    "cgShippedWithinDays": _cg_shipped_within_days,
}
# --- OpenMetadata's built-in test types -------------------------------------------------------
# Same meaning as OpenMetadata's own validators (openmetadata-ingestion, metadata/data_quality/validations):
# Min / Max are both inclusive and one of the two may be empty; a check on ONE value of the table (count,
# sum, mean, ...) returns one row when it fails; a check on the values returns the bad rows.
MAX_INTERVAL = 36500
RANGE_TYPES = ("HOUR", "DAY", "MONTH", "YEAR")
NOT_IN_A_REGEX = re.compile(r"\{\{|\{%|\{#|\}\}|%\}|#\}|\(\?|[\x00-\x1f]")


def _om_bounds(c, low_param, high_param):
    low, high = c.number(low_param, required=False), c.number(high_param, required=False)
    if low is None and high is None:
        raise Skip("enter Min, Max or both")
    if low is not None and high is not None and float(low) > float(high):
        raise Skip("Min must not be greater than Max")
    return low, high


def _om_outside(value, low, high):
    return " or ".join(([f"{value} < {low}"] if low is not None else [])
                       + ([f"{value} > {high}"] if high is not None else []))


def _om_one_value(c, name, expression, condition, where=()):
    """One row (the value) when the value of the whole table breaks the condition."""
    where = list(where) + c.current(c.table, "t")
    return (f"select n.{name}\nfrom (\n    select {expression} as {name}\n    from {c.rel()} t\n"
            + ("    where " + "\n      and ".join(where) + "\n" if where else "")
            + f") n\nwhere {condition}")


def _om_literals(c, param, column):
    """The values of a list parameter as checked literals for this column."""
    kind = c.table["columns"][column]["kind"]
    values = value_list(c.params.get(param.lower()))
    if not values:
        raise Skip(f"the parameter {param} is empty")
    if len(values) > c.rules.MAX_VALUES:
        raise Skip(f"the parameter {param} has more than {c.rules.MAX_VALUES} values")
    try:
        literals = [c.rules._literal(v, kind if kind in ("number", "date") else "text", f"the parameter {param}")
                    for v in values]
    except c.rules.RuleProblem as exc:
        raise Skip(str(exc).rstrip("."))
    return ", ".join(dict.fromkeys(literals))


def _om_regex(c, param):
    """The pattern as a text literal (quotes doubled). A regex may use single curly brackets ({2,5})."""
    text = c.raw(param)
    if not text:
        raise Skip(f"the parameter {param} is empty")
    if len(text) > c.rules.MAX_VALUE_LENGTH:
        raise Skip(f"the parameter {param} is longer than {c.rules.MAX_VALUE_LENGTH} characters")
    if NOT_IN_A_REGEX.search(text):
        raise Skip(f"the parameter {param} ('{text[:40]}') has text that is not allowed "
                   "(double curly brackets, (? or a control character) - refused")
    try:
        re.compile(text)
    except (re.error, RecursionError, OverflowError):
        raise Skip(f"the parameter {param} ('{text[:40]}') is not a valid regular expression")
    return "'" + text.replace("'", "''") + "'"


def _om_dictionary(c):
    """ALL_TAB_COLUMNS of the tested table. Its owner comes from dbt's ref() / source(), so the rule
    stays attached to its dbt table and works when the tables belong to another user than the login."""
    return (f"from all_tab_columns\n    where owner = upper('{c.rel()[:-3]}.schema }}}}')\n"
            f"      and table_name = '{c.table['name']}'")


def _om_row_count_between(c):
    low, high = _om_bounds(c, "minValue", "maxValue")
    return _om_one_value(c, "row_count", "count(*)", _om_outside("n.row_count", low, high))


def _om_row_count_equal(c):
    return _om_one_value(c, "row_count", "count(*)", f"n.row_count <> {c.number('value', whole=True)}")


def _om_row_inserted_count_between(c):
    col = c.column_param("columnName", DATE)
    unit = c.raw("rangeType").upper()
    if unit not in RANGE_TYPES:
        raise Skip(f"the parameter rangeType must be one of {', '.join(RANGE_TYPES)}")
    interval = int(c.number("rangeInterval", whole=True))
    if interval > MAX_INTERVAL:
        raise Skip(f"the parameter rangeInterval must not be more than {MAX_INTERVAL}")
    low, high = _om_bounds(c, "min", "max")
    # like OpenMetadata: a DATE column counts from the start of that day, a TIMESTAMP column to the second
    now = "current_date" if c.table["columns"][col]["type"].upper().startswith("DATE") else "current_timestamp"
    since = {"HOUR": f"{now} - {interval} / 24", "DAY": f"{now} - {interval}",
             "MONTH": f"add_months({now}, -{interval})", "YEAR": f"add_months({now}, -{interval * 12})"}[unit]
    if now == "current_date":
        since = f"trunc({since})"
    return _om_one_value(c, "row_count", "count(*)", _om_outside("n.row_count", low, high),
                         where=[f"t.{col} >= {since}"])


def _om_column_count(c, condition):
    return (f"select n.column_count\nfrom (\n    select count(*) as column_count\n    {_om_dictionary(c)}\n"
            f") n\nwhere n.column_count = 0 or {condition}")


def _om_column_count_between(c):
    low, high = _om_bounds(c, "minColValue", "maxColValue")
    return _om_column_count(c, _om_outside("n.column_count", low, high))


def _om_column_count_equal(c):
    return _om_column_count(c, f"n.column_count <> {c.number('columnCount', whole=True)}")


def _om_column_name_exists(c):
    name = c.plain_name("columnName").upper()
    return (f"select '{name}' as missing_column\nfrom dual\nwhere not exists (\n    select 1\n"
            f"    {_om_dictionary(c)}\n      and column_name = '{name}'\n)")


def _om_column_names_match_set(c):
    names = [n.strip().upper() for n in c.raw("columnNames").split(",")]
    if names == [""]:
        raise Skip("the parameter columnNames is empty")
    for name in names:
        if len(name) > 128 or not PLAIN_NAME.match(name):
            raise Skip(f"the parameter columnNames: '{name[:40]}' is not a plain column name - refused")
    if len(set(names)) != len(names):
        raise Skip("the parameter columnNames has the same column name twice")
    ordered = c.raw("ordered").lower() == "true"
    expected = "\n    union all ".join(f"select '{n}' as column_name, {i} as position from dual"
                                       for i, n in enumerate(names, 1))
    return ("select e.column_name as expected_column, a.column_name as found_column\nfrom (\n"
            f"    {expected}\n) e\nfull outer join (\n"
            "    select column_name, row_number() over (order by column_id) as position\n"
            f"    {_om_dictionary(c)}\n) a on a.column_name = e.column_name"
            + (" and a.position = e.position" if ordered else "")
            + "\nwhere e.column_name is null or a.column_name is null")


def _om_column_value(name, expression):
    """A "... To Be Between" check on one value of a number column (no value at all = not passed)."""
    def build(c):
        col = c.column(NUMBER)
        low, high = _om_bounds(c, f"minValueFor{name}", f"maxValueFor{name}")
        short = re.sub(r"\W", "_", expression.split("(")[0]).lower() + "_value"
        return _om_one_value(c, short, expression.format(col=f"t.{col}"),
                             f"n.{short} is null or " + _om_outside(f"n.{short}", low, high))
    return build


def _om_lengths_between(c):
    col = c.column(TEXT)
    low, high = _om_bounds(c, "minLength", "maxLength")
    return c.rows(f"t.{col} is not null and ({_om_outside(f'length(t.{col})', low, high)})")


def _om_missing_count(c):
    col = c.column()
    expected = c.number("missingCountValue", whole=True)
    missing = f"t.{col} is null"
    if c.raw("missingValueMatch"):
        missing += f" or t.{col} in ({_om_literals(c, 'missingValueMatch', col)})"
    return _om_one_value(c, "missing_count", f"count(case when {missing} then 1 end)",
                         f"n.missing_count <> {expected}")


def _om_not_in_set(c):
    col = c.column()
    return c.rows(f"t.{col} in ({_om_literals(c, 'forbiddenValues', col)})")


def _om_match_regex(c):
    col = c.column(TEXT)
    return c.rows(f"t.{col} is not null and not regexp_like(t.{col}, {_om_regex(c, 'regex')})")


def _om_not_match_regex(c):
    col = c.column(TEXT)       # like OpenMetadata: an empty value does not count as "not matching"
    return c.rows(f"t.{col} is null or regexp_like(t.{col}, {_om_regex(c, 'forbiddenRegex')})")


OM_RULES = {
    "tableRowCountToBeBetween": _om_row_count_between,
    "tableRowCountToEqual": _om_row_count_equal,
    "tableRowInsertedCountToBeBetween": _om_row_inserted_count_between,
    "tableColumnCountToBeBetween": _om_column_count_between,
    "tableColumnCountToEqual": _om_column_count_equal,
    "tableColumnNameToExist": _om_column_name_exists,
    "tableColumnToMatchSet": _om_column_names_match_set,
    "columnValueMaxToBeBetween": _om_column_value("MaxInCol", "max({col})"),
    "columnValueMinToBeBetween": _om_column_value("MinInCol", "min({col})"),
    "columnValueMeanToBeBetween": _om_column_value("MeanInCol", "avg({col})"),
    "columnValueMedianToBeBetween": _om_column_value("MedianInCol", "median({col})"),
    "columnValueStdDevToBeBetween": _om_column_value("StdDevInCol", "stddev_pop({col})"),
    "columnValuesSumToBeBetween": _om_column_value("ColSum", "sum({col})"),
    "columnValueLengthsToBeBetween": _om_lengths_between,
    "columnValuesMissingCount": _om_missing_count,
    "columnValuesToBeNotInSet": _om_not_in_set,
    "columnValuesToMatchRegex": _om_match_regex,
    "columnValuesToNotMatchRegex": _om_not_match_regex,
}
# Built-in types that cannot be one read-only SELECT on this project's tables: left in the tool, with the reason.
NOT_SUPPORTED = {
    "tableDiff": "it compares with a second table through OpenMetadata's own diff engine, not with one SELECT "
                 "(write the comparison as a Custom SQL Query instead)",
    "columnValuesToBeAtExpectedLocation": "it needs OpenMetadata's own map data (cities / postal codes), "
                                          "which is not in Oracle",
}
TABLE_LEVEL = {"cgUniqueCombination", "cgRowCountBetween", "cgColumnALessOrEqualB", "cgPriceNotAboveMrp",
               "cgGrossEqualsQtyTimesPrice", "cgNetEqualsGrossMinusDiscount",
               "cgGoodEqualsProducedMinusRejected", "cgNoSalesForInactiveProduct"}
TABLE_LEVEL |= {name for name in OM_RULES if name.startswith("table")}
KNOWN_DEFINITIONS = set(COLUMN_TYPES) | {CUSTOM_SQL} | set(CG_RULES) | set(OM_RULES)
# The Bronze / Silver / Gold rules of the Test Library (names layer..., list: layer_test_cases.py). Most are a
# second name for a test type above - same builder, same checks, some values fixed:
# {rule name: (test type, {fixed values})}. The others have a SQL Query (see library_sql above).
try:
    from layer_test_cases import LIBRARY_ALIASES as LAYER_RULES
except Exception:                            # without the list they are reported in one line, not run
    LAYER_RULES = {}


# --- header lines of a rule file ------------------------------------------------------------

def header_of(text, rules):
    """{key: value} of the "-- key: value" lines at the top of a rule file."""
    head = {}
    for line in text.replace("\r\n", "\n").split("\n"):
        m = rules.HEADER.match(line.strip())
        if not m:
            break
        head.setdefault(m.group(1), m.group(2).strip())
    return head


def with_header(text, key, value):
    """The file text with "-- key: value" added at the end of its header lines."""
    lines = text.split("\n")
    at = next((i for i, line in enumerate(lines) if not line.startswith("--")
               or line.startswith("-- Returns")), len(lines))
    return "\n".join(lines[:at] + [f"-- {key}: {value}"] + lines[at:])


def without_header(text, key):
    return "\n".join(line for line in text.split("\n") if not re.match(rf"^--\s*{key}\s*:", line))


def plain_text(text):
    """One line without anything Jinja could read ({ } #)."""
    return " ".join(re.sub(r"[{}#%]", "", str(text)).split())[:200]


def custom_file(rule_id, table, description, severity, sql, rules, *, column="", definition=CUSTOM_SQL,
                enabled=True, why_off=""):
    """A custom SQL rule in the format of the hand-written rule files (not editable on the Rules page)."""
    header = [
        f"-- rule_id: {rule_id}",
        f"-- layer: {table['layer']}",
        f"-- table: {table['model']}",
        f"-- column: {column}".rstrip(),
        f"-- description: {description}",
        f"-- severity: {severity}",
        "-- rule_type: custom",
        f"-- created_by: {CREATED_BY}",
        f"-- test_definition: {definition}",
    ]
    if not enabled:
        header.append(f"-- disabled_by: {CREATED_BY} ({plain_text(why_off)})")
    # last line of defence: the only Jinja in the file is our own config() and ref()/source()
    if "{%" in sql or "{#" in sql or sql.count("{{") != sql.count("{{ ref(") + sql.count("{{ source(") \
            or any("{" in line or "}" in line for line in header):
        raise Skip("the rule contains text that is not allowed ({{ or {%)")
    return "\n".join(header + [rules._config_line(severity, enabled),
                               "-- Returns the BAD rows. 0 rows = PASS.", sql]) + "\n"


def convert(case, tables, files, rules, definition_enabled=lambda name: None, definition_of=lambda name: None):
    """Write the dbt rule file of one test case. Returns (file name, rule type, why it is off or "")
    or raises Skip. definition_enabled(name) -> False when the test definition is switched off;
    definition_of(name) -> the test definition (its SQL Query is needed for one made in the tool)."""
    definition = case["testDefinition"]["name"]
    label = case["testDefinition"].get("displayName") or definition
    base, fixed = LAYER_RULES.get(definition, (definition, {}))      # a layer rule runs as the test type behind it
    made = None if base in KNOWN_DEFINITIONS else (definition_of(definition) or {})
    if made is not None and made.get("provider") != "user":       # a built-in type we do not know
        if definition in NOT_SUPPORTED:
            raise Skip(f"the test type '{label}' cannot be run by dbt: {NOT_SUPPORTED[definition]}")
        raise Skip(f"the test type '{label}' cannot be turned into a dbt rule")
    schema, table_name, column = link_parts(case)
    table = tables.get(table_name)
    if table is None:
        raise Skip(f"{table_name} is not a bronze, silver or gold table of this dbt project")
    params = {**params_of(case), **fixed}
    description = description_of(case, rules)
    severity = "warn" if table["layer"] == "bronze" else "error"
    enabled = definition_enabled(definition) is not False
    why_off = "" if enabled else f"its test definition {definition} is switched off in the Test Library"

    if base in CG_RULES or base in OM_RULES:
        cg_column = "" if base in TABLE_LEVEL else (column or "")
        build = CG_RULES.get(base) or OM_RULES[base]
        sql = build(CgCase(tables, table, None if base in TABLE_LEVEL else column, params, rules))
        rule_type = definition

        def render(rule_id):
            return custom_file(rule_id, table, description, severity, sql, rules, column=cg_column,
                               definition=definition, enabled=enabled, why_off=why_off)
    elif base == CUSTOM_SQL:
        strategy = str(params.get("strategy") or "ROWS").strip().upper()
        operator = str(params.get("operator") or "<=").strip()
        try:
            zero = float(str(params.get("threshold") or "0").strip()) == 0
        except ValueError:
            zero = False
        if strategy != "ROWS" or operator not in ("<=", "==") or not zero:
            raise Skip("only the form 'the query returns the bad rows, 0 rows = pass' is supported "
                       "(Strategy ROWS, Threshold 0 or empty, Operator empty)")
        sql = custom_sql(params.get("sqlExpression"), table, schema, tables, rules)
        rule_type = "custom"

        def render(rule_id):
            return custom_file(rule_id, table, description, severity, sql, rules,
                               enabled=enabled, why_off=why_off)
    elif made is not None:                   # made in the tool: its SQL Query, checked like a custom SQL
        if not str(made.get("sqlExpression") or "").strip():
            raise Skip(f"the test definition '{label}' has no SQL Query (Test Library -> edit it)")
        try:
            sql = custom_sql(library_sql(made["sqlExpression"], table, column, params, rules),
                             table, schema, tables, rules)
        except Skip as why:
            raise Skip(f"the SQL Query of the test definition '{label}' cannot be used: {why}")
        rule_type = definition

        def render(rule_id):
            return custom_file(rule_id, table, description, severity, sql, rules, column=column or "",
                               definition=definition, enabled=enabled, why_off=why_off)
    else:
        rule_type = COLUMN_TYPES[base]
        if rule_type == "between":
            rule_params = {"min": params.get("minValue"), "max": params.get("maxValue")}
        elif rule_type == "accepted_values":
            rule_params = {"values": value_list(params.get("allowedValues"))}
        else:
            rule_params = {}
        try:
            spec = rules.RuleSpec(tables, table_name, column, rule_type, rule_params)
        except rules.RuleProblem as exc:
            raise Skip(str(exc).rstrip("."))

        def render(rule_id):
            text = rules.render_file(rule_id=rule_id, spec=spec, description=description,
                                     severity=severity, created_by=CREATED_BY, enabled=enabled)
            text = with_header(text, "test_definition", definition)
            return text if enabled else with_header(text, "disabled_by", f"{CREATED_BY} ({why_off})")
    try:
        with files.lock:
            rule_id = files.next_rule_id()
            if not rules.RULE_ID.match(rule_id):
                raise Skip("there is no free rule id left (R999 is used)")
            name = f"{rule_id}_{rules._slug(description)}_{table['layer']}"
            files.write(name, render(rule_id))
    except rules.RuleProblem as exc:
        raise Skip(str(exc).rstrip("."))
    return name, rule_type, why_off


def load_state():
    try:
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        return state if isinstance(state, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(state):
    if state:
        STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    elif STATE_FILE.exists():
        STATE_FILE.unlink()


def remove_case(case_id, token):
    """Delete the original test case. Returns None when it is gone, else the reason."""
    try:
        call("DELETE", f"/dataQuality/testCases/{case_id}?hardDelete=true&recursive=true", token)
        return None
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        return f"HTTP {e.code}" + (" - the ingestion-bot is not allowed to delete it" if e.code == 403 else "")
    except (urllib.error.URLError, OSError) as e:
        return type(e).__name__


# --- rules deleted in OpenMetadata ----------------------------------------------------------

def openmetadata_rule_files(directory=None):
    """{rule name: path} of the rule files that came from OpenMetadata (header "-- created_by: openmetadata").
    Rule files made elsewhere (the Rules page of the upload app, by hand) are never listed."""
    found = {}
    try:
        paths = sorted(p for p in Path(directory or RULES_DIR).iterdir()
                       if p.is_file() and p.suffix.lower() == ".sql")
    except OSError:
        return found
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()[:15]
        except (OSError, UnicodeDecodeError):
            continue
        for line in lines:
            m = re.match(r"^--\s*created_by\s*:\s*(.*)$", line.strip(), re.I)
            if m and m.group(1).strip().lower() == CREATED_BY:
                found[path.stem] = path
    return found


def dbt_cases_by_name(token):
    """{name: test case} of this service, soft-deleted ones included (a live one wins over a deleted one)."""
    cases = {}
    for c in get_all("/dataQuality/testCases?limit=1000&include=all&fields=testDefinition,testCaseResult", token):
        if f"::{om.SERVICE}." in c["entityLink"] and (c["name"] not in cases or not c.get("deleted")):
            cases[c["name"]] = c
    return cases


def load_seen():
    """(the rules whose dbt test case was seen in OpenMetadata, did the file exist?)"""
    try:
        seen = json.loads(SEEN_FILE.read_text(encoding="utf-8"))
        return (seen if isinstance(seen, dict) else {}), True
    except (OSError, ValueError):
        return {}, False


def save_seen(seen):
    tmp = SEEN_FILE.with_name(SEEN_FILE.name + ".tmp")
    tmp.write_text(json.dumps(seen, indent=2), encoding="utf-8")
    os.replace(tmp, SEEN_FILE)


def tests_with_results():
    """Names of the dbt tests that have a result in dbt's last result files. Used ONCE only, the first
    time (no SEEN_FILE yet): a rule with results from earlier runs was sent to OpenMetadata before."""
    names = set()
    for path in RESULT_FILES:
        try:
            for r in json.loads(path.read_text(encoding="utf-8")).get("results", []):
                parts = r.get("unique_id", "").split(".")
                if parts[0] == "test" and len(parts) > 2:
                    names.add(parts[2])
        except (OSError, ValueError):
            pass
    return names


def wants_delete(case):
    """The user wrote DELETE at the start of the description (OpenMetadata's own Delete refuses a test
    case that has results)."""
    text = re.sub(r"<[^>]+>", " ", str(case.get("description") or ""))
    return text.strip().upper().startswith(DELETE_WORD)


def wants_disable(case):
    """The description starts with the word DISABLE: the rule is switched off (its file stays)."""
    text = re.sub(r"<[^>]+>", " ", str(case.get("description") or ""))
    return DISABLE_WORD.match(text.strip()) is not None


# --- the rule's own row in the Test Library ---------------------------------------------------
# For a rule file R00N_x the dbt push makes the test definition "R00N_x_table" (Test Platform dbt), or
# "R00N_x" when the rule is on one column (see move_rules_to_columns below).
OWN_ROW_NOTE = ("Business rule of this project, run by dbt. Switch it off here: dbt does not run it "
                "from the next pipeline run on. Switch it on again: it runs again.")
OFF_STATUS = "Aborted"


def own_names(rule_name):
    """The two names the rule's own row can have: on one column, on the whole table."""
    return rule_name, f"{rule_name}_table"


def own_definition(rule_name, case=None, read=None):
    """The name of the rule's own row: the test definition of its dbt test case. Without a test case
    (not sent yet, or deleted in the tool): the row that is there, else the name of a table rule."""
    current = ((case or {}).get("testDefinition") or {}).get("name")
    if current in own_names(rule_name):
        return current
    for name in own_names(rule_name) if read else ():
        if is_own_row(read(name)):
            return name
    return own_names(rule_name)[1]


def is_own_row(d):
    """A row the dbt push made (never one of the tool's own test types)."""
    return bool(d) and "dbt" in (d.get("testPlatforms") or []) and d.get("provider") != "system"


def is_dbt_case(case, rule_files=()):
    """The test case of a dbt rule - it must never be read as a new rule added in the tool: its test
    definition is its own row, or it is named like a rule file."""
    name, definition = case["name"], (case.get("testDefinition") or {}).get("name")
    return (definition == own_names(name)[1] or name in rule_files
            or (definition == name and re.match(r"^R\d+_", name) is not None))


def unlock_switch(rule_name, read, token, case=None):
    """Make the Enabled switch of the rule's own row clickable. The tool greys it out while the Test
    Platforms of a row do not contain OpenMetadata. Supported Services = Dbt keeps the row out of the
    Test Type list of Add Test Case (that list asks for the service of the table, Oracle).
    Returns True when the row was changed."""
    d = read(own_definition(rule_name, case, read))
    platforms = (d or {}).get("testPlatforms") or []
    if "dbt" not in platforms or "OpenMetadata" in platforms:
        return False
    patch = [{"op": "add", "path": "/testPlatforms/-", "value": "OpenMetadata"},
             {"op": "add", "path": "/supportedServices", "value": ["Dbt"]}]
    if not d.get("description"):
        patch.append({"op": "add", "path": "/description", "value": OWN_ROW_NOTE})
    send("PATCH", f"/dataQuality/testDefinitions/{d['id']}", token, patch, "application/json-patch+json")
    return True


def name_own_row(rule_name, path, case, read, token):
    """A readable Display Name on the rule's own row: "R001 - <the rule it was made from> (<TABLE>)",
    e.g. "R001 - Bronze - Completeness - Non-Empty Batch (BRZ_PRODUCTS)". Only while the row has no
    display name of its own (one typed by the user is kept). Returns the new display name or None.
    A rule on one column shows the column too: (SLV_SALES_ORDERS.qty)."""
    d = read(own_definition(rule_name, case, read))
    if not d or "dbt" not in (d.get("testPlatforms") or []) or (d.get("displayName") or d["name"]) != d["name"]:
        return None
    made_from = None
    for line in path.read_text(encoding="utf-8").splitlines()[:15]:
        m = re.match(r"^--\s*test_definition\s*:\s*(\S+)", line.strip(), re.I)
        if m:
            made_from = m.group(1)
    if not made_from:
        return None
    label = (read(made_from) or {}).get("displayName") or made_from
    column = link_column(case)
    where = link_parts(case)[1] + (f".{column}" if column else "")
    display = f"{rule_name.split('_', 1)[0]} - {label} ({where})"[:250]
    # PUT with the row's own values: the ingestion-bot may not PATCH a display name (HTTP 403).
    # Read fresh: the row was changed a moment ago (its switch was unlocked) and a PUT with the old
    # values would undo that. The category goes along too, a PUT without it would remove it.
    d = call("GET", f"/dataQuality/testDefinitions/{d['id']}", token)
    keys = ("name", "description", "entityType", "testPlatforms", "supportedDataTypes", "parameterDefinition",
            "supportedServices", "sqlExpression", "dataQualityDimension")
    body = {k: d[k] for k in keys if d.get(k) is not None}
    body.setdefault("description", OWN_ROW_NOTE)
    body["displayName"] = display
    send("PUT", "/dataQuality/testDefinitions", token, body)
    if d.get("enabled") is False:      # a PUT switches the row on again: keep a switched-off row off
        send("PATCH", f"/dataQuality/testDefinitions/{d['id']}", token,
             [{"op": "replace", "path": "/enabled", "value": False}], "application/json-patch+json")
    return display


def made_from(path):
    """The test definition a rule file was made from: its header line "-- test_definition:"
    (older rule files have none: it follows from their "-- rule_type:"). None when unknown."""
    head = {}
    for line in path.read_text(encoding="utf-8").splitlines()[:15]:
        m = re.match(r"^--\s*(test_definition|rule_type)\s*:\s*(\S+)", line.strip(), re.I)
        if m:
            head[m.group(1).lower()] = m.group(2)
    return head.get("test_definition") or DEFINITION_OF_TYPE.get(head.get("rule_type", "").lower())


def copy_dimension(rule_name, path, read, token, case=None):
    """The category (Data Quality Dimension: Completeness, Validity, ...) of the rule it was made from
    goes on the rule's own row, so the Data Quality page of the tool counts the rule under it and not
    under "No Dimension". Only while the own row has none (one picked by the user is kept); nothing
    when the rule it was made from has none. Returns the dimension that was set or None."""
    d = read(own_definition(rule_name, case, read))
    if not d or "dbt" not in (d.get("testPlatforms") or []) or d.get("dataQualityDimension"):
        return None
    original = made_from(path)
    dimension = (read(original) or {}).get("dataQualityDimension") if original else None
    if not dimension:
        return None
    # PATCH: the ingestion-bot may change this field, and the switch and the display name stay as they are.
    send("PATCH", f"/dataQuality/testDefinitions/{d['id']}", token,
         [{"op": "add", "path": "/dataQualityDimension", "value": dimension}], "application/json-patch+json")
    return dimension


# The Data Quality page (Data Dimensions) does not read the category from the own row: it counts what
# its search index says, and the index reads a test case again only when the test case really changes
# (or gets a new result). So a category put on the own row later is not counted until then.
NO_DIMENSION = "NoDimension"                 # the tool's name for "counted under No Dimension"
INDEX_WAIT = 3                               # seconds the search index may be behind


def counted_under(dimension, token):
    """The ids of the test cases the tool counts under this dimension (what the Data Quality page shows)."""
    ids, offset, step = set(), 0, 500
    while True:
        page = call("GET", f"/dataQuality/testCases/search/list?limit={step}&offset={offset}"
                           f"&dataQualityDimension={urllib.parse.quote(dimension)}", token)
        rows = page.get("data") or []
        ids |= {c["id"] for c in rows}
        offset += step
        if len(rows) < step:
            return ids


def counted_wrong(cases, read, token):
    """The test cases (rule name -> test case) the tool counts under another dimension than the one of
    their own row. An own row without a dimension belongs under "No Dimension"."""
    wanted = {}
    for name, case in cases.items():
        row = read(own_definition(name, case, read))
        if is_own_row(row):
            wanted.setdefault(row.get("dataQualityDimension") or NO_DIMENSION, {})[name] = case
    wrong = {}
    for dimension, mine in wanted.items():
        there = counted_under(dimension, token)
        wrong.update({name: case for name, case in mine.items() if case["id"] not in there})
    return wrong


def read_into_index_again(case, token):
    """Make the tool read one test case into its search index again. It has no call for that, and a
    change that changes nothing is ignored. So one switch a dbt rule does not use ("Compute Passed /
    Failed Row Count") is flipped and set back at once: the test case ends exactly as it was (only its
    version number goes up)."""
    path = f"/dataQuality/testCases/{case['id']}"
    flag = bool(call("GET", path, token).get("computePassedFailedRowCount"))
    for value in (not flag, flag):
        send("PATCH", path, token, [{"op": "add", "path": "/computePassedFailedRowCount", "value": value}],
             "application/json-patch+json")


def count_by_dimension(cases, token):
    """Every rule is counted under the category of its own row on the Data Quality page. Only the test
    cases that are counted wrong are touched, so a normal run does nothing here. Returns their names."""
    wrong = counted_wrong(cases, definition_reader(token), token)
    if wrong:                                # the index may only be a moment behind: look once more
        time.sleep(INDEX_WAIT)
        wrong = counted_wrong({name: cases[name] for name in wrong}, definition_reader(token), token)
    for case in wrong.values():
        read_into_index_again(case, token)
    return sorted(wrong)


def show_switched_off(case, why, token):
    """The visible sign in the tool: the test case of a switched-off rule gets the result Aborted with the
    reason (once: not again while its last result is Aborted). The next dbt result replaces it."""
    if ((case.get("testCaseResult") or {}).get("testCaseStatus")) == OFF_STATUS:
        return
    send("POST", "/dataQuality/testCases/testCaseResults/" + urllib.parse.quote(case["fullyQualifiedName"], safe=""),
         token, {"timestamp": int(time.time() * 1000), "testCaseStatus": OFF_STATUS,
                 "result": f"SWITCHED OFF in OpenMetadata ({why}) - dbt does not run this rule."})


def remove_own_definition(rule_name, read, token):
    """The rule is gone: its own row in the Test Library goes too (else a dead row with a switch stays)."""
    for name in own_names(rule_name):
        d = read(name)
        if is_own_row(d):
            call("DELETE", f"/dataQuality/testDefinitions/{d['id']}?hardDelete=true&recursive=true", token)


# --- rules on one column ------------------------------------------------------------------------
# A rule that checks ONE column hangs on that column in OpenMetadata, not on the table: then the
# lineage shows its result on the column. Which rules: the rule files with a "-- column:" line that
# read one table only (with two tables OpenMetadata cannot tell which one the column belongs to).
RELATION = re.compile(r"\{\{\s*(ref|source)\(([^)]*)\)")


def column_rules(directory=None):
    """{rule name: column} of the rule files that check one column of one table."""
    found = {}
    try:
        paths = sorted(p for p in Path(directory or RULES_DIR).iterdir() if p.is_file() and p.suffix.lower() == ".sql")
    except OSError:
        return found
    for path in paths:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        head = {}
        for line in text.splitlines()[:15]:
            m = re.match(r"^--\s*(rule_id|column)\s*:\s*(.*)$", line.strip(), re.I)
            if m:
                head.setdefault(m.group(1).lower(), m.group(2).strip())
        column = head.get("column", "")
        relations = {(kind, "".join(args.split())) for kind, args in RELATION.findall(text)}
        if head.get("rule_id") and PLAIN_NAME.match(column) and len(relations) == 1:
            found[path.stem] = column
    return found


def live_cases(token, fields="testDefinition"):
    """{name: [test cases]} of this service (not the deleted ones). A rule has ONE; two with the same
    name (one on the table, one on a column) are only there while a move was stopped half-way."""
    cases = {}
    for c in get_all(f"/dataQuality/testCases?limit=1000&fields={fields}", token):
        if f"::{om.SERVICE}." in c["entityLink"]:
            cases.setdefault(c["name"], []).append(c)
    return cases


def om_column(table_fqn, column, token):
    """The column as OpenMetadata spells it, or None when this table has no such column there."""
    table = call("GET", "/tables/name/" + urllib.parse.quote(table_fqn, safe="") + "?fields=columns", token)
    return next((c["name"] for c in table.get("columns") or [] if c["name"].lower() == column.lower()), None)


def move_rule_to_column(name, column, old, new, read, token):
    """Move one rule from its table to its column. old: its test case on the table, new: its test case
    on the column when that is there already. The new one is made first and the old one removed last,
    so the rule is never without a test case (a rule without one would count as deleted in the tool).
    What the user did on the old own row goes along: switched off, the display name, the category.
    Returns the line to print, or None when the table has no such column in OpenMetadata."""
    table_fqn = old["entityLink"].strip("<>").split("::")[2]
    spelled = om_column(table_fqn, column, token)
    if spelled is None:
        return None
    old_name, new_name = own_names(name)[1], own_names(name)[0]
    old_row = read(old_name) if is_own_row(read(old_name)) else None
    new_row = read(new_name)
    if new_row is None:                      # the own row of the column rule, with what the old one had
        body = {"name": new_name, "entityType": "COLUMN", "testPlatforms": ["dbt"]}
        for key in ("description", "testPlatforms", "supportedServices", "dataQualityDimension",
                    "parameterDefinition"):
            if (old_row or {}).get(key):
                body[key] = old_row[key]
        if old_row and (old_row.get("displayName") or old_name) != old_name:
            body["displayName"] = old_row["displayName"]
        body.setdefault("description", OWN_ROW_NOTE)
        new_row = send("POST", "/dataQuality/testDefinitions", token, body)
    if new is None:                          # OpenMetadata refuses a new test case on a switched-off row:
        if new_row.get("enabled") is False:  # (a move stopped half-way) on for a moment
            send("PATCH", f"/dataQuality/testDefinitions/{new_row['id']}", token,
                 [{"op": "replace", "path": "/enabled", "value": True}], "application/json-patch+json")
        body = {"name": name, "entityLink": f"<#E::table::{table_fqn}::columns::{spelled}>",
                "testDefinition": new_name}
        for key in ("description", "displayName", "parameterValues"):
            if old.get(key):
                body[key] = old[key]
        new = send("POST", "/dataQuality/testCases", token, body)
        last = old.get("testCaseResult") or {}
        if last.get("testCaseStatus") and last.get("timestamp"):     # its last result shows until the next one
            keep = {k: last[k] for k in ("timestamp", "testCaseStatus", "result", "testResultValue") if last.get(k)}
            try:
                send("POST", "/dataQuality/testCases/testCaseResults/"
                     + urllib.parse.quote(new["fullyQualifiedName"], safe=""), token, keep)
            except urllib.error.HTTPError:
                pass                         # only the last result; the next run sends a new one
    off = (old_row or {}).get("enabled") is False or new_row.get("enabled") is False
    if off:
        send("PATCH", f"/dataQuality/testDefinitions/{new_row['id']}", token,
             [{"op": "replace", "path": "/enabled", "value": False}], "application/json-patch+json")
    problem = remove_case(old["id"], token)
    if problem:
        raise RuntimeError(f"its test case on the table could not be removed ({problem})")
    if old_row:
        call("DELETE", f"/dataQuality/testDefinitions/{old_row['id']}?hardDelete=true&recursive=true", token)
    return (f"Rule {name} now hangs on the column {spelled} of {table_fqn.split('.')[-1]} in OpenMetadata "
            f"(before: on the table){' - it stays switched off' if off else ''}. "
            "The lineage shows its result on that column.")


def move_rules_to_columns(token):
    """Rules on one column that still hang on the table in OpenMetadata (sent before rules went to their
    column) are moved to the column. One line per moved rule; a rule that cannot be moved stays as it is."""
    wanted = column_rules()
    if not wanted:
        return
    cases = live_cases(token, "testDefinition,testCaseResult")
    read = definition_reader(token)
    for name, column in wanted.items():
        mine = [c for c in cases.get(name, []) if (c.get("testDefinition") or {}).get("name") in own_names(name)]
        old = [c for c in mine if link_column(c) is None]
        new = [c for c in mine if link_column(c) is not None]
        if len(old) != 1 or len(new) > 1:
            continue
        try:
            line = move_rule_to_column(name, column, old[0], new[0] if new else None, read, token)
            if line:
                print(line)
        except Exception as e:               # this rule stays on the table; the next run tries again
            print(f"Rule {name} could not be moved to its column {column} in OpenMetadata "
                  f"({type(e).__name__}: {str(e)[:150]}) - it stays on the table.")


def definition_reader(token):
    """name -> the test definition of the Test Library / None (not found); one call per name, remembered."""
    known = {}

    def read(name):
        if name not in known:
            try:
                known[name] = call("GET", "/dataQuality/testDefinitions/name/"
                                   + urllib.parse.quote(name, safe=""), token)
            except urllib.error.HTTPError as e:
                if e.code != 404:
                    raise
                known[name] = None
        return known[name]
    return read


def definition_switch(read):
    """name -> True / False (the Test Library switch) / None (not found)."""
    def enabled(name):
        d = read(name)
        return None if d is None else d.get("enabled") is not False
    return enabled


def switch_rules(cases, definition_enabled, rules, directory=None, token=None):
    """Switch rule files from OpenMetadata off / on again:
      off - its own row in the Test Library, or the test definition it was made from, is switched off
            there, or the description of its test case starts with DISABLE;
      on  - none of that any more, and the sync had switched it off itself ("-- disabled_by: openmetadata").
    The file stays; dbt skips it ({{ config(enabled=false ...) }}). One line per switched-off rule."""
    files = rules.RuleFiles(Path(directory or RULES_DIR))
    for name, path in openmetadata_rule_files(directory).items():
        text = path.read_text(encoding="utf-8")
        head = header_of(text, rules)
        enabled_now = rules.parse_file(name, text)["enabled"]
        ours = head.get("disabled_by", "").lower().startswith(CREATED_BY)
        case = cases.get(name)
        if case is not None and case.get("deleted"):
            case = None
        reasons = []
        own = head.get("test_definition") or DEFINITION_OF_TYPE.get(head.get("rule_type", "").lower())
        current = ((case or {}).get("testDefinition") or {}).get("name")
        for definition in dict.fromkeys(d for d in (own, current, *own_names(name)) if d):
            if definition_enabled(definition) is False and definition in own_names(name):
                reasons.append("its own row in the Test Library is switched off")
            elif definition_enabled(definition) is False:
                reasons.append(f"its test definition {plain_text(definition)} is switched off in the Test Library")
        if case is not None and wants_disable(case):
            reasons.append("the description of its test case starts with DISABLE")
        why = "; ".join(reasons)
        if reasons and case is not None and token:
            try:
                show_switched_off(case, why, token)
            except Exception as e:           # only the sign in the tool; the rule is switched off anyway
                print(f"Rule {name}: 'switched off' could not be shown in OpenMetadata ({type(e).__name__}).")
        if reasons and enabled_now:
            text = rules.set_enabled(without_header(text, "disabled_by"), False)
            files.write(name, with_header(text, "disabled_by", f"{CREATED_BY} ({why})"))
            print(f"Rule {name} SWITCHED OFF ({why}) - the rule file is kept, dbt does not run it.")
        elif reasons:
            print(f"Rule {name} is switched off ({why}) - not run.")
        elif not enabled_now and ours:
            files.write(name, rules.set_enabled(without_header(text, "disabled_by"), True))
            print(f"Rule {name} SWITCHED ON again (switched on in OpenMetadata) - dbt runs it again.")
        elif not enabled_now:
            print(f"Rule {name} is switched off on the Rules page of the upload app - not run.")


def mark_seen(token):
    """Remember the rules whose dbt test case is in OpenMetadata now (called after a push)."""
    files = openmetadata_rule_files()
    cases = dbt_cases_by_name(token)
    seen, _ = load_seen()
    read = definition_reader(token)
    there = {}
    for name in files:
        case = cases.get(name)
        if case is not None and not case.get("deleted"):
            there[name] = case
            seen.setdefault(name, {"seen_at": time.strftime("%Y-%m-%d %H:%M:%S")})
            try:                             # its own switch in the Test Library can be clicked from now on
                if unlock_switch(name, read, token, case):
                    print(f"     Rule {name}: the switch of its own row in the Test Library can be used now.")
            except Exception as e:
                print(f"     Rule {name}: its switch in the Test Library could not be unlocked ({type(e).__name__}).")
            try:                             # a readable name on its own row
                display = name_own_row(name, files[name], case, read, token)
                if display:
                    print(f"     Rule {name}: its row in the Test Library is now shown as '{display}'.")
            except Exception as e:
                print(f"     Rule {name}: its row in the Test Library got no display name ({type(e).__name__}).")
            try:                             # the category of the rule it was made from (Data Dimensions)
                dimension = copy_dimension(name, files[name], read, token, case)
                if dimension:
                    print(f"     Rule {name}: its row in the Test Library now has the dimension '{dimension}'.")
            except Exception as e:
                print(f"     Rule {name}: its row in the Test Library got no dimension ({type(e).__name__}).")
    save_seen({name: seen[name] for name in seen if name in files})
    try:                                     # the Data Quality page counts each rule under its category
        fixed = count_by_dimension(there, token)
        if fixed:
            print(f"     {len(fixed)} rule(s) are now counted under their category on the Data Quality page "
                  f"(Data Dimensions): {', '.join(n.split('_', 1)[0] for n in fixed)}.")
    except Exception as e:
        print(f"     Data Dimensions of the Data Quality page not checked ({type(e).__name__}).")


def remove_deleted_rules(token):
    """Remove the rule files of rules the user deleted in OpenMetadata. A rule counts as deleted when
      - its test case is soft-deleted there, or
      - its test case is gone AND was seen there before (so a rule that was never pushed is kept), or
      - the description of its test case starts with DELETE.
    Only rule files with "-- created_by: openmetadata" are looked at."""
    files = openmetadata_rule_files()
    seen, had_state = load_seen()
    if not files:
        if not had_state or seen:
            save_seen({})
        return
    cases = dbt_cases_by_name(token)
    read = definition_reader(token)
    first_time = set() if had_state else tests_with_results()
    for name, path in files.items():
        case = cases.get(name)
        why = None
        if case is None:
            if name in seen:
                why = "its test case is not there any more"
            elif name in first_time:
                why = "its test case is not there any more; it has results from earlier runs"
            else:
                print(f"Rule {name} is not in OpenMetadata yet (its results were not sent so far) - kept.")
        elif case.get("deleted"):
            why = "its test case was deleted there"
        elif wants_delete(case):
            why = f"its description starts with {DELETE_WORD}"
        else:
            seen.setdefault(name, {"seen_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        if why is None:
            continue
        try:
            path.unlink()
        except OSError as exc:
            print(f"Rule {name} was deleted in OpenMetadata ({why}) but its rule file could not be removed: {exc}")
            continue
        seen.pop(name, None)
        print(f"Rule {name} was deleted in OpenMetadata ({why}) - rule file removed.")
        if case is not None:                 # the left-over test case must not linger
            problem = remove_case(case["id"], token)
            if problem:
                print(f"  Its test case could not be removed in OpenMetadata ({problem}); "
                      "the next push removes it.")
        try:
            remove_own_definition(name, read, token)
        except Exception as e:
            print(f"  Its row in the Test Library could not be removed ({type(e).__name__}); delete it there.")
    save_seen({name: seen[name] for name in seen if (RULES_DIR / f"{name}.sql").exists()})


def main():
    try:
        with urllib.request.urlopen(om.OM + "/system/version", timeout=PING_SECONDS) as r:
            r.read()
    except (urllib.error.URLError, OSError):
        print("OpenMetadata is not running - no rules are read from it.")
        return
    token = om.token()

    if sys.argv[1:] == ["--seen"]:           # after a push: only remember which rules are there now
        mark_seen(token)
        return
    try:                                     # rules on one column that still hang on the table there
        move_rules_to_columns(token)
    except Exception as e:                   # must never stop the steps below (or dbt)
        print(f"Rules on one column not checked: {type(e).__name__}: {e}")
    try:                                     # rules deleted in OpenMetadata: their rule files go too
        remove_deleted_rules(token)
    except Exception as e:                   # must never stop the new rules below (or dbt)
        print(f"Deleted rules not checked: {type(e).__name__}: {e}")

    definition_of = definition_reader(token)
    definition_enabled = definition_switch(definition_of)
    if openmetadata_rule_files():            # switched off / on again in OpenMetadata (Test Library, DISABLE)
        try:
            sys.path.insert(0, str(om.ROOT))
            from upload_app.backend import rules
            switch_rules(dbt_cases_by_name(token), definition_enabled, rules, token=token)
        except Exception as e:               # must never stop the new rules below (or dbt)
            print(f"Switched-off rules not checked: {type(e).__name__}: {e}")

    # Test cases made in OpenMetadata use its own test types; the ones from dbt use the dbt types.
    rule_files = {p.stem for p in RULES_DIR.glob("*.sql")} if RULES_DIR.is_dir() else set()
    ui_definitions = {d["name"] for d in
                      get_all("/dataQuality/testDefinitions?limit=200&testPlatform=OpenMetadata", token)}
    ui_definitions |= KNOWN_DEFINITIONS
    cases = get_all("/dataQuality/testCases?limit=1000&fields=testDefinition", token)
    cases = [c for c in cases if f"::{om.SERVICE}." in c["entityLink"]
             and (c.get("testDefinition") or {}).get("name") in ui_definitions
             # not the test case of a dbt rule (its own row has the platform OpenMetadata too, see unlock_switch)
             and not is_dbt_case(c, rule_files)]

    # Rules written earlier whose original could not be deleted then: try again, never write a second file.
    state = load_state()
    by_id = {c["id"]: c for c in cases}
    done = set()
    for case_id in list(state):
        if case_id in by_id:
            done.add(case_id)
            why = remove_case(case_id, token)
            if why:
                print(f"Rule {state[case_id]['file']} is a dbt rule already, but its original test case "
                      f"'{state[case_id]['name']}' is still in OpenMetadata ({why}). Delete it there by hand.")
                continue
        del state[case_id]
    save_state(state)
    cases = [c for c in cases if c["id"] not in done]
    if not cases:
        print("No new rules in OpenMetadata.")
        return

    # Only now the slower part: the rule writer of the upload app and dbt's table list.
    sys.path.insert(0, str(om.ROOT))
    from upload_app.backend import rules
    from upload_app.backend.catalog import Catalog
    from remove_old_tests import dbt_test_names

    if not (om.TARGET / "manifest.json").exists() or not (om.TARGET / "catalog.json").exists():
        print(f"{len(cases)} test case(s) added in OpenMetadata are not turned into dbt rules yet: "
              "run .\\run_dbt.ps1 docs generate once (manifest.json / catalog.json are missing).")
        return
    dbt_tests = dbt_test_names(om.TARGET / "manifest.json")
    tables = rules.known_tables(Catalog(om.TARGET))
    files = rules.RuleFiles(om.ROOT / "dbt_project" / "tests" / "business_rules")

    written, skipped, off = [], [], []
    for case in sorted(cases, key=lambda c: (c.get("updatedAt") or 0, c["name"])):
        if case["name"] in dbt_tests:        # a dbt test after all
            continue
        table_name = link_parts(case)[1]
        if wants_disable(case):              # becomes a rule once the word is removed
            off.append(f"Switched off (description starts with DISABLE) - not turned into a dbt rule while "
                       f"it is: '{case['name']}' on {table_name}.")
            continue
        try:
            name, rule_type, why_off = convert(case, tables, files, rules, definition_enabled, definition_of)
        except Skip as why:
            skipped.append(f"Not turned into a dbt rule (left as it is in OpenMetadata): "
                           f"'{case['name']}' on {table_name} - {why}.")
            continue
        state[case["id"]] = {"name": case["name"], "file": name}
        save_state(state)                    # remembered before the delete: never a second file
        why = remove_case(case["id"], token)
        note = ""
        if why is None:
            del state[case["id"]]
            save_state(state)
        else:
            note = (f"  - its original test case '{case['name']}' could not be deleted in OpenMetadata "
                    f"({why}): delete it there by hand")
        if why_off:
            note += f"  - SWITCHED OFF ({why_off}): the file is kept, dbt does not run it"
        written.append(f"  {name}  ({table_name}, {rule_type}){note}")

    if written:
        word = "rule" if len(written) == 1 else "rules"
        print(f"{len(written)} new {word} from OpenMetadata (now in dbt_project\\tests\\business_rules):")
        for line in written:
            print(line)
    elif not skipped and not off:
        print("No new rules in OpenMetadata.")
    for line in skipped + off:
        print(line)


if __name__ == "__main__":
    try:
        main()
    except urllib.error.HTTPError as e:
        hint = f" - the token in {om.token_source()} is no longer valid" if e.code == 401 else ""
        print(f"Rules from OpenMetadata not read: it answered HTTP {e.code}{hint}.")
    except SystemExit as e:
        if isinstance(e.code, str):
            print(f"Rules from OpenMetadata not read: {e.code}")
    except Exception as e:      # must never stop dbt
        print(f"Rules from OpenMetadata not read: {type(e).__name__}: {e}")
    sys.exit(0)
