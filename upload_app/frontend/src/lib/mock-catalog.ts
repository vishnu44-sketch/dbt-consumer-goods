/**
 * Mock data catalog used when NEXT_PUBLIC_USE_MOCK=true.
 *
 * Same shape as GET /api/catalog/... on the real backend. The tables, columns and rules
 * follow the real dbt project (dbt_project\models); row counts are made-up demo numbers.
 * Kept apart from mock.ts so the upload mock and the catalog mock can change independently.
 */
import type {
  CatalogGroup,
  CatalogLayer,
  CatalogLayerId,
  CatalogPreview,
  CatalogPreviewValue,
  CatalogRule,
  CatalogRuleResult,
  CatalogTable,
  CatalogTableDetail,
} from "@/lib/types";

/** Rules and columns as written below; `column` and the last test `result` are added on request. */
type MockRule = Omit<CatalogRule, "column" | "result">;
interface MockColumn {
  name: string;
  type: string | null;
  description: string;
  rules: MockRule[];
}

function delay(min = 250, max = 700): Promise<void> {
  const ms = Math.round(min + Math.random() * (max - min));
  return new Promise((resolve) => setTimeout(resolve, ms));
}

/* ------------------------------------------------------------------ */
/* rule helpers                                                        */
/* ------------------------------------------------------------------ */

const notNull: MockRule = { test: "not_null", rule_id: null, label: "Not null", severity: "error" };
const unique: MockRule = { test: "unique", rule_id: null, label: "Unique", severity: "error" };
const warnNotNull: MockRule = { ...notNull, severity: "warn" };
const warnUnique: MockRule = { ...unique, severity: "warn" };

function accepted(values: string[], severity = "error"): MockRule {
  return { test: "accepted_values", rule_id: null, label: `One of: ${values.join(", ")}`, severity };
}

function relates(table: string, column: string, severity = "error"): MockRule {
  return { test: "relationships", rule_id: null, label: `Exists in ${table}.${column}`, severity };
}

function rule(ruleId: string, label: string, severity = "error", test = "expression_is_true"): MockRule {
  return { test, rule_id: ruleId, label, severity };
}

const R001 = (s = "error") => rule("R001", "Quantity on a sales order line must be greater than 0", s);
const R002 = (s = "error") => rule("R002", "Expiry date must be after the manufacturing date", s);
const R003 = (s = "error") => rule("R003", "Ship date must not be before the order date", s);
const R004 = (s = "error") => rule("R004", "Unit price must not be above the product's MRP", s);
const R005 = (s = "error") => rule("R005", "Rejected quantity must not be greater than quantity produced", s);
const R006 = (s = "error") =>
  rule("R006", "SKU must exist in the product master", s, "relationships");

const ruleIdColumn = (ids: string): MockColumn => ({
  name: "RULE_ID",
  type: "VARCHAR2(100)",
  description: `Rule(s) the row breaks, e.g. '${ids}'. Several rules are separated by '; '.`,
  rules: [notNull],
});
const rejectReasonColumn: MockColumn = {
  name: "REJECT_REASON",
  type: "VARCHAR2(4000)",
  description: "Plain-English reason(s) the row was rejected.",
  rules: [notNull],
};
const loadedAtColumn = (layer: "bronze" | "silver"): MockColumn => ({
  name: "LOADED_AT",
  type: "TIMESTAMP(6)",
  description:
    layer === "bronze"
      ? "When the row was loaded into the BRONZE table."
      : "When the source row was loaded into BRONZE.",
  rules: [],
});
const rejectedAtColumn: MockColumn = {
  name: "REJECTED_AT",
  type: "TIMESTAMP(6)",
  description: "When the row was moved to the rejected table.",
  rules: [],
};

/* ------------------------------------------------------------------ */
/* tables                                                              */
/* ------------------------------------------------------------------ */

type Col = [name: string, type: string, description: string, rules?: MockRule[]];

interface MockTable {
  name: string;
  layer: CatalogLayerId;
  group: CatalogGroup | null;
  description: string;
  row_count: number | null;
  columns: MockColumn[];
  table_rules?: MockRule[];
  depends_on?: string[];
}

function cols(list: Col[]): MockColumn[] {
  return list.map(([name, type, description, rules = []]) => ({ name, type, description, rules }));
}

const LAYERS: Omit<CatalogLayer, "table_count">[] = [
  {
    id: "bronze",
    name: "Bronze",
    description:
      "Raw tables loaded from the uploaded Excel files, exactly as received (bad rows included), plus a LOADED_AT timestamp.",
  },
  {
    id: "silver_clean",
    name: "Silver - clean",
    description:
      "Cleaned, typed and de-duplicated rows that pass every rule. Gold is built only from these tables.",
  },
  {
    id: "silver_rejected",
    name: "Silver - rejected",
    description:
      "Rows that break at least one rule, with their original values, the rule id(s) and the reason.",
  },
  {
    id: "gold",
    name: "Gold",
    description: "Star schema for reporting: dimensions, facts and ready-made report tables.",
  },
];

