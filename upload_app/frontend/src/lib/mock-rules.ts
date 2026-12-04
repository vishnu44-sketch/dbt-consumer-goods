/**
 * Mock business rules used when NEXT_PUBLIC_USE_MOCK=true.
 *
 * Same shape as /api/rules on the real backend. Rules live in memory only (a page reload
 * brings the demo set back); the preview returns made-up counts.
 */
import { ApiError } from "@/lib/api-error";
import type {
  BusinessRule,
  RuleColumn,
  RuleInput,
  RuleLayer,
  RuleOptions,
  RuleParams,
  RulePreview,
  RuleTable,
} from "@/lib/types";

function delay(min = 250, max = 700): Promise<void> {
  const ms = Math.round(min + Math.random() * (max - min));
  return new Promise((resolve) => setTimeout(resolve, ms));
}

type Col = [name: string, type: string];

function columns(list: Col[]): RuleColumn[] {
  return list.map(([name, type]) => ({
    name,
    type,
    kind: type === "NUMBER" ? "number" : type === "DATE" ? "date" : "text",
  }));
}

const SALES: Col[] = [
  ["order_id", "VARCHAR2"],
  ["line_no", "NUMBER"],
  ["distributor_id", "VARCHAR2"],
  ["sku_id", "VARCHAR2"],
  ["order_date", "DATE"],
  ["ship_date", "DATE"],
  ["qty", "NUMBER"],
  ["unit_price", "NUMBER"],
  ["discount_pct", "NUMBER"],
];
const PRODUCTS: Col[] = [
  ["sku_id", "VARCHAR2"],
  ["product_name", "VARCHAR2"],
  ["category", "VARCHAR2"],
  ["mrp", "NUMBER"],
  ["shelf_life_days", "NUMBER"],
  ["is_active", "VARCHAR2"],
];
const BATCHES: Col[] = [
  ["batch_id", "VARCHAR2"],
  ["plant_id", "VARCHAR2"],
  ["sku_id", "VARCHAR2"],
  ["mfg_date", "DATE"],
  ["expiry_date", "DATE"],
  ["qty_produced", "NUMBER"],
  ["qty_rejected", "NUMBER"],
];

function table(name: string, cols: Col[]): RuleTable {
  return { name, model: name.toLowerCase(), columns: columns(cols) };
}

const LAYERS: RuleOptions["layers"] = [
  {
    id: "bronze",
    name: "Bronze",
    tables: [
      table("BRZ_PRODUCTION_BATCHES", BATCHES),
      table("BRZ_PRODUCTS", PRODUCTS),
      table("BRZ_SALES_ORDERS", SALES),
    ],
  },
  {
    id: "silver",
    name: "Silver",
    tables: [
      table("SLV_PRODUCTION_BATCHES", BATCHES),
      table("SLV_PRODUCTS", PRODUCTS),
      table("SLV_SALES_ORDERS", SALES),
    ],
  },
  {
    id: "gold",
    name: "Gold",
    tables: [
      table("DIM_PRODUCT", PRODUCTS),
      table("FCT_SALES", [...SALES, ["net_amount", "NUMBER"]]),
    ],
  },
];

const RULE_TYPES: RuleOptions["rule_types"] = [
  { id: "not_null", label: "Not empty", needs_column: true, help: "The column must have a value in every row." },
  { id: "unique", label: "Unique", needs_column: true, help: "No value of the column may occur more than once." },
  {
    id: "between",
    label: "Between (min / max)",
    needs_column: true,
    help: "The value must lie between a minimum and a maximum (one of the two is enough). Empty values are not flagged.",
  },
  {
    id: "accepted_values",
    label: "Allowed values",
    needs_column: true,
    help: "The value must be one of a fixed list. Empty values are not flagged.",
  },
  {
    id: "relationships",
    label: "Must exist in another table",
    needs_column: true,
    help: "Every value must also exist in a column of another table (e.g. a product id).",
  },
  {
    id: "custom",
    label: "Custom condition",
    needs_column: false,
    help: "A condition that must be TRUE for a good row, e.g. ship_date >= order_date.",
  },
];

