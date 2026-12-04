"""FILE PRE-CHECK: compare the columns of every input file with the BRZ_* tables in Oracle.

Runs before anything is loaded (step 2 of run_demo.ps1).
  * The expected columns come from the database (USER_TAB_COLUMNS of every BRZ_* table,
    without LOADED_AT) - the same rule as scripts\\load_excel_to_bronze.py:
    input_data\\<id>.xlsx (or .csv) -> BRZ_<ID>, column names match ignoring upper/lower case.
  * Only the header row of each file is read.
  * Result FAILED if a file misses a column or cannot be opened (not a real .xlsx, damaged).
    A file without a table, or a table without a file, is only a note (the loader skips them).
  * A coloured Excel report is written to logs\\precheck\\ and mailed to the recipients
    in MAIL_RECIPIENTS (success or failure mail, see scripts\\mailer.py).

Exit code 0 = OK (pipeline continues), 1 = FAILED (pipeline stops). Mail problems never change it.

Usage:  .venv\\Scripts\\python.exe scripts\\precheck_files.py [--input-dir DIR] [--no-mail]
"""

import argparse
import html
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import pandas as pd
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mailer                                                          # noqa: E402
from load_excel_to_bronze import IGNORED_FILES, PREFIX, TABLES, brz_tables, connect  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
REPORT_DIR = ROOT / "logs" / "precheck"

GREEN = ("C6EFCE", "006100")
RED = ("FFC7CE", "9C0006")
YELLOW = ("FFEB9C", "9C5700")


# ---------------------------------------------------------------- checking

def expected_columns(cur):
    """{TABLE: [COLUMN, ...]} for every BRZ_* table, without LOADED_AT.

    One of the 5 demo tables that does not exist yet is checked against its bootstrap
    definition, because the loader creates it from that definition.
    """
    tables = {t: [c for c, *_ in cols if c != "LOADED_AT"] for t, cols in brz_tables(cur).items()}
    for table, cols in TABLES.values():
        tables.setdefault(table, [c.upper() for c, _ in cols])
    return tables


def find_file(input_dir, file_id):
    for ext in (".xlsx", ".csv"):
        path = input_dir / f"{file_id}{ext}"
        if path.is_file():
            return path
    return None


def source_files(input_dir):
    return sorted(p for p in input_dir.iterdir()
                  if p.is_file() and p.suffix.lower() in (".xlsx", ".csv")
                  and p.name.lower() not in IGNORED_FILES and not p.name.startswith("~$"))


def read_header(path):
    """Header row of the file as a list of strings (raises ValueError with a clear reason)."""
    if path.suffix.lower() == ".xlsx":
        if not zipfile.is_zipfile(path):
            raise ValueError("not a real .xlsx file (renamed CSV, old .xls, password-protected or damaged)")
        reader = pd.read_excel
    else:
        reader = pd.read_csv
    try:
        return [str(h) for h in reader(path, nrows=0).columns]
    except Exception as exc:
        raise ValueError(f"cannot be opened: {str(exc).splitlines()[0] if str(exc) else type(exc).__name__}")


def check_file(path, table, columns):
    """Compare one file with its table (loader rule: same name, upper/lower case ignored)."""
    res = {"file": path.name, "id": path.stem.lower(), "table": table, "expected": columns,
           "found": [], "missing": [], "extra": [], "error": None}
    try:
        header = read_header(path)
    except ValueError as exc:
        res.update(status="FAILED", missing=list(columns), error=str(exc))
        return res
    by_name = {h.upper(): h for h in header}
    res["found"] = [c for c in columns if c in by_name]
    res["missing"] = [c for c in columns if c not in by_name]
    used = {by_name[c] for c in res["found"]}
    res["extra"] = [h for h in header if h not in used]
    res["status"] = "FAILED" if res["missing"] else "OK"
    return res


def run_checks(cur, input_dir):
    tables = expected_columns(cur)
    demo = [t for t, _ in TABLES.values()]
    order = [t for t in demo if t in tables] + sorted(t for t in tables if t not in demo)
    results = []
    for table in order:
        file_id = table[len(PREFIX):].lower()
        path = find_file(input_dir, file_id)
        if path is None:
            results.append({"file": f"{file_id}.xlsx", "id": file_id, "table": table, "status": "NO FILE",
                            "expected": tables[table], "found": [], "missing": [], "extra": [], "error": None})
        else:
            results.append(check_file(path, table, tables[table]))
    table_ids = {t[len(PREFIX):].lower() for t in tables}
    for path in source_files(input_dir):
        if path.stem.lower() not in table_ids:
            results.append({"file": path.name, "id": path.stem.lower(), "table": f"(no {PREFIX}{path.stem.upper()})",
                            "status": "NO TABLE", "expected": [], "found": [], "missing": [], "extra": [],
                            "error": None})
    return results


