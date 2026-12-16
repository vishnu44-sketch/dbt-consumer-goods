"""The BRONZE / SILVER / GOLD data quality test cases of this project (the manager's list of 17).

This file is only the LIST. It is read by add_layer_test_cases.py, which
  * adds the test cases to OpenMetadata (like Add Test Case in the tool), and
  * writes the Excel file docs/data_quality_test_cases.xlsx.

MANAGER_CASES   the 17 test cases of the manager: number, layer, category, name, severity,
                status (covered / partly / not_applicable) and a note in plain words.
CASES           our test cases: one per table (or column). Each belongs to one test case of the list.
                Only the names in SHORT_LIST are used (19: bronze 8, silver 6, gold 5).
LIBRARY         the 17 rules of the Test Library ("Bronze - ...", "Silver - ...", "Gold - ..."), to add
                test cases by hand in the tool. See the end of this file.

One test case:
    no          number of the test case of the list it belongs to (B1 ... G6)
    name        name of the test case: <table>_<what it checks>, lower case, at most 40 characters
    table       the table it is added on
    column      the column it is added on ("" = on the table)
    type        the Test Type (name of the test definition, see TYPES)
    params      the values typed in Add Test Case (for a Custom SQL Query: the SELECT of the BAD rows)
    what        what it checks, in plain words (no * and no curly brackets)
    result      the real result on the demo data on the day TESTED_ON: ("pass", 0) or ("fail", rows)
                rows = the number of rows the check returned (bad rows; 1 for a check on one total)

The description of a test case is built from this (see description()):
    <name>: <Layer> - <Category> - <Test case>: <what>. Severity: <blocking|warning>.
It starts with the name because the pipeline names the dbt rule after the first 40 characters of
the description (R00N_<those characters>_<layer>), and add_layer_test_cases.py finds a test case
again by that start, also after the pipeline turned it into a rule.

A BRONZE test case whose result is "fail" is NOT added by default: a failed BRONZE rule holds back
the tables built from that BRZ_ table. It is added only with --include-failing-bronze.
"""

TESTED_ON = "2026-12-16"

LAYERS = ("bronze", "silver", "gold")

# What a failed rule does in OUR pipeline (not the same as the manager's flow, see NOTES).
IF_IT_FAILS = {
    "bronze": "BLOCKS: the tables built from this BRZ_ table are not loaded in that run, and an alert mail is sent.",
    "silver": "Does not block: the box 'dbt test' turns red in Airflow. The tables are already loaded.",
    "gold": "Does not block: the box 'dbt test' turns red in Airflow. The tables are already loaded.",
}

NOTES = [
    "What blocks in our pipeline: only BRONZE. A failed rule on a BRZ_ table (also one marked "
    "'warning') holds back the tables built from it and sends a mail. A failed SILVER or GOLD rule turns "
    "the box 'dbt test' red, but the tables are already loaded. The requested flow also skips GOLD when a "
    "SILVER rule fails - our pipeline does not do that.",
    "Not applicable: S4 UoM and Currency Normalization (our data has no unit-of-measure, currency or FX "
    "columns) and G6 Dashboard Refresh Readiness (not a rule: it is the order of the pipeline - Airflow "
    "runs 'dbt test' after the tables are loaded and before the Power BI lineage step; the pipeline does "
    "not refresh Power BI itself).",
    "Partly covered: B4 (no currency / country columns), B5 (no source_file_id), S2 (no order_status "
    "column), S5 (no tax column), G1 (no margin / OTIF data), G3 (the two sales reports have a different "
    "grain) and G5 (there is no list of expected regions / categories). The reason is in each row.",
]

# Test Type: name of the test definition -> what the tool shows in the Test Type list.
TYPES = {
    "tableRowInsertedCountToBeBetween": "Table Row Inserted Count To be Between",
    "columnValuesToBeNotNull": "Column Values To Be Not Null",
    "columnValuesToBeUnique": "Column Values To Be Unique",
    "tableCustomSQLQuery": "Custom SQL Query",
    "cgNoBlankText": "B01 No blank text",
    "cgValuePositive": "B02 Value must be positive",
    "cgValueNotNegative": "B03 Value not negative",
    "cgValidEmail": "B04 Valid email format",
    "cgMatchesPattern": "B06 Starts with / pattern",
    "cgFlagYN": "B07 Flag must be Y or N",
    "cgDateNotInFuture": "B08 Date not in the future",
    "cgUniqueCombination": "B09 Unique combination of 2 columns",
    "cgRowCountBetween": "B10 Row count between",
    "cgValueExistsInTable": "F01 Value exists in master table",
    "cgPercentBetween0And100": "F03 Percent between 0 and 100",
    "cgGrossEqualsQtyTimesPrice": "F05 Gross = qty x price",
    "cgNetEqualsGrossMinusDiscount": "F06 Net = gross - discount",
    "cgGoodEqualsProducedMinusRejected": "F07 Good qty = produced - rejected",
    "cgShippedWithinDays": "F10 Shipped within N days",
}
CUSTOM_SQL = "tableCustomSQLQuery"


def m(no, layer, category, test, severity, status, note):
    return {"no": no, "layer": layer, "category": category, "test": test, "severity": severity,
            "status": status, "note": note}


