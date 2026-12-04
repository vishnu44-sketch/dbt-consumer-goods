"""Show the demo results in Oracle: row counts per layer and a preview of the reports.

  - BRONZE (BRZ_*) vs SILVER rows: good rows (SLV_*) + rejected rows (SLV_*_REJECTED)
    and a balance check: bronze rows = good rows + rejected rows
  - rejected rows per rule (R001, R002, ...) and a few example rejected rows
  - planted bad rows (input_data/planted_issues.csv) vs rows rejected in silver
  - GOLD table row counts (DIM_* / FCT_* / RPT_*)
  - first rows of the 4 report tables

A table that dbt has not built yet is shown as "(not built yet)".
The password from .env is never printed.
"""

import csv
import os
import sys
import time
from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

import oracledb
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
load_dotenv(ROOT / ".env")
PLANTED_CSV = ROOT / "input_data" / "planted_issues.csv"
NOT_BUILT = "(not built yet)"
# Tables with soft-deleted rows (column IS_DELETED, filled in main): only rows with is_deleted = 'N' are current.
SOFT_DELETE = set()

# Excel file -> (bronze table, good silver table, rejected silver table)
SOURCES = {
    "products.xlsx": ("BRZ_PRODUCTS", "SLV_PRODUCTS", "SLV_PRODUCTS_REJECTED"),
    "distributors.xlsx": ("BRZ_DISTRIBUTORS", "SLV_DISTRIBUTORS", "SLV_DISTRIBUTORS_REJECTED"),
    "production_batches.xlsx": ("BRZ_PRODUCTION_BATCHES", "SLV_PRODUCTION_BATCHES",
                                "SLV_PRODUCTION_BATCHES_REJECTED"),
    "inventory.xlsx": ("BRZ_INVENTORY", "SLV_INVENTORY", "SLV_INVENTORY_REJECTED"),
    "sales_orders.xlsx": ("BRZ_SALES_ORDERS", "SLV_SALES_ORDERS", "SLV_SALES_ORDERS_REJECTED"),
}
# Columns shown for the example rejected rows (only the ones that exist in the table are used).
KEY_COLUMNS = {
    "SLV_PRODUCTS_REJECTED": ["sku_id", "product_name", "mrp"],
    "SLV_DISTRIBUTORS_REJECTED": ["distributor_id", "distributor_name", "email"],
    "SLV_PRODUCTION_BATCHES_REJECTED": ["batch_id", "sku_id", "mfg_date", "expiry_date",
                                       "qty_produced", "qty_rejected"],
    "SLV_INVENTORY_REJECTED": ["warehouse_id", "sku_id", "batch_id", "qty_on_hand"],
    "SLV_SALES_ORDERS_REJECTED": ["order_id", "line_no", "sku_id", "distributor_id", "qty", "unit_price"],
}
# Planted problems that silver repairs instead of rejecting the row.
REPAIRED_RULES = {"R008": "blank email -> email NULL, has_email = 'N' (row kept)",
                  "R009": "is_active 'Yes' / 'Active' -> 'Y' (row kept)"}
GOLD = ["DIM_DATE", "DIM_PRODUCT", "DIM_DISTRIBUTOR",
        "FCT_SALES", "FCT_PRODUCTION", "FCT_INVENTORY",
        "RPT_MONTHLY_SALES", "RPT_PRODUCTION_YIELD", "RPT_NEAR_EXPIRY_STOCK", "RPT_TOP_PRODUCTS"]


def connect():
    required = ["ORACLE_HOST", "ORACLE_PORT", "ORACLE_SERVICE", "ORACLE_USER", "ORACLE_PASSWORD"]
    missing = [k for k in required if not os.getenv(k)]
    if missing:
        sys.exit(f"Missing in .env: {', '.join(missing)}")
    dsn = f"{os.environ['ORACLE_HOST']}:{os.environ['ORACLE_PORT']}/{os.environ['ORACLE_SERVICE']}"
    for attempt in range(1, 4):
        try:
            return oracledb.connect(user=os.environ["ORACLE_USER"], password=os.environ["ORACLE_PASSWORD"],
                                    dsn=dsn, tcp_connect_timeout=15)
        except oracledb.Error as e:
            if "DPY-6005" in str(e) and attempt < 3:
                print(f"  Connection failed (DPY-6005), trying again in 5 seconds ({attempt}/3) ...")
                time.sleep(5)
                continue
            sys.exit(f"Could not connect to Oracle: {e}")


