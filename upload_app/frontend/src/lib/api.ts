import { API_URL, MAX_FILE_MB, USE_MOCK } from "@/lib/config";
import { mockApi } from "@/lib/mock";
import { mockCatalogApi } from "@/lib/mock-catalog";
import { mockRulesApi } from "@/lib/mock-rules";
import { ApiError } from "@/lib/api-error";
import { saveBlob } from "@/lib/save-blob";
import type { AdminUser, NewUser, UserChanges } from "@/lib/types";
import type { CheckResult, SendResult, Source, UploadLogEntry, User } from "@/lib/types";
import type { CatalogLayer, CatalogPreview, CatalogTable, CatalogTableDetail } from "@/lib/types";
import type { BusinessRule, RuleInput, RuleOptions, RulePreview } from "@/lib/types";
import type {
  MailRecipient,
  MailRecipientChanges,
  MailSettings,
  MailSettingsInput,
  NewMailRecipient,
  TestMailResult,
} from "@/lib/types";

const TIMEOUT_MS = 60_000;
const TIMEOUT_MESSAGE = "The check took too long. Try a smaller file.";
const TOO_BIG_MESSAGE = `File too big (max ${MAX_FILE_MB} MB)`;

/** One FastAPI 422 validation item ({ loc, msg, type }) as text, e.g. "username: too short". */
function validationItem(item: unknown): string {
  if (typeof item === "string") return item;
  if (item && typeof item === "object") {
    const { msg, loc } = item as { msg?: unknown; loc?: unknown };
    if (typeof msg === "string") {
      // pydantic prefixes custom validator messages with "Value error, "
      const text = msg.replace(/^Value error,\s*/i, "");
      // loc is e.g. ["body", "username"]: show the field name, not "body"
      const field = Array.isArray(loc)
        ? loc.filter((p) => p !== "body" && p !== "query" && p !== "path").join(".")
        : "";
      return field ? `${field}: ${text}` : text;
    }
  }
  return "Invalid value";
}

/** Turn a FastAPI error body ({ detail: string | [{ loc, msg, type }] }) into a readable message. */
async function errorMessage(res: Response): Promise<string> {
  if (res.status === 413) return TOO_BIG_MESSAGE;
  try {
    const body = await res.json();
    const detail = body?.detail;
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail) && detail.length > 0) {
      return Array.from(new Set(detail.map(validationItem))).join("; ");
    }
    if (detail && typeof detail === "object") return validationItem(detail);
  } catch {
    // body was not JSON
  }
  return `Request failed (${res.status} ${res.statusText})`.trim();
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, {
      ...init,
      credentials: "include",
      signal: controller.signal,
    });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error(TIMEOUT_MESSAGE);
    }
    throw new Error("Cannot reach the server. Is the backend running?");
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) throw new ApiError(await errorMessage(res), res.status);
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  return (text ? JSON.parse(text) : undefined) as T;
}

const jsonHeaders = { "Content-Type": "application/json" };

// Errors keep the HTTP status (e.g. 401 wrong password, 403 not allowed, 503 catalog not built).
export { ApiError };

/** GET for the data catalog: like request(), but the thrown error carries the HTTP status. */
async function catalogGet<T>(path: string): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { credentials: "include", signal: controller.signal });
  } catch (err) {
    if (err instanceof DOMException && err.name === "AbortError") {
      throw new Error("The server took too long to answer. Try again.");
    }
    throw new Error("Cannot reach the server. Is the backend running?");
  } finally {
    clearTimeout(timer);
  }
  if (!res.ok) throw new ApiError(await errorMessage(res), res.status);
  return (await res.json()) as T;
}

/** File name from a Content-Disposition header (filename* or filename), or null. */
function fileNameFrom(header: string | null): string | null {
  if (!header) return null;
  const star = /filename\*\s*=\s*(?:UTF-8'')?([^;]+)/i.exec(header);
  if (star) {
    try {
      return decodeURIComponent(star[1].trim().replace(/^"|"$/g, ""));
    } catch {
      // fall through to the plain filename
    }
  }
  const plain = /filename\s*=\s*("([^"]*)"|[^;]+)/i.exec(header);
  const name = plain ? (plain[2] ?? plain[1]).trim() : "";
  return name || null;
}

