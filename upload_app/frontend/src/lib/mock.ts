/**
 * Mock backend used when NEXT_PUBLIC_USE_MOCK=true.
 *
 * Behaves like the future FastAPI backend so the UI can be demoed without it:
 *   - demo accounts (password "demo1234" for all): admin (admin), vishnu (uploader),
 *     viewer (viewer); admins can add and edit users, all kept in sessionStorage
 *   - the check result is decided by the file name:
 *       contains "bad"  -> REFUSED
 *       contains "warn" -> WARNING
 *       anything else   -> OK
 *   - session and upload log live in sessionStorage (survive a page refresh)
 *   - check results live in memory (lost on refresh, like an expired check)
 *   - send "saves" the file as <source>.<format> in the pipeline folder and, when a
 *     file for that source was sent before, reports it as archived
 */
import { ApiError } from "@/lib/api-error";
import { MAX_FILE_MB } from "@/lib/config";
import { canUpload, MIN_PASSWORD_LENGTH, USERNAME_PATTERN } from "@/lib/roles";
import { saveBlob } from "@/lib/save-blob";
import type {
  AdminUser,
  CheckResult,
  CheckStatus,
  ColumnMatch,
  Issue,
  MailProvider,
  MailRecipient,
  MailRecipientChanges,
  MailSettings,
  MailSettingsInput,
  NewMailRecipient,
  NewUser,
  Role,
  SendResult,
  Source,
  TestMailResult,
  UploadLogEntry,
  User,
  UserChanges,
} from "@/lib/types";

/* ------------------------------------------------------------------ */
/* helpers                                                             */
/* ------------------------------------------------------------------ */

// v2: the session holds only the username (name and role come from the user list)
const SESSION_KEY = "mock_session_v2";
const USERS_KEY = "mock_users_v1";
/** Where the real backend saves files for the pipeline (shown after a send). */
const PIPELINE_DIR = "D:\\vishnu\\dbt-consumer-goods\\input_data";
/** Unexpected column the "bad" and "warn" demo files contain (ignored by the pipeline). */
const EXTRA_COLUMN = "remarks";
// v2: ignore upload logs saved in the browser by the earlier demo data
const LOG_KEY = "mock_upload_log_v2";

function delay(min = 400, max = 1200): Promise<void> {
  const ms = Math.round(min + Math.random() * (max - min));
  return new Promise((resolve) => setTimeout(resolve, ms));
}

function readStorage<T>(key: string): T | null {
  if (typeof window === "undefined") return null;
  try {
    const raw = window.sessionStorage.getItem(key);
    return raw ? (JSON.parse(raw) as T) : null;
  } catch {
    return null;
  }
}

function writeStorage(key: string, value: unknown): void {
  if (typeof window === "undefined") return;
  try {
    if (value === null) window.sessionStorage.removeItem(key);
    else window.sessionStorage.setItem(key, JSON.stringify(value));
  } catch {
    // storage blocked: keep going without persistence
  }
}

function pad(n: number, width = 2): string {
  return String(n).padStart(width, "0");
}

/** 20261126_153012 */
function timestampPrefix(d = new Date()): string {
  return (
    `${d.getFullYear()}${pad(d.getMonth() + 1)}${pad(d.getDate())}_` +
    `${pad(d.getHours())}${pad(d.getMinutes())}${pad(d.getSeconds())}`
  );
}