def fmt(v, col=""):
    if col in ("year_month", "year", "month") or col.endswith("_id"):
        return "" if v is None else (v.strftime("%Y-%m") if isinstance(v, (date, datetime)) else str(v))
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d") if v.time() == datetime.min.time() else v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, date):
        return v.strftime("%Y-%m-%d")
    if isinstance(v, (int, float, Decimal)) and not isinstance(v, bool):
        if float(v) == int(v):
            return f"{int(v):,}"
        return f"{float(v):,.2f}"
    return ascii_text(v)


def ascii_text(v, max_len=None):
    """Plain ASCII text (the Windows PowerShell 5.1 console does not show every character)."""
    t = " ".join(str(v).split()).encode("ascii", "replace").decode("ascii")
    if max_len and len(t) > max_len:
        t = t[:max_len - 3] + "..."
    return t


def print_rows(cols, rows, indent="  "):
    text = [[fmt(v, c) for v, c in zip(r, cols)] for r in rows]
    widths = [max(len(c), *(len(r[i]) for r in text)) if text else len(c) for i, c in enumerate(cols)]
    numeric = [bool(rows) and all(isinstance(r[i], (int, float, Decimal)) or r[i] is None for r in rows)
               for i in range(len(cols))]
    print(indent + "  ".join(c.rjust(w) if n else c.ljust(w) for c, w, n in zip(cols, widths, numeric)))
    print(indent + "  ".join("-" * w for w in widths))
    for r in text:
        print(indent + "  ".join(v.rjust(w) if n else v.ljust(w) for v, w, n in zip(r, widths, numeric)))


def print_text_table(headers, rows, right=(), indent="  "):
    """Print a table of strings; the column numbers in `right` are right aligned."""
    widths = [max(len(h), *(len(r[i]) for r in rows)) if rows else len(h) for i, h in enumerate(headers)]

    def line(vals):
        return indent + "  ".join(v.rjust(w) if i in right else v.ljust(w)
                                  for i, (v, w) in enumerate(zip(vals, widths))).rstrip()
    print(line(headers))
    print(indent + "  ".join("-" * w for w in widths))
    for r in rows:
        print(line(r))


def query(cur, sql, limit=None):
    cur.execute(sql)
    cols = [d[0].lower() for d in cur.description]
    rows = cur.fetchmany(limit) if limit else cur.fetchall()
    return cols, rows


def is_missing_table(err):
    return "ORA-00942" in str(err)


def show_report(cur, existing, table, title, sql, limit=None, empty_text="(no rows)"):
    print(f"\n{table} - {title}")
    if table not in existing:
        print(f"  {NOT_BUILT}")
        return
    try:
        cols, rows = query(cur, sql, limit)
    except oracledb.DatabaseError as e:
        if is_missing_table(e):
            print(f"  {NOT_BUILT}")
            return
        # Columns may differ from what this script expects: show the table as it is.
        print(f"  (preview query failed: {str(e).splitlines()[0]}) - first rows as they are:")
        cols, rows = query(cur, f"SELECT * FROM {table}", 10)
    if rows:
        print_rows(cols, rows)
    else:
        print(f"  {empty_text}")


def current(table):
    """WHERE clause for the current rows of a table (soft-deleted rows left out)."""
    return " WHERE is_deleted = 'N'" if table in SOFT_DELETE else ""


def count(cur, existing, table):
    """Current row count, or None when the table does not exist (yet)."""
    if table not in existing:
        return None
    try:
        cur.execute(f"SELECT COUNT(*) FROM {table}{current(table)}")
    except oracledb.DatabaseError as e:
        if is_missing_table(e):   # dropped meanwhile, e.g. while dbt rebuilds it
            return None
        raise
    return cur.fetchone()[0]


def n(v):
    return NOT_BUILT if v is None else f"{v:,}"


def split_list(text):
    """'R001; R004' -> ['R001', 'R004']"""
    return [p.strip() for p in str(text or "").split(";") if p.strip()]


def rejected_rows(cur, existing, table):
    """[(rule_id, reject_reason), ...] of one rejected table, or None when it is not built."""
    if table not in existing:
        return None
    try:
        _, rows = query(cur, f"SELECT rule_id, reject_reason FROM {table}{current(table)}")
    except oracledb.DatabaseError as e:
        if not is_missing_table(e):
            print(f"  (could not read {table}: {str(e).splitlines()[0]})")
        return None
    return rows


def rules_of_rows(rows):
    """Rule id -> (number of rows, example reason). A row with 'R001; R004' counts once for each rule."""
    per_rule = {}
    for rule_text, reason_text in rows:
        rules = split_list(rule_text) or ["(no rule id)"]
        reasons = split_list(reason_text)
        for i, rule in enumerate(dict.fromkeys(rules)):
            # rule ids and reasons are joined in the same order: take the matching reason if possible
            reason = reasons[i] if len(reasons) == len(rules) else (reason_text or "")
            cnt, example = per_rule.get(rule, (0, reason))
            per_rule[rule] = (cnt + 1, example)
    return per_rule


