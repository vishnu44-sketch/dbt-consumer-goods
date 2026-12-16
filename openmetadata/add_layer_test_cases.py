"""Add the BRONZE / SILVER / GOLD test cases of layer_test_cases.py to OpenMetadata in one go.

    python add_layer_test_cases.py                    add the test cases (like Add Test Case in the tool)
    python add_layer_test_cases.py --list             only print them (nothing is read from or sent to the tool)
    python add_layer_test_cases.py --dry-run          say what would be added, add nothing
    python add_layer_test_cases.py --layer bronze     only one layer: bronze, silver or gold
    python add_layer_test_cases.py --only NAME ...    only the test case(s) with this name
    python add_layer_test_cases.py --include-failing-bronze
                                                      also add the BRONZE test cases that FAIL on the demo data
    python add_layer_test_cases.py --excel            write docs/data_quality_test_cases.xlsx (for the manager)
    python add_layer_test_cases.py --remove           take the test cases out of the tool again
                                                      (also with --layer / --only / --dry-run)

After adding: trigger the pipeline. At its next run every test case becomes a dbt rule
(R00N_<name>..., see sync_rules_from_openmetadata.py), dbt runs it and the result is sent back.

Safe to run again - nothing is added twice. A test case is left out when
  * a test case with its name is in OpenMetadata already, or
  * the pipeline turned it into a rule already: a rule file in dbt_project/tests/business_rules has a
    description that starts with "<name>:", or OpenMetadata has the test case of that rule
    (R00N_<first 40 characters of the description>_<layer>).
(A rule you deleted in the tool is added again by the next run of this script.)

A BRONZE test case that fails on the demo data would hold back the tables built from that BRZ_ table.
It is not added by default: it is printed with the reason. --include-failing-bronze adds it too.
A test case whose table, column or test type is missing in OpenMetadata is reported in one line and left out.
The ingestion-bot token is read by om_tools.token() and never printed.
"""

import argparse
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path

import layer_test_cases as lib
import om_tools as om

RULES_DIR = om.ROOT / "dbt_project" / "tests" / "business_rules"
EXCEL_FILE = om.ROOT / "docs" / "data_quality_test_cases.xlsx"
MAX_NAME = 40                # the pipeline names the rule after the first 40 characters of the description
MAX_DESCRIPTION = 200        # longer descriptions are cut by the pipeline
BY_DEFAULT, WITH_OPTION = "Added by default", "Added only with --include-failing-bronze"


def call(method, path, token, body=None):
    data = json.dumps(body).encode("utf-8") if body is not None else None
    req = urllib.request.Request(om.OM + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=60) as r:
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


# --- the list ---------------------------------------------------------------------------------

def check_list():
    """Stop with one line when layer_test_cases.py has a mistake (so nothing half-right is sent)."""
    names = Counter(case["name"] for case in lib.CASES)
    slugs = Counter((rule_slug(case), lib.table_layer(case)) for case in lib.CASES)
    for case in lib.CASES:
        name, text = case["name"], lib.description(case)
        problem = None
        if case["no"] not in lib.MANAGER or lib.MANAGER[case["no"]]["status"] == "not_applicable":
            problem = f"its number {case['no']} is not a manager test case with rules"
        elif names[name] > 1:
            problem = "the name is used twice"
        elif not re.match(r"^[a-z][a-z0-9_]*$", name) or len(name) > MAX_NAME:
            problem = f"the name must be lower case letters, digits and _ (at most {MAX_NAME} characters)"
        elif case["type"] not in lib.TYPES:
            problem = f"the test type {case['type']} is not in TYPES"
        elif len(text) > MAX_DESCRIPTION or re.search(r"[{}*<>]", text):
            problem = f"the description is longer than {MAX_DESCRIPTION} characters or has one of {{ }} * < >"
        elif case["result"][0] not in ("pass", "fail"):
            problem = "the result must be pass or fail"
        elif slugs[(rule_slug(case), lib.table_layer(case))] > 1:
            problem = "another test case would get the same rule name"
        if problem:
            raise SystemExit(f"layer_test_cases.py: {name}: {problem}.")


def selected(args):
    cases = [case for case in lib.CASES if not args.layer or lib.layer_of(case) == args.layer]
    if args.only:
        unknown = [name for name in args.only if name not in {case["name"] for case in lib.CASES}]
        if unknown:
            raise SystemExit(f"No test case is named {', '.join(unknown)} (see --list).")
        cases = [case for case in cases if case["name"] in args.only]
    return cases