# ---------------------------------------------------------------- Excel report

def _fill(cell, colours, bold=False):
    bg, fg = colours
    cell.fill = PatternFill("solid", start_color=bg, end_color=bg)
    cell.font = Font(color=fg, bold=bold)


def _header(ws, row, names, widths):
    for i, (name, width) in enumerate(zip(names, widths), start=1):
        cell = ws.cell(row=row, column=i, value=name)
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", start_color="1F4E78", end_color="1F4E78")
        cell.alignment = Alignment(vertical="center")
        ws.column_dimensions[cell.column_letter].width = width
    ws.freeze_panes = ws.cell(row=row + 1, column=1)


def _title(ws, text, run_time):
    ws.cell(row=1, column=1, value=text).font = Font(bold=True, size=14)
    ws.cell(row=2, column=1, value=f"Run time: {run_time:%Y-%m-%d %H:%M:%S}").font = Font(italic=True, color="595959")


def _sheet_name(file_id, used):
    name = "".join(ch for ch in file_id if ch not in '[]:*?/\\')[:31] or "file"
    base, n = name, 1
    while name.lower() in used:
        n += 1
        name = f"{base[:31 - len(str(n)) - 1]}_{n}"
    used.add(name.lower())
    return name


STATUS_TEXT = {"OK": "OK", "FAILED": "FAILED", "NO FILE": "NO FILE (skipped)", "NO TABLE": "NO TABLE (not loaded)"}
STATUS_COLOUR = {"OK": GREEN, "FAILED": RED, "NO FILE": YELLOW, "NO TABLE": YELLOW}


def write_report(results, overall, run_time):
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    path = REPORT_DIR / f"file_check_report_{run_time:%Y%m%d_%H%M%S}.xlsx"
    wb = Workbook()

    ws = wb.active
    ws.title = "Summary"
    _title(ws, f"File check against the database - {overall}", run_time)
    names = ["File", "Table", "Result", "Columns expected", "Found", "Missing", "Extra", "Missing column names"]
    _header(ws, 4, names, [28, 28, 22, 17, 10, 10, 10, 60])
    row = 5
    for r in results:
        values = [r["file"], r["table"], STATUS_TEXT[r["status"]], len(r["expected"]), len(r["found"]),
                  len(r["missing"]), len(r["extra"]),
                  r["error"] or ", ".join(c.lower() for c in r["missing"])]
        if r["status"] in ("NO FILE", "NO TABLE"):
            values[3:7] = ["-", "-", "-", "-"]
            values[7] = "no file - the loader skips this table" if r["status"] == "NO FILE" \
                else "no BRZ_ table in the database - the file is not loaded"
        for col, value in enumerate(values, start=1):
            _fill(ws.cell(row=row, column=col, value=value), STATUS_COLOUR[r["status"]], bold=(col == 3))
        row += 1

    used = {"summary"}
    for r in results:
        if r["status"] not in ("OK", "FAILED"):
            continue
        ws = wb.create_sheet(_sheet_name(r["id"], used))
        _title(ws, f"{r['file']} -> {r['table']}: {r['status']}", run_time)
        _header(ws, 4, ["Column (database)", "In file?", "Status"], [32, 12, 22])
        row = 5
        if r["error"]:
            verb = "is " if r["error"].startswith("not ") else ""
            cell = ws.cell(row=3, column=1, value=f"Problem: the file {verb}{r['error']}")
            cell.font = Font(bold=True, color=RED[1])
        found = set(r["found"])
        for c in r["expected"]:
            ok = c in found
            for col, value in enumerate([c.lower(), "Yes" if ok else "No", "OK" if ok else "MISSING"], start=1):
                _fill(ws.cell(row=row, column=col, value=value), GREEN if ok else RED, bold=(col == 3 and not ok))
            row += 1
        for h in r["extra"]:
            for col, value in enumerate([h, "Yes (extra)", "Extra - ignored"], start=1):
                _fill(ws.cell(row=row, column=col, value=value), YELLOW)
            row += 1
    wb.save(path)
    return path