MANAGER_CASES = [
    # ---------------------------------------------------------------- BRONZE
    m("B1", "bronze", "Timeliness", "Daily Source Feed Arrival", "blocking", "covered",
      "Every BRZ_ table must have rows loaded in the last day (column loaded_at)."),
    m("B2", "bronze", "Completeness", "Non-Empty Batch", "blocking", "covered",
      "Every BRZ_ table must have at least 1 row."),
    m("B3", "bronze", "Completeness", "Mandatory Source Identifiers Present", "blocking", "covered",
      "The key columns and key dates must be filled (not empty, not only spaces)."),
    m("B4", "bronze", "Validity", "Raw Code / Format Sanity", "warning", "partly",
      "SKU code, e-mail format and dates not in the future are checked. "
      "Our data has no currency or country code columns."),
    m("B5", "bronze", "Uniqueness", "Raw Ingestion Replay Check", "warning", "partly",
      "The business key must not be loaded twice. Our BRZ_ tables have no source_file_id / "
      "source_record_id, so the business key is used."),
    # ---------------------------------------------------------------- SILVER
    m("S1", "silver", "Uniqueness", "Conformed Entity Grain Uniqueness", "blocking", "covered",
      "One row per business key in every SLV_ table."),
    m("S2", "silver", "Validity", "Allowed Domain & Range Enforcement", "blocking", "partly",
      "qty > 0, unit_price >= 0 and the Y/N flags are checked. Our data has no order_status column."),
    m("S3", "silver", "Consistency", "Referential Integrity to Master Data", "blocking", "covered",
      "Every sku_id / distributor_id must exist in the product / distributor master table."),
    m("S4", "silver", "Consistency", "Unit-of-Measure (UoM) & Currency Normalization", "blocking",
      "not_applicable",
      "Our data has no unit-of-measure, currency or FX columns (one unit, one currency). No rule."),
    m("S5", "silver", "Accuracy", "Line-Level Functional Rule Check", "blocking", "partly",
      "gross = qty x price, net = gross - discount and discount 0-100 are checked. gross_amount and "
      "net_amount are in FCT_SALES (not in SILVER). Our data has no tax column."),
    m("S6", "silver", "Completeness", "Critical Enrichment Fill Rate", "warning", "covered",
      "Less than 1 percent of the rows may have an empty region / e-mail / category."),
    # ---------------------------------------------------------------- GOLD
    m("G1", "gold", "Accuracy", "Executive KPI Formula Verification", "blocking", "partly",
      "Our KPIs are checked: good qty, yield %, rejection %, days to ship. "
      "Our data has no margin or OTIF figures."),
    m("G2", "gold", "Consistency", "Silver-to-Gold Aggregate Reconciliation", "blocking", "covered",
      "Row count, orders and totals of FCT_SALES = SLV_SALES_ORDERS; totals of RPT_MONTHLY_SALES = FCT_SALES."),
    m("G3", "gold", "Consistency", "Cross-Mart Metric Alignment", "blocking", "partly",
      "RPT_TOP_PRODUCTS holds only the top 10 products and has no month / region, so its total cannot be "
      "equal to RPT_MONTHLY_SALES. What is compared: each product's share of sales must fit the total "
      "net sales of RPT_MONTHLY_SALES."),
    m("G4", "gold", "Uniqueness", "Reporting Grain Uniqueness", "blocking", "covered",
      "One row per reporting grain in the report tables."),
    m("G5", "gold", "Completeness", "Zero Missing Mandatory Reporting Segments", "warning / blocking", "partly",
      "Every region and category that has sales must be in RPT_MONTHLY_SALES. There is no list of the "
      "regions / categories that are expected, so only those with sales are checked."),
    m("G6", "gold", "Timeliness", "Dashboard Refresh Readiness", "blocking", "not_applicable",
      "Not a rule. It is the order of the pipeline: Airflow loads the tables, then runs 'dbt test' and sends "
      "the results to OpenMetadata, then the Power BI lineage step. The pipeline has no step that "
      "refreshes Power BI, so a failed test cannot hold a refresh back."),
]


def c(no, name, table, column, test_type, params, what, result):
    return {"no": no, "name": name, "table": table, "column": column, "type": test_type,
            "params": params, "what": what, "result": result}


def sql(text):
    """A Custom SQL Query: one SELECT that returns the BAD rows (0 rows = pass)."""
    lines = [line.rstrip() for line in text.strip("\n").split("\n")]
    indent = min(len(line) - len(line.lstrip()) for line in lines if line.strip())
    return {"sqlExpression": "\n".join(line[indent:] for line in lines), "strategy": "ROWS", "threshold": "0"}


LAST_DAY = {"columnName": "loaded_at", "rangeType": "DAY", "rangeInterval": "1", "min": "1"}
AT_LEAST_1_ROW = {"minRows": "1", "maxRows": "100000000"}
PASS = ("pass", 0)


def fill_rate(table, column):
    return sql(f"""
        select n.total_rows, n.empty_rows
        from (
            select count(*) as total_rows, count(case when t.{column} is null then 1 end) as empty_rows
            from {table} t
            where t.is_deleted = 'N'
        ) n
        where n.empty_rows > 0 and n.empty_rows * 100 >= n.total_rows
    """)


def grain(table, columns):
    cols = ", ".join(f"t.{col}" for col in columns)
    return sql(f"""
        select {cols}, count(*) as duplicate_rows
        from {table} t
        where t.is_deleted = 'N'
        group by {cols}
        having count(*) > 1
    """)