def status_of(case):
    return WITH_OPTION if lib.blocks_if_added(case) else BY_DEFAULT


def result_text(case, dated=False):
    kind, rows = case["result"]
    text = "Pass" if kind == "pass" else f"Fail ({rows} row{'' if rows == 1 else 's'})"
    return f"{text} - tested {lib.TESTED_ON}" if dated else text


def params_text(case):
    if case["type"] == lib.CUSTOM_SQL:
        return case["params"]["sqlExpression"]
    return ", ".join(f"{key} = {value}" for key, value in case["params"].items())


def print_list(cases):
    for layer in lib.LAYERS:
        rows = [case for case in cases if lib.layer_of(case) == layer]
        if not rows:
            continue
        print(f"\n{layer.upper()}  ({len(rows)} test cases)")
        for man in (man for man in lib.MANAGER_CASES if man["layer"] == layer):
            mine = [case for case in rows if case["no"] == man["no"]]
            if not mine and man["status"] != "not_applicable":
                continue
            print(f"  {man['no']}  {man['category']} - {man['test']}   [manager: {man['severity']}]"
                  + {"partly": "   PARTLY", "not_applicable": "   NOT APPLICABLE"}.get(man["status"], ""))
            if man["status"] != "covered":
                print(f"      {man['note']}")
            for case in mine:
                where = case["table"] + (f".{case['column']}" if case["column"] else "")
                mark = "" if status_of(case) == BY_DEFAULT else "   <- only with --include-failing-bronze"
                print(f"      {case['name']:<41} {where:<38} {lib.TYPES[case['type']]:<40} "
                      f"{result_text(case)}{mark}")
    counts = Counter(status_of(case) for case in cases)
    failing = [case["name"] for case in cases if lib.fails(case) and status_of(case) == BY_DEFAULT]
    print(f"\n{len(cases)} test cases: {counts[BY_DEFAULT]} added by default, "
          f"{counts[WITH_OPTION]} only with --include-failing-bronze. Results: demo data of {lib.TESTED_ON}.")
    if failing:
        print(f"SILVER / GOLD test cases that fail on the demo data (added, they turn the box 'dbt test' red): "
              f"{', '.join(failing)}")


# --- what is in OpenMetadata / in the rule files already ----------------------------------------

def clean(text):
    return " ".join(re.sub(r"<[^>]+>", " ", str(text or "")).split())


def rule_slug(case):
    """The middle part of the rule name the pipeline gives this test case: R00N_<this>_<layer of the table>
    (the same as _slug() of upload_app/backend/rules.py: the first 40 characters of the description)."""
    return re.sub(r"[^a-z0-9]+", "_", lib.description(case).lower()).strip("_")[:MAX_NAME].strip("_")


def already_there(token):
    """({test case name: table} of the test cases in the tool, [(description, rule name)] of the rule files)."""
    by_name, rule_files = {}, []
    for case in get_all("/dataQuality/testCases?limit=1000", token):
        if f"::{om.SERVICE}." in case["entityLink"]:
            by_name[case["name"]] = om.table_of(case)
    try:
        paths = sorted(RULES_DIR.glob("*.sql"))
    except OSError:
        paths = []
    for path in paths:
        try:
            lines = path.read_text(encoding="utf-8").splitlines()[:15]
        except (OSError, UnicodeDecodeError):
            continue
        for line in lines:
            m = re.match(r"^--\s*description\s*:\s*(.*)$", line.strip())
            if m:
                rule_files.append((clean(m.group(1)), path.stem))
    return by_name, rule_files


def found_as(case, by_name, rule_files):
    """Where this test case is already, or None:
      - a test case with its name (not turned into a rule yet),
      - a rule file whose description starts with "<name>:" (turned into a rule by the pipeline),
      - a test case named like that rule, R00N_<start of the description>_<layer> (its result was sent)."""
    if case["name"] in by_name:
        return f"test case {case['name']} on {by_name[case['name']]}"
    start = case["name"] + ":"
    rule = next((name for text, name in rule_files if text.startswith(start)), None)
    if rule:
        return f"rule {rule}"
    as_rule = re.compile(rf"^R\d{{3}}_{re.escape(rule_slug(case))}_{lib.table_layer(case)}$")
    return next((f"test case {name} on {table}" for name, table in by_name.items() if as_rule.match(name)), None)


# --- add ----------------------------------------------------------------------------------------

