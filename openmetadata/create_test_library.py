"""Add 20 consumer-goods test definitions (B01-B10, F01-F10) to the OpenMetadata Test Library.

    python create_test_library.py          create the 20 (or update them if they already exist)
    python create_test_library.py --list   print the 20 with their enabled flag

After this, open a table in OpenMetadata -> Data Quality tab -> Add test case;
the "B.." / "F.." tests appear in the Test Type list (column tests only for
matching column types: text, number or date).

Only definitions whose name starts with "cg" are touched; built-in definitions are
never changed. The ingestion-bot token is read by om_tools.token() and never printed.
The tests are run by dbt (see sync_rules_from_openmetadata.py), not by OpenMetadata.
"""

import json
import sys
import urllib.error
import urllib.parse
import urllib.request

from om_tools import OM, token

# testPlatform "OpenMetadata" is required: the UI "Add test case" form only lists
# definitions with testPlatform=OpenMetadata. "dbt" says who really runs them.
PLATFORMS = ["OpenMetadata", "dbt"]

TEXT = ["VARCHAR", "CHAR", "STRING", "TEXT", "MEDIUMTEXT", "LOWCARDINALITY"]
NUMBER = ["NUMBER", "NUMERIC", "INT", "FLOAT", "DOUBLE", "DECIMAL", "TINYINT", "SMALLINT", "BIGINT", "BYTEINT"]
DATE = ["DATE", "DATETIME", "TIMESTAMP", "TIMESTAMPZ"]

BRONZE = "Suggested layer: **bronze** (also fine on silver / gold)."
SILVER = "Suggested layer: **silver / gold**."


def p(name, display, data_type, description, required=True):
    return {"name": name, "displayName": display, "dataType": data_type,
            "description": description, "required": required}


def d(name, display, entity, dimension, meaning, example, layer, types=(), params=()):
    kind = "Basic" if display.startswith("B") else "Functional"
    return {
        "name": name,
        "displayName": display,
        "description": f"**{kind} rule {display.split()[0]}.** {meaning}\n\n"
                       f"Example (this project): {example}\n\n{layer}\n\n"
                       "Run by dbt (synced from OpenMetadata by sync_rules_from_openmetadata.py).",
        "entityType": entity,
        "testPlatforms": PLATFORMS,
        "supportedDataTypes": list(types),
        "supportedServices": [],
        "dataQualityDimension": dimension,
        "parameterDefinition": list(params),
    }


