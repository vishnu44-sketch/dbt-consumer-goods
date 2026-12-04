"""Generic file check, driven by the column metadata of the source's BRZ_ table in Oracle.

A source is a dict (see backend/sources.py): {"id", "name", "format", "columns": [{"name", "type"
("text" | "number" | "date"), "max_length"?, "length_unit"?, "precision"?, "scale"?}, ...]}.
The upload check only looks at the FILE and its COLUMNS; row-level data quality (blanks,
codes like 'Yes' instead of 'Y', duplicate rows or keys, ...) is NOT checked here - dbt silver
repairs those rows or moves them to the SLV_*_REJECTED tables with a reason.

ERROR (file is REFUSED)     -> things that would break the bronze load: wrong/damaged file, empty
                               file, file too big, missing column, a value that does not fit its
                               Oracle column (not a number, not a date, text too long, number too large)
WARNING (can still be sent) -> the column layout differs a little: extra columns (ignored by the
                               loader) or columns in a different order (the loader reads by name)
"""

from __future__ import annotations

import difflib
import hashlib
import math
import re
import zipfile
from datetime import date, datetime, time
from pathlib import Path

import pandas as pd

MAX_FILE_MB = 25
MAX_FILE_BYTES = MAX_FILE_MB * 1024 * 1024
MAX_ITEMS_PER_CHECK = 20       # row-level items listed per check before "... and N more rows"
PREVIEW_ROWS = 10

ZIP_SIGNATURE = b"PK\x03\x04"
OLE_SIGNATURE = b"\xd0\xcf\x11\xe0"


# ---------------------------------------------------------------- small helpers

def file_sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def issue(check: str, row: int | None, column: str | None, message: str) -> dict:
    return {"check": check, "row": row, "column": column, "message": message}


def is_blank(v) -> bool:
    if v is None:
        return True
    if isinstance(v, float) and math.isnan(v):
        return True
    if v is pd.NaT:
        return True
    return False


def show(v, limit: int = 40) -> str:
    s = str(v)
    return s if len(s) <= limit else s[: limit - 3] + "..."


def json_safe(v):
    """Cell value -> something json.dumps accepts (dates as YYYY-MM-DD, NaN -> None)."""
    if is_blank(v):
        return None
    if isinstance(v, (pd.Timestamp, datetime)):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, time):
        return v.isoformat()
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):   # numpy scalar
        v = v.item()
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        if math.isinf(v):
            return str(v)
        return int(v) if v.is_integer() and abs(v) < 2**53 else v
    return str(v)


def number_limits(spec: dict) -> tuple[bool, float | None]:
    """NUMBER(12,2) -> (is_integer=False, max_abs=1e10); NUMBER(6) -> (True, 1e6); NUMBER -> (False, None)."""
    precision, scale = spec.get("precision"), spec.get("scale")
    is_int = scale == 0
    if precision is None:
        return is_int, None
    return is_int, 10.0 ** (int(precision) - int(scale or 0))


def text_too_long(text: str, spec: dict) -> bool:
    size = spec.get("max_length")
    if not size:
        return False
    length = len(text.encode("utf-8")) if spec.get("length_unit", "byte") == "byte" else len(text)
    return length > size


def normalise_column_name(name: str) -> str:
    return re.sub(r"[\s\-_.]+", "_", str(name).strip().lower()).strip("_")


# ---------------------------------------------------------------- result building

class Collector:
    """Collects errors per (check, column) group and limits long row lists; warnings as they come."""

    def __init__(self):
        self.errors: dict[tuple, list] = {}
        self.warnings: list[dict] = []

    def error(self, check, row, column, message):
        self.errors.setdefault((check, column), []).append(issue(check, row, column, message))

    def warn(self, check, column, message):
        self.warnings.append(issue(check, None, column, message))

    def finish(self) -> tuple[list, list]:
        errors = []
        for items in self.errors.values():
            errors.extend(_limit(items))
        return errors, list(self.warnings)


def _limit(items: list) -> list:
    row_items = [i for i in items if i["row"] is not None]
    if len(row_items) <= MAX_ITEMS_PER_CHECK:
        return items
    other = [i for i in items if i["row"] is None]
    first = row_items[:MAX_ITEMS_PER_CHECK]
    rest = len(row_items) - MAX_ITEMS_PER_CHECK
    return other + first + [issue(first[0]["check"], None, first[0]["column"],
                                  f"... and {rest} more rows")]


def empty_result(source: dict) -> dict:
    expected = [c["name"] for c in source["columns"]]
    return {
        "status": "REFUSED",
        "errors": [],
        "warnings": [],
        "columns": {"expected": expected, "matched": [], "missing": list(expected), "extra": []},
        "summary": {"rows": 0, "min_date": None, "max_date": None, "columns": [], "preview": []},
    }