CASES = [
    # ================================================================ BRONZE
    # B1 Timeliness - Daily Source Feed Arrival
    c("B1", "brz_products_feed_arrived", "BRZ_PRODUCTS", "", "tableRowInsertedCountToBeBetween", LAST_DAY,
      "BRZ_PRODUCTS has rows loaded in the last day", PASS),
    c("B1", "brz_distributors_feed_arrived", "BRZ_DISTRIBUTORS", "", "tableRowInsertedCountToBeBetween", LAST_DAY,
      "BRZ_DISTRIBUTORS has rows loaded in the last day", PASS),
    c("B1", "brz_sales_orders_feed_arrived", "BRZ_SALES_ORDERS", "", "tableRowInsertedCountToBeBetween", LAST_DAY,
      "BRZ_SALES_ORDERS has rows loaded in the last day", PASS),
    c("B1", "brz_inventory_feed_arrived", "BRZ_INVENTORY", "", "tableRowInsertedCountToBeBetween", LAST_DAY,
      "BRZ_INVENTORY has rows loaded in the last day", PASS),
    c("B1", "brz_production_batches_feed_arrived", "BRZ_PRODUCTION_BATCHES", "", "tableRowInsertedCountToBeBetween",
      LAST_DAY, "BRZ_PRODUCTION_BATCHES has rows loaded in the last day", PASS),
    # B2 Completeness - Non-Empty Batch
    c("B2", "brz_products_not_empty", "BRZ_PRODUCTS", "", "cgRowCountBetween", AT_LEAST_1_ROW,
      "BRZ_PRODUCTS has at least 1 row", PASS),
    c("B2", "brz_distributors_not_empty", "BRZ_DISTRIBUTORS", "", "cgRowCountBetween", AT_LEAST_1_ROW,
      "BRZ_DISTRIBUTORS has at least 1 row", PASS),
    c("B2", "brz_sales_orders_not_empty", "BRZ_SALES_ORDERS", "", "cgRowCountBetween", AT_LEAST_1_ROW,
      "BRZ_SALES_ORDERS has at least 1 row", PASS),
    c("B2", "brz_inventory_not_empty", "BRZ_INVENTORY", "", "cgRowCountBetween", AT_LEAST_1_ROW,
      "BRZ_INVENTORY has at least 1 row", PASS),
    c("B2", "brz_production_batches_not_empty", "BRZ_PRODUCTION_BATCHES", "", "cgRowCountBetween", AT_LEAST_1_ROW,
      "BRZ_PRODUCTION_BATCHES has at least 1 row", PASS),
    # B3 Completeness - Mandatory Source Identifiers Present
    c("B3", "brz_products_sku_id_present", "BRZ_PRODUCTS", "sku_id", "cgNoBlankText", {},
      "sku_id of BRZ_PRODUCTS is never empty or only spaces", ("fail", 1)),
    c("B3", "brz_distributors_distributor_id_present", "BRZ_DISTRIBUTORS", "distributor_id", "cgNoBlankText", {},
      "distributor_id of BRZ_DISTRIBUTORS is never empty", PASS),
    c("B3", "brz_sales_orders_order_id_present", "BRZ_SALES_ORDERS", "order_id", "cgNoBlankText", {},
      "order_id of BRZ_SALES_ORDERS is never empty or only spaces", PASS),
    c("B3", "brz_sales_orders_line_no_present", "BRZ_SALES_ORDERS", "line_no", "columnValuesToBeNotNull", {},
      "line_no of BRZ_SALES_ORDERS is never empty", PASS),
    c("B3", "brz_sales_orders_order_date_present", "BRZ_SALES_ORDERS", "order_date", "columnValuesToBeNotNull", {},
      "order_date of BRZ_SALES_ORDERS is never empty", PASS),
    c("B3", "brz_inventory_batch_id_present", "BRZ_INVENTORY", "batch_id", "cgNoBlankText", {},
      "batch_id of BRZ_INVENTORY is never empty or only spaces", PASS),
    c("B3", "brz_inventory_snapshot_date_present", "BRZ_INVENTORY", "snapshot_date", "columnValuesToBeNotNull", {},
      "snapshot_date of BRZ_INVENTORY is never empty", PASS),
    c("B3", "brz_production_batches_batch_id_present", "BRZ_PRODUCTION_BATCHES", "batch_id", "cgNoBlankText", {},
      "batch_id of BRZ_PRODUCTION_BATCHES is never empty", PASS),
    # B4 Validity - Raw Code / Format Sanity
    c("B4", "brz_products_sku_id_starts_with_sku", "BRZ_PRODUCTS", "sku_id", "cgMatchesPattern", {"pattern": "SKU%"},
      "sku_id of BRZ_PRODUCTS starts with SKU", PASS),
    c("B4", "brz_distributors_email_format", "BRZ_DISTRIBUTORS", "email", "cgValidEmail", {},
      "email of BRZ_DISTRIBUTORS looks like name@domain.ext", PASS),
    c("B4", "brz_sales_orders_order_date_not_future", "BRZ_SALES_ORDERS", "order_date", "cgDateNotInFuture", {},
      "order_date of BRZ_SALES_ORDERS is not in the future", PASS),
    c("B4", "brz_production_batches_mfg_not_future", "BRZ_PRODUCTION_BATCHES", "mfg_date", "cgDateNotInFuture", {},
      "mfg_date of BRZ_PRODUCTION_BATCHES is not in the future", PASS),
    # B5 Uniqueness - Raw Ingestion Replay Check
    c("B5", "brz_sales_orders_order_line_unique", "BRZ_SALES_ORDERS", "", "cgUniqueCombination",
      {"columnA": "order_id", "columnB": "line_no"},
      "order_id + line_no is loaded only once in BRZ_SALES_ORDERS", ("fail", 5)),
    c("B5", "brz_products_sku_id_unique", "BRZ_PRODUCTS", "sku_id", "columnValuesToBeUnique", {},
      "sku_id is loaded only once in BRZ_PRODUCTS", ("fail", 4)),
    c("B5", "brz_distributors_distributor_id_unique", "BRZ_DISTRIBUTORS", "distributor_id", "columnValuesToBeUnique",
      {}, "distributor_id is loaded only once in BRZ_DISTRIBUTORS", PASS),
    c("B5", "brz_production_batches_batch_id_unique", "BRZ_PRODUCTION_BATCHES", "batch_id", "columnValuesToBeUnique",
      {}, "batch_id is loaded only once in BRZ_PRODUCTION_BATCHES", PASS),

    # ================================================================ SILVER
    # S1 Uniqueness - Conformed Entity Grain Uniqueness
    c("S1", "slv_sales_orders_order_line_unique", "SLV_SALES_ORDERS", "", "cgUniqueCombination",
      {"columnA": "order_id", "columnB": "line_no"},
      "one row per order_id + line_no in SLV_SALES_ORDERS", PASS),
    c("S1", "slv_products_sku_id_unique", "SLV_PRODUCTS", "sku_id", "columnValuesToBeUnique", {},
      "one row per sku_id in SLV_PRODUCTS", PASS),
    c("S1", "slv_distributors_distributor_id_unique", "SLV_DISTRIBUTORS", "distributor_id", "columnValuesToBeUnique",
      {}, "one row per distributor_id in SLV_DISTRIBUTORS", PASS),
    c("S1", "slv_production_batches_batch_id_unique", "SLV_PRODUCTION_BATCHES", "batch_id", "columnValuesToBeUnique",
      {}, "one row per batch_id in SLV_PRODUCTION_BATCHES", PASS),
    c("S1", "slv_inventory_grain_unique", "SLV_INVENTORY", "", CUSTOM_SQL,
      grain("SLV_INVENTORY", ["warehouse_id", "batch_id", "snapshot_date"]),
      "one row per warehouse_id + batch_id + snapshot_date in SLV_INVENTORY", PASS),
    # S2 Validity - Allowed Domain & Range Enforcement
    c("S2", "slv_sales_orders_qty_positive", "SLV_SALES_ORDERS", "qty", "cgValuePositive", {},
      "qty of SLV_SALES_ORDERS is greater than 0", PASS),
    c("S2", "slv_sales_orders_unit_price_not_negative", "SLV_SALES_ORDERS", "unit_price", "cgValueNotNegative", {},
      "unit_price of SLV_SALES_ORDERS is 0 or more", PASS),
    c("S2", "slv_products_is_active_y_or_n", "SLV_PRODUCTS", "is_active", "cgFlagYN", {},
      "is_active of SLV_PRODUCTS is Y or N", PASS),
    c("S2", "slv_distributors_is_active_y_or_n", "SLV_DISTRIBUTORS", "is_active", "cgFlagYN", {},
      "is_active of SLV_DISTRIBUTORS is Y or N", PASS),
    # S3 Consistency - Referential Integrity to Master Data
    c("S3", "slv_sales_orders_sku_in_products", "SLV_SALES_ORDERS", "sku_id", "cgValueExistsInTable",
      {"refTable": "SLV_PRODUCTS", "refColumn": "sku_id"},
      "every sku_id of SLV_SALES_ORDERS exists in SLV_PRODUCTS", PASS),
    c("S3", "slv_sales_orders_distributor_in_master", "SLV_SALES_ORDERS", "distributor_id", "cgValueExistsInTable",
      {"refTable": "SLV_DISTRIBUTORS", "refColumn": "distributor_id"},
      "every distributor_id of SLV_SALES_ORDERS exists in SLV_DISTRIBUTORS", PASS),
    c("S3", "slv_inventory_sku_in_products", "SLV_INVENTORY", "sku_id", "cgValueExistsInTable",
      {"refTable": "SLV_PRODUCTS", "refColumn": "sku_id"},
      "every sku_id of SLV_INVENTORY exists in SLV_PRODUCTS", PASS),
    c("S3", "slv_production_batches_sku_in_products", "SLV_PRODUCTION_BATCHES", "sku_id", "cgValueExistsInTable",
      {"refTable": "SLV_PRODUCTS", "refColumn": "sku_id"},
      "every sku_id of SLV_PRODUCTION_BATCHES exists in SLV_PRODUCTS", PASS),
    # S5 Accuracy - Line-Level Functional Rule Check
    c("S5", "slv_sales_orders_discount_pct_0_to_100", "SLV_SALES_ORDERS", "discount_pct", "cgPercentBetween0And100",
      {}, "discount_pct of SLV_SALES_ORDERS is between 0 and 100", PASS),
    c("S5", "fct_sales_gross_is_qty_x_price", "FCT_SALES", "", "cgGrossEqualsQtyTimesPrice",
      {"grossColumn": "gross_amount", "qtyColumn": "qty", "priceColumn": "unit_price", "tolerance": "0.01"},
      "gross_amount = qty x unit_price in FCT_SALES (tolerance 0.01)", PASS),
    c("S5", "fct_sales_net_is_gross_less_discount", "FCT_SALES", "", "cgNetEqualsGrossMinusDiscount",
      {"netColumn": "net_amount", "grossColumn": "gross_amount", "discountPctColumn": "discount_pct",
       "tolerance": "0.01"},
      "net_amount = gross_amount less discount_pct in FCT_SALES (tolerance 0.01)", PASS),
    # S6 Completeness - Critical Enrichment Fill Rate
    c("S6", "slv_distributors_region_fill_rate", "SLV_DISTRIBUTORS", "", CUSTOM_SQL,
      fill_rate("SLV_DISTRIBUTORS", "region"),
      "less than 1 percent of SLV_DISTRIBUTORS has an empty region", PASS),
    c("S6", "slv_distributors_email_fill_rate", "SLV_DISTRIBUTORS", "", CUSTOM_SQL,
      fill_rate("SLV_DISTRIBUTORS", "email"),
      "less than 1 percent of SLV_DISTRIBUTORS has an empty email", ("fail", 1)),
    c("S6", "slv_products_category_fill_rate", "SLV_PRODUCTS", "", CUSTOM_SQL,
      fill_rate("SLV_PRODUCTS", "category"),
      "less than 1 percent of SLV_PRODUCTS has an empty category", PASS),

    # ================================================================ GOLD
    # G1 Accuracy - Executive KPI Formula Verification
    c("G1", "fct_production_good_qty_formula", "FCT_PRODUCTION", "", "cgGoodEqualsProducedMinusRejected",
      {"goodColumn": "qty_good", "producedColumn": "qty_produced", "rejectedColumn": "qty_rejected"},
      "qty_good = qty_produced - qty_rejected in FCT_PRODUCTION", PASS),
    c("G1", "fct_production_yield_pct_0_to_100", "FCT_PRODUCTION", "yield_pct", "cgPercentBetween0And100", {},
      "yield_pct of FCT_PRODUCTION is between 0 and 100", PASS),
    c("G1", "fct_production_rejection_pct_0_to_100", "FCT_PRODUCTION", "rejection_pct", "cgPercentBetween0And100", {},
      "rejection_pct of FCT_PRODUCTION is between 0 and 100", PASS),
    c("G1", "rpt_production_yield_pct_0_to_100", "RPT_PRODUCTION_YIELD", "yield_pct", "cgPercentBetween0And100", {},
      "yield_pct of RPT_PRODUCTION_YIELD is between 0 and 100", PASS),
    c("G1", "fct_sales_shipped_within_7_days", "FCT_SALES", "days_to_ship", "cgShippedWithinDays", {"maxDays": "7"},
      "days_to_ship of FCT_SALES is at most 7 days", PASS),
    # G2 Consistency - Silver-to-Gold Aggregate Reconciliation
    c("G2", "fct_sales_matches_slv_sales_orders", "FCT_SALES", "", CUSTOM_SQL, sql("""
        select s.silver_rows, g.gold_rows, s.silver_orders, g.gold_orders,
               s.silver_gross, g.gold_gross, s.silver_net, g.gold_net
        from (
            select count(*) as silver_rows, count(distinct o.order_id) as silver_orders,
                   nvl(sum(o.qty * o.unit_price), 0) as silver_gross,
                   nvl(sum(round(o.qty * o.unit_price * (1 - nvl(o.discount_pct, 0) / 100), 2)), 0) as silver_net
            from SLV_SALES_ORDERS o
            where o.is_deleted = 'N'
        ) s
        cross join (
            select count(*) as gold_rows, count(distinct f.order_id) as gold_orders,
                   nvl(sum(f.gross_amount), 0) as gold_gross, nvl(sum(f.net_amount), 0) as gold_net
            from FCT_SALES f
            where f.is_deleted = 'N'
        ) g
        where s.silver_rows <> g.gold_rows
           or s.silver_orders <> g.gold_orders
           or abs(s.silver_gross - g.gold_gross) > 0.01
           or abs(s.silver_net - g.gold_net) > 0.01
      """), "rows, orders, gross and net of FCT_SALES = SLV_SALES_ORDERS (tolerance 0.01)", PASS),
    c("G2", "rpt_monthly_sales_matches_fct_sales", "RPT_MONTHLY_SALES", "", CUSTOM_SQL, sql("""
        select r.report_units, f.fact_units, r.report_gross, f.fact_gross, r.report_net, f.fact_net
        from (
            select nvl(sum(m.units), 0) as report_units, nvl(sum(m.gross_sales), 0) as report_gross,
                   nvl(sum(m.net_sales), 0) as report_net
            from RPT_MONTHLY_SALES m
            where m.is_deleted = 'N'
        ) r
        cross join (
            select nvl(sum(s.qty), 0) as fact_units, nvl(sum(s.gross_amount), 0) as fact_gross,
                   nvl(sum(s.net_amount), 0) as fact_net
            from FCT_SALES s
            where s.is_deleted = 'N'
        ) f
        where r.report_units <> f.fact_units
           or abs(r.report_gross - f.fact_gross) > 0.01
           or abs(r.report_net - f.fact_net) > 0.01
      """), "units, gross and net sales of RPT_MONTHLY_SALES = FCT_SALES (tolerance 0.01)", PASS),
    # G3 Consistency - Cross-Mart Metric Alignment
    c("G3", "rpt_top_products_share_matches_monthly", "RPT_TOP_PRODUCTS", "", CUSTOM_SQL, sql("""
        select t.sku_id, t.net_sales, t.share_of_sales_pct, m.total_net_sales
        from RPT_TOP_PRODUCTS t
        cross join (
            select sum(r.net_sales) as total_net_sales
            from RPT_MONTHLY_SALES r
            where r.is_deleted = 'N'
        ) m
        where t.is_deleted = 'N'
          and (m.total_net_sales is null
               or m.total_net_sales = 0
               or abs(t.share_of_sales_pct - round(t.net_sales / nullif(m.total_net_sales, 0) * 100, 2)) > 0.01)
      """), "share_of_sales_pct of RPT_TOP_PRODUCTS fits the total net sales of RPT_MONTHLY_SALES", PASS),
    # G4 Uniqueness - Reporting Grain Uniqueness
    c("G4", "rpt_monthly_sales_grain_unique", "RPT_MONTHLY_SALES", "", CUSTOM_SQL,
      grain("RPT_MONTHLY_SALES", ["year_month", "region", "category"]),
      "one row per year_month + region + category in RPT_MONTHLY_SALES", PASS),
    c("G4", "rpt_production_yield_grain_unique", "RPT_PRODUCTION_YIELD", "", CUSTOM_SQL,
      grain("RPT_PRODUCTION_YIELD", ["year_month", "plant_id", "category"]),
      "one row per year_month + plant_id + category in RPT_PRODUCTION_YIELD", PASS),
    c("G4", "rpt_top_products_sku_id_unique", "RPT_TOP_PRODUCTS", "sku_id", "columnValuesToBeUnique", {},
      "one row per sku_id in RPT_TOP_PRODUCTS", PASS),
    # G5 Completeness - Zero Missing Mandatory Reporting Segments
    c("G5", "rpt_monthly_sales_all_regions_present", "RPT_MONTHLY_SALES", "", CUSTOM_SQL, sql("""
        select distinct nvl(d.region, 'Unknown') as missing_region
        from FCT_SALES f
        join DIM_DISTRIBUTOR d on d.distributor_id = f.distributor_id and d.is_deleted = 'N'
        where f.is_deleted = 'N'
          and not exists (
              select 1
              from RPT_MONTHLY_SALES r
              where r.is_deleted = 'N'
                and r.region = nvl(d.region, 'Unknown')
          )
      """), "every region with sales in FCT_SALES is in RPT_MONTHLY_SALES", PASS),
    c("G5", "rpt_monthly_sales_all_categories_present", "RPT_MONTHLY_SALES", "", CUSTOM_SQL, sql("""
        select distinct nvl(p.category, 'Unknown') as missing_category
        from FCT_SALES f
        join DIM_PRODUCT p on p.sku_id = f.sku_id and p.is_deleted = 'N'
        where f.is_deleted = 'N'
          and not exists (
              select 1
              from RPT_MONTHLY_SALES r
              where r.is_deleted = 'N'
                and r.category = nvl(p.category, 'Unknown')
          )
      """), "every category with sales in FCT_SALES is in RPT_MONTHLY_SALES", PASS),
]