const SEVERITIES: RuleOptions["severities"] = [
  { id: "error", label: "Error", help: "Must pass: a bad row fails the dbt test run." },
  { id: "warn", label: "Warning", help: "Bad rows are reported, the run still succeeds." },
];

function findTable(name: string): { layer: RuleLayer; table: RuleTable } {
  const key = name.trim().toUpperCase();
  for (const layer of LAYERS) {
    const found = layer.tables.find((t) => t.name === key);
    if (found) return { layer: layer.id, table: found };
  }
  throw new ApiError(`Unknown table '${name}'. Choose one from the list.`, 400);
}

function relation(layer: RuleLayer, t: RuleTable): string {
  return layer === "bronze" ? `{{ source('bronze', '${t.model}') }}` : `{{ ref('${t.model}') }}`;
}

function literal(value: string | number, kind: RuleColumn["kind"]): string {
  const text = String(value).trim();
  if (kind === "number") {
    if (!/^-?\d+(\.\d+)?$/.test(text)) throw new ApiError(`'${text}' is not a number.`, 400);
    return text;
  }
  if (kind === "date") {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(text)) throw new ApiError("Write the date as YYYY-MM-DD.", 400);
    return `date '${text}'`;
  }
  return `'${text.replace(/'/g, "''")}'`;
}

/** The SELECT of the bad rows, like backend\rules.py builds it (with fewer checks). */
function buildSql(input: RuleInput): { sql: string; layer: RuleLayer; table: RuleTable } {
  const { layer, table: t } = findTable(input.table);
  const rel = relation(layer, t);
  const col = t.columns.find((c) => c.name === (input.column ?? "").toLowerCase());
  if (input.rule_type !== "custom" && !col) {
    throw new ApiError("Choose the column the rule checks.", 400);
  }
  const p = input.params;
  const name = col?.name ?? "";
  const kind = col?.kind ?? "text";
  let sql: string;
  switch (input.rule_type) {
    case "not_null":
      sql = `select *\nfrom ${rel}\nwhere ${name} is null`;
      break;
    case "unique":
      sql =
        `select *\nfrom ${rel}\nwhere ${name} in (\n    select ${name}\n    from ${rel}\n` +
        `    where ${name} is not null\n    group by ${name}\n    having count(*) > 1\n)`;
      break;
    case "between": {
      if (kind === "text") throw new ApiError("A min / max rule needs a number or date column.", 400);
      const parts: string[] = [];
      if (p.min !== undefined && String(p.min).trim() !== "") parts.push(`${name} < ${literal(p.min, kind)}`);
      if (p.max !== undefined && String(p.max).trim() !== "") parts.push(`${name} > ${literal(p.max, kind)}`);
      if (parts.length === 0) throw new ApiError("Enter a minimum, a maximum or both.", 400);
      sql = `select *\nfrom ${rel}\nwhere ${parts.join(" or ")}`;
      break;
    }
    case "accepted_values": {
      const values = p.values ?? [];
      if (values.length === 0) throw new ApiError("Enter at least one allowed value.", 400);
      sql = `select *\nfrom ${rel}\nwhere ${name} not in (${values.map((v) => literal(v, kind)).join(", ")})`;
      break;
    }
    case "relationships": {
      if (!p.to_table) throw new ApiError("Choose the other table from the list.", 400);
      const other = findTable(p.to_table);
      const toCol = other.table.columns.find((c) => c.name === (p.to_column ?? "").toLowerCase());
      if (!toCol) throw new ApiError(`Choose a column of ${other.table.name}.`, 400);
      sql =
        `select t.*\nfrom ${rel} t\nwhere t.${name} is not null\n  and not exists (\n    select 1\n` +
        `    from ${relation(other.layer, other.table)} p\n    where p.${toCol.name} = t.${name}\n)`;
      break;
    }
    default: {
      const condition = (p.condition ?? "").replace(/\s+/g, " ").trim();
      if (!condition) throw new ApiError("Enter the condition, e.g. ship_date >= order_date.", 400);
      if (/;|--|\/\*|\*\/|[{}]/.test(condition)) {
        throw new ApiError("The condition must not contain a semicolon, comments or curly brackets.", 400);
      }
      if (/\b(select|insert|update|delete|merge|drop|alter|create|truncate|grant|execute|begin|declare)\b/i.test(condition)) {
        throw new ApiError("That word is not allowed in a condition.", 400);
      }
      sql = `select *\nfrom ${rel}\nwhere not (${condition})`;
    }
  }
  return { sql, layer, table: t };
}