function isoDate(d: Date): string {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`;
}

function addDays(base: string, days: number): string {
  const d = new Date(`${base}T00:00:00`);
  d.setDate(d.getDate() + days);
  return isoDate(d);
}

function newId(prefix: string): string {
  return `${prefix}_${Date.now().toString(36)}${Math.random().toString(36).slice(2, 8)}`;
}

/* ------------------------------------------------------------------ */
/* users (sessionStorage)                                              */
/* ------------------------------------------------------------------ */

const MOCK_PASSWORD = "demo1234";

type StoredUser = AdminUser & { password: string };

function seedUsers(): StoredUser[] {
  const created = new Date(Date.now() - 30 * 24 * 3600 * 1000).toISOString();
  const seed: Array<[string, string, Role, number | null]> = [
    // username, full name, role, last login (hours ago)
    ["admin", "Administrator", "admin", 2],
    ["vishnu", "Vishnu", "uploader", 5],
    ["viewer", "Demo Viewer", "viewer", null],
  ];
  return seed.map(([username, full_name, role, lastLoginHours]) => ({
    username,
    full_name,
    role,
    is_active: true,
    created_at: created,
    created_by: username === "admin" ? null : "admin",
    last_login:
      lastLoginHours === null
        ? null
        : new Date(Date.now() - lastLoginHours * 3600 * 1000).toISOString(),
    password: MOCK_PASSWORD,
  }));
}

function loadUsers(): StoredUser[] {
  const stored = readStorage<StoredUser[]>(USERS_KEY);
  if (stored) return stored;
  const seeded = seedUsers();
  writeStorage(USERS_KEY, seeded);
  return seeded;
}

function saveUsers(users: StoredUser[]): void {
  writeStorage(USERS_KEY, users);
}

function toUser(u: StoredUser): User {
  return { username: u.username, full_name: u.full_name, role: u.role };
}

function toAdminUser(u: StoredUser): AdminUser {
  return {
    username: u.username,
    full_name: u.full_name,
    role: u.role,
    is_active: u.is_active,
    created_at: u.created_at,
    created_by: u.created_by,
    last_login: u.last_login,
  };
}

function findUser(users: StoredUser[], username: string): StoredUser | undefined {
  const key = username.trim().toLowerCase();
  return users.find((u) => u.username.toLowerCase() === key);
}

/** The logged-in, active user (or a 401 like the real backend). */
function currentUser(): User {
  const username = readStorage<string>(SESSION_KEY);
  const found = username ? findUser(loadUsers(), username) : undefined;
  if (!found || !found.is_active) throw new ApiError("Not logged in", 401);
  return toUser(found);
}

function requireAdmin(): User {
  const user = currentUser();
  if (user.role !== "admin") throw new ApiError("Only administrators can manage users", 403);
  return user;
}

function checkNewPassword(password: string): void {
  if (password.length < MIN_PASSWORD_LENGTH) {
    throw new ApiError(`Password must be at least ${MIN_PASSWORD_LENGTH} characters`, 400);
  }
}

function activeAdminCount(users: StoredUser[]): number {
  return users.filter((u) => u.is_active && u.role === "admin").length;
}

/* ------------------------------------------------------------------ */
/* sources                                                             */
/* Consumer-goods manufacturing demo. These column lists only drive    */
/* the mock; the real checks come from the backend later.              */
/* ------------------------------------------------------------------ */

const SOURCES: Source[] = [
  {
    id: "products",
    name: "Products",
    description: "Product master: one row per SKU",
    format: "xlsx",
    columns: [
      { name: "sku_id", type: "code", required: true, pattern: "^SKU\\d{3}$" },
      { name: "product_name", type: "text", required: true },
      {
        name: "category",
        type: "code",
        required: true,
        pattern: "^(Personal Care|Home Care|Food & Beverages)$",
      },
      { name: "pack_size", type: "text", required: true },
      { name: "mrp", type: "number", required: true },
      { name: "shelf_life_days", type: "number", required: true },
      { name: "is_active", type: "code", required: true, pattern: "^(Y|N)$" },
    ],
  },
  {
    id: "distributors",
    name: "Distributors",
    description: "Distributors we sell to",
    format: "xlsx",
    columns: [
      { name: "distributor_id", type: "code", required: true, pattern: "^DIS\\d{3}$" },
      { name: "distributor_name", type: "text", required: true },
      { name: "region", type: "code", required: true, pattern: "^(North|South|East|West)$" },
      { name: "city", type: "text", required: true },
      { name: "email", type: "text", required: true },
      { name: "is_active", type: "code", required: true, pattern: "^(Y|N)$" },
    ],
  },
  {
    id: "production_batches",
    name: "Production batches",
    description: "Batches made in our plants",
    format: "xlsx",
    columns: [
      { name: "batch_id", type: "code", required: true, pattern: "^BAT\\d{5}$" },
      { name: "plant_id", type: "code", required: true, pattern: "^PL\\d{2}$" },
      { name: "sku_id", type: "code", required: true, pattern: "^SKU\\d{3}$" },
      { name: "mfg_date", type: "date", required: true },
      { name: "expiry_date", type: "date", required: true },
      { name: "qty_produced", type: "number", required: true },
      { name: "qty_rejected", type: "number", required: true },
    ],
  },
  {
    id: "inventory",
    name: "Inventory",
    description: "Stock per warehouse, product and batch",
    format: "xlsx",
    columns: [
      { name: "warehouse_id", type: "code", required: true, pattern: "^WH\\d{2}$" },
      { name: "sku_id", type: "code", required: true, pattern: "^SKU\\d{3}$" },
      { name: "batch_id", type: "code", required: true, pattern: "^BAT\\d{5}$" },
      { name: "snapshot_date", type: "date", required: true },
      { name: "qty_on_hand", type: "number", required: true },
    ],
  },
  {
    id: "sales_orders",
    name: "Sales orders",
    description: "Sales order lines to distributors",
    format: "xlsx",
    columns: [
      { name: "order_id", type: "code", required: true, pattern: "^SO\\d{6}$" },
      { name: "line_no", type: "number", required: true },
      { name: "distributor_id", type: "code", required: true, pattern: "^DIS\\d{3}$" },
      { name: "sku_id", type: "code", required: true, pattern: "^SKU\\d{3}$" },
      { name: "order_date", type: "date", required: true },
      // blank for orders that are not shipped yet
      { name: "ship_date", type: "date", required: false },
      { name: "qty", type: "number", required: true },
      { name: "unit_price", type: "number", required: true },
      { name: "discount_pct", type: "number", required: true },
    ],
  },
];

/** The date column used for min/max date in the summary (null = no date column). */
const MAIN_DATE: Record<string, string | null> = {
  products: null,
  distributors: null,
  production_batches: "mfg_date",
  inventory: "snapshot_date",
  sales_orders: "order_date",
};

/**
 * What the "bad" demo file breaks, per source: a missing column plus a value the database
 * column cannot hold (text in a number column, or text longer than the column allows).
 */
const BAD_CASE: Record<
  string,
  { missing: string; number: string | null; text: string; textLimit: number }
> = {
  products: { missing: "mrp", number: "shelf_life_days", text: "product_name", textLimit: 100 },
  distributors: { missing: "email", number: null, text: "city", textLimit: 50 },
  production_batches: { missing: "qty_rejected", number: "qty_produced", text: "plant_id", textLimit: 10 },
  inventory: { missing: "batch_id", number: "qty_on_hand", text: "warehouse_id", textLimit: 10 },
  sales_orders: { missing: "unit_price", number: "qty", text: "order_id", textLimit: 20 },
};

/* ------------------------------------------------------------------ */
/* fake data                                                           */
/* ------------------------------------------------------------------ */

// name, category, pack size, MRP (INR), shelf life (days)
const PRODUCTS: Array<[string, string, string, number, number]> = [
  ["Herbal Soap 100 g", "Personal Care", "100 g", 45, 730],
  ["Neem Face Wash 150 ml", "Personal Care", "150 ml", 165, 540],
  ["Coconut Hair Oil 200 ml", "Personal Care", "200 ml", 120, 720],
  ["Mint Toothpaste 150 g", "Personal Care", "150 g", 95, 730],
  ["Lemon Dishwash Gel 500 ml", "Home Care", "500 ml", 110, 540],
  ["Detergent Powder 1 kg", "Home Care", "1 kg", 135, 720],
  ["Floor Cleaner 1 L", "Home Care", "1 L", 199, 720],
  ["Glass Cleaner 500 ml", "Home Care", "500 ml", 99, 720],
  ["Masala Tea 250 g", "Food & Beverages", "250 g", 140, 365],
  ["Instant Coffee 100 g", "Food & Beverages", "100 g", 285, 540],
  ["Glucose Biscuits 200 g", "Food & Beverages", "200 g", 30, 180],
  ["Mango Drink 1 L", "Food & Beverages", "1 L", 99, 270],
];

// name, region, city
const DISTRIBUTORS: Array<[string, string, string]> = [
  ["Sri Lakshmi Traders", "South", "Chennai"],
  ["Ganesh Agencies", "West", "Pune"],
  ["Annapurna Distributors", "East", "Kolkata"],
  ["Shree Balaji Enterprises", "North", "Jaipur"],
  ["Kaveri Marketing", "South", "Bengaluru"],
  ["Om Sai Distributors", "West", "Mumbai"],
  ["Gupta Wholesale", "North", "Lucknow"],
  ["Maa Durga Traders", "East", "Bhubaneswar"],
  ["Vel Murugan Agencies", "South", "Madurai"],
  ["Patel Brothers", "West", "Ahmedabad"],
];

type Row = Record<string, string | number | null>;

/** Which product a row refers to (products: in order; others: spread out). */
function productIndex(sourceId: string, i: number): number {
  return sourceId === "products" ? i % PRODUCTS.length : (i * 5) % PRODUCTS.length;
}

/** Which distributor a row refers to (sales orders: one per order of 3 lines). */
function distributorIndex(sourceId: string, i: number): number {
  return sourceId === "distributors"
    ? i % DISTRIBUTORS.length
    : (Math.floor(i / 3) * 3) % DISTRIBUTORS.length;
}

function batchNumber(sourceId: string, i: number): number {
  return sourceId === "production_batches" ? 10231 + i : 10231 + ((i * 3) % 20);
}

function sampleValue(column: string, sourceId: string, i: number): string | number | null {
  const product = PRODUCTS[productIndex(sourceId, i)];
  const distributor = DISTRIBUTORS[distributorIndex(sourceId, i)];
  const order = Math.floor(i / 3);
  switch (column) {
    case "sku_id":
      return `SKU${pad(productIndex(sourceId, i) + 1, 3)}`;
    case "product_name":
      return product[0];
    case "category":
      return product[1];
    case "pack_size":
      return product[2];
    case "mrp":
      return product[3];
    case "shelf_life_days":
      return product[4];
    case "is_active":
      return i % 9 === 4 ? "N" : "Y";
    case "distributor_id":
      return `DIS${pad(distributorIndex(sourceId, i) + 1, 3)}`;
    case "distributor_name":
      return distributor[0];
    case "region":
      return distributor[1];
    case "city":
      return distributor[2];
    case "email":
      return `orders@${distributor[0].toLowerCase().replace(/[^a-z]/g, "")}.in`;
    case "batch_id":
      return `BAT${pad(batchNumber(sourceId, i), 5)}`;
    case "plant_id":
      return `PL${pad((i % 3) + 1)}`;
    case "mfg_date":
      return addDays("2025-11-03", Math.floor(i / 2));
    case "expiry_date":
      return addDays(addDays("2025-11-03", Math.floor(i / 2)), product[4]);
    case "qty_produced":
      return 5000 + ((i * 7) % 11) * 500;
    case "qty_rejected":
      return (i * 37) % 90;
    case "warehouse_id":
      return `WH${pad((i % 4) + 1)}`;
    case "snapshot_date":
      return addDays("2025-11-24", Math.floor(i / 4) * 7);
    case "qty_on_hand":
      return 120 + ((i * 263) % 2400);
    case "order_id":
      return `SO${pad(251101 + order, 6)}`;
    case "line_no":
      return (i % 3) + 1;
    case "order_date":
      return addDays("2025-11-03", order);
    case "ship_date":
      // every fourth order is still pending: no ship date yet
      return order % 4 === 3 ? null : addDays(addDays("2025-11-03", order), 2 + (order % 2));
    case "qty":
      return 12 * (2 + ((i * 7) % 15));
    case "unit_price":
      return Math.round(product[3] * 0.78 * 100) / 100;
    case "discount_pct":
      return [0, 2.5, 5, 0, 7.5][i % 5];
    case EXTRA_COLUMN:
      return i % 4 === 1 ? "check with plant" : null;
    default:
      return null;
  }
}

function buildRows(source: Source, columns: string[], count: number): Row[] {
  return Array.from({ length: count }, (_, i) => {
    const row: Row = {};
    for (const c of columns) row[c] = sampleValue(c, source.id, i);
    return row;
  });
}

/* ------------------------------------------------------------------ */
/* upload log (sessionStorage)                                         */
/* ------------------------------------------------------------------ */

function hoursAgo(h: number): Date {
  return new Date(Date.now() - h * 3600 * 1000);
}

function seedLog(): UploadLogEntry[] {
  const seed: Array<[string, string, CheckStatus, string, number, number]> = [
    // source, original name, status, user, rows, hours ago
    ["products", "products_master_2025.xlsx", "OK", "asha", 24, 96],
    ["distributors", "distributors_list_2025.xlsx", "OK", "asha", 40, 94],
    ["production_batches", "production_batches_bad_dates.xlsx", "REFUSED", "ravi", 0, 49],
    ["production_batches", "production_batches_2025_11.xlsx", "OK", "ravi", 186, 48],
    ["inventory", "inventory_snapshot_2025_11_28.xlsx", "WARNING", "asha", 412, 26],
    ["sales_orders", "sales_orders_2025_11.xlsx", "OK", "ravi", 1260, 5],
  ];
  return seed
    .map(([source, name, status, user, rows, h], idx) => {
      const at = hoursAgo(h);
      return {
        id: idx + 1,
        source,
        original_name: name,
        stored_name: status === "REFUSED" ? null : `${timestampPrefix(at)}_${name}`,
        uploaded_by: user,
        uploaded_at: at.toISOString(),
        row_count: rows,
        status,
      };
    })
    .reverse();
}

function loadLog(): UploadLogEntry[] {
  const stored = readStorage<UploadLogEntry[]>(LOG_KEY);
  if (stored) return stored;
  const seeded = seedLog();
  writeStorage(LOG_KEY, seeded);
  return seeded;
}

function appendLog(entry: Omit<UploadLogEntry, "id">): UploadLogEntry {
  const entries = loadLog();
  const id = entries.reduce((max, e) => Math.max(max, e.id), 0) + 1;
  const full = { ...entry, id };
  writeStorage(LOG_KEY, [full, ...entries]);
  return full;
}

/* ------------------------------------------------------------------ */
/* checks (memory)                                                     */
/* ------------------------------------------------------------------ */

const checks = new Map<string, CheckResult>();
const sentChecks = new Set<string>();

function buildCheck(source: Source, file: File): CheckResult {
  const lower = file.name.toLowerCase();
  const ext = lower.includes(".") ? lower.split(".").pop() : "";
  const dateCol =
    source.id in MAIN_DATE
      ? MAIN_DATE[source.id]
      : (source.columns.find((c) => c.type === "date")?.name ?? null);
  const allColumns = source.columns.map((c) => c.name);
  const rows = Math.max(12, Math.min(5000, Math.round(file.size / 90)));

  const errors: Issue[] = [];
  const warnings: Issue[] = [];
  let columns = allColumns;
  let columnMatch: ColumnMatch = {
    expected: allColumns,
    matched: allColumns,
    missing: [],
    extra: [],
  };

  if (ext !== source.format) {
    // the file cannot be read, so no header row was found
    columnMatch = { expected: allColumns, matched: [], missing: allColumns, extra: [] };
    errors.push({
      check: "file_type",
      row: null,
      column: null,
      message: "File content does not match its extension",
    });
  } else if (lower.includes("bad")) {
    const bad = BAD_CASE[source.id] ?? {
      missing: allColumns[1],
      number: null,
      text: allColumns[0],
      textLimit: 20,
    };
    const missing = bad.missing;
    const matched = allColumns.filter((c) => c !== missing);
    columns = [...matched, EXTRA_COLUMN];
    columnMatch = { expected: allColumns, matched, missing: [missing], extra: [EXTRA_COLUMN] };
    errors.push({ check: "header", row: null, column: missing, message: `Column '${missing}' is missing` });
    if (bad.number) {
      for (const [row, value] of [[9, "ten"], [14, "n/a"]] as const) {
        errors.push({
          check: "number_format",
          row,
          column: bad.number,
          message: `Row ${row}: '${value}' in ${bad.number} is not a number`,
        });
      }
    }
    if (dateCol && columns.includes(dateCol)) {
      errors.push({
        check: "date_format",
        row: 12,
        column: dateCol,
        message: `Row 12: '31/02/2025' in ${dateCol} is not a date`,
      });
    }
    errors.push({
      check: "text_length",
      row: 19,
      column: bad.text,
      message: `Row 19: ${bad.text} is too long (${bad.textLimit + 12} characters, the limit is ${bad.textLimit})`,
    });
    warnings.push({
      check: "header",
      row: null,
      column: EXTRA_COLUMN,
      message: `Column '${EXTRA_COLUMN}' is not used and will be ignored`,
    });
  } else if (lower.includes("warn")) {
    // metadata only: an extra column and the first two columns swapped
    columns = [allColumns[1], allColumns[0], ...allColumns.slice(2), EXTRA_COLUMN];
    columnMatch = { expected: allColumns, matched: allColumns, missing: [], extra: [EXTRA_COLUMN] };
    warnings.push(
      {
        check: "header",
        row: null,
        column: EXTRA_COLUMN,
        message: `Column '${EXTRA_COLUMN}' is not used and will be ignored`,
      },
      {
        check: "column_order",
        row: null,
        column: null,
        message: "Columns are in a different order - this is fine, the pipeline reads them by name",
      },
    );
  }

  const status: CheckStatus = errors.length > 0 ? "REFUSED" : warnings.length > 0 ? "WARNING" : "OK";
  const preview = errors.some((e) => e.check === "file_type")
    ? []
    : buildRows(source, columns, Math.min(10, rows));
  const dates =
    dateCol && columns.includes(dateCol) && preview.length > 0
      ? preview.map((r) => r[dateCol]).filter((v): v is string => typeof v === "string").sort()
      : [];

  return {
    check_id: newId("chk"),
    source: source.id,
    file_name: file.name,
    size_bytes: file.size,
    status,
    errors,
    warnings,
    columns: columnMatch,
    summary: {
      rows: preview.length === 0 ? 0 : rows,
      min_date: dates[0] ?? null,
      max_date: dates[dates.length - 1] ?? null,
      columns: preview.length === 0 ? [] : columns,
      preview,
    },
    duplicate_of: null,
  };
}

/* ------------------------------------------------------------------ */
/* mail notifications (in memory: lost on a page refresh)              */
/* ------------------------------------------------------------------ */

/** Where the real backend saves mails when no mail login is set. */
const MAIL_DIR = "D:\\vishnu\\dbt-consumer-goods\\logs\\mail";
const MAIL_EMAIL_PATTERN = /^[^@\s<>,;"']+@[^@\s<>,;"']+\.[A-Za-z]{2,}$/;

const MAIL_PROVIDERS: MailProvider[] = [
  {
    id: "gmail",
    name: "Gmail",
    host: "smtp.gmail.com",
    port: 587,
    help: "Gmail needs an App Password (Google account > Security > App passwords). Your normal Gmail password will not work.",
  },
  {
    id: "outlook",
    name: "Outlook.com",
    host: "smtp-mail.outlook.com",
    port: 587,
    help: "Outlook.com (and Hotmail / Live) uses smtp-mail.outlook.com, port 587.",
  },
  {
    id: "office365",
    name: "Office 365",
    host: "smtp.office365.com",
    port: 587,
    help: "Office 365 needs SMTP AUTH enabled for the mailbox by your Microsoft 365 admin.",
  },
  {
    id: "custom",
    name: "Custom SMTP",
    host: null,
    port: null,
    help: "Any other mail server: enter its host name and port (usually 587 with STARTTLS).",
  },
];

let mailRecipients: MailRecipient[] = [
  {
    id: 1,
    email: "plant.manager@example.com",
    name: "Plant manager",
    on_success: true,
    on_failure: true,
    is_active: true,
    created_at: new Date(Date.now() - 7 * 24 * 3600 * 1000).toISOString(),
    created_by: "admin",
  },
  {
    id: 2,
    email: "data.team@example.com",
    name: "Data team",
    on_success: false,
    on_failure: true,
    is_active: true,
    created_at: new Date(Date.now() - 3 * 24 * 3600 * 1000).toISOString(),
    created_by: "admin",
  },
];
let mailNextId = 3;
let mailSettingsState: Omit<MailSettings, "configured" | "sender" | "providers"> = {
  provider: "gmail",
  smtp_host: null,
  smtp_port: null,
  from_name: "Data Pipeline",
  updated_at: null,
  updated_by: null,
};

function requireMailAdmin(): User {
  const user = currentUser();
  if (user.role !== "admin") {
    throw new ApiError("Only administrators can manage mail settings", 403);
  }
  return user;
}

function mailEmail(value: string): string {
  const email = value.trim().toLowerCase();
  if (!email) throw new ApiError("Enter an email address.", 400);
  if (email.length > 200 || !MAIL_EMAIL_PATTERN.test(email)) {
    throw new ApiError(`'${email}' is not a valid email address.`, 400);
  }
  return email;
}

function mailSettingsAnswer(): MailSettings {
  const preset = MAIL_PROVIDERS.find((p) => p.id === mailSettingsState.provider);
  const custom = mailSettingsState.provider === "custom";
  return {
    ...mailSettingsState,
    smtp_host: custom ? mailSettingsState.smtp_host : (preset?.host ?? null),
    smtp_port: custom ? mailSettingsState.smtp_port : (preset?.port ?? null),
    configured: false, // the demo has no mail login: test mails are "saved"
    sender: null,
    providers: MAIL_PROVIDERS,
  };
}

/* ------------------------------------------------------------------ */
/* public mock api (same shape as the real api)                        */
/* ------------------------------------------------------------------ */

export const mockApi = {
  async login(username: string, password: string): Promise<User> {
    await delay();
    const users = loadUsers();
    const found = findUser(users, username);
    if (!found || found.password !== password) {
      throw new ApiError("Wrong username or password", 401);
    }
    if (!found.is_active) {
      throw new ApiError("This account is disabled. Ask an administrator.", 403);
    }
    found.last_login = new Date().toISOString();
    saveUsers(users);
    writeStorage(SESSION_KEY, found.username);
    return toUser(found);
  },

  async logout(): Promise<void> {
    await delay(200, 400);
    writeStorage(SESSION_KEY, null);
  },

  async me(): Promise<User | null> {
    await delay(200, 400);
    try {
      return currentUser();
    } catch {
      return null;
    }
  },

  async sources(): Promise<Source[]> {
    await delay();
    currentUser();
    return SOURCES.map((s) => ({ ...s, columns: s.columns.map((c) => ({ ...c })) }));
  },

  /**
   * Mock mode: the real backend sends an .xlsx with only the header row, but building an
   * .xlsx in the browser needs an extra library. So the mock saves a header-only .csv
   * ("<id>_template.csv") instead; Excel opens it the same way.
   */
  async downloadTemplate(sourceId: string): Promise<void> {
    await delay(200, 500);
    currentUser();
    const source = SOURCES.find((s) => s.id === sourceId);
    if (!source) throw new ApiError(`Unknown source '${sourceId}'`, 404);
    const quote = (v: string) => (/[",\r\n]/.test(v) ? `"${v.replace(/"/g, '""')}"` : v);
    const header = source.columns.map((c) => quote(c.name)).join(",") + "\r\n";
    saveBlob(new Blob([header], { type: "text/csv;charset=utf-8" }), `${sourceId}_template.csv`);
  },

  async check(sourceId: string, file: File): Promise<CheckResult> {
    const user = currentUser();
    if (!canUpload(user.role)) throw new ApiError("Only uploaders can upload files", 403);
    if (file.size > MAX_FILE_MB * 1024 * 1024) throw new Error(`File too big (max ${MAX_FILE_MB} MB)`);
    const source = SOURCES.find((s) => s.id === sourceId);
    if (!source) throw new Error(`Unknown source '${sourceId}'`);
    await delay(800, 1200);

    const result = buildCheck(source, file);
    checks.set(result.check_id, result);
    if (result.status === "REFUSED") {
      appendLog({
        source: source.id,
        original_name: file.name,
        stored_name: null,
        uploaded_by: user.username,
        uploaded_at: new Date().toISOString(),
        row_count: result.summary.rows,
        status: "REFUSED",
      });
    }
    return result;
  },

  async send(checkId: string): Promise<SendResult> {
    const user = currentUser();
    if (!canUpload(user.role)) throw new ApiError("Only uploaders can upload files", 403);
    await delay();
    const check = checks.get(checkId);
    if (!check) throw new Error("This check has expired. Please check the file again.");
    if (check.status === "REFUSED") throw new Error("A refused file cannot be sent");
    if (sentChecks.has(checkId)) throw new Error("This file was already sent");

    const source = SOURCES.find((s) => s.id === check.source);
    const storedName = `${check.source}.${source?.format ?? "xlsx"}`;
    // a file sent earlier for the same source is moved to the archive folder
    const hadPrevious = loadLog().some((e) => e.source === check.source && e.stored_name !== null);
    const archivedAs = hadPrevious ? `archive\\${timestampPrefix()}_${storedName}` : null;
    const entry = appendLog({
      source: check.source,
      original_name: check.file_name,
      stored_name: storedName,
      uploaded_by: user.username,
      uploaded_at: new Date().toISOString(),
      row_count: check.summary.rows,
      status: check.status,
    });
    sentChecks.add(checkId);
    return {
      stored_name: storedName,
      stored_path: `${PIPELINE_DIR}\\${storedName}`,
      archived_as: archivedAs,
      log_id: entry.id,
    };
  },

  async log(limit = 50): Promise<UploadLogEntry[]> {
    currentUser();
    await delay();
    return [...loadLog()]
      .sort((a, b) => b.uploaded_at.localeCompare(a.uploaded_at) || b.id - a.id)
      .slice(0, limit);
  },

  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    const me = currentUser();
    await delay();
    const users = loadUsers();
    const found = findUser(users, me.username);
    if (!found || found.password !== currentPassword) {
      throw new ApiError("Current password is wrong", 400);
    }
    checkNewPassword(newPassword);
    if (newPassword === currentPassword) {
      throw new ApiError("The new password must be different from the current one", 400);
    }
    found.password = newPassword;
    saveUsers(users);
  },

  async adminUsers(): Promise<AdminUser[]> {
    requireAdmin();
    await delay();
    return loadUsers()
      .map(toAdminUser)
      .sort((a, b) => a.username.localeCompare(b.username));
  },

  async adminCreateUser(input: NewUser): Promise<AdminUser> {
    const admin = requireAdmin();
    await delay();
    // like the real backend: usernames are stored in lower case
    const username = input.username.trim().toLowerCase();
    if (!USERNAME_PATTERN.test(username)) {
      throw new ApiError(
        "Username must be 3-50 characters: letters, digits, dot, underscore or dash",
        400,
      );
    }
    const fullName = input.full_name.trim();
    if (!fullName) throw new ApiError("Full name is required", 400);
    checkNewPassword(input.password);
    const users = loadUsers();
    if (findUser(users, username)) throw new ApiError(`User '${username}' already exists`, 409);
    const created: StoredUser = {
      username,
      full_name: fullName,
      role: input.role,
      is_active: true,
      created_at: new Date().toISOString(),
      created_by: admin.username,
      last_login: null,
      password: input.password,
    };
    saveUsers([...users, created]);
    return toAdminUser(created);
  },

  async adminUpdateUser(username: string, changes: UserChanges): Promise<AdminUser> {
    const admin = requireAdmin();
    await delay();
    const users = loadUsers();
    const found = findUser(users, username);
    if (!found) throw new ApiError(`User '${username}' not found`, 404);
    const isSelf = found.username === admin.username;
    if (isSelf && ((changes.role && changes.role !== "admin") || changes.is_active === false)) {
      throw new ApiError("You cannot remove your own admin access", 400);
    }
    const next: StoredUser = { ...found };
    if (changes.full_name !== undefined) {
      next.full_name = changes.full_name.trim();
      if (!next.full_name) throw new ApiError("Full name is required", 400);
    }
    if (changes.role !== undefined) next.role = changes.role;
    if (changes.is_active !== undefined) next.is_active = changes.is_active;
    const after = users.map((u) => (u === found ? next : u));
    if (activeAdminCount(after) === 0) {
      throw new ApiError("At least one active admin is needed", 400);
    }
    saveUsers(after);
    return toAdminUser(next);
  },

  async adminResetPassword(username: string, password: string): Promise<void> {
    requireAdmin();
    await delay();
    checkNewPassword(password);
    const users = loadUsers();
    const found = findUser(users, username);
    if (!found) throw new ApiError(`User '${username}' not found`, 404);
    found.password = password;
    saveUsers(users);
  },
  async mailRecipients(): Promise<MailRecipient[]> {
    requireMailAdmin();
    await delay(250, 600);
    return [...mailRecipients].sort((a, b) => a.email.localeCompare(b.email));
  },

  async mailAddRecipient(input: NewMailRecipient): Promise<MailRecipient> {
    const admin = requireMailAdmin();
    await delay(250, 600);
    const email = mailEmail(input.email);
    const name = input.name.trim();
    if (name.length > 100) throw new ApiError("The name can be at most 100 characters.", 400);
    if (mailRecipients.some((r) => r.email === email)) {
      throw new ApiError(`Recipient '${email}' already exists`, 409);
    }
    const created: MailRecipient = {
      id: mailNextId++,
      email,
      name,
      on_success: input.on_success,
      on_failure: input.on_failure,
      is_active: true,
      created_at: new Date().toISOString(),
      created_by: admin.username,
    };
    mailRecipients = [...mailRecipients, created];
    return { ...created };
  },

  async mailUpdateRecipient(id: number, changes: MailRecipientChanges): Promise<MailRecipient> {
    requireMailAdmin();
    await delay(200, 500);
    const found = mailRecipients.find((r) => r.id === id);
    if (!found) throw new ApiError(`Recipient ${id} not found`, 404);
    const next: MailRecipient = { ...found };
    if (changes.name !== undefined) {
      next.name = changes.name.trim();
      if (next.name.length > 100) throw new ApiError("The name can be at most 100 characters.", 400);
    }
    if (changes.on_success !== undefined) next.on_success = changes.on_success;
    if (changes.on_failure !== undefined) next.on_failure = changes.on_failure;
    if (changes.is_active !== undefined) next.is_active = changes.is_active;
    mailRecipients = mailRecipients.map((r) => (r.id === id ? next : r));
    return { ...next };
  },

  async mailDeleteRecipient(id: number): Promise<void> {
    requireMailAdmin();
    await delay(200, 500);
    if (!mailRecipients.some((r) => r.id === id)) {
      throw new ApiError(`Recipient ${id} not found`, 404);
    }
    mailRecipients = mailRecipients.filter((r) => r.id !== id);
  },

  async mailSettings(): Promise<MailSettings> {
    requireMailAdmin();
    await delay(250, 600);
    return mailSettingsAnswer();
  },

  async mailSaveSettings(input: MailSettingsInput): Promise<MailSettings> {
    const admin = requireMailAdmin();
    await delay(300, 700);
    if (!MAIL_PROVIDERS.some((p) => p.id === input.provider)) {
      throw new ApiError(`Unknown mail provider '${input.provider}'.`, 400);
    }
    let host: string | null = null;
    let port: number | null = null;
    if (input.provider === "custom") {
      host = (input.smtp_host ?? "").trim();
      port = input.smtp_port ?? null;
      if (!host || port === null) throw new ApiError("Custom SMTP needs a server host and a port.", 400);
      if (!/^[A-Za-z0-9.-]+$/.test(host)) {
        throw new ApiError(`'${host}' is not a valid server host name.`, 400);
      }
      if (!Number.isInteger(port) || port < 1 || port > 65535) {
        throw new ApiError("The port must be a number from 1 to 65535.", 400);
      }
    }
    const fromName = (input.from_name ?? "").trim();
    if (fromName.length > 100) {
      throw new ApiError("The sender name can be at most 100 characters.", 400);
    }
    mailSettingsState = {
      provider: input.provider,
      smtp_host: host,
      smtp_port: port,
      from_name: fromName,
      updated_at: new Date().toISOString(),
      updated_by: admin.username,
    };
    return mailSettingsAnswer();
  },

  async mailSendTest(to?: string): Promise<TestMailResult> {
    requireMailAdmin();
    await delay(600, 1400);
    const list = to?.trim()
      ? [mailEmail(to)]
      : mailRecipients.filter((r) => r.is_active).map((r) => r.email);
    if (list.length === 0) {
      throw new ApiError("There are no active recipients. Add one, or type an email address.", 400);
    }
    return {
      status: "saved",
      detail: "Mail login not set (SMTP_USER / SMTP_PASSWORD in .env): the mail was saved as a file (demo).",
      eml_path: `${MAIL_DIR}\\${timestampPrefix()}_test_mail_from_the_data_upload_app.eml`,
      to: list,
    };
  },
};