# The SHORT LIST that is used: 19 test cases (bronze 8, silver 6, gold 5), all passing on the demo data.
# The other test cases above are a reserve: put a name in this list to use it too.
SHORT_LIST = (
    # bronze
    "brz_sales_orders_order_date_not_future", "brz_sales_orders_not_empty", "brz_products_not_empty",
    "brz_sales_orders_order_id_present", "brz_distributors_distributor_id_present",
    "brz_products_sku_id_starts_with_sku", "brz_distributors_email_format",
    "brz_distributors_distributor_id_unique",
    # silver
    "slv_sales_orders_order_line_unique", "slv_sales_orders_qty_positive", "slv_sales_orders_sku_in_products",
    "fct_sales_gross_is_qty_x_price", "fct_sales_net_is_gross_less_discount", "slv_distributors_region_fill_rate",
    # gold
    "fct_production_good_qty_formula", "fct_sales_matches_slv_sales_orders",
    "rpt_top_products_share_matches_monthly", "rpt_monthly_sales_grain_unique",
    "rpt_monthly_sales_all_regions_present",
)
ALL_CASES = CASES
CASES = [case for case in ALL_CASES if case["name"] in SHORT_LIST]

MANAGER = {case["no"]: case for case in MANAGER_CASES}


def manager_of(case):
    return MANAGER[case["no"]]