def om_tables(token):
    """{TABLE NAME: (fully qualified name, {column names})} of this service in OpenMetadata."""
    rows = get_all(f"/tables?limit=200&include=non-deleted&fields=columns&database={om.SERVICE}.ORCL", token)
    return {t["name"].upper(): (t["fullyQualifiedName"], {col["name"].lower() for col in t.get("columns") or []})
            for t in rows}


def definition_known(name, token, known={}):
    if name not in known:
        try:
            call("GET", "/dataQuality/testDefinitions/name/" + urllib.parse.quote(name, safe=""), token)
            known[name] = True
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
            known[name] = False
    return known[name]


def body_of(case, table_fqn):
    link = f"<#E::table::{table_fqn}" + (f"::columns::{case['column']}>" if case["column"] else ">")
    return {"name": case["name"], "description": lib.description(case), "entityLink": link,
            "testDefinition": case["type"],
            "parameterValues": [{"name": key, "value": str(value)} for key, value in case["params"].items()]}


def add(cases, args):
    token = om.token()
    tables = om_tables(token)
    by_name, rule_files = already_there(token)
    added, there, held, left_out = [], [], [], []
    for case in cases:
        name = case["name"]
        where = found_as(case, by_name, rule_files)
        if where:
            there.append(name)
            print(f"  already there  {name:<41} ({where})")
            continue
        if lib.blocks_if_added(case) and not args.include_failing_bronze:
            held.append(name)
            print(f"  NOT ADDED      {name:<41} {result_text(case)} on the demo data: as a BRONZE rule it would "
                  f"hold back the tables built from {case['table']}")
            continue
        table = tables.get(case["table"])
        problem = None
        if table is None:
            problem = f"the table {case['table']} is not in OpenMetadata"
        elif case["column"] and case["column"] not in table[1]:
            problem = f"{case['table']} has no column {case['column']} in OpenMetadata"
        elif not definition_known(case["type"], token):
            problem = (f"the test type '{lib.TYPES[case['type']]}' ({case['type']}) is not in the Test Library"
                       + (" - run create_test_library.py" if case["type"].startswith("cg") else ""))
        if problem is None and not args.dry_run:
            try:
                call("POST", "/dataQuality/testCases", token, body_of(case, table[0]))
            except urllib.error.HTTPError as e:
                if e.code == 409:
                    there.append(name)
                    print(f"  already there  {name:<41} (OpenMetadata has a test case with this name)")
                    continue
                if e.code == 401:
                    raise
                problem = f"OpenMetadata answered HTTP {e.code}: {clean(e.read().decode(errors='replace'))[:200]}"
        if problem:
            left_out.append(name)
            print(f"  LEFT OUT       {name:<41} {problem}")
            continue
        added.append(name)
        fail_note = f"   ({result_text(case)} on the demo data)" if lib.fails(case) else ""
        print(f"  {'would add' if args.dry_run else 'added    '}      {name:<41} on {case['table']}"
              + (f".{case['column']}" if case["column"] else "") + fail_note)
    word = "would be added" if args.dry_run else "added"
    print(f"\n{len(added)} test case(s) {word}, {len(there)} already there, "
          f"{len(held)} failing BRONZE test case(s) not added, {len(left_out)} left out.")
    if held:
        print("To add the failing BRONZE test cases too (they hold back tables until the data is fixed): "
              "--include-failing-bronze")
    red = [case["name"] for case in cases if case["name"] in added and lib.fails(case)
           and not lib.blocks_if_added(case)]
    if red:
        print(f"These fail on the demo data and will turn the box 'dbt test' red: {', '.join(red)}")
    if added and not args.dry_run:
        print("Now trigger the pipeline in Airflow: each test case becomes a dbt rule and gets its result.")


# --- remove -------------------------------------------------------------------------------------

