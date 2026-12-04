/** Small display helpers shared by the upload components. */

import { MAX_FILE_MB } from "@/lib/config";

export function errorText(err: unknown): string {
  if (err instanceof Error && err.message) return err.message;
  return typeof err === "string" && err ? err : "Something went wrong. Please try again.";
}

/** 1536 -> "1.5 KB" */
export function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  const units = ["KB", "MB", "GB"];
  let value = bytes / 1024;
  let unit = 0;
  while (value >= 1024 && unit < units.length - 1) {
    value /= 1024;
    unit += 1;
  }
  return `${value >= 10 ? Math.round(value) : value.toFixed(1)} ${units[unit]}`;
}

/** "2026-08-25" -> "25 Aug 2026"; anything else is shown as-is; null -> "-" */
export function formatDate(value: string | null): string {
  if (!value) return "-";
  const match = /^(\d{4})-(\d{2})-(\d{2})/.exec(value);
  if (!match) return value;
  const d = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  if (Number.isNaN(d.getTime())) return value;
  return d.toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
}

/** "column_order" -> "Column order" (fallback when a check has no friendly label) */
export function humanize(value: string): string {
  const text = value.replace(/[_-]+/g, " ").trim();
  return text ? text[0].toUpperCase() + text.slice(1) : value;
}

export const TOO_BIG_TEXT = `File too big (max ${MAX_FILE_MB} MB)`;

export function isTooBig(file: File): boolean {
  return file.size > MAX_FILE_MB * 1024 * 1024;
}

/** True when the file name ends with the source's extension, e.g. ".xlsx". */
export function hasExtension(file: File, format: string): boolean {
  return file.name.toLowerCase().endsWith(`.${format.toLowerCase()}`);
}