const realApi = {
  login(username: string, password: string): Promise<User> {
    return request<User>("/api/auth/login", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ username, password }),
    });
  },

  async logout(): Promise<void> {
    await request<unknown>("/api/auth/logout", { method: "POST" });
  },

  async me(): Promise<User | null> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    let res: Response;
    try {
      res = await fetch(`${API_URL}/api/auth/me`, {
        credentials: "include",
        signal: controller.signal,
      });
    } catch {
      // backend unreachable or timed out -> treat as "not logged in"
      return null;
    } finally {
      clearTimeout(timer);
    }
    if (res.status === 401) return null;
    if (!res.ok) throw new ApiError(await errorMessage(res), res.status);
    return (await res.json()) as User;
  },

  sources(): Promise<Source[]> {
    return request<Source[]>("/api/sources");
  },

  /** Download the header-only Excel template of a source (saved by the browser). */
  async downloadTemplate(sourceId: string): Promise<void> {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
    let res: Response;
    try {
      res = await fetch(`${API_URL}/api/sources/${encodeURIComponent(sourceId)}/template`, {
        credentials: "include",
        signal: controller.signal,
      });
    } catch (err) {
      if (err instanceof DOMException && err.name === "AbortError") {
        throw new Error("The server took too long to answer. Try again.");
      }
      throw new Error("Cannot reach the server. Is the backend running?");
    } finally {
      clearTimeout(timer);
    }
    if (!res.ok) throw new ApiError(await errorMessage(res), res.status);
    const blob = await res.blob();
    const fileName =
      fileNameFrom(res.headers.get("Content-Disposition")) ?? `${sourceId}_template.xlsx`;
    saveBlob(blob, fileName);
  },

  check(sourceId: string, file: File): Promise<CheckResult> {
    if (file.size > MAX_FILE_MB * 1024 * 1024) {
      return Promise.reject(new Error(TOO_BIG_MESSAGE));
    }
    const form = new FormData();
    form.append("source", sourceId);
    form.append("file", file);
    return request<CheckResult>("/api/uploads/check", { method: "POST", body: form });
  },

  send(checkId: string): Promise<SendResult> {
    return request<SendResult>(`/api/uploads/${encodeURIComponent(checkId)}/send`, {
      method: "POST",
    });
  },

  log(limit = 50): Promise<UploadLogEntry[]> {
    return request<UploadLogEntry[]>(`/api/uploads/log?limit=${limit}`);
  },

  catalogLayers(): Promise<CatalogLayer[]> {
    return catalogGet<CatalogLayer[]>("/api/catalog/layers");
  },

  catalogTables(layerId: string): Promise<CatalogTable[]> {
    return catalogGet<CatalogTable[]>(`/api/catalog/layers/${encodeURIComponent(layerId)}/tables`);
  },

  catalogTable(name: string): Promise<CatalogTableDetail> {
    return catalogGet<CatalogTableDetail>(`/api/catalog/tables/${encodeURIComponent(name)}`);
  },

  catalogPreview(name: string, limit = 10): Promise<CatalogPreview> {
    return catalogGet<CatalogPreview>(
      `/api/catalog/tables/${encodeURIComponent(name)}/preview?limit=${limit}`,
    );
  },

  async changePassword(currentPassword: string, newPassword: string): Promise<void> {
    await request<void>("/api/auth/change-password", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ current_password: currentPassword, new_password: newPassword }),
    });
  },

  adminUsers(): Promise<AdminUser[]> {
    return request<AdminUser[]>("/api/admin/users");
  },

  adminCreateUser(user: NewUser): Promise<AdminUser> {
    return request<AdminUser>("/api/admin/users", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(user),
    });
  },

  adminUpdateUser(username: string, changes: UserChanges): Promise<AdminUser> {
    return request<AdminUser>(`/api/admin/users/${encodeURIComponent(username)}`, {
      method: "PATCH",
      headers: jsonHeaders,
      body: JSON.stringify(changes),
    });
  },

  async adminResetPassword(username: string, password: string): Promise<void> {
    await request<void>(`/api/admin/users/${encodeURIComponent(username)}/reset-password`, {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify({ password }),
    });
  },
  mailRecipients(): Promise<MailRecipient[]> {
    return request<MailRecipient[]>("/api/admin/mail/recipients");
  },

  mailAddRecipient(recipient: NewMailRecipient): Promise<MailRecipient> {
    return request<MailRecipient>("/api/admin/mail/recipients", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(recipient),
    });
  },

  mailUpdateRecipient(id: number, changes: MailRecipientChanges): Promise<MailRecipient> {
    return request<MailRecipient>(`/api/admin/mail/recipients/${id}`, {
      method: "PATCH",
      headers: jsonHeaders,
      body: JSON.stringify(changes),
    });
  },

  async mailDeleteRecipient(id: number): Promise<void> {
    await request<void>(`/api/admin/mail/recipients/${id}`, { method: "DELETE" });
  },

  mailSettings(): Promise<MailSettings> {
    return request<MailSettings>("/api/admin/mail/settings");
  },

  mailSaveSettings(input: MailSettingsInput): Promise<MailSettings> {
    return request<MailSettings>("/api/admin/mail/settings", {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(input),
    });
  },

  /** Send a test mail to `to`, or (empty) to every active recipient. */
  mailSendTest(to?: string): Promise<TestMailResult> {
    return request<TestMailResult>("/api/admin/mail/test", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(to ? { to } : {}),
    });
  },

  rules(): Promise<BusinessRule[]> {
    return request<BusinessRule[]>("/api/rules");
  },

  ruleOptions(): Promise<RuleOptions> {
    return request<RuleOptions>("/api/rules/options");
  },

  /** Build the rule's SQL and count the rows that would fail right now (nothing is saved). */
  rulePreview(rule: RuleInput): Promise<RulePreview> {
    return request<RulePreview>("/api/rules/preview", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(rule),
    });
  },

  ruleCreate(rule: RuleInput): Promise<BusinessRule> {
    return request<BusinessRule>("/api/rules", {
      method: "POST",
      headers: jsonHeaders,
      body: JSON.stringify(rule),
    });
  },

  ruleUpdate(name: string, rule: RuleInput): Promise<BusinessRule> {
    return request<BusinessRule>(`/api/rules/${encodeURIComponent(name)}`, {
      method: "PUT",
      headers: jsonHeaders,
      body: JSON.stringify(rule),
    });
  },

  ruleSetEnabled(name: string, enabled: boolean): Promise<BusinessRule> {
    return request<BusinessRule>(`/api/rules/${encodeURIComponent(name)}`, {
      method: "PATCH",
      headers: jsonHeaders,
      body: JSON.stringify({ enabled }),
    });
  },

  async ruleDelete(name: string): Promise<void> {
    await request<void>(`/api/rules/${encodeURIComponent(name)}`, { method: "DELETE" });
  },
};

export const api: typeof realApi = USE_MOCK
  ? { ...mockApi, ...mockCatalogApi, ...mockRulesApi }
  : realApi;