function fileText(rule: Omit<BusinessRule, "file">): string {
  const off = rule.enabled ? "" : "enabled=false, ";
  const header = [
    `-- rule_id: ${rule.rule_id}`,
    `-- layer: ${rule.layer}`,
    `-- table: ${rule.table.toLowerCase()}`,
    `-- column: ${rule.column ?? ""}`.trimEnd(),
    `-- description: ${rule.description}`,
    `-- severity: ${rule.severity}`,
    `-- rule_type: ${rule.rule_type}`,
    `-- created_by: ${rule.created_by}`,
  ];
  if (rule.params) header.push(`-- params: ${JSON.stringify(rule.params)}`);
  return [
    ...header,
    `{{ config(${off}severity='${rule.severity}', tags=['business_rule']) }}`,
    "-- Returns the BAD rows. 0 rows = PASS.",
    rule.sql,
    "",
  ].join("\n");
}

function withFile(rule: Omit<BusinessRule, "file">): BusinessRule {
  return { ...rule, file: fileText(rule) };
}

function slug(text: string): string {
  const s = text.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40);
  return s.replace(/_+$/, "") || "rule";
}

function seed(
  ruleId: string,
  tableName: string,
  column: string | null,
  description: string,
  condition: string,
  status: BusinessRule["last_result"]["status"],
  failures: number | null,
): BusinessRule {
  const { layer, table: t } = findTable(tableName);
  return withFile({
    rule_id: ruleId,
    name: `${ruleId}_${slug(description)}_${layer}`,
    layer,
    table: t.name,
    column,
    description,
    severity: layer === "bronze" ? "warn" : "error",
    rule_type: "custom",
    enabled: true,
    created_by: "system",
    params: null,
    sql: `select *\nfrom ${relation(layer, t)}\nwhere not (${condition})`,
    editable: false,
    deletable: false,
    last_result: { status, failures, message: null },
  });
}

function seedRules(): BusinessRule[] {
  const rules = [
    seed("R001", "BRZ_SALES_ORDERS", "qty", "Quantity on a sales order line must be greater than 0", "qty > 0", "warn", 10),
    seed("R001", "SLV_SALES_ORDERS", "qty", "Quantity on a sales order line must be greater than 0", "qty > 0", "pass", 0),
    seed("R002", "BRZ_PRODUCTION_BATCHES", "expiry_date", "Expiry date must be after the manufacturing date", "expiry_date > mfg_date", "warn", 4),
    seed("R002", "SLV_PRODUCTION_BATCHES", "expiry_date", "Expiry date must be after the manufacturing date", "expiry_date > mfg_date", "pass", 0),
    seed("R003", "BRZ_SALES_ORDERS", "ship_date", "Ship date must not be before the order date", "ship_date >= order_date", "warn", 6),
    seed("R003", "SLV_SALES_ORDERS", "ship_date", "Ship date must not be before the order date", "ship_date >= order_date", "pass", 0),
    seed("R005", "SLV_PRODUCTION_BATCHES", "qty_rejected", "Rejected quantity must not be greater than quantity produced", "qty_rejected <= qty_produced", "pass", 0),
  ];
  const input: RuleInput = {
    table: "SLV_SALES_ORDERS",
    column: "discount_pct",
    rule_type: "between",
    params: { min: 0, max: 50 },
    description: "Discount must not be more than 50%",
    severity: "error",
  };
  rules.push(fromInput("R013", input, "admin", true));
  return rules;
}