def layer_of(case):
    """The manager's layer of the test case (a SILVER case may sit on a GOLD table: see S5)."""
    return manager_of(case)["layer"]


def table_layer(case):
    """The layer of the table itself - this decides what a failed rule does in our pipeline."""
    prefix = case["table"].split("_")[0]
    return {"BRZ": "bronze", "SLV": "silver"}.get(prefix, "gold")


def severity_of(case):
    """blocking / warning (G5 is 'warning / blocking' in the manager's list: blocking)."""
    return "warning" if manager_of(case)["severity"] == "warning" else "blocking"


def description(case):
    man = manager_of(case)
    return (f"{case['name']}: {man['layer'].capitalize()} - {man['category']} - {man['test']}: "
            f"{case['what']}. Severity: {severity_of(case)}.")


def fails(case):
    return case["result"][0] == "fail"


def blocks_if_added(case):
    """A BRONZE table rule that fails on the demo data: adding it would hold back tables."""
    return table_layer(case) == "bronze" and fails(case)


# ================================================================ THE RULES OF THE TEST LIBRARY
# The 17 kinds of check behind the short list, as rules of the Test Library of the tool (names layer...).
# There they show as "<Layer> - <Category> - <title>" and are picked by hand in Add Test Case (Test Type).
# add_layer_test_cases.py --library creates them, --remove-library removes them.
#
# One rule:
#     name      name of the test definition: layer<1 bronze, 2 silver, 3 gold><manager case><what>
#               (so the Test Library lists them together, in the order of the manager's list)
#     no        the manager case it belongs to: gives the layer, the category and the severity
#     title     the last part of the display name
#     entity    TABLE (added on the table) or COLUMN (added on a column)
#     checks    what it checks, in plain words
#     add_on    on which of our tables / columns to add it
#     same_as   it runs as this test type of the pipeline (same builder, same checks), with the values 'fixed'
#     query     or: its own SQL Query - one SELECT of the BAD rows; the pipeline fills in
#               {{ table_name }}, {{ column_name }} and {{ parameter name }}
#     kinds     COLUMN rules: the kinds of column the tool offers it for (text, number, date)
#     params    the values typed in Add Test Case
#     use       the test cases of the short list made with it: (name, column to pick, values to type)
LIBRARY_PREFIX = "layer"
TEXT, NUMBER, DATE = "text", "number", "date"
ANY = (TEXT, NUMBER, DATE)