DEFINITIONS = [
    d("cgNoBlankText", "B01 No blank text", "COLUMN", "Completeness",
      "The text must not be empty or only spaces (NULL is checked by not-null tests).",
      "BRZ_PRODUCTS.product_name must not be '' or '   '.", BRONZE, TEXT),
    d("cgValuePositive", "B02 Value must be positive", "COLUMN", "Validity",
      "The number must be greater than 0.",
      "BRZ_SALES_ORDERS.qty > 0, BRZ_PRODUCTS.mrp > 0.", BRONZE, NUMBER),
    d("cgValueNotNegative", "B03 Value not negative", "COLUMN", "Validity",
      "The number must be 0 or more.",
      "BRZ_INVENTORY.qty_on_hand >= 0, BRZ_SALES_ORDERS.discount_pct >= 0.", BRONZE, NUMBER),
    d("cgValidEmail", "B04 Valid email format", "COLUMN", "Validity",
      "The text must look like an email address (name@domain.ext).",
      "BRZ_DISTRIBUTORS.email such as 'orders@abc-traders.in'.", BRONZE, TEXT),
    d("cgTextLengthBetween", "B05 Text length between", "COLUMN", "Validity",
      "The number of characters must be between a minimum and a maximum.",
      "BRZ_PRODUCTS.sku_id length between 3 and 20.", BRONZE, TEXT,
      [p("minLength", "Min length", "INT", "Shortest allowed text, e.g. 3."),
       p("maxLength", "Max length", "INT", "Longest allowed text, e.g. 20.")]),
    d("cgMatchesPattern", "B06 Starts with / pattern", "COLUMN", "Validity",
      "The text must match a SQL LIKE pattern (% = any characters, _ = one character).",
      "BRZ_PRODUCTS.sku_id LIKE 'SKU%'.", BRONZE, TEXT,
      [p("pattern", "LIKE pattern", "STRING", "SQL LIKE pattern, e.g. SKU% (starts with SKU) or %@%.%.")]),
    d("cgFlagYN", "B07 Flag must be Y or N", "COLUMN", "Validity",
      "The flag column may only contain 'Y' or 'N'.",
      "BRZ_PRODUCTS.is_active, BRZ_DISTRIBUTORS.is_active in ('Y','N').", BRONZE, TEXT),
    d("cgDateNotInFuture", "B08 Date not in the future", "COLUMN", "Validity",
      "The date must be today or earlier.",
      "BRZ_SALES_ORDERS.order_date <= today, BRZ_PRODUCTION_BATCHES.mfg_date <= today.", BRONZE, DATE),
    d("cgUniqueCombination", "B09 Unique combination of 2 columns", "TABLE", "Uniqueness",
      "The pair of values in two columns must appear only once in the table.",
      "BRZ_SALES_ORDERS: (order_id, line_no) is unique.", BRONZE, (),
      [p("columnA", "Column A", "STRING", "First column name, e.g. order_id."),
       p("columnB", "Column B", "STRING", "Second column name, e.g. line_no.")]),
    d("cgRowCountBetween", "B10 Row count between", "TABLE", "Integrity",
      "The table must have between a minimum and a maximum number of rows.",
      "BRZ_PRODUCTS has between 1 and 100000 rows.", BRONZE, (),
      [p("minRows", "Min rows", "INT", "Fewest rows allowed, e.g. 1."),
       p("maxRows", "Max rows", "INT", "Most rows allowed, e.g. 100000.")]),
    d("cgValueExistsInTable", "F01 Value exists in master table", "COLUMN", "Integrity",
      "Every value must exist in a column of a master table (foreign key check).",
      "BRZ_SALES_ORDERS.sku_id must exist in BRZ_PRODUCTS.sku_id.", BRONZE, TEXT + NUMBER,
      [p("refTable", "Master table", "STRING", "Master table name, e.g. BRZ_PRODUCTS."),
       p("refColumn", "Master column", "STRING", "Column in the master table, e.g. sku_id.")]),
    d("cgColumnALessOrEqualB", "F02 Column A <= Column B", "TABLE", "Consistency",
      "In every row the value of column A must be less than or equal to column B (numbers or dates).",
      "BRZ_SALES_ORDERS: order_date <= ship_date; BRZ_PRODUCTION_BATCHES: mfg_date <= expiry_date, "
      "qty_rejected <= qty_produced.", BRONZE, (),
      [p("columnA", "Column A (smaller)", "STRING", "Column that must be smaller or equal, e.g. order_date."),
       p("columnB", "Column B (bigger)", "STRING", "Column that must be bigger or equal, e.g. ship_date.")]),
    d("cgPercentBetween0And100", "F03 Percent between 0 and 100", "COLUMN", "Validity",
      "A percentage must be between 0 and 100.",
      "FCT_SALES.discount_pct, FCT_PRODUCTION.yield_pct between 0 and 100.", SILVER, NUMBER),
    d("cgPriceNotAboveMrp", "F04 Price not above MRP", "TABLE", "Consistency",
      "The selling price must not be higher than the product MRP (looked up in the product table).",
      "FCT_SALES.unit_price <= DIM_PRODUCT.mrp, joined on sku_id.", SILVER, (),
      [p("priceColumn", "Price column", "STRING", "Price column in this table, e.g. unit_price."),
       p("keyColumn", "Product key column", "STRING", "Product key in both tables, e.g. sku_id."),
       p("productTable", "Product table", "STRING", "Table that holds the MRP, e.g. DIM_PRODUCT."),
       p("mrpColumn", "MRP column", "STRING", "MRP column in the product table, e.g. mrp.")]),
    d("cgGrossEqualsQtyTimesPrice", "F05 Gross = qty x price", "TABLE", "Accuracy",
      "Gross amount must equal quantity x unit price (within a small tolerance).",
      "FCT_SALES: gross_amount = qty * unit_price.", SILVER, (),
      [p("grossColumn", "Gross column", "STRING", "Gross amount column, e.g. gross_amount."),
       p("qtyColumn", "Quantity column", "STRING", "Quantity column, e.g. qty."),
       p("priceColumn", "Price column", "STRING", "Unit price column, e.g. unit_price."),
       p("tolerance", "Tolerance", "NUMBER", "Allowed rounding difference, default 0.01.", required=False)]),
    d("cgNetEqualsGrossMinusDiscount", "F06 Net = gross - discount", "TABLE", "Accuracy",
      "Net amount must equal gross amount minus the discount percent (within a small tolerance).",
      "FCT_SALES: net_amount = gross_amount * (1 - discount_pct / 100).", SILVER, (),
      [p("netColumn", "Net column", "STRING", "Net amount column, e.g. net_amount."),
       p("grossColumn", "Gross column", "STRING", "Gross amount column, e.g. gross_amount."),
       p("discountPctColumn", "Discount % column", "STRING", "Discount percent column (0-100), e.g. discount_pct."),
       p("tolerance", "Tolerance", "NUMBER", "Allowed rounding difference, default 0.01.", required=False)]),
    d("cgGoodEqualsProducedMinusRejected", "F07 Good qty = produced - rejected", "TABLE", "Accuracy",
      "Good quantity must equal produced quantity minus rejected quantity.",
      "FCT_PRODUCTION: qty_good = qty_produced - qty_rejected.", SILVER, (),
      [p("goodColumn", "Good qty column", "STRING", "Good quantity column, e.g. qty_good."),
       p("producedColumn", "Produced qty column", "STRING", "Produced quantity column, e.g. qty_produced."),
       p("rejectedColumn", "Rejected qty column", "STRING", "Rejected quantity column, e.g. qty_rejected.")]),
    d("cgNoSalesForInactiveProduct", "F08 No sales for inactive products", "TABLE", "Consistency",
      "There must be no sales rows for products marked inactive in the product table.",
      "FCT_SALES.sku_id must not point to a DIM_PRODUCT row with is_active = 'N'.", SILVER, (),
      [p("keyColumn", "Product key column", "STRING", "Product key in both tables, e.g. sku_id."),
       p("productTable", "Product table", "STRING", "Table with the active flag, e.g. DIM_PRODUCT."),
       p("activeColumn", "Active flag column", "STRING", "Y/N active flag in the product table, e.g. is_active.")]),
    d("cgStockNotExpired", "F09 Stock not expired", "COLUMN", "Validity",
      "Stock on hand must not be expired: the days-to-expiry column must be 0 or more.",
      "FCT_INVENTORY.days_to_expiry >= 0.", SILVER, NUMBER),
    d("cgShippedWithinDays", "F10 Shipped within N days", "COLUMN", "Validity",
      "Orders must be shipped within N days: the days-to-ship column must be <= N.",
      "FCT_SALES.days_to_ship <= 7.", SILVER, NUMBER,
      [p("maxDays", "Max days", "INT", "Most days allowed between order and shipping, e.g. 7.")]),
]


