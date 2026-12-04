"use client";

import { useCallback } from "react";
import { CircleX, RefreshCw, RotateCcw, Rows3 } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { CatalogPreview, CatalogPreviewColumn, CatalogPreviewValue } from "@/lib/types";

import { formatCount } from "./catalog-style";
import { useCatalogQuery } from "./use-catalog-query";

const PREVIEW_ROWS = 10;
const MAX_TEXT = 60;

const numberFormat = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 4 });
const dateFormat = new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric" });
const dateTimeFormat = new Intl.DateTimeFormat("en-GB", {
  day: "2-digit",
  month: "short",
  year: "numeric",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
});

type ColumnKind = "number" | "plain-number" | "date" | "rule" | "reason" | "text";

function isNumberType(type: string | null): boolean {
  const t = (type ?? "").toUpperCase();
  return /^(NUMBER|FLOAT|INTEGER|BINARY_(FLOAT|DOUBLE|INTEGER))/.test(t);
}

/** How a column is shown. Ids, keys, line numbers and years are numbers too, but never get "1,234". */
function columnKind(column: CatalogPreviewColumn, rejected: boolean): ColumnKind {
  const name = column.name.toLowerCase();
  const type = (column.type ?? "").toUpperCase();
  if (rejected && name === "rule_id") return "rule";
  if (rejected && name === "reject_reason") return "reason";
  if (isNumberType(type)) {
    const idLike = /(_id|_key|_no)$/.test(name) || name === "year" || name === "month";
    return idLike ? "plain-number" : "number";
  }
  if (type.startsWith("DATE") || type.startsWith("TIMESTAMP")) return "date";
  return "text";
}

/** "2026-03-09" -> "09 Mar 2026"; "2026-03-09T14:05:00" -> "09 Mar 2026, 14:05:00". */
function formatDate(value: string): string {
  const m = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}))?)?/.exec(value);
  if (!m) return value;
  const [, y, mo, d, h, mi, s] = m;
  // built from the parts, so the browser's time zone never moves the day
  const date = new Date(Number(y), Number(mo) - 1, Number(d), Number(h ?? 0), Number(mi ?? 0), Number(s ?? 0));
  if (Number.isNaN(date.getTime())) return value;
  return h === undefined ? dateFormat.format(date) : dateTimeFormat.format(date);
}

function Cell({ value, kind }: { value: CatalogPreviewValue; kind: ColumnKind }) {
  if (value === null || value === undefined || value === "") {
    return <span className="text-slate-300">-</span>;
  }
  if (kind === "rule") {
    return (
      <span className="flex flex-wrap gap-1">
        {String(value)
          .split(";")
          .map((id) => id.trim())
          .filter(Boolean)
          .map((id, i) => (
            <span
              key={`${id}-${i}`}
              className="inline-flex h-5 items-center rounded-md border border-violet-200 bg-violet-50 px-1.5 font-mono text-[11px] font-semibold text-violet-700"
            >
              {id}
            </span>
          ))}
      </span>
    );
  }
  if (typeof value === "number") {
    return <>{kind === "number" ? numberFormat.format(value) : String(value)}</>;
  }
  if (typeof value === "boolean") return <>{value ? "true" : "false"}</>;
  if (kind === "date") {
    return <span title={value}>{formatDate(value)}</span>;
  }
  const limit = kind === "reason" ? MAX_TEXT * 2 : MAX_TEXT;
  if (value.length > limit) {
    return <span title={value}>{value.slice(0, limit).trimEnd()}&hellip;</span>;
  }
  return <>{value}</>;
}

function PreviewSkeleton() {
  return (
    <div className="space-y-2 p-4" aria-busy="true" aria-label="Loading the data preview">
      <Skeleton className="h-8 w-full" />
      {Array.from({ length: 6 }, (_, i) => (
        <Skeleton key={i} className="h-6 w-full" />
      ))}
    </div>
  );
}

