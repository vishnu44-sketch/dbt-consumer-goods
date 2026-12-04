/** admin = everything + manage users; uploader = check and send files; viewer = read-only. */
export type Role = "admin" | "uploader" | "viewer";

export interface User {
  username: string;
  full_name: string;
  role: Role;
}

/** A user account as the admin endpoints return it. */
export interface AdminUser {
  username: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  created_at: string; // ISO
  created_by: string | null;
  last_login: string | null; // ISO, null = never logged in
}

export interface NewUser {
  username: string;
  full_name: string;
  role: Role;
  password: string;
}

export interface UserChanges {
  full_name?: string;
  role?: Role;
  is_active?: boolean;
}

export type ColumnType = "text" | "number" | "date" | "code";

export interface SourceColumn {
  name: string;
  type: ColumnType;
  required: boolean;
  /** Short explanation of the column (from the database comment), when there is one. */
  description?: string;
  /** Regex the values must match (older sources only; the database-driven ones have none). */
  pattern?: string;
}

export interface Source {
  id: string;
  name: string;
  description: string;
  format: "xlsx" | "csv";
  columns: SourceColumn[];
}

export type CheckStatus = "OK" | "WARNING" | "REFUSED";

export interface Issue {
  check: string;
  row: number | null;
  column?: string | null;
  message: string;
}

export interface CheckSummary {
  rows: number;
  min_date: string | null;
  max_date: string | null;
  columns: string[];
  preview: Record<string, string | number | null>[];
}

/** Header row of the file compared with the expected layout. */
export interface ColumnMatch {
  expected: string[];
  matched: string[]; // expected columns found in the file
  missing: string[]; // expected columns not found
  extra: string[]; // columns in the file that are not expected (ignored by the pipeline)
}

export interface CheckResult {
  check_id: string;
  source: string;
  file_name: string;
  size_bytes: number;
  status: CheckStatus;
  errors: Issue[];
  warnings: Issue[];
  columns: ColumnMatch;
  summary: CheckSummary;
  duplicate_of: string | null; // always null now (kept for API compatibility)
}

export interface SendResult {
  stored_name: string; // file name in the pipeline folder, e.g. "products.xlsx"
  stored_path: string; // full path the pipeline reads, e.g. "D:\\...\\input_data\\products.xlsx"
  archived_as: string | null; // previous file moved to input_data\archive\..., or null if there was none
  log_id: number;
}

export interface UploadLogEntry {
  id: number;
  source: string;
  original_name: string;
  stored_name: string | null;
  uploaded_by: string;
  uploaded_at: string;
  row_count: number;
  status: CheckStatus;
}

/* ------------------------------------------------------------------ */
/* Data catalog                                                        */
/* ------------------------------------------------------------------ */

export type CatalogLayerId = "bronze" | "silver_clean" | "silver_rejected" | "gold";

/** Gold tables are split into dimensions, facts and reports; other layers have no group. */
export type CatalogGroup = "dims" | "facts" | "reports";

export interface CatalogLayer {
  id: CatalogLayerId;
  name: string;
  description: string;
  table_count: number;
}

/** Outcome of a rule in the last `dbt test` run ("not_run" = no test results available). */
export type CatalogRuleStatus = "pass" | "fail" | "warn" | "error" | "skipped" | "not_run";

export interface CatalogRuleResult {
  status: CatalogRuleStatus;
  failures: number | null; // number of bad rows found
  message: string | null; // dbt message, e.g. the database error
}

/** A data test on a column or a table. `rule_id` is set for business rules, e.g. "R001". */
export interface CatalogRule {
  test: string;
  rule_id: string | null;
  label: string;
  severity: string; // "error" | "warn"
  column: string | null; // null = rule on the whole table
  result: CatalogRuleResult;
}

export interface CatalogTable {
  name: string; // Oracle table name, e.g. "FCT_SALES"
  model: string; // dbt model / source name, e.g. "fct_sales"
  layer: CatalogLayerId;
  group: CatalogGroup | null;
  description: string;
  row_count: number | null; // null = table not built yet / count unknown
  column_count: number;
}

export interface CatalogColumn {
  name: string;
  type: string | null;
  description: string;
  rules: CatalogRule[];
}

export interface CatalogTableDetail {
  name: string;
  model: string;
  layer: CatalogLayerId;
  layer_name: string;
  group: CatalogGroup | null;
  description: string;
  row_count: number | null;
  columns: CatalogColumn[];
  table_rules: CatalogRule[];
  depends_on: string[]; // Oracle table names this table is built from
  tests_run_at: string | null; // ISO time of the last `dbt test`; null = tests not run yet
}

/** GET /api/catalog/tables/{name}/rules: every rule of a table, flattened. */
export interface CatalogTableRules {
  table: string;
  tests_run_at: string | null;
  rules: CatalogRule[];
}