def call(method, path, body=None, content_type="application/json"):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(OM + path, data=data, method=method,
                                 headers={"Authorization": f"Bearer {token()}", "Content-Type": content_type})
    with urllib.request.urlopen(req, timeout=60) as r:
        text = r.read()
        return json.loads(text) if text else {}


def existing(name):
    try:
        return call("GET", f"/dataQuality/testDefinitions/name/{urllib.parse.quote(name)}")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return None
        raise


def cmd_create():
    for body in DEFINITIONS:
        old = existing(body["name"])
        if old and old.get("provider") == "system":
            print(f"  SKIP {body['name']}: a built-in definition has this name")
            continue
        new = call("PUT", "/dataQuality/testDefinitions", body)
        off = bool(old) and old.get("enabled") is False
        if off:     # a PUT switches the rule on again: a rule that was switched off stays off
            call("PATCH", f"/dataQuality/testDefinitions/{old['id']}",
                 [{"op": "replace", "path": "/enabled", "value": False}], "application/json-patch+json")
        print(f"  {'updated' if old else 'created'}  {new['name']:<36} {new['displayName']}"
              + ("  (stays switched off)" if off else ""))
    print(f"Done: {len(DEFINITIONS)} test definitions in the OpenMetadata Test Library.")


def cmd_list():
    print(f"  {'Name':<36} {'Display name':<38} {'Type':<7} Enabled")
    for body in DEFINITIONS:
        cur = existing(body["name"])
        state = "MISSING" if cur is None else str(cur.get("enabled", True))
        print(f"  {body['name']:<36} {body['displayName']:<38} {body['entityType']:<7} {state}")


if __name__ == "__main__":
    try:
        cmd_list() if "--list" in sys.argv[1:] else cmd_create()
    except urllib.error.HTTPError as e:
        raise SystemExit(f"OpenMetadata answered HTTP {e.code}: {e.read().decode(errors='replace')[:500]}")
    except urllib.error.URLError as e:
        raise SystemExit(f"OpenMetadata is not reachable at {OM}: {e.reason}")