const TABLES: MockTable[] = [
  /* ---------------- bronze ---------------- */
  {
    name: "BRZ_PRODUCTS",
    layer: "bronze",
    group: null,
    description: "Product master (one row per SKU) as received from products.xlsx.",
    row_count: 42,
    columns: [
      ...cols([
        ["SKU_ID", "VARCHAR2(50)", "Business key of the product (stock keeping unit), e.g. SKU001.", [warnUnique, warnNotNull]],
        ["PRODUCT_NAME", "VARCHAR2(200)", "Product name shown on the pack."],
        ["CATEGORY", "VARCHAR2(100)", "Product category - Home Care, Personal Care or Food & Beverages.", [accepted(["Home Care", "Personal Care", "Food & Beverages"], "warn")]],
        ["PACK_SIZE", "VARCHAR2(50)", "Pack size as text, e.g. 500 ml or 1 kg."],
        ["MRP", "NUMBER", "Maximum retail price of one unit (INR). No sale may be priced above it."],
        ["SHELF_LIFE_DAYS", "NUMBER", "Days from manufacture until the product expires."],
        ["IS_ACTIVE", "VARCHAR2(10)", "Y = on sale, N = discontinued. Raw data also contains 'y' and 'Yes'.", [accepted(["Y", "N"], "warn")]],
      ]),
      loadedAtColumn("bronze"),
    ],
  },
  {
    name: "BRZ_DISTRIBUTORS",
    layer: "bronze",
    group: null,
    description: "Distributors who buy from us, as received from distributors.xlsx.",
    row_count: 26,
    columns: [
      ...cols([
        ["DISTRIBUTOR_ID", "VARCHAR2(50)", "Business key of the distributor, e.g. DIS001.", [warnUnique, warnNotNull]],
        ["DISTRIBUTOR_NAME", "VARCHAR2(200)", "Trading name of the distributor."],
        ["REGION", "VARCHAR2(50)", "Sales region - North, South, East or West.", [accepted(["North", "South", "East", "West"], "warn")]],
        ["CITY", "VARCHAR2(100)", "City where the distributor is based."],
        ["EMAIL", "VARCHAR2(200)", "Contact email of the distributor (some arrive blank).", [warnNotNull]],
        ["IS_ACTIVE", "VARCHAR2(10)", "Y = active, N = inactive. Raw data also contains 'Yes' and 'Active'.", [accepted(["Y", "N"], "warn")]],
      ]),
      loadedAtColumn("bronze"),
    ],
  },
  {
    name: "BRZ_PRODUCTION_BATCHES",
    layer: "bronze",
    group: null,
    description: "Production batches made in our plants, as received from production_batches.xlsx.",
    row_count: 1215,
    columns: [
      ...cols([
        ["BATCH_ID", "VARCHAR2(50)", "Business key of the production batch.", [warnUnique, warnNotNull]],
        ["PLANT_ID", "VARCHAR2(20)", "Plant that made the batch."],
        ["SKU_ID", "VARCHAR2(50)", "Product made in the batch."],
        ["MFG_DATE", "DATE", "Manufacturing date."],
        ["EXPIRY_DATE", "DATE", "Expiry date of the batch."],
        ["QTY_PRODUCED", "NUMBER", "Units produced in the batch."],
        ["QTY_REJECTED", "NUMBER", "Units rejected by quality control."],
      ]),
      loadedAtColumn("bronze"),
    ],
    table_rules: [R002("warn"), R005("warn")],
  },
  {
    name: "BRZ_INVENTORY",
    layer: "bronze",
    group: null,
    description:
      "Stock on hand per warehouse and batch on a snapshot date, as received from inventory.xlsx.",
    row_count: 3480,
    columns: [
      ...cols([
        ["WAREHOUSE_ID", "VARCHAR2(20)", "Warehouse holding the stock."],
        ["SKU_ID", "VARCHAR2(50)", "Product in stock.", [R006("warn")]],
        ["BATCH_ID", "VARCHAR2(50)", "Production batch the stock comes from."],
        ["SNAPSHOT_DATE", "DATE", "Date the stock was counted."],
        ["QTY_ON_HAND", "NUMBER", "Units in stock on the snapshot date (must not be negative).", [{ test: "expression_is_true", rule_id: null, label: "qty_on_hand >= 0", severity: "warn" }]],
      ]),
      loadedAtColumn("bronze"),
    ],
  },
  {
    name: "BRZ_SALES_ORDERS",
    layer: "bronze",
    group: null,
    description: "Sales order lines (one row per order line), as received from sales_orders.xlsx.",
    row_count: 8932,
    columns: [
      ...cols([
        ["ORDER_ID", "VARCHAR2(50)", "Business key of the sales order.", [warnNotNull]],
        ["LINE_NO", "NUMBER", "Line number within the order.", [warnNotNull]],
        ["DISTRIBUTOR_ID", "VARCHAR2(50)", "Distributor who placed the order."],
        ["SKU_ID", "VARCHAR2(50)", "Product ordered.", [R006("warn")]],
        ["ORDER_DATE", "DATE", "Date the order was placed."],
        ["SHIP_DATE", "DATE", "Date the line was shipped; empty while the line is pending."],
        ["QTY", "NUMBER", "Units ordered."],
        ["UNIT_PRICE", "NUMBER", "Selling price of one unit (INR) before discount."],
        ["DISCOUNT_PCT", "NUMBER", "Line discount in percent (0-100)."],
      ]),
      loadedAtColumn("bronze"),
    ],
    table_rules: [R001("warn"), R003("warn"), R004("warn")],
  },

  /* ---------------- silver - clean ---------------- */
  {
    name: "SLV_PRODUCTS",
    layer: "silver_clean",
    group: null,
    description: "One clean row per product: names trimmed, categories and Y/N flags standardised.",
    row_count: 40,
    columns: [
      ...cols([
        ["SKU_ID", "VARCHAR2(50)", "Business key of the product, upper case.", [unique, notNull]],
        ["PRODUCT_NAME", "VARCHAR2(200)", "Product name, trimmed.", [notNull]],
        ["CATEGORY", "VARCHAR2(100)", "Personal Care, Home Care or Food & Beverages.", [accepted(["Home Care", "Personal Care", "Food & Beverages"])]],
        ["PACK_SIZE", "VARCHAR2(50)", "Pack size as printed on the pack."],
        ["MRP", "NUMBER(10,2)", "Maximum retail price of one unit (INR).", [notNull]],
        ["SHELF_LIFE_DAYS", "NUMBER", "Shelf life from the manufacturing date, in days."],
        ["IS_ACTIVE", "CHAR(1)", "Y = on sale, N = discontinued.", [accepted(["Y", "N"])]],
      ]),
      loadedAtColumn("silver"),
    ],
    depends_on: ["BRZ_PRODUCTS"],
  },
  {
    name: "SLV_DISTRIBUTORS",
    layer: "silver_clean",
    group: null,
    description: "One clean row per distributor: regions standardised, emails in lower case.",
    row_count: 25,
    columns: [
      ...cols([
        ["DISTRIBUTOR_ID", "VARCHAR2(50)", "Business key of the distributor.", [unique, notNull]],
        ["DISTRIBUTOR_NAME", "VARCHAR2(200)", "Trading name of the distributor.", [notNull]],
        ["REGION", "VARCHAR2(50)", "North, South, East or West.", [accepted(["North", "South", "East", "West"])]],
        ["CITY", "VARCHAR2(100)", "City where the distributor is based."],
        ["EMAIL", "VARCHAR2(200)", "Contact email in lower case. Can be empty."],
        ["IS_ACTIVE", "CHAR(1)", "Y = active distributor, N = inactive.", [accepted(["Y", "N"])]],
      ]),
      loadedAtColumn("silver"),
    ],
    depends_on: ["BRZ_DISTRIBUTORS"],
  },
  {
    name: "SLV_PRODUCTION_BATCHES",
    layer: "silver_clean",
    group: null,
    description: "Production batches that pass every rule (R002, R005, R006 and no duplicates).",
    row_count: 1188,
    columns: cols([
      ["BATCH_ID", "VARCHAR2(50)", "Business key of the batch.", [unique, notNull]],
      ["PLANT_ID", "VARCHAR2(20)", "Plant that made the batch (PL01-PL04).", [notNull]],
      ["SKU_ID", "VARCHAR2(50)", "Product made.", [relates("SLV_PRODUCTS", "SKU_ID")]],
      ["MFG_DATE", "DATE", "Manufacturing date.", [notNull]],
      ["EXPIRY_DATE", "DATE", "Date the batch expires.", [notNull]],
      ["QTY_PRODUCED", "NUMBER", "Units produced in the batch.", [notNull]],
      ["QTY_REJECTED", "NUMBER", "Units rejected by quality control."],
      ["LOADED_AT", "TIMESTAMP(6)", "When the source row was loaded into BRONZE."],
    ]),
    table_rules: [R002(), R005()],
    depends_on: ["BRZ_PRODUCTION_BATCHES", "SLV_PRODUCTS"],
  },
  {
    name: "SLV_INVENTORY",
    layer: "silver_clean",
    group: null,
    description: "Inventory snapshot rows with a known product and a quantity that is not negative.",
    row_count: 3402,
    columns: cols([
      ["WAREHOUSE_ID", "VARCHAR2(20)", "Warehouse holding the stock (WH01-WH05).", [notNull]],
      ["SKU_ID", "VARCHAR2(50)", "Product in stock.", [relates("SLV_PRODUCTS", "SKU_ID")]],
      ["BATCH_ID", "VARCHAR2(50)", "Production batch of the stock."],
      ["SNAPSHOT_DATE", "DATE", "Date the stock was counted.", [notNull]],
      ["QTY_ON_HAND", "NUMBER", "Units in stock on the snapshot date.", [notNull]],
      ["LOADED_AT", "TIMESTAMP(6)", "When the source row was loaded into BRONZE."],
    ]),
    depends_on: ["BRZ_INVENTORY", "SLV_PRODUCTS"],
  },
  {
    name: "SLV_SALES_ORDERS",
    layer: "silver_clean",
    group: null,
    description:
      "Sales order lines that pass every rule (R000-R007). Pending lines (no ship date) are kept.",
    row_count: 8611,
    columns: cols([
      ["ORDER_ID", "VARCHAR2(50)", "Sales order number, e.g. SO000101.", [notNull]],
      ["LINE_NO", "NUMBER", "Line number within the order. order_id + line_no is the key.", [notNull]],
      ["DISTRIBUTOR_ID", "VARCHAR2(50)", "Distributor who placed the order.", [relates("SLV_DISTRIBUTORS", "DISTRIBUTOR_ID")]],
      ["SKU_ID", "VARCHAR2(50)", "Product sold.", [R006()]],
      ["ORDER_DATE", "DATE", "Date the order was placed.", [notNull]],
      ["SHIP_DATE", "DATE", "Date the line shipped. NULL = not shipped yet (pending).", [R003()]],
      ["QTY", "NUMBER", "Units ordered.", [R001()]],
      ["UNIT_PRICE", "NUMBER(10,2)", "Selling price per unit on the order (INR).", [R004()]],
      ["DISCOUNT_PCT", "NUMBER(5,2)", "Line discount in percent (0-100)."],
      ["LOADED_AT", "TIMESTAMP(6)", "When the source row was loaded into BRONZE."],
    ]),
    table_rules: [
      { test: "unique_combination_of_columns", rule_id: "R007", label: "order_id + line_no is unique (no duplicate lines)", severity: "error" },
    ],
    depends_on: ["BRZ_SALES_ORDERS", "SLV_PRODUCTS", "SLV_DISTRIBUTORS"],
  },

  /* ---------------- silver - rejected ---------------- */
  {
    name: "SLV_PRODUCTS_REJECTED",
    layer: "silver_rejected",
    group: null,
    description: "Product rows that could not be cleaned (missing or duplicate SKU).",
    row_count: 2,
    columns: [
      ...cols([
        ["SKU_ID", "VARCHAR2(50)", "Original SKU as received."],
        ["PRODUCT_NAME", "VARCHAR2(200)", "Original product name."],
        ["CATEGORY", "VARCHAR2(100)", "Original category."],
        ["MRP", "VARCHAR2(50)", "Original MRP value."],
      ]),
      ruleIdColumn("R000"),
      rejectReasonColumn,
      loadedAtColumn("silver"),
      rejectedAtColumn,
    ],
    depends_on: ["BRZ_PRODUCTS"],
  },
  {
    name: "SLV_DISTRIBUTORS_REJECTED",
    layer: "silver_rejected",
    group: null,
    description: "Distributor rows that could not be cleaned (missing or duplicate id).",
    row_count: 1,
    columns: [
      ...cols([
        ["DISTRIBUTOR_ID", "VARCHAR2(50)", "Original distributor id as received."],
        ["DISTRIBUTOR_NAME", "VARCHAR2(200)", "Original trading name."],
        ["REGION", "VARCHAR2(50)", "Original region."],
      ]),
      ruleIdColumn("R007"),
      rejectReasonColumn,
      loadedAtColumn("silver"),
      rejectedAtColumn,
    ],
    depends_on: ["BRZ_DISTRIBUTORS"],
  },
  {
    name: "SLV_PRODUCTION_BATCHES_REJECTED",
    layer: "silver_rejected",
    group: null,
    description: "Production batches that break R002, R005 or R006, with the original values.",
    row_count: 27,
    columns: [
      ...cols([
        ["BATCH_ID", "VARCHAR2(50)", "Original batch id."],
        ["PLANT_ID", "VARCHAR2(20)", "Original plant id."],
        ["SKU_ID", "VARCHAR2(50)", "Original SKU."],
        ["MFG_DATE", "VARCHAR2(50)", "Original manufacturing date."],
        ["EXPIRY_DATE", "VARCHAR2(50)", "Original expiry date."],
        ["QTY_PRODUCED", "VARCHAR2(50)", "Original quantity produced."],
        ["QTY_REJECTED", "VARCHAR2(50)", "Original quantity rejected."],
      ]),
      ruleIdColumn("R002; R005"),
      rejectReasonColumn,
      loadedAtColumn("silver"),
      rejectedAtColumn,
    ],
    depends_on: ["BRZ_PRODUCTION_BATCHES", "SLV_PRODUCTS"],
  },
  {
    name: "SLV_INVENTORY_REJECTED",
    layer: "silver_rejected",
    group: null,
    description: "Inventory rows with an unknown SKU or a negative quantity.",
    row_count: 78,
    columns: [
      ...cols([
        ["WAREHOUSE_ID", "VARCHAR2(20)", "Original warehouse id."],
        ["SKU_ID", "VARCHAR2(50)", "Original SKU."],
        ["BATCH_ID", "VARCHAR2(50)", "Original batch id."],
        ["SNAPSHOT_DATE", "VARCHAR2(50)", "Original snapshot date."],
        ["QTY_ON_HAND", "VARCHAR2(50)", "Original quantity on hand."],
      ]),
      ruleIdColumn("R006"),
      rejectReasonColumn,
      loadedAtColumn("silver"),
      rejectedAtColumn,
    ],
    depends_on: ["BRZ_INVENTORY", "SLV_PRODUCTS"],
  },
  {
    name: "SLV_SALES_ORDERS_REJECTED",
    layer: "silver_rejected",
    group: null,
    description:
      "Every bronze sales order line that breaks at least one rule, with its ORIGINAL raw values, the rule(s) and the reason(s).",
    row_count: 321,
    columns: [
      ...cols([
        ["ORDER_ID", "VARCHAR2(50)", "Original order id as received."],
        ["LINE_NO", "VARCHAR2(50)", "Original line number."],
        ["DISTRIBUTOR_ID", "VARCHAR2(50)", "Original distributor id."],
        ["SKU_ID", "VARCHAR2(50)", "Original SKU."],
        ["ORDER_DATE", "VARCHAR2(50)", "Original order date."],
        ["SHIP_DATE", "VARCHAR2(50)", "Original ship date."],
        ["QTY", "VARCHAR2(50)", "Original quantity."],
        ["UNIT_PRICE", "VARCHAR2(50)", "Original unit price."],
        ["DISCOUNT_PCT", "VARCHAR2(50)", "Original discount percent."],
      ]),
      {
        ...ruleIdColumn("R001; R004"),
        rules: [
          notNull,
          accepted(["R000", "R001", "R003", "R004", "R006", "R007"]),
        ],
      },
      rejectReasonColumn,
      loadedAtColumn("silver"),
      rejectedAtColumn,
    ],
    depends_on: ["BRZ_SALES_ORDERS", "SLV_PRODUCTS"],
  },

  /* ---------------- gold - dims ---------------- */
  {
    name: "DIM_DATE",
    layer: "gold",
    group: "dims",
    description: "One row per calendar day covering every order, batch and snapshot date.",
    row_count: 1096,
    columns: cols([
      ["DATE_KEY", "NUMBER(8)", "Surrogate key of the day as a number in YYYYMMDD form, e.g. 20250131.", [unique, notNull]],
      ["CALENDAR_DATE", "DATE", "The calendar day (Oracle DATE, no time part).", [unique, notNull]],
      ["DAY_OF_MONTH", "NUMBER(2)", "Day number within the month (1-31)."],
      ["DAY_NAME", "VARCHAR2(9)", "English day name, e.g. Monday."],
      ["DAY_OF_WEEK", "NUMBER(1)", "Day number within the week, 1 = Monday ... 7 = Sunday (ISO)."],
      ["WEEK_OF_YEAR", "NUMBER(2)", "ISO week number (1-53)."],
      ["MONTH_NUM", "NUMBER(2)", "Month number (1-12)."],
      ["MONTH_NAME", "VARCHAR2(9)", "English month name, e.g. January."],
      ["YEAR_MONTH", "VARCHAR2(7)", "Year and month as text, e.g. 2025-01. Used to group reports by month.", [notNull]],
      ["QUARTER", "VARCHAR2(2)", "Calendar quarter, Q1 to Q4.", [accepted(["Q1", "Q2", "Q3", "Q4"])]],
      ["YEAR_NUM", "NUMBER(4)", "Calendar year, e.g. 2025."],
      ["IS_WEEKEND", "CHAR(1)", "Y for Saturday and Sunday, N for weekdays.", [accepted(["Y", "N"])]],
    ]),
    depends_on: [],
  },
  {
    name: "DIM_PRODUCT",
    layer: "gold",
    group: "dims",
    description: "One row per product (SKU). Cleaning and de-duplication happen in silver.",
    row_count: 40,
    columns: cols([
      ["SKU_ID", "VARCHAR2(50)", "Business key of the product, e.g. SKU001.", [unique, notNull]],
      ["PRODUCT_NAME", "VARCHAR2(200)", "Product name, e.g. Neem Fresh Bath Soap.", [notNull]],
      ["CATEGORY", "VARCHAR2(100)", "Personal Care, Home Care or Food & Beverages.", [accepted(["Home Care", "Personal Care", "Food & Beverages"])]],
      ["PACK_SIZE", "VARCHAR2(50)", "Pack size as printed on the pack, e.g. 100 g."],
      ["MRP", "NUMBER(10,2)", "Maximum retail price of one unit (INR). Used to value stock.", [notNull]],
      ["SHELF_LIFE_DAYS", "NUMBER", "Shelf life from the manufacturing date, in days."],
      ["IS_ACTIVE", "CHAR(1)", "Y = product is on sale, N = discontinued.", [accepted(["Y", "N"])]],
    ]),
    depends_on: ["SLV_PRODUCTS"],
  },
  {
    name: "DIM_DISTRIBUTOR",
    layer: "gold",
    group: "dims",
    description: "One row per distributor with region, city and contact details.",
    row_count: 25,
    columns: cols([
      ["DISTRIBUTOR_ID", "VARCHAR2(50)", "Business key of the distributor, e.g. DIS001.", [unique, notNull]],
      ["DISTRIBUTOR_NAME", "VARCHAR2(200)", "Trading name of the distributor.", [notNull]],
      ["REGION", "VARCHAR2(50)", "Sales region - North, South, East or West.", [accepted(["North", "South", "East", "West"])]],
      ["CITY", "VARCHAR2(100)", "City where the distributor is based."],
      ["EMAIL", "VARCHAR2(200)", "Contact email in lower case. Can be empty - see has_email."],
      ["HAS_EMAIL", "CHAR(1)", "Y if an email is on file, N if it is missing.", [accepted(["Y", "N"])]],
      ["IS_ACTIVE", "CHAR(1)", "Y = active distributor, N = inactive.", [accepted(["Y", "N"])]],
    ]),
    depends_on: ["SLV_DISTRIBUTORS"],
  },

  /* ---------------- gold - facts ---------------- */
  {
    name: "FCT_SALES",
    layer: "gold",
    group: "facts",
    description:
      "One row per sales order line (shipped and pending). Category and region are not stored here: join DIM_PRODUCT / DIM_DISTRIBUTOR.",
    row_count: 8611,
    columns: cols([
      ["ORDER_ID", "VARCHAR2(50)", "Sales order number, e.g. SO000101.", [notNull]],
      ["LINE_NO", "NUMBER", "Line number within the order. order_id + line_no is the key.", [notNull]],
      ["DISTRIBUTOR_ID", "VARCHAR2(50)", "Distributor who placed the order.", [relates("DIM_DISTRIBUTOR", "DISTRIBUTOR_ID")]],
      ["SKU_ID", "VARCHAR2(50)", "Product sold.", [relates("DIM_PRODUCT", "SKU_ID")]],
      ["ORDER_DATE", "DATE", "Date the order was placed.", [notNull]],
      ["ORDER_DATE_KEY", "NUMBER(8)", "order_date as YYYYMMDD; joins to DIM_DATE.DATE_KEY.", [relates("DIM_DATE", "DATE_KEY")]],
      ["SHIP_DATE", "DATE", "Date the line shipped. NULL = not shipped yet (pending)."],
      ["DAYS_TO_SHIP", "NUMBER", "Days between order_date and ship_date. NULL while pending.", [R003()]],
      ["IS_SHIPPED", "CHAR(1)", "Y if the line has shipped (ship_date filled), N if pending.", [accepted(["Y", "N"])]],
      ["QTY", "NUMBER", "Units ordered.", [R001()]],
      ["UNIT_PRICE", "NUMBER(10,2)", "Selling price per unit on the order (INR).", [R004()]],
      ["DISCOUNT_PCT", "NUMBER(5,2)", "Line discount in percent (0-100)."],
      ["GROSS_AMOUNT", "NUMBER(14,2)", "qty x unit_price, before discount (INR)."],
      ["NET_AMOUNT", "NUMBER(14,2)", "Revenue after the line discount (INR), from the net_amount macro."],
    ]),
    table_rules: [
      { test: "unique_combination_of_columns", rule_id: "R007", label: "order_id + line_no is unique", severity: "error" },
    ],
    depends_on: ["SLV_SALES_ORDERS", "DIM_PRODUCT", "DIM_DISTRIBUTOR"],
  },
  {
    name: "FCT_PRODUCTION",
    layer: "gold",
    group: "facts",
    description: "One row per production batch with good units, rejection % and yield %.",
    row_count: 1188,
    columns: cols([
      ["BATCH_ID", "VARCHAR2(50)", "Business key of the batch, e.g. BAT00001.", [unique, notNull]],
      ["PLANT_ID", "VARCHAR2(20)", "Plant that made the batch (PL01-PL04).", [notNull]],
      ["SKU_ID", "VARCHAR2(50)", "Product made.", [relates("DIM_PRODUCT", "SKU_ID")]],
      ["MFG_DATE", "DATE", "Manufacturing date."],
      ["MFG_DATE_KEY", "NUMBER(8)", "mfg_date as YYYYMMDD; joins to DIM_DATE.DATE_KEY.", [relates("DIM_DATE", "DATE_KEY")]],
      ["EXPIRY_DATE", "DATE", "Date the batch expires.", [R002()]],
      ["QTY_PRODUCED", "NUMBER", "Units produced in the batch."],
      ["QTY_REJECTED", "NUMBER", "Units rejected by quality control.", [R005()]],
      ["QTY_GOOD", "NUMBER", "qty_produced - qty_rejected."],
      ["REJECTION_PCT", "NUMBER(5,1)", "qty_rejected as a percentage of qty_produced (1 decimal)."],
      ["YIELD_PCT", "NUMBER(5,1)", "qty_good as a percentage of qty_produced (1 decimal)."],
    ]),
    depends_on: ["SLV_PRODUCTION_BATCHES", "DIM_PRODUCT"],
  },
  {
    name: "FCT_INVENTORY",
    layer: "gold",
    group: "facts",
    description: "Stock on hand per warehouse, product and batch, with days to expiry and stock value.",
    row_count: 3402,
    columns: cols([
      ["WAREHOUSE_ID", "VARCHAR2(20)", "Warehouse holding the stock (WH01-WH05).", [notNull]],
      ["SKU_ID", "VARCHAR2(50)", "Product in stock.", [relates("DIM_PRODUCT", "SKU_ID")]],
      ["BATCH_ID", "VARCHAR2(50)", "Production batch of the stock."],
      ["SNAPSHOT_DATE", "DATE", "Date the stock was counted.", [notNull]],
      ["SNAPSHOT_DATE_KEY", "NUMBER(8)", "snapshot_date as YYYYMMDD; joins to DIM_DATE.DATE_KEY.", [relates("DIM_DATE", "DATE_KEY")]],
      ["QTY_ON_HAND", "NUMBER", "Units in stock on the snapshot date."],
      ["EXPIRY_DATE", "DATE", "Expiry date of the batch. NULL if the batch is unknown."],
      ["DAYS_TO_EXPIRY", "NUMBER", "expiry_date - snapshot_date in days. Negative = already expired."],
      ["STOCK_VALUE", "NUMBER(14,2)", "qty_on_hand x product MRP (INR)."],
    ]),
    depends_on: ["SLV_INVENTORY", "SLV_PRODUCTION_BATCHES", "DIM_PRODUCT"],
  },

  /* ---------------- gold - reports ---------------- */
  {
    name: "RPT_MONTHLY_SALES",
    layer: "gold",
    group: "reports",
    description: "Dashboard: sales per month, region and product category (shipped + pending).",
    row_count: 432,
    columns: cols([
      ["YEAR_MONTH", "VARCHAR2(7)", "Month of the order date, e.g. 2025-01.", [notNull]],
      ["REGION", "VARCHAR2(50)", "Distributor region - North, South, East or West."],
      ["CATEGORY", "VARCHAR2(100)", "Product category."],
      ["ORDER_COUNT", "NUMBER", "Number of distinct orders with at least one line in the group."],
      ["UNITS", "NUMBER", "Units ordered."],
      ["GROSS_SALES", "NUMBER(14,2)", "Sales before discount (INR)."],
      ["NET_SALES", "NUMBER(14,2)", "Sales after discount (INR)."],
    ]),
    table_rules: [
      { test: "unique_combination_of_columns", rule_id: null, label: "year_month + region + category is unique", severity: "error" },
    ],
    depends_on: ["FCT_SALES", "DIM_DATE", "DIM_DISTRIBUTOR", "DIM_PRODUCT"],
  },
  {
    name: "RPT_PRODUCTION_YIELD",
    layer: "gold",
    group: "reports",
    description: "Yield and rejection % per month, plant and product category.",
    row_count: 432,
    columns: cols([
      ["YEAR_MONTH", "VARCHAR2(7)", "Month of the manufacturing date, e.g. 2025-01.", [notNull]],
      ["PLANT_ID", "VARCHAR2(20)", "Plant (PL01-PL04)."],
      ["CATEGORY", "VARCHAR2(100)", "Product category."],
      ["BATCHES", "NUMBER", "Number of batches made."],
      ["QTY_PRODUCED", "NUMBER", "Units produced."],
      ["QTY_REJECTED", "NUMBER", "Units rejected."],
      ["REJECTION_PCT", "NUMBER(5,1)", "qty_rejected as a percentage of qty_produced (1 decimal)."],
      ["YIELD_PCT", "NUMBER(5,1)", "Good units as a percentage of qty_produced (1 decimal)."],
    ]),
    depends_on: ["FCT_PRODUCTION", "DIM_DATE", "DIM_PRODUCT"],
  },
  {
    name: "RPT_NEAR_EXPIRY_STOCK",
    layer: "gold",
    group: "reports",
    description: "Stock on the latest snapshot that expires within 90 days, with its value at risk.",
    row_count: 117,
    columns: cols([
      ["SNAPSHOT_DATE", "DATE", "Latest snapshot date in FCT_INVENTORY."],
      ["WAREHOUSE_ID", "VARCHAR2(20)", "Warehouse holding the stock."],
      ["SKU_ID", "VARCHAR2(50)", "Product."],
      ["PRODUCT_NAME", "VARCHAR2(200)", "Product name."],
      ["CATEGORY", "VARCHAR2(100)", "Product category."],
      ["BATCH_ID", "VARCHAR2(50)", "Production batch."],
      ["EXPIRY_DATE", "DATE", "Expiry date of the batch."],
      ["DAYS_TO_EXPIRY", "NUMBER", "Days from the snapshot date to expiry."],
      ["QTY_ON_HAND", "NUMBER", "Units in stock."],
      ["STOCK_VALUE", "NUMBER(14,2)", "qty_on_hand x MRP (INR) - value at risk of expiring."],
    ]),
    depends_on: ["FCT_INVENTORY", "DIM_PRODUCT"],
  },
  {
    name: "RPT_TOP_PRODUCTS",
    layer: "gold",
    group: "reports",
    description: "Products ranked by net sales, with their share of total sales.",
    row_count: null,
    columns: cols([
      ["SALES_RANK", "NUMBER", "1 = highest net sales. Ties are broken by sku_id.", [unique, notNull]],
      ["SKU_ID", "VARCHAR2(50)", "Product.", [unique]],
      ["PRODUCT_NAME", "VARCHAR2(200)", "Product name."],
      ["CATEGORY", "VARCHAR2(100)", "Product category."],
      ["UNITS", "NUMBER", "Units ordered."],
      ["NET_SALES", "NUMBER(14,2)", "Sales after discount (INR)."],
      ["SHARE_OF_SALES_PCT", "NUMBER(5,2)", "net_sales as a percentage of the net sales of all SKUs (2 decimals)."],
    ]),
    depends_on: ["FCT_SALES", "DIM_PRODUCT"],
  },
];