def remove(cases, args):
    """Take the test cases of the list out of OpenMetadata again: the test case itself (not a rule yet) or
    the test case of its rule R00N_... (the pipeline then removes the rule file at its next run)."""
    token = om.token()
    in_tool = {c["name"]: c for c in get_all("/dataQuality/testCases?limit=1000", token)
               if f"::{om.SERVICE}." in c["entityLink"]}
    _, rule_files = already_there(token)
    removed = rules = missing = 0
    for case in cases:
        as_rule = re.compile(rf"^R\d{{3}}_{re.escape(rule_slug(case))}_{lib.table_layer(case)}$")
        names = [n for n in in_tool if n == case["name"] or as_rule.match(n)]
        rule = next((name for text, name in rule_files if text.startswith(case["name"] + ":")), None)
        for name in names:
            is_rule = name != case["name"]
            if not args.dry_run:
                call("DELETE", f"/dataQuality/testCases/{in_tool[name]['id']}?hardDelete=true&recursive=true", token)
            removed += 1
            rules += is_rule
            print(f"  {'would remove' if args.dry_run else 'removed':<14} {name:<41} on {om.table_of(in_tool[name])}"
                  + ("   (its rule file goes at the next pipeline run)" if is_rule else ""))
        if not names and rule:
            missing += 1
            print(f"  NOT REMOVED    {case['name']:<41} it is the rule file {rule}.sql and has no test case in the tool yet: "
                  f"trigger the pipeline once, then run --remove again")
        elif not names:
            missing += 1
            print(f"  not there      {case['name']}")
    print(f"\n{removed} test case(s) {'would be ' if args.dry_run else ''}removed, {missing} not there or not removed.")
    if rules and not args.dry_run:
        print("Now trigger the pipeline in Airflow: it removes the rule files of the removed rules.")


# --- the Excel file for the manager -----------------------------------------------------------

COLUMNS = [("No", 7), ("Category", 14), ("Manager's test case", 30), ("Our table", 26), ("Column(s)", 22),
           ("Rule used", 30), ("Parameters / SQL", 60), ("Severity (manager)", 12),
           ("What happens in our pipeline if it fails", 42), ("Result on current demo data", 22),
           ("Status", 44), ("Test case name", 42)]


def columns_text(case):
    if case["column"]:
        return case["column"]
    named = [str(value) for key, value in case["params"].items() if "column" in key.lower()]
    return ", ".join(named)


def status_text(case):
    man = lib.manager_of(case)
    return status_of(case) + (f". Partly: {man['note']}" if man["status"] == "partly" else "")


def sheet_rows(layer):
    """The rows of one layer sheet: the manager's cases in order, each with our test cases."""
    rows = []
    for man in (man for man in lib.MANAGER_CASES if man["layer"] == layer):
        mine = [case for case in lib.CASES if case["no"] == man["no"]]
        if not mine:
            rows.append([man["no"], man["category"], man["test"], "-", "-", "-", "-", man["severity"], "-", "-",
                         f"Not applicable: {man['note']}", "-"])
        for i, case in enumerate(mine, 1):
            rows.append([f"{man['no']}.{i}", man["category"], man["test"], case["table"], columns_text(case),
                         f"{lib.TYPES[case['type']]} ({case['type']})", params_text(case) or "-", man["severity"],
                         lib.IF_IT_FAILS[lib.table_layer(case)], result_text(case, dated=True),
                         status_text(case), case["name"]])
    return rows


def summary_counts():
    """{layer: {...}} - the numbers of the Summary sheet (also checked after writing the file)."""
    out = {}
    for layer in lib.LAYERS:
        cases = [case for case in lib.CASES if lib.layer_of(case) == layer]
        manager = [man for man in lib.MANAGER_CASES if man["layer"] == layer]
        out[layer] = {
            "manager": len(manager),
            "covered": sum(man["status"] == "covered" for man in manager),
            "partly": sum(man["status"] == "partly" for man in manager),
            "not_applicable": sum(man["status"] == "not_applicable" for man in manager),
            "cases": len(cases),
            "by_default": sum(status_of(case) == BY_DEFAULT for case in cases),
            "with_option": sum(status_of(case) == WITH_OPTION for case in cases),
            "pass": sum(not lib.fails(case) for case in cases),
            "fail": sum(lib.fails(case) for case in cases),
        }
    return out