function fromInput(ruleId: string, input: RuleInput, createdBy: string, enabled: boolean): BusinessRule {
  const { sql, layer, table: t } = buildSql(input);
  const description = input.description.replace(/\s+/g, " ").trim();
  if (!description) throw new ApiError("Enter a description.", 400);
  return withFile({
    rule_id: ruleId,
    name: `${ruleId}_${slug(description)}_${layer}`,
    layer,
    table: t.name,
    column: input.rule_type === "custom" ? null : (input.column ?? "").toLowerCase() || null,
    description,
    severity: input.severity,
    rule_type: input.rule_type,
    enabled,
    created_by: createdBy,
    params: cleanParams(input.params),
    sql,
    editable: true,
    deletable: true,
    last_result: { status: "not_run", failures: null, message: null },
  });
}

function cleanParams(params: RuleParams): RuleParams {
  return JSON.parse(JSON.stringify(params)) as RuleParams;
}

let rules: BusinessRule[] | null = null;

function all(): BusinessRule[] {
  if (rules === null) rules = seedRules();
  return rules;
}

function find(name: string): BusinessRule {
  const found = all().find((r) => r.name === name);
  if (!found) throw new ApiError(`Rule '${name}' not found`, 404);
  return found;
}

function nextRuleId(): string {
  const max = all().reduce((m, r) => Math.max(m, Number(r.rule_id.slice(1)) || 0), 0);
  return `R${String(max + 1).padStart(3, "0")}`;
}

function sorted(list: BusinessRule[]): BusinessRule[] {
  return [...list].sort((a, b) => a.rule_id.localeCompare(b.rule_id) || a.name.localeCompare(b.name));
}

export const mockRulesApi = {
  async rules(): Promise<BusinessRule[]> {
    await delay();
    return sorted(all());
  },

  async ruleOptions(): Promise<RuleOptions> {
    await delay(150, 400);
    return { layers: LAYERS, rule_types: RULE_TYPES, severities: SEVERITIES, next_rule_id: nextRuleId() };
  },

  async rulePreview(input: RuleInput): Promise<RulePreview> {
    await delay(500, 1100);
    const { sql, table: t } = buildSql(input);
    const total = t.name.includes("SALES") ? 9000 : 500;
    // made-up numbers: bronze tables have a few bad rows, the others are clean
    const bad = t.name.startsWith("BRZ_") ? 10 : 0;
    const shown = t.columns.slice(0, 6);
    const sample = Array.from({ length: bad }, (_, i) =>
      Object.fromEntries(
        shown.map((c) => [
          c.name,
          c.kind === "number" ? -i : c.kind === "date" ? "2026-03-0" + ((i % 9) + 1) : `${c.name.toUpperCase()}_${i + 1}`,
        ]),
      ),
    );
    return { sql, bad_rows: bad, total_rows: total, columns: shown.map((c) => c.name), sample };
  },

  async ruleCreate(input: RuleInput): Promise<BusinessRule> {
    await delay();
    const ruleId = (input.rule_id ?? "").trim().toUpperCase() || nextRuleId();
    if (!/^R\d{3}$/.test(ruleId)) throw new ApiError("The rule id must look like R013 (R + 3 digits).", 400);
    if (all().some((r) => r.rule_id === ruleId)) throw new ApiError(`Rule ${ruleId} already exists`, 409);
    const created = fromInput(ruleId, input, "admin", true);
    rules = [...all(), created];
    return created;
  },

  async ruleUpdate(name: string, input: RuleInput): Promise<BusinessRule> {
    await delay();
    const current = find(name);
    if (!current.editable) {
      throw new ApiError("This rule was not made on the Rules page and cannot be edited here.", 400);
    }
    const changed = { ...fromInput(current.rule_id, input, current.created_by, current.enabled), name };
    if (changed.layer !== current.layer) {
      throw new ApiError("A rule cannot move to another layer. Add a new rule instead.", 400);
    }
    rules = all().map((r) => (r.name === name ? changed : r));
    return changed;
  },

  async ruleSetEnabled(name: string, enabled: boolean): Promise<BusinessRule> {
    await delay(150, 400);
    const changed = withFile({ ...find(name), enabled });
    rules = all().map((r) => (r.name === name ? changed : r));
    return changed;
  },

  async ruleDelete(name: string): Promise<void> {
    await delay(150, 400);
    if (!find(name).deletable) {
      throw new ApiError("System rules cannot be deleted. Switch the rule off instead.", 400);
    }
    rules = all().filter((r) => r.name !== name);
  },
};