def set_status(result: dict) -> dict:
    result["status"] = "REFUSED" if result["errors"] else ("WARNING" if result["warnings"] else "OK")
    return result


def refuse(source: dict, check: str, message: str) -> dict:
    result = empty_result(source)
    result["errors"].append(issue(check, None, None, message))
    return result


# ---------------------------------------------------------------- the checks

def check_file_type(path: Path, fmt: str) -> tuple[str, str] | None:
    """Returns (check, message) if the file is not a real .xlsx, else None."""
    ext = path.suffix.lower()
    if ext != f".{fmt}":
        return "file_type", (f"This is a '{ext or 'no extension'}' file. Please upload an Excel "
                             f".{fmt} file (in Excel: File > Save As > Excel Workbook).")
    with open(path, "rb") as f:
        head = f.read(8)
    if head.startswith(ZIP_SIGNATURE):
        return None
    if head.startswith(OLE_SIGNATURE):
        return "file_type", ("This file is password protected or saved in the old .xls format. "
                             "Remove the password and save it as Excel Workbook (.xlsx).")
    return "file_type", ("This file is not a real Excel file - it looks like a CSV or text file that "
                         "was renamed to .xlsx. Open it in Excel and save it as Excel Workbook (.xlsx).")


def read_sheet(path: Path) -> pd.DataFrame:
    """Read the first sheet like the loader does, but keep every cell as it is (dtype=object)."""
    return pd.read_excel(path, sheet_name=0, dtype=object, engine="openpyxl")


def check_columns(source: dict, file_columns: list[str], c: Collector) -> dict:
    """Compare the header row with the expected columns.

    The loader picks the columns by their EXACT name (df[[...]]), so a column that differs only in
    upper/lower case, spaces or underscores cannot be read: it counts as missing, with a rename hint.
    Extra columns and a different column order do not matter to the loader -> warnings only.
    """
    expected = [x["name"] for x in source["columns"]]
    matched = [x for x in expected if x in file_columns]
    missing = [x for x in expected if x not in file_columns]
    extra = [x for x in file_columns if x not in expected]

    renamed = {}   # extra column -> missing column it looks like
    for m in missing:
        best, best_ratio, same_name = None, 0.0, False
        for e in extra:
            if e in renamed:
                continue
            if normalise_column_name(e) == normalise_column_name(m):
                best, same_name = e, True
                break
            ratio = difflib.SequenceMatcher(None, e.lower(), m.lower()).ratio()
            if ratio >= 0.8 and ratio > best_ratio:
                best, best_ratio = e, ratio
        if best and same_name:
            renamed[best] = m
            c.error("header", None, m,
                    f"Column '{best}' looks like '{m}' - rename it to exactly '{m}'. The pipeline "
                    "reads columns by their exact name, so upper/lower case, spaces and underscores "
                    "matter.")
        elif best:
            renamed[best] = m
            c.error("header", None, m, f"Column '{best}' looks like '{m}' - rename it to '{m}'")
        else:
            c.error("header", None, m, f"Column '{m}' is missing")
    for e in extra:
        if e in renamed:
            continue
        if e.startswith("Unnamed:"):
            c.warn("header", e, "A column without a header name will be ignored")
        else:
            c.warn("header", e, f"Column '{e}' is not used and will be ignored")

    in_file_order = [x for x in file_columns if x in expected]
    if not missing and in_file_order != expected:
        c.warn("column_order", None,
               "Columns are in a different order - this is fine, the pipeline reads them by name")
    return {"expected": expected, "matched": matched, "missing": missing, "extra": extra}


def check_cells(source: dict, df: pd.DataFrame, c: Collector, date_column: str | None):
    """Per-cell checks for values that the loader cannot put into the Oracle column.
    Blank cells are skipped (they load as NULL). Returns (min_date, max_date) of the date column."""
    dates_seen: list[pd.Timestamp] = []

    for spec in source["columns"]:
        name = spec["name"]
        if name not in df.columns:
            continue
        kind = spec["type"]
        is_int, max_abs = number_limits(spec) if kind == "number" else (False, None)

        for idx, v in enumerate(df[name].tolist()):
            row = idx + 2   # header is Excel row 1
            if is_blank(v):
                continue
            if kind == "number":
                _check_number(v, row, name, is_int, max_abs, c)
            elif kind == "date":
                ts = _check_date(v, row, name, c)
                if ts is not None and name == date_column:
                    dates_seen.append(ts)
            else:
                text = str(v)
                if text_too_long(text, spec):
                    c.error("text_length", row, name,
                            f"Row {row}: {name} is too long ({len(text)} characters, "
                            f"the limit is {spec['max_length']})")

    if not dates_seen:
        return None, None
    return min(dates_seen).strftime("%Y-%m-%d"), max(dates_seen).strftime("%Y-%m-%d")