def write_excel(path=EXCEL_FILE):
    from openpyxl import Workbook, load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    bold, fill = Font(bold=True), PatternFill("solid", fgColor="D9E1F2")
    wrap = Alignment(wrap_text=True, vertical="top")

    def header(sheet, row, titles):
        for col, title in enumerate(titles, 1):
            cell = sheet.cell(row=row, column=col, value=title)
            cell.font, cell.fill, cell.alignment = bold, fill, wrap

    book = Workbook()
    summary = book.active
    summary.title = "Summary"
    summary["A1"] = "Data quality test cases by layer (Bronze / Silver / Gold)"
    summary["A1"].font = Font(bold=True, size=14)
    summary["A2"] = (f"Results: demo data, tested on {lib.TESTED_ON}. "
                     "Made by openmetadata/add_layer_test_cases.py --excel from openmetadata/layer_test_cases.py.")
    titles = ["Layer", "Manager's test cases", "Covered", "Partly", "Not applicable", "Our test cases",
              "Added by default", "Added only with the option", "Pass on demo data", "Fail on demo data"]
    keys = ["manager", "covered", "partly", "not_applicable", "cases", "by_default", "with_option", "pass", "fail"]
    header(summary, 4, titles)
    counts = summary_counts()
    for row, layer in enumerate(lib.LAYERS, 5):
        summary.append([layer.capitalize()] + [counts[layer][key] for key in keys])
    summary.append(["Total"] + [sum(counts[layer][key] for layer in lib.LAYERS) for key in keys])
    for cell in summary[8]:
        cell.font = bold
    summary["A10"] = "Notes"
    summary["A10"].font = bold
    notes = lib.NOTES + [
        "'Added only with the option' = a BRONZE test case that fails on the demo data (the demo files have bad "
        "rows on purpose). It would hold back tables, so it is added only with --include-failing-bronze.",
        "'Result' = the real result of the rule in dbt on the demo data. The number is the rows the check "
        "returned (bad rows; 1 for a check on one total)."]
    for row, note in enumerate(notes, 11):
        cell = summary.cell(row=row, column=1, value=note)
        cell.alignment = wrap
        summary.merge_cells(start_row=row, start_column=1, end_row=row, end_column=len(titles))
        summary.row_dimensions[row].height = 48
    summary.column_dimensions["A"].width = 14
    for col in range(2, len(titles) + 1):
        summary.column_dimensions[get_column_letter(col)].width = 17
    summary.row_dimensions[4].height = 32

    for layer in lib.LAYERS:
        sheet = book.create_sheet(layer.capitalize())
        header(sheet, 1, [title for title, _ in COLUMNS])
        for row in sheet_rows(layer):
            sheet.append(row)
        for col, (_, width) in enumerate(COLUMNS, 1):
            sheet.column_dimensions[get_column_letter(col)].width = width
        for row in sheet.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = wrap
        sheet.freeze_panes = "A2"
    path.parent.mkdir(parents=True, exist_ok=True)
    book.save(path)

    # read it back: the file opens and its rows are the list
    book = load_workbook(path)
    for layer in lib.LAYERS:
        sheet = book[layer.capitalize()]
        names = [row[-1] for row in sheet.iter_rows(min_row=2, values_only=True) if row[-1] not in (None, "-")]
        expected = [case["name"] for man in lib.MANAGER_CASES if man["layer"] == layer
                    for case in lib.CASES if case["no"] == man["no"]]
        if names != expected:
            raise SystemExit(f"{path}: the sheet {layer.capitalize()} does not match the list - not usable.")
    total = sum(counts[layer]["cases"] for layer in lib.LAYERS)
    print(f"Written: {path}")
    print(f"  {total} test cases - " + ", ".join(
        f"{layer} {counts[layer]['cases']} ({counts[layer]['by_default']} by default, "
        f"{counts[layer]['with_option']} only with the option)" for layer in lib.LAYERS))


def main():
    parser = argparse.ArgumentParser(description="Add the BRONZE / SILVER / GOLD test cases to OpenMetadata.")
    parser.add_argument("--list", action="store_true", help="only print the test cases")
    parser.add_argument("--excel", action="store_true", help=f"write {EXCEL_FILE.name} in the folder docs")
    parser.add_argument("--dry-run", action="store_true", help="say what would be added (or removed), change nothing")
    parser.add_argument("--remove", action="store_true", help="take the test cases out of the tool again")
    parser.add_argument("--layer", choices=lib.LAYERS, help="only this layer")
    parser.add_argument("--only", nargs="+", metavar="NAME", help="only the test case(s) with this name")
    parser.add_argument("--include-failing-bronze", action="store_true",
                        help="also add the BRONZE test cases that fail on the demo data (they hold back tables)")
    args = parser.parse_args()
    check_list()
    if args.excel:
        write_excel()
        return
    cases = selected(args)
    if args.list:
        print_list(cases)
        return
    print(f"OpenMetadata: {om.OM}")
    if args.remove:
        remove(lib.CASES if not (args.layer or args.only) else cases, args)
        return
    add(cases, args)


if __name__ == "__main__":
    try:
        sys.stdout.reconfigure(errors="replace")
    except (AttributeError, ValueError):
        pass
    try:
        main()
    except urllib.error.HTTPError as e:
        hint = f" - the token in {om.token_source()} is no longer valid" if e.code == 401 else ""
        raise SystemExit(f"OpenMetadata answered HTTP {e.code}{hint}")
    except urllib.error.URLError as e:
        raise SystemExit(f"OpenMetadata is not reachable at {om.OM}: {e.reason}")