/* ------------------------------------------------------------------ */
/* public mock catalog api (same shape as the real api)                */
/* ------------------------------------------------------------------ */

/** Last `dbt test` run of the mock: a few hours ago. */
const TESTS_RUN_AT = new Date(Date.now() - 3 * 60 * 60 * 1000).toISOString();

/**
 * Bad rows found by the last mock test run, as "TABLE|COLUMN|rule" (rule = rule_id or test name,
 * empty column = table rule). Like the real demo data: the bronze tables carry the dirty rows
 * (warnings only); silver and gold pass every rule.
 */
const MOCK_BAD_ROWS: Record<string, number> = {
  "BRZ_PRODUCTS|SKU_ID|unique": 1,
  "BRZ_PRODUCTS|IS_ACTIVE|accepted_values": 2,
  "BRZ_DISTRIBUTORS|EMAIL|not_null": 3,
  "BRZ_DISTRIBUTORS|IS_ACTIVE|accepted_values": 2,
  "BRZ_PRODUCTION_BATCHES||R002": 10,
  "BRZ_PRODUCTION_BATCHES||R005": 10,
  "BRZ_INVENTORY|SKU_ID|R006": 5,
  "BRZ_INVENTORY|QTY_ON_HAND|expression_is_true": 10,
  "BRZ_SALES_ORDERS|SKU_ID|R006": 10,
  "BRZ_SALES_ORDERS||R001": 10,
  "BRZ_SALES_ORDERS||R003": 10,
  "BRZ_SALES_ORDERS||R004": 10,
};