def p(name, display, data_type, description, required=True):
    return {"name": name, "displayName": display, "dataType": data_type, "description": description,
            "required": required}


def use(case, column=None, **values):
    """A test case of the list made with this rule. column / values: only when they are not those of the case
    (a case that is a Custom SQL Query in CASES has its column and values in the SQL)."""
    return case, column, values


def query_of(case_name):
    return next(case for case in ALL_CASES if case["name"] == case_name)["params"]["sqlExpression"]


def rule(name, no, title, entity, checks, add_on, same_as=None, fixed=None, query=None, kinds=(), params=(),
         use=()):
    return {"name": LIBRARY_PREFIX + name, "no": no, "title": title, "entity": entity, "checks": checks,
            "add_on": add_on, "same_as": same_as, "fixed": dict(fixed or {}), "query": query, "kinds": tuple(kinds),
            "params": list(params), "use": list(use)}


FILL_RATE_QUERY = sql("""
    select n.total_rows, n.empty_rows
    from (
        select count(*) as total_rows, count(case when t.{{ column_name }} is null then 1 end) as empty_rows
        from {{ table_name }} t
        where t.is_deleted = 'N'
    ) n
    where n.empty_rows > 0 and n.empty_rows * 100 >= n.total_rows * {{ maxEmptyPercent }}
""")["sqlExpression"]
GRAIN_QUERY = sql("""
    select {{ grainColumns }}, count(*) as duplicate_rows
    from {{ table_name }} t
    where t.is_deleted = 'N'
    group by {{ grainColumns }}
    having count(*) > 1
""")["sqlExpression"]