def _check_number(v, row, name, is_int, max_abs, c: Collector):
    if isinstance(v, bool):
        num = float(v)
    elif isinstance(v, (int, float)) or (hasattr(v, "item") and not isinstance(v, str)):
        num = float(v)
    elif isinstance(v, str):
        if not v.strip():
            c.error("number_format", row, name,
                    f"Row {row}: {name} contains only spaces - clear the cell or enter a number")
            return
        try:
            num = float(v)
        except ValueError:
            c.error("number_format", row, name, f"Row {row}: '{show(v)}' in {name} is not a number")
            return
        if is_int:
            try:
                int(v)     # the loader does int(value)
            except ValueError:
                c.error("number_format", row, name,
                        f"Row {row}: '{show(v)}' in {name} is not a whole number")
                return
    else:   # a date or time typed into a number column
        c.error("number_format", row, name, f"Row {row}: '{show(json_safe(v))}' in {name} is not a number")
        return
    if math.isnan(num) or math.isinf(num):
        c.error("number_format", row, name, f"Row {row}: '{show(v)}' in {name} is not a number")
    elif max_abs is not None and abs(num) >= max_abs:
        c.error("number_format", row, name,
                f"Row {row}: {show(v)} in {name} is too large for the database column")


def _check_date(v, row, name, c: Collector) -> pd.Timestamp | None:
    if isinstance(v, (pd.Timestamp, datetime, date)) and not isinstance(v, bool):
        try:
            return pd.Timestamp(v)
        except Exception:
            c.error("date_format", row, name, f"Row {row}: '{show(v)}' in {name} is not a valid date")
            return None
    if isinstance(v, str):
        if not v.strip():
            c.error("date_format", row, name,
                    f"Row {row}: {name} contains only spaces - clear the cell or enter a date")
            return None
        try:
            ts = pd.Timestamp(v)     # the loader does pd.Timestamp(value)
        except Exception:
            ts = None
        if ts is None or pd.isna(ts):
            c.error("date_format", row, name, f"Row {row}: '{show(v)}' in {name} is not a date")
            return None
        return ts
    # a plain number or a time-only cell in a date column
    c.error("date_format", row, name, f"Row {row}: '{show(json_safe(v))}' in {name} is not a date")
    return None


def first_date_column(source: dict) -> str | None:
    return next((x["name"] for x in source["columns"] if x["type"] == "date"), None)


def run_validation(path, source: dict, date_column: str | None = None) -> dict:
    """Check one file against one source definition. Returns the CheckResult body.
    min_date / max_date come from `date_column` (default: the first date column)."""
    path = Path(path)
    date_column = date_column or first_date_column(source)
    try:
        size = path.stat().st_size
    except OSError:
        return refuse(source, "file_open", "The file could not be found or opened.")
    if size == 0:
        return refuse(source, "empty_file", "The file is empty (0 bytes).")
    if size > MAX_FILE_BYTES:
        return refuse(source, "file_size",
                      f"The file is too big ({size / 1024 / 1024:.1f} MB). The limit is {MAX_FILE_MB} MB.")

    bad_type = check_file_type(path, source.get("format") or "xlsx")
    if bad_type:
        return refuse(source, *bad_type)

    try:
        df = read_sheet(path)
    except (zipfile.BadZipFile, KeyError, ValueError, OSError, EOFError) as exc:
        return refuse(source, "file_open",
                      "The file cannot be opened - it may be damaged or not a real Excel workbook. "
                      f"Open it in Excel and save it again. ({type(exc).__name__})")
    except Exception as exc:   # anything else openpyxl may raise on a broken file
        return refuse(source, "file_open",
                      f"The file cannot be opened - it may be damaged. ({type(exc).__name__}: {show(exc, 120)})")

    df.columns = [str(x) for x in df.columns]
    # The loader keeps all rows (even blank ones in the middle); trailing blank rows are trimmed by pandas.
    row_count = len(df)

    c = Collector()
    columns = check_columns(source, list(df.columns), c)

    if row_count == 0:
        c.error("empty_file", None, None, "The file has a header row but no data rows.")
        min_date = max_date = None
    else:
        min_date, max_date = check_cells(source, df, c, date_column)

    errors, warnings = c.finish()
    preview = [{k: json_safe(v) for k, v in rec.items()}
               for rec in df.head(PREVIEW_ROWS).to_dict("records")]
    result = {
        "status": "OK",
        "errors": errors,
        "warnings": warnings,
        "columns": columns,
        "summary": {"rows": row_count, "min_date": min_date, "max_date": max_date,
                    "columns": list(df.columns), "preview": preview},
    }
    return set_status(result)