function mockResult(table: string, column: string | null, rule: MockRule): CatalogRuleResult {
  const bad = MOCK_BAD_ROWS[`${table}|${column ?? ""}|${rule.rule_id ?? rule.test}`];
  if (!bad) return { status: "pass", failures: 0, message: null };
  const warn = rule.severity.toLowerCase().startsWith("warn");
  return {
    status: warn ? "warn" : "fail",
    failures: bad,
    message: `Got ${bad} result${bad === 1 ? "" : "s"}, configured to ${warn ? "warn" : "fail"} if != 0`,
  };
}

function withResult(table: string, column: string | null, rule: MockRule): CatalogRule {
  return { ...rule, column, result: mockResult(table, column, rule) };
}

function notFound(message: string): Error {
  return new Error(message);
}

function summary(t: MockTable): CatalogTable {
  return {
    name: t.name,
    model: t.name.toLowerCase(),
    layer: t.layer,
    group: t.group,
    description: t.description,
    row_count: t.row_count,
    column_count: t.columns.length,
  };
}

/* ------------------------------------------------------------------ */
/* data preview: made-up but plausible rows, the same on every call    */
/* ------------------------------------------------------------------ */

const pick = <T,>(list: T[], i: number): T => list[i % list.length];
const pad = (n: number, width: number) => String(n).padStart(width, "0");
const isoDay = (i: number) => `2026-${pad((i % 9) + 1, 2)}-${pad(((i * 3) % 27) + 1, 2)}`;