function PreviewTable({ preview }: { preview: CatalogPreview }) {
  const rejected = preview.table.toUpperCase().endsWith("_REJECTED");
  const kinds = preview.columns.map((c) => columnKind(c, rejected));

  return (
    <div
      className="max-h-[30rem] overflow-auto outline-none focus-visible:ring-3 focus-visible:ring-slate-900/15"
      tabIndex={0}
      role="region"
      aria-label={`First rows of ${preview.table}`}
    >
      <table className="w-full border-separate border-spacing-0 text-sm">
        <thead>
          <tr>
            {preview.columns.map((c, i) => {
              const kind = kinds[i];
              const numeric = kind === "number" || kind === "plain-number";
              return (
                <th
                  key={c.name}
                  scope="col"
                  className={cn(
                    "sticky top-0 z-10 border-b border-slate-200 bg-slate-50 px-3 py-2 text-left align-bottom font-medium whitespace-nowrap first:pl-4 last:pr-4",
                    numeric && "text-right",
                    kind === "rule" && "bg-violet-50",
                    kind === "reason" && "bg-red-50",
                  )}
                >
                  <span className="block font-mono text-xs font-semibold text-slate-900">{c.name}</span>
                  <span className="block font-mono text-[10px] font-normal text-slate-400">
                    {c.type ?? " "}
                  </span>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {preview.rows.map((row, r) => (
            <tr key={r} className="hover:bg-slate-50/70">
              {preview.columns.map((c, i) => {
                const kind = kinds[i];
                const numeric = kind === "number" || kind === "plain-number";
                return (
                  <td
                    key={c.name}
                    className={cn(
                      "border-b border-slate-100 px-3 py-2 whitespace-nowrap text-slate-700 first:pl-4 last:pr-4",
                      numeric && "text-right tabular-nums",
                      kind === "rule" && "bg-violet-50/40",
                      kind === "reason" && "bg-red-50/50 text-red-800",
                      r === preview.rows.length - 1 && "border-b-0",
                    )}
                  >
                    <Cell value={row[i] ?? null} kind={kind} />
                  </td>
                );
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** "Data preview": the first rows of one table, loaded on its own so the page never waits for it. */
export function DataPreview({ table, rowCount = null }: { table: string; rowCount?: number | null }) {
  const load = useCallback(() => api.catalogPreview(table, PREVIEW_ROWS), [table]);
  const { data, error, loading, retry } = useCatalogQuery(`preview:${table}`, load);
  // the page's own row count fills in when the preview could not get one
  const total = data ? (data.total_rows ?? rowCount) : null;

  return (
    <section aria-labelledby="preview-title" className="space-y-3">
      <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h2 id="preview-title" className="text-lg font-semibold text-slate-900">
            Data preview
          </h2>
          <p className="text-sm text-slate-500">
            First {PREVIEW_ROWS} rows, read live from the database.
          </p>
        </div>
        <Button variant="outline" size="sm" onClick={retry} disabled={loading} className="self-start sm:self-auto">
          <RefreshCw className={cn(loading && "animate-spin")} />
          Refresh
        </Button>
      </div>

      {error ? (
        <Alert variant="destructive" className="border-red-200 bg-red-50 px-4 py-3">
          <CircleX />
          <AlertTitle>Could not load the data preview</AlertTitle>
          <AlertDescription className="space-y-3">
            <p>{error instanceof Error && error.message ? error.message : "Something went wrong."}</p>
            <Button size="sm" variant="outline" className="bg-white" onClick={retry}>
              <RotateCcw />
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      ) : (
        <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
          {loading || !data ? (
            <PreviewSkeleton />
          ) : data.rows.length === 0 ? (
            <div className="flex flex-col items-center gap-2 p-8 text-center">
              <Rows3 className="size-6 text-slate-400" aria-hidden />
              <p className="text-sm text-slate-600">This table has no rows</p>
            </div>
          ) : (
            <>
              <PreviewTable preview={data} />
              <p className="border-t border-slate-100 bg-slate-50/60 px-4 py-2 text-xs text-slate-500">
                Showing {formatCount(data.row_count_shown)}
                {total !== null ? ` of ${formatCount(total)}` : ""}{" "}
                {(total ?? data.row_count_shown) === 1 ? "row" : "rows"}
                {data.ordered_by ? (
                  <>
                    , ordered by <span className="font-mono text-slate-600">{data.ordered_by}</span>
                  </>
                ) : null}
              </p>
            </>
          )}
        </div>
      )}
    </section>
  );
}