export interface CatalogPreviewColumn {
  name: string;
  type: string | null; // e.g. "VARCHAR2", "NUMBER", "DATE", "TIMESTAMP"
}

/** One cell: dates arrive as ISO text ("2026-03-09" or "2026-03-09T14:05:00"), null = empty. */
export type CatalogPreviewValue = string | number | boolean | null;

/** GET /api/catalog/tables/{name}/preview: the first rows of a table, read live from Oracle. */
export interface CatalogPreview {
  table: string;
  columns: CatalogPreviewColumn[];
  rows: CatalogPreviewValue[][]; // values in column order
  row_count_shown: number;
  total_rows: number | null; // null = count unknown
  ordered_by: string | null; // column the rows are sorted by
}

/* ------------------------------------------------------------------ */
/* mail notifications (admins only)                                    */
/* ------------------------------------------------------------------ */

/** Someone who gets the pipeline mails. */
export interface MailRecipient {
  id: number;
  email: string; // lower case
  name: string;
  on_success: boolean; // mail when the files are OK and the pipeline continues
  on_failure: boolean; // mail when a column is missing and the pipeline stops
  is_active: boolean;
  created_at: string | null; // ISO
  created_by: string | null;
}

export interface NewMailRecipient {
  email: string;
  name: string;
  on_success: boolean;
  on_failure: boolean;
}

export interface MailRecipientChanges {
  name?: string;
  on_success?: boolean;
  on_failure?: boolean;
  is_active?: boolean;
}

export type MailProviderId = "gmail" | "outlook" | "office365" | "custom";

export interface MailProvider {
  id: MailProviderId;
  name: string;
  host: string | null; // null for custom
  port: number | null;
  help: string;
}

/** The mail server. The SMTP login itself is only in the .env file, never in the app. */
export interface MailSettings {
  provider: MailProviderId;
  smtp_host: string | null;
  smtp_port: number | null;
  from_name: string;
  configured: boolean; // SMTP_USER and SMTP_PASSWORD are set in .env
  sender: string | null; // the sending address (MAIL_FROM or SMTP_USER)
  updated_at: string | null;
  updated_by: string | null;
  providers: MailProvider[];
}

export interface MailSettingsInput {
  provider: MailProviderId;
  smtp_host?: string | null;
  smtp_port?: number | null;
  from_name?: string;
}

/** sent = delivered to the mail server; saved = no mail login, kept as an .eml file. */
export type TestMailStatus = "sent" | "saved" | "skipped" | "failed";

export interface TestMailResult {
  status: TestMailStatus;
  detail: string;
  eml_path: string | null;
  to: string[];
}

/* ------------------------------------------------------------------ */
/* business rules (dbt test files; admins add them on the Rules page)  */
/* ------------------------------------------------------------------ */

export type RuleLayer = "bronze" | "silver" | "gold";
export type RuleSeverity = "error" | "warn";
export type RuleType =
  | "not_null"
  | "unique"
  | "between"
  | "accepted_values"
  | "relationships"
  | "custom";

/** Inputs of a rule type: between {min,max}, accepted_values {values}, relationships
 *  {to_table,to_column}, custom {condition}; not_null and unique have none. */
export interface RuleParams {
  min?: number | string;
  max?: number | string;
  values?: (string | number)[];
  to_table?: string;
  to_column?: string;
  condition?: string;
}

export interface RuleLastResult {
  status: "pass" | "warn" | "fail" | "error" | "not_run";
  failures: number | null; // number of bad rows found
  message: string | null;
}

export interface BusinessRule {
  rule_id: string; // "R013"
  name: string; // file name without .sql; the key for edit / enable / delete
  layer: RuleLayer | "";
  table: string; // Oracle table name
  column: string | null;
  description: string;
  severity: RuleSeverity;
  rule_type: RuleType;
  enabled: boolean;
  created_by: string;
  params: RuleParams | null; // null = written by hand (SQL is shown read-only)
  sql: string; // the SELECT of the bad rows
  file: string; // the whole test file
  editable: boolean;
  deletable: boolean;
  last_result: RuleLastResult;
}

export interface RuleColumn {
  name: string;
  type: string | null;
  kind: "number" | "text" | "date" | "other";
}

export interface RuleTable {
  name: string;
  model: string;
  columns: RuleColumn[];
}

export interface RuleOptions {
  layers: { id: RuleLayer; name: string; tables: RuleTable[] }[];
  rule_types: { id: RuleType; label: string; help: string; needs_column: boolean }[];
  severities: { id: RuleSeverity; label: string; help: string }[];
  next_rule_id: string;
}

export interface RuleInput {
  rule_id?: string;
  table: string;
  column: string | null;
  rule_type: RuleType;
  params: RuleParams;
  description: string;
  severity: RuleSeverity;
}

export type RuleCell = string | number | boolean | null;

export interface RulePreview {
  sql: string;
  bad_rows: number;
  total_rows: number;
  columns: string[];
  sample: Record<string, RuleCell>[];
}