const MOCK_REASONS: Record<string, string> = {
  R000: "Duplicate row: the same business key was already loaded",
  R001: "Quantity on a sales order line must be greater than 0",
  R002: "Expiry date must be after the manufacturing date",
  R003: "Ship date must not be before the order date",
  R004: "Unit price must not be above the product's MRP",
  R005: "Rejected quantity must not be greater than quantity produced",
  R006: "The SKU does not exist in the product master",
  R007: "The distributor does not exist in the distributor master",
};
const MOCK_RULE_SETS = ["R001", "R004", "R006", "R001; R004", "R003", "R002", "R005", "R000"];

function mockCell(column: MockColumn, i: number, table: string): CatalogPreviewValue {
  const name = column.name.toUpperCase();
  const type = (column.type ?? "").toUpperCase();
  const n = i + 1;
  if (name === "RULE_ID") return pick(MOCK_RULE_SETS, i);
  if (name === "REJECT_REASON") {
    return pick(MOCK_RULE_SETS, i)
      .split("; ")
      .map((id) => MOCK_REASONS[id] ?? id)
      .join("; ");
  }
  if (type.startsWith("TIMESTAMP")) return `2026-11-27T09:${pad(41 + (i % 10), 2)}:${pad((i * 7) % 60, 2)}`;
  if (type.startsWith("DATE") || /_DATE$/.test(name) || name === "FULL_DATE") {
    const day = isoDay(i);
    return type.startsWith("DATE") || i % 7 !== 6 ? day : day.split("-").reverse().join("/");
  }
  if (name === "EMAIL") return i % 4 === 3 ? null : `orders${n}@distributor${n}.example`;
  if (/SKU/.test(name)) return `SKU${pad(n, 3)}`;
  if (/DISTRIBUTOR_(ID|KEY)$/.test(name)) return type.startsWith("NUMBER") ? n : `DIS${pad(n, 3)}`;
  if (/BATCH_ID$/.test(name)) return `BAT${pad(n, 5)}`;
  if (/ORDER_ID$/.test(name)) return `SO${pad(1000 + n, 6)}`;
  if (/PLANT/.test(name) || /WAREHOUSE/.test(name)) return `${/PLANT/.test(name) ? "PL" : "WH"}${pad((i % 3) + 1, 2)}`;
  if (name === "YEAR") return 2026;
  if (name === "MONTH") return (i % 12) + 1;
  if (/_NAME$/.test(name)) {
    if (/MONTH/.test(name)) return pick(["January", "February", "March", "April", "May", "June"], i);
    if (/DAY/.test(name)) return pick(["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"], i);
    if (/DISTRIBUTOR/.test(name)) return `${pick(["Sunrise", "Metro", "Apex", "Coastal", "Prime"], i)} Traders ${n}`;
    return `${pick(["Fresh", "Bright", "Pure", "Soft", "Daily"], i)} ${pick(["Soap", "Shampoo", "Detergent", "Tea", "Biscuits"], i + 2)} ${pick(["100 g", "500 ml", "1 kg"], i)}`;
  }
  if (name === "CATEGORY") return pick(["Home Care", "Personal Care", "Food & Beverages"], i);
  if (name === "REGION") return pick(["North", "South", "East", "West"], i);
  if (name === "CITY") return pick(["Delhi", "Chennai", "Kolkata", "Mumbai", "Pune", "Jaipur"], i);
  if (name === "PACK_SIZE") return pick(["100 g", "500 ml", "1 kg", "200 ml"], i);
  if (/^IS_/.test(name)) return table.startsWith("BRZ_") && i % 5 === 4 ? "Yes" : pick(["Y", "Y", "Y", "N"], i);
  const asText = (v: number): CatalogPreviewValue => (type.startsWith("NUMBER") ? v : String(v));
  if (/(_KEY|_ID|_NO)$/.test(name)) return asText(/_NO$/.test(name) ? (i % 4) + 1 : 20260100 + n);
  if (/PCT|RATE|YIELD|SHARE/.test(name)) return asText(Math.round(((i * 37) % 250) / 10 * 100) / 100);
  if (/PRICE|MRP/.test(name)) return asText(45 + ((i * 17) % 300) + 0.5);
  if (/AMOUNT|REVENUE|SALES|VALUE/.test(name)) return asText(12500 + ((i * 7919) % 480000) + 0.75);
  if (/QTY|UNITS|ROWS|COUNT|STOCK|DAYS|RANK/.test(name)) return asText(/RANK/.test(name) ? n : 40 + ((i * 613) % 4800));
  if (type.startsWith("NUMBER")) return 100 + ((i * 97) % 9000);
  return `${name.toLowerCase().replace(/_/g, " ")} ${n}`;
}