LIBRARY = [
    # ---------------------------------------------------------------- BRONZE
    rule("1B2NonEmptyBatch", "B2", "Non-Empty Batch", "TABLE",
         "The table has at least 1 row.",
         "any BRZ_ table, for example BRZ_SALES_ORDERS, BRZ_PRODUCTS",
         same_as="cgRowCountBetween", fixed=AT_LEAST_1_ROW,
         use=[use("brz_sales_orders_not_empty"), use("brz_products_not_empty")]),
    rule("1B3IdentifierPresent", "B3", "Mandatory Identifier Present", "COLUMN",
         "The column is never empty or only spaces.",
         "a text key column of a BRZ_ table, for example BRZ_SALES_ORDERS.order_id, BRZ_DISTRIBUTORS.distributor_id",
         same_as="cgNoBlankText", kinds=[TEXT],
         use=[use("brz_sales_orders_order_id_present"), use("brz_distributors_distributor_id_present")]),
    rule("1B4CodePattern", "B4", "Code Starts With / Pattern", "COLUMN",
         "Every value fits the pattern (empty values are not checked).",
         "a text code column of a BRZ_ table, for example BRZ_PRODUCTS.sku_id",
         same_as="cgMatchesPattern", kinds=[TEXT],
         params=[p("pattern", "Pattern", "STRING",
                   "What the value must look like: % = any characters, _ = one character. "
                   "Example: SKU% (starts with SKU).")],
         use=[use("brz_products_sku_id_starts_with_sku")]),
    rule("1B4EmailFormat", "B4", "E-mail Format", "COLUMN",
         "Every value looks like name@domain.ext (empty values are not checked).",
         "an e-mail column of a BRZ_ table, for example BRZ_DISTRIBUTORS.email",
         same_as="cgValidEmail", kinds=[TEXT],
         use=[use("brz_distributors_email_format")]),
    rule("1B4DateNotInFuture", "B4", "Date Not In Future", "COLUMN",
         "No date in the column is after today (empty values are not checked).",
         "a date column of a BRZ_ table, for example BRZ_SALES_ORDERS.order_date, BRZ_PRODUCTION_BATCHES.mfg_date",
         same_as="cgDateNotInFuture", kinds=[DATE],
         use=[use("brz_sales_orders_order_date_not_future")]),
    rule("1B5KeyUnique", "B5", "Replay Check (Key Loaded Once)", "COLUMN",
         "No value of the key column is loaded twice.",
         "the business key column of a BRZ_ table, for example BRZ_DISTRIBUTORS.distributor_id",
         same_as="columnValuesToBeUnique", kinds=ANY,
         use=[use("brz_distributors_distributor_id_unique")]),
    # ---------------------------------------------------------------- SILVER
    rule("2S1GrainUnique", "S1", "Entity Grain Unique (2 Columns)", "TABLE",
         "The pair of values of two columns is there only once.",
         "a SLV_ table with a key of two columns, for example SLV_SALES_ORDERS (order_id + line_no)",
         same_as="cgUniqueCombination",
         params=[p("columnA", "Column A", "STRING", "First column of the key, for example order_id."),
                 p("columnB", "Column B", "STRING", "Second column of the key, for example line_no.")],
         use=[use("slv_sales_orders_order_line_unique")]),
    rule("2S2ValuePositive", "S2", "Value Positive", "COLUMN",
         "The number is greater than 0.",
         "a number column of a SLV_ table, for example SLV_SALES_ORDERS.qty",
         same_as="cgValuePositive", kinds=[NUMBER],
         use=[use("slv_sales_orders_qty_positive")]),
    rule("2S3ReferentialIntegrity", "S3", "Referential Integrity", "COLUMN",
         "Every value exists in a column of the master table (empty values are not checked).",
         "a key column of a SLV_ table that points to master data, for example SLV_SALES_ORDERS.sku_id",
         same_as="cgValueExistsInTable", kinds=[TEXT, NUMBER],
         params=[p("refTable", "Master table", "STRING", "Name of the master table, for example SLV_PRODUCTS."),
                 p("refColumn", "Master column", "STRING", "Column of the master table, for example sku_id.")],
         use=[use("slv_sales_orders_sku_in_products")]),
    rule("2S5GrossQtyPrice", "S5", "Gross = Qty x Price", "TABLE",
         "In every row the gross amount = quantity x unit price.",
         "FCT_SALES (gross_amount is not in a SLV_ table)",
         same_as="cgGrossEqualsQtyTimesPrice",
         params=[p("grossColumn", "Gross column", "STRING", "Gross amount column: gross_amount."),
                 p("qtyColumn", "Quantity column", "STRING", "Quantity column: qty."),
                 p("priceColumn", "Price column", "STRING", "Unit price column: unit_price."),
                 p("tolerance", "Tolerance", "NUMBER", "Allowed rounding difference: 0.01 (empty = 0).",
                   required=False)],
         use=[use("fct_sales_gross_is_qty_x_price")]),
    rule("2S5NetGrossDiscount", "S5", "Net = Gross - Discount", "TABLE",
         "In every row the net amount = gross amount less the discount percent.",
         "FCT_SALES (net_amount is not in a SLV_ table)",
         same_as="cgNetEqualsGrossMinusDiscount",
         params=[p("netColumn", "Net column", "STRING", "Net amount column: net_amount."),
                 p("grossColumn", "Gross column", "STRING", "Gross amount column: gross_amount."),
                 p("discountPctColumn", "Discount % column", "STRING", "Discount percent column: discount_pct."),
                 p("tolerance", "Tolerance", "NUMBER", "Allowed rounding difference: 0.01 (empty = 0).",
                   required=False)],
         use=[use("fct_sales_net_is_gross_less_discount")]),
    rule("2S6FillRate", "S6", "Enrichment Fill Rate", "COLUMN",
         "Less than the given percent of the rows has an empty value in the column.",
         "a column of a SLV_ table that must be filled, for example SLV_DISTRIBUTORS.region. "
         "Only on a table with the column is_deleted (SLV_, DIM_, FCT_, RPT_), not on a BRZ_ table",
         query=FILL_RATE_QUERY, kinds=ANY,
         params=[p("maxEmptyPercent", "Max empty percent", "NUMBER",
                   "A number, for example 1: the rule fails when 1 percent or more of the rows is empty.")],
         use=[use("slv_distributors_region_fill_rate", "region", maxEmptyPercent="1")]),
    # ---------------------------------------------------------------- GOLD
    rule("3G1GoodQtyFormula", "G1", "KPI Good Qty = Produced - Rejected", "TABLE",
         "In every row the good quantity = produced quantity - rejected quantity.",
         "FCT_PRODUCTION",
         same_as="cgGoodEqualsProducedMinusRejected",
         params=[p("goodColumn", "Good qty column", "STRING", "Good quantity column: qty_good."),
                 p("producedColumn", "Produced qty column", "STRING", "Produced quantity column: qty_produced."),
                 p("rejectedColumn", "Rejected qty column", "STRING", "Rejected quantity column: qty_rejected.")],
         use=[use("fct_production_good_qty_formula")]),
    rule("3G2SilverGoldReconciliation", "G2", "Silver-to-Gold Reconciliation", "TABLE",
         "Rows, orders, gross and net sales of FCT_SALES are equal to SLV_SALES_ORDERS (tolerance 0.01).",
         "only FCT_SALES (the rule is made for this table; on another table it is not run and the log says why)",
         query=query_of("fct_sales_matches_slv_sales_orders"),
         use=[use("fct_sales_matches_slv_sales_orders")]),
    rule("3G3CrossMartAlignment", "G3", "Cross-Mart Alignment", "TABLE",
         "The share of sales of every product in RPT_TOP_PRODUCTS fits the total net sales of RPT_MONTHLY_SALES.",
         "only RPT_TOP_PRODUCTS (the rule is made for this table; on another table it is not run and the log "
         "says why)",
         query=query_of("rpt_top_products_share_matches_monthly"),
         use=[use("rpt_top_products_share_matches_monthly")]),
    rule("3G4ReportingGrain", "G4", "Reporting Grain", "TABLE",
         "There is only one row per reporting grain (the columns you type).",
         "a RPT_ table, for example RPT_MONTHLY_SALES (year_month, region, category). "
         "Only on a table with the column is_deleted (SLV_, DIM_, FCT_, RPT_), not on a BRZ_ table",
         query=GRAIN_QUERY,
         params=[p("grainColumns", "Grain columns", "STRING",
                   "The columns of the grain with a comma between them, for example: year_month, region, category")],
         use=[use("rpt_monthly_sales_grain_unique", grainColumns="year_month, region, category")]),
    rule("3G5RegionsPresent", "G5", "No Missing Regions", "TABLE",
         "Every region that has sales in FCT_SALES is in RPT_MONTHLY_SALES.",
         "only RPT_MONTHLY_SALES (the rule is made for this table; on another table it is not run and the log "
         "says why)",
         query=query_of("rpt_monthly_sales_all_regions_present"),
         use=[use("rpt_monthly_sales_all_regions_present")]),
]

