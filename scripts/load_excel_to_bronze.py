"""Load the files in input_data/ into the BRZ_* (bronze) tables in Oracle.

Bronze is the landing layer: rows are loaded exactly as they are in the file,
bad rows included. Cleaning happens later, in dbt (silver / gold).

How it works (no code change needed for a new table):
  * The TABLE STRUCTURE COMES FROM THE DATABASE. Every table named BRZ_* in your own
    schema is found (USER_TABLES / USER_TAB_COLUMNS) and loaded from
    input_data/<id>.xlsx (or <id>.csv), where <id> = table name without BRZ_, in lower case.
    Example: BRZ_SALES_ORDERS <- input_data/sales_orders.xlsx
  * The table is kept as it is: it is emptied (TRUNCATE, or DELETE if that fails) and
    reloaded. Columns are read BY NAME and converted by their Oracle data type.
    LOADED_AT is filled by its default (SYSTIMESTAMP).
  * A file missing a table column fails that table; extra file columns are ignored.
  * BOOTSTRAP: the 5 demo tables in TABLES are created first if they do not exist yet
    (fresh schema). No table is ever dropped, and only BRZ_* tables are touched.
"""

import os
import sys
import time
from pathlib import Path

import oracledb
import pandas as pd
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
INPUT_DIR = ROOT / "input_data"
load_dotenv(ROOT / ".env")

PREFIX = "BRZ_"
IGNORED_FILES = {"planted_issues.csv"}      # documentation of the planted bad rows, not a source
BATCH_SIZE = 1000

# Bootstrap DDL only: used to CREATE one of these 5 tables when it does not exist yet.
# When the table exists, its structure is read from the database instead.
# Format: file id -> (Oracle table, column definitions). Everything is nullable:
# bronze keeps bad data as it arrives.
TABLES = {
    "products": ("BRZ_PRODUCTS", [
        ("sku_id", "VARCHAR2(20)"),
        ("product_name", "VARCHAR2(100)"),
        ("category", "VARCHAR2(50)"),
        ("pack_size", "VARCHAR2(30)"),
        ("mrp", "NUMBER(12,2)"),
        ("shelf_life_days", "NUMBER(6)"),
        ("is_active", "VARCHAR2(10)"),
    ]),
    "distributors": ("BRZ_DISTRIBUTORS", [
        ("distributor_id", "VARCHAR2(20)"),
        ("distributor_name", "VARCHAR2(100)"),
        ("region", "VARCHAR2(20)"),
        ("city", "VARCHAR2(50)"),
        ("email", "VARCHAR2(150)"),
        ("is_active", "VARCHAR2(10)"),
    ]),
    "production_batches": ("BRZ_PRODUCTION_BATCHES", [
        ("batch_id", "VARCHAR2(20)"),
        ("plant_id", "VARCHAR2(10)"),
        ("sku_id", "VARCHAR2(20)"),
        ("mfg_date", "DATE"),
        ("expiry_date", "DATE"),
        ("qty_produced", "NUMBER(12)"),
        ("qty_rejected", "NUMBER(12)"),
    ]),
    "inventory": ("BRZ_INVENTORY", [
        ("warehouse_id", "VARCHAR2(10)"),
        ("sku_id", "VARCHAR2(20)"),
        ("batch_id", "VARCHAR2(20)"),
        ("snapshot_date", "DATE"),
        ("qty_on_hand", "NUMBER(12)"),
    ]),
    "sales_orders": ("BRZ_SALES_ORDERS", [
        ("order_id", "VARCHAR2(20)"),
        ("line_no", "NUMBER(6)"),
        ("distributor_id", "VARCHAR2(20)"),
        ("sku_id", "VARCHAR2(20)"),
        ("order_date", "DATE"),
        ("ship_date", "DATE"),
        ("qty", "NUMBER(12)"),
        ("unit_price", "NUMBER(12,2)"),
        ("discount_pct", "NUMBER(5,2)"),
    ]),
}

# Safety net: this script may only ever create / empty BRZ_* tables.
assert all(t.startswith(PREFIX) for t, _ in TABLES.values())


class LoadError(Exception):
    """A table could not be loaded (message is shown to the user)."""


# ---------------------------------------------------------------- database