export const mockCatalogApi = {
  async catalogPreview(name: string, limit = 10): Promise<CatalogPreview> {
    await delay(400, 1100);
    const t = TABLES.find((x) => x.name === name.toUpperCase());
    if (!t) throw notFound(`Unknown table '${name}'`);
    const shown = Math.min(limit, t.row_count ?? 0);
    return {
      table: t.name,
      columns: t.columns.map((c) => ({
        name: c.name.toLowerCase(),
        type: (c.type ?? "").replace(/\(.*?\)/g, "").trim() || null,
      })),
      rows: Array.from({ length: shown }, (_, i) => t.columns.map((c) => mockCell(c, i, t.name))),
      row_count_shown: shown,
      total_rows: t.row_count,
      ordered_by: t.columns[0]?.name.toLowerCase() ?? null,
    };
  },

  async catalogLayers(): Promise<CatalogLayer[]> {
    await delay();
    return LAYERS.map((l) => ({
      ...l,
      table_count: TABLES.filter((t) => t.layer === l.id).length,
    }));
  },

  async catalogTables(layerId: string): Promise<CatalogTable[]> {
    await delay();
    if (!LAYERS.some((l) => l.id === layerId)) throw notFound(`Unknown layer '${layerId}'`);
    return TABLES.filter((t) => t.layer === layerId).map(summary);
  },

  async catalogTable(name: string): Promise<CatalogTableDetail> {
    await delay();
    const t = TABLES.find((x) => x.name === name.toUpperCase());
    if (!t) throw notFound(`Unknown table '${name}'`);
    const layer = LAYERS.find((l) => l.id === t.layer);
    return {
      ...summary(t),
      layer_name: layer?.name ?? t.layer,
      columns: t.columns.map((c) => ({
        ...c,
        rules: c.rules.map((r) => withResult(t.name, c.name, r)),
      })),
      table_rules: (t.table_rules ?? []).map((r) => withResult(t.name, null, r)),
      depends_on: [...(t.depends_on ?? [])],
      tests_run_at: TESTS_RUN_AT,
    };
  },
};