# ---------------------------------------------------------------- mail

def mail_body(results, ok, run_time, report_path):
    colour = {"OK": GREEN, "FAILED": RED, "NO FILE": YELLOW, "NO TABLE": YELLOW}
    rows_html, rows_text = [], []
    for r in results:
        missing = r["error"] or ", ".join(c.lower() for c in r["missing"]) or "-"
        if r["status"] == "NO FILE":
            missing = "no file - skipped"
        elif r["status"] == "NO TABLE":
            missing = "no table in the database - not loaded"
        bg, fg = colour[r["status"]]
        rows_html.append(
            f'<tr style="background:#{bg};color:#{fg}"><td style="padding:4px 10px">{html.escape(r["file"])}</td>'
            f'<td style="padding:4px 10px"><b>{STATUS_TEXT[r["status"]]}</b></td>'
            f'<td style="padding:4px 10px">{html.escape(missing)}</td></tr>')
        rows_text.append(f"  {r['file']:<28} {STATUS_TEXT[r['status']]:<22} {missing}")
    failed = [r for r in results if r["status"] == "FAILED"]
    checked = [r for r in results if r["status"] in ("OK", "FAILED")]
    if ok:
        intro = f"All {len(checked)} files have every column the database expects."
        nxt = "The pipeline continues: the files are loaded into the BRZ_* tables and dbt builds the rest."
    else:
        intro = f"{len(failed)} of {len(checked)} file(s) are missing columns the database expects."
        nxt = "The pipeline was stopped. Nothing was loaded. Fix the file(s) and run again."
    # New (extra) columns: not loaded, but the business must know about them.
    with_new = [r for r in checked if r["extra"]]
    new_html, new_text = "", ""
    if with_new:
        items_html, items_text = [], []
        for r in with_new:
            cols = ", ".join(r["extra"])
            alters = "; ".join(f"ALTER TABLE {r['table']} ADD ({c.lower()} VARCHAR2(100))" for c in r["extra"])
            items_html.append(
                f"<li><b>{html.escape(r['file'])}</b> has NEW column(s): <b>{html.escape(cols)}</b><br>"
                f"Not loaded, because the table {html.escape(r['table'])} has no such column.<br>"
                f"To load it, add it to the table, e.g.: <code>{html.escape(alters)}</code></li>")
            items_text.append(f"  {r['file']} has NEW column(s): {cols}\n"
                              f"    Not loaded, because the table {r['table']} has no such column.\n"
                              f"    To load it, add it to the table, e.g.: {alters}")
        new_html = ('<div style="background:#FFEB9C;color:#7F6000;padding:8px 12px;border:1px solid #E0C000">'
                    "<p><b>WARNING - new column(s) found (not loaded)</b></p>"
                    f"<ul>{''.join(items_html)}</ul>"
                    "<p>The pipeline continued with the known columns.</p></div>")
        new_text = ("WARNING - new column(s) found (not loaded):\n" + "\n".join(items_text)
                    + "\n  The pipeline continued with the known columns.\n\n")
    body_html = f"""<html><body style="font-family:Segoe UI,Arial,sans-serif;font-size:14px">
<p>File check before loading - {run_time:%Y-%m-%d %H:%M:%S}</p>
<p>{html.escape(intro)}</p>
{new_html}
<table style="border-collapse:collapse;border:1px solid #ccc">
<tr style="background:#1F4E78;color:#fff"><th style="padding:4px 10px;text-align:left">File</th>
<th style="padding:4px 10px;text-align:left">Result</th>
<th style="padding:4px 10px;text-align:left">Missing columns</th></tr>
{''.join(rows_html)}
</table>
<p><b>What happens next:</b> {html.escape(nxt)}</p>
<p>The attached Excel report ({html.escape(report_path.name)}) shows every column:
green = found, red = missing, yellow = extra (ignored).</p>
</body></html>"""
    body_text = (f"File check before loading - {run_time:%Y-%m-%d %H:%M:%S}\n\n{intro}\n\n"
                 + new_text
                 + "\n".join(rows_text)
                 + f"\n\nWhat happens next: {nxt}\n\nReport attached: {report_path.name}\n")
    return body_html, body_text