def connect(attempts=3):
    required = ["ORACLE_HOST", "ORACLE_PORT", "ORACLE_SERVICE", "ORACLE_USER", "ORACLE_PASSWORD"]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)}")
    dsn = f"{os.environ['ORACLE_HOST']}:{os.environ['ORACLE_PORT']}/{os.environ['ORACLE_SERVICE']}"
    for attempt in range(1, attempts + 1):
        try:
            return oracledb.connect(user=os.environ["ORACLE_USER"], password=os.environ["ORACLE_PASSWORD"],
                                    dsn=dsn, tcp_connect_timeout=15)
        except oracledb.Error as exc:
            if attempt == attempts:
                sys.exit(f"Could not connect to Oracle after {attempts} attempts: {exc}")
            print(f"  Connect attempt {attempt} failed ({str(exc).splitlines()[0]}) - retrying ...")
            time.sleep(5 * attempt)


def brz_tables(cur):
    """{TABLE_NAME: [(COLUMN_NAME, DATA_TYPE, DATA_SCALE, CHAR_LENGTH), ...]} for every BRZ_* table."""
    cur.execute("""
        SELECT c.table_name, c.column_name, c.data_type, c.data_scale, c.char_length
        FROM user_tab_columns c
        JOIN user_tables t ON t.table_name = c.table_name
        WHERE c.table_name LIKE 'BRZ!_%' ESCAPE '!'
        ORDER BY c.table_name, c.column_id""")
    tables = {}
    for table, column, dtype, scale, length in cur:
        tables.setdefault(table, []).append((column, dtype, scale, length))
    return tables


def bootstrap(cur, existing):
    """Create any of the 5 demo tables that does not exist yet. Never drops anything."""
    created = []
    for table, columns in TABLES.values():
        if table in existing:
            continue
        col_ddl = ",\n    ".join(f"{c} {t}" for c, t in columns)
        cur.execute(f"""
            CREATE TABLE {table} (
                {col_ddl},
                loaded_at TIMESTAMP DEFAULT SYSTIMESTAMP
            )""")
        created.append(table)
    return created


def empty_table(cur, table):
    try:
        cur.execute(f'TRUNCATE TABLE "{table}"')
    except oracledb.Error:
        cur.execute(f'DELETE FROM "{table}"')


# ---------------------------------------------------------------- files

def find_file(file_id):
    for ext in (".xlsx", ".csv"):
        path = INPUT_DIR / f"{file_id}{ext}"
        if path.is_file():
            return path
    return None


def source_files():
    """Top-level .xlsx / .csv files in input_data/ (archive folder and helper files ignored)."""
    return sorted(p for p in INPUT_DIR.iterdir()
                  if p.is_file() and p.suffix.lower() in (".xlsx", ".csv")
                  and p.name.lower() not in IGNORED_FILES and not p.name.startswith("~$"))


def is_text(dtype):
    return dtype in ("VARCHAR2", "NVARCHAR2", "CHAR", "NCHAR", "CLOB", "NCLOB", "VARCHAR")


def convert(val, dtype, scale):
    """One file value -> the Python value Oracle expects for this column type."""
    if val is None or (not isinstance(val, str) and pd.isna(val)) or (isinstance(val, str) and val == ""):
        return None
    if is_text(dtype):
        return str(val)
    if dtype == "NUMBER" and scale == 0:
        return int(val)
    if dtype in ("NUMBER", "FLOAT", "BINARY_FLOAT", "BINARY_DOUBLE"):
        return float(val)
    if dtype == "DATE" or dtype.startswith("TIMESTAMP"):
        return pd.Timestamp(val).to_pydatetime()
    return val