def planted_issues():
    """[(file, row_number, rule), ...] from planted_issues.csv, or None when the file is missing."""
    if not PLANTED_CSV.exists():
        return None
    with PLANTED_CSV.open(newline="", encoding="utf-8") as f:
        return [(r["file"], r["row_number"], (r.get("rule") or "").strip().upper()) for r in csv.DictReader(f)]


def main():
    with connect() as conn, conn.cursor() as cur:
        cur.execute("SELECT table_name FROM user_tables")
        existing = {r[0] for r in cur.fetchall()}
        cur.execute("SELECT table_name FROM user_tab_columns WHERE column_name = 'IS_DELETED'")
        SOFT_DELETE.update(r[0] for r in cur.fetchall())

        # --- Bronze vs silver (good + rejected) ----------------------------------------
        print("Rows in BRONZE vs SILVER (every bronze row is either good or rejected)\n")
        counts = {}
        rows = []
        for file, (brz, slv, rej) in SOURCES.items():
            b, g, r = count(cur, existing, brz), count(cur, existing, slv), count(cur, existing, rej)
            counts[file] = (b, g, r)
            if None in (b, g, r):
                check = "-"
            else:
                check = "OK" if b == g + r else f"MISMATCH ({b - g - r:+,})"
            rows.append([brz, n(b), n(g), n(r), check])
        print_text_table(["Bronze table", "rows", "SLV good rows", "SLV_..._REJECTED rows", "balance check"],
                         rows, right=(1, 2, 3))
        print("\n  balance check: OK = bronze rows = good rows + rejected rows (no row is lost).")

        # --- Rejected rows by rule ---------------------------------------------------------
        print("\nRejected rows by rule (a row that breaks 2 rules is counted once for each rule)\n")
        rejected = {}       # rejected table -> rows, or None when not built
        rule_rows = []
        rejected_per_rule = defaultdict(int)
        for file, (_, _, rej) in SOURCES.items():
            rejected[rej] = rejected_rows(cur, existing, rej)
            if rejected[rej] is None:
                continue
            for rule, (cnt, example) in rules_of_rows(rejected[rej]).items():
                rule_rows.append([rule, rej, f"{cnt:,}", ascii_text(example, 60)])
                rejected_per_rule[(file, rule)] += cnt
        not_built = [t for t, v in rejected.items() if v is None]
        if rule_rows:
            rule_rows.sort(key=lambda r: (r[0], r[1]))
            print_text_table(["rule_id", "table", "rows", "example reason"], rule_rows, right=(2,))
        elif len(not_built) < len(rejected):
            print("  No rejected rows.")
        for t in not_built:
            print(f"  {t}: {NOT_BUILT}")

        # --- Examples of rejected rows --------------------------------------------------------
        print("\nExamples of rejected rows (up to 2 per table)")
        for rej, wanted in KEY_COLUMNS.items():
            print(f"\n{rej}")
            if rejected.get(rej) is None:
                print(f"  {NOT_BUILT}")
                continue
            if not rejected[rej]:
                print("  (no rejected rows)")
                continue
            cur.execute("SELECT LOWER(column_name) FROM user_tab_columns WHERE table_name = :t", t=rej)
            have = {r[0] for r in cur.fetchall()}
            cols = [c for c in wanted if c in have] + ["rule_id", "reject_reason"]
            order = "rule_id, " + ", ".join(cols[:2]) if len(cols) > 2 else "rule_id"
            try:
                cols, data = query(cur, f"SELECT {', '.join(cols)} FROM {rej}{current(rej)} ORDER BY {order}", 2)
            except oracledb.DatabaseError as e:
                print(f"  {NOT_BUILT}" if is_missing_table(e) else f"  (query failed: {str(e).splitlines()[0]})")
                continue
            data = [tuple(ascii_text(v, 60) if c == "reject_reason" and v is not None else v
                          for v, c in zip(r, cols)) for r in data]
            print_rows(cols, data)

        # --- Planted issues vs rejected rows -----------------------------------------------
        planted = planted_issues()
        print("\nPlanted bad rows (input_data/planted_issues.csv) vs rows rejected in silver\n")
        if planted is None:
            print("  planted_issues.csv not found - run:  .venv\\Scripts\\python.exe scripts\\generate_excel.py")
        else:
            bad_rows, repaired_only = defaultdict(set), defaultdict(set)
            rules_of_row = defaultdict(set)
            for file, row_no, rule in planted:
                rules_of_row[(file, row_no)].add(rule)
            for (file, row_no), rules in rules_of_row.items():
                bad_rows[file].add(row_no)
                if rules <= set(REPAIRED_RULES):
                    repaired_only[file].add(row_no)
            rows = []
            tot_p = tot_fix = tot_r = 0
            complete = True
            for file in SOURCES:
                p, fix, r = len(bad_rows[file]), len(repaired_only[file]), counts[file][2]
                tot_p, tot_fix = tot_p + p, tot_fix + fix
                if r is None:
                    complete = False
                else:
                    tot_r += r
                rows.append([file, f"{p:,}", f"{fix:,}", f"{p - fix:,}", n(r)])
            rows.append(["TOTAL", f"{tot_p:,}", f"{tot_fix:,}", f"{tot_p - tot_fix:,}",
                         f"{tot_r:,}" if complete else NOT_BUILT])
            print_text_table(["Excel file", "planted bad rows", "repaired", "to reject", "rejected in silver"],
                             rows, right=(1, 2, 3, 4))

            # per rule: planted issues vs rejected rows with that rule id
            planted_per_rule = defaultdict(int)
            for file, _, rule in planted:
                planted_per_rule[(file, rule)] += 1
            keys = sorted(set(planted_per_rule) | set(rejected_per_rule), key=lambda k: (k[1], k[0]))
            rows = []
            for file, rule in keys:
                r = rejected[SOURCES[file][2]]
                if rule in REPAIRED_RULES:
                    rej_text = "repaired"
                elif r is None:
                    rej_text = NOT_BUILT
                else:
                    rej_text = f"{rejected_per_rule.get((file, rule), 0):,}"
                rows.append([rule, file, f"{planted_per_rule.get((file, rule), 0):,}", rej_text])
            print()
            print_text_table(["Rule", "Excel file", "planted", "rejected rows"], rows, right=(2, 3))
            print("\n  Some planted problems are repaired in silver, not rejected:")
            for rule, text in REPAIRED_RULES.items():
                print(f"    {rule} {text}")
            print("  The numbers can also differ because one row can break more than one rule,")
            print("  and inventory rows of a rejected or unknown batch are rejected too (R012).")

        # --- Gold -----------------------------------------------------------------
        print("\nGOLD tables\n")
        for t in GOLD:
            print(f"  {t:<24}{n(count(cur, existing, t)):>16}")

        # --- Report previews --------------------------------------------------------
        show_report(cur, existing, "RPT_MONTHLY_SALES", "totals of the latest 6 months",
                    "SELECT * FROM (SELECT year_month, SUM(units) AS units, SUM(gross_sales) AS gross_sales, "
                    "SUM(net_sales) AS net_sales FROM rpt_monthly_sales" + current("RPT_MONTHLY_SALES")
                    + " GROUP BY year_month "
                    "ORDER BY year_month DESC) WHERE ROWNUM <= 6 ORDER BY year_month")
        show_report(cur, existing, "RPT_MONTHLY_SALES", "top 8 lines of the latest month",
                    "SELECT year_month, region, category, order_count, units, gross_sales, net_sales "
                    "FROM rpt_monthly_sales WHERE is_deleted = 'N' "
                    "AND year_month = (SELECT MAX(year_month) FROM rpt_monthly_sales WHERE is_deleted = 'N') "
                    "ORDER BY net_sales DESC", limit=8)
        show_report(cur, existing, "RPT_TOP_PRODUCTS", "best selling products",
                    "SELECT sales_rank, sku_id, product_name, category, units, net_sales, share_of_sales_pct "
                    "FROM rpt_top_products WHERE is_deleted = 'N' ORDER BY sales_rank")
        show_report(cur, existing, "RPT_PRODUCTION_YIELD", "latest month",
                    "SELECT year_month, plant_id, category, batches, qty_produced, qty_rejected, rejection_pct, "
                    "yield_pct FROM rpt_production_yield WHERE is_deleted = 'N' "
                    "AND year_month = (SELECT MAX(year_month) FROM rpt_production_yield WHERE is_deleted = 'N') "
                    "ORDER BY plant_id, category")
        near = count(cur, existing, "RPT_NEAR_EXPIRY_STOCK")
        title = "stock close to expiry" + ("" if not near else f" (first 10 of {near:,})")
        show_report(cur, existing, "RPT_NEAR_EXPIRY_STOCK", title,
                    "SELECT snapshot_date, warehouse_id, sku_id, product_name, category, batch_id, expiry_date, "
                    "days_to_expiry, qty_on_hand, stock_value FROM rpt_near_expiry_stock WHERE is_deleted = 'N' "
                    "ORDER BY days_to_expiry, warehouse_id, sku_id",
                    limit=10, empty_text="none - no stock is close to its expiry date")


if __name__ == "__main__":
    main()