def send_report_mail(conn, results, ok, run_time, report_path):
    """Send the success / failure mail. Returns the line to print. Never raises."""
    try:
        checked = [r for r in results if r["status"] in ("OK", "FAILED")]
        failed = [r for r in results if r["status"] == "FAILED"]
        with_new = [r for r in checked if r["extra"]]
        if ok and with_new:
            subject = (f"WARNING: Pipeline check OK - {len(with_new)} file(s) have NEW columns (not loaded): "
                       + "; ".join(f"{r['file']}: {', '.join(r['extra'])}" for r in with_new))
        elif ok:
            subject = f"Pipeline check OK - all {len(checked)} files match the database"
        else:
            subject = f"Pipeline STOPPED - {len(failed)} file(s) have missing columns"
        mailer.ensure_tables(conn)
        to = mailer.get_recipients(conn, "success" if ok else "failure")
        body_html, body_text = mail_body(results, ok, run_time, report_path)
        res = mailer.send_mail(conn, subject, body_html, body_text, [report_path], to)
        return res["detail"]
    except Exception as exc:
        return f"Mail not sent: {type(exc).__name__}: {str(exc).splitlines()[0] if str(exc) else ''}"


# ---------------------------------------------------------------- main

def rel(path):
    try:
        return str(Path(path).relative_to(ROOT))
    except ValueError:
        return str(path)


def main():
    ap = argparse.ArgumentParser(description="Check the input files' columns against the BRZ_* tables.")
    ap.add_argument("--input-dir", default=str(ROOT / "input_data"), help="folder with the files (default input_data)")
    ap.add_argument("--no-mail", action="store_true", help="do not send / save a mail (for testing)")
    args = ap.parse_args()
    input_dir = Path(args.input_dir).resolve()
    if not input_dir.is_dir():
        sys.exit(f"Input folder not found: {input_dir}")

    run_time = datetime.now()
    print(f"Checking the columns of the files in {rel(input_dir)}\\ against the database (BRZ_* tables)")
    print("(only the header row is read; names must match, upper/lower case ignored)\n")

    with connect() as conn:
        with conn.cursor() as cur:
            results = run_checks(cur, input_dir)

        print(f"  {'File':<26} {'Oracle table':<24} {'Expected':>8} {'Found':>6} {'Missing':>8} {'Extra':>6}  Result")
        print(f"  {'-'*26} {'-'*24} {'-'*8} {'-'*6} {'-'*8} {'-'*6}  ------")
        for r in results:
            if r["status"] in ("NO FILE", "NO TABLE"):
                print(f"  {r['file']:<26} {r['table']:<24} {'-':>8} {'-':>6} {'-':>8} {'-':>6}  {STATUS_TEXT[r['status']]}")
            else:
                print(f"  {r['file']:<26} {r['table']:<24} {len(r['expected']):>8} {len(r['found']):>6} "
                      f"{len(r['missing']):>8} {len(r['extra']):>6}  {r['status']}")
        lines = []
        for r in results:
            if r["status"] == "FAILED":
                why = r["error"] or "missing columns: " + ", ".join(c.lower() for c in r["missing"])
                lines.append(f"  FAILED  {r['file']}: {why}")
        for r in results:
            if r["status"] in ("OK", "FAILED") and r["extra"]:
                lines.append(f"  Note:   {r['file']}: extra columns (ignored by the loader): {', '.join(r['extra'])}")
            elif r["status"] == "NO TABLE":
                lines.append(f"  Note:   {r['file']}: no table {PREFIX}{Path(r['file']).stem.upper()} "
                             "in the database - not loaded")
            elif r["status"] == "NO FILE":
                lines.append(f"  Note:   {r['table']}: no file {r['id']}.xlsx - the loader skips this table")
        if lines:
            print("\n" + "\n".join(lines))

        failed = [r for r in results if r["status"] == "FAILED"]
        checked = [r for r in results if r["status"] in ("OK", "FAILED")]
        ok = not failed
        overall = "OK" if ok else "FAILED"
        report = write_report(results, overall, run_time)
        print(f"\n  Report: {rel(report)}")

        if args.no_mail:
            print("  Mail:   not sent (--no-mail)")
        else:
            print(f"  Mail:   {send_report_mail(conn, results, ok, run_time, report)}")

    print()
    if ok:
        print(f"RESULT: OK - all {len(checked)} files match the database. The pipeline continues.")
        return 0
    print(f"RESULT: STOPPED - {len(failed)} file(s) have missing columns. Nothing was loaded. "
          "Fix the file(s) and run again.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