def read_rows(path, columns):
    """Read the file and return (rows in DB column order, extra file columns).

    columns = [(COLUMN_NAME, DATA_TYPE, DATA_SCALE, CHAR_LENGTH), ...] without LOADED_AT.
    File headers are matched to DB columns by name, ignoring case.
    """
    reader = pd.read_excel if path.suffix.lower() == ".xlsx" else pd.read_csv
    header = [str(h) for h in reader(path, nrows=0).columns]
    by_name = {h.upper(): h for h in header}

    missing = [c for c, *_ in columns if c not in by_name]
    if missing:
        raise LoadError(f"missing columns: {', '.join(c.lower() for c in missing)}")
    used = {by_name[c] for c, *_ in columns}
    extra = [h for h in header if h not in used]

    # Text columns are read as text, so codes like '007' keep their leading zeros.
    text_headers = {by_name[c]: str for c, dtype, *_ in columns if is_text(dtype)}
    df = reader(path, dtype=text_headers)
    df = df[[by_name[c] for c, *_ in columns]]

    rows = []
    for line_no, rec in enumerate(df.itertuples(index=False), start=2):
        try:
            rows.append([convert(val, dtype, scale) for (_, dtype, scale, _), val in zip(columns, rec)])
        except (ValueError, TypeError) as exc:
            raise LoadError(f"row {line_no}: {exc}") from exc
    return rows, extra


def insert_rows(cur, table, columns, rows):
    names = ", ".join(f'"{c}"' for c, *_ in columns)
    binds = ", ".join(f":{i}" for i in range(1, len(columns) + 1))
    sql = f'INSERT INTO "{table}" ({names}) VALUES ({binds})'
    for start in range(0, len(rows), BATCH_SIZE):
        cur.executemany(sql, rows[start:start + BATCH_SIZE])


# ---------------------------------------------------------------- main

def main():
    print("Loading the files in input_data\\ into Oracle BRONZE (BRZ_*) tables")
    print("(table structure comes from the database; each table is emptied and reloaded)\n")
    notes, failures = [], []
    all_ok = True
    loaded_tables = 0

    with connect() as conn, conn.cursor() as cur:
        tables = brz_tables(cur)
        created = bootstrap(cur, tables)
        for table in created:
            notes.append(f"{table} did not exist - created from the bootstrap definition")
        if created:
            tables = brz_tables(cur)

        # The 5 demo tables first (in their usual order), then any other BRZ_ table A-Z.
        demo = [t for t, _ in TABLES.values()]
        order = [t for t in demo if t in tables] + sorted(t for t in tables if t not in demo)

        print(f"  {'File':<26} {'Oracle table':<24} {'File rows':>10} {'Oracle rows':>12}  Check")
        print(f"  {'-'*26} {'-'*24} {'-'*10} {'-'*12}  -----")
        for table in order:
            file_id = table[len(PREFIX):].lower()
            path = find_file(file_id)
            if path is None:
                print(f"  {file_id + '.xlsx':<26} {table:<24} {'-':>10} {'-':>12}  skipped (no file)")
                continue
            columns = [c for c in tables[table] if c[0] != "LOADED_AT"]
            try:
                rows, extra = read_rows(path, columns)
                if extra:
                    notes.append(f"{path.name}: extra columns ignored: {', '.join(extra)}")
                empty_table(cur, table)
                insert_rows(cur, table, columns, rows)
                conn.commit()
                cur.execute(f'SELECT COUNT(*) FROM "{table}"')
                loaded = cur.fetchone()[0]
            except (LoadError, oracledb.Error) as exc:
                conn.rollback()
                all_ok = False
                msg = str(exc).splitlines()[0]
                failures.append(f"{table} <- {path.name}: {msg}")
                print(f"  {path.name:<26} {table:<24} {'-':>10} {'-':>12}  FAILED")
                continue
            ok = loaded == len(rows)
            all_ok &= ok
            loaded_tables += 1
            print(f"  {path.name:<26} {table:<24} {len(rows):>10,} {loaded:>12,}  {'OK' if ok else 'MISMATCH'}")

    # Files that have no BRZ_ table to go into.
    table_ids = {t[len(PREFIX):].lower() for t in tables}
    for path in source_files():
        if path.stem.lower() not in table_ids:
            notes.append(f"{path.name}: no table {PREFIX}{path.stem.upper()} in the database - file not loaded")

    print()
    for msg in failures:
        print(f"  FAILED  {msg}")
    for msg in notes:
        print(f"  Note:   {msg}")
    if failures or notes:
        print()
    if not all_ok:
        sys.exit(f"Bronze load had problems ({loaded_tables} table(s) loaded) - check the output above.")
    print(f"All {loaded_tables} BRZ tables with a file loaded. Row counts match the files exactly.")


if __name__ == "__main__":
    main()