# For sync_rules_from_openmetadata.py: {rule name: (the test type it runs as, {fixed values})}.
LIBRARY_ALIASES = {r["name"]: (r["same_as"], r["fixed"]) for r in LIBRARY if r["same_as"]}
LIBRARY_IF_IT_FAILS = {
    "bronze": "On a BRZ_ table: the tables built from it are not loaded in that run, and an alert mail is sent.",
    "silver": "The box 'dbt test' turns red in Airflow. The tables are already loaded.",
    "gold": "The box 'dbt test' turns red in Airflow. The tables are already loaded.",
}


def library_layer(r):
    return MANAGER[r["no"]]["layer"]


def library_display(r):
    """What the Test Library and the Test Type list show: <Layer> - <Category> - <title>."""
    man = MANAGER[r["no"]]
    return f"{man['layer'].capitalize()} - {man['category']} - {r['title']}"


def library_description(r):
    man = MANAGER[r["no"]]
    values = "; ".join(f"**{q['displayName']}** - {q['description']}" for q in r["params"]) or "nothing"
    return "\n\n".join([
        f"**{man['layer'].capitalize()} rule, {man['category']}.** Test case {r['no']}: {man['test']}.",
        f"Checks: {r['checks']}",
        f"Add it on: {r['add_on']}.",
        f"Values to type: {values}",
        f"Severity: {man['severity']}.",
        f"If it fails: {LIBRARY_IF_IT_FAILS[man['layer']]}",
        "Run by dbt at the next pipeline run (see sync_rules_from_openmetadata.py).",
    ])


def library_rule_of(case):
    """(the rule of the Test Library to pick for this test case, column to pick, {parameter: value to type})
    or None when no rule of LIBRARY is made for it."""
    for r in LIBRARY:
        for name, column, values in r["use"]:
            if name == case["name"]:
                typed = values or {q["name"]: case["params"][q["name"]] for q in r["params"]
                                   if q["name"] in case["params"]}
                return r, column or case["column"], typed
    return None
