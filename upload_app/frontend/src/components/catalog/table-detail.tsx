"use client";

import { useCallback, useMemo, useState } from "react";
import Link from "next/link";
import {
  ArrowUpRight,
  ChevronRight,
  Columns3,
  FileSpreadsheet,
  ListChecks,
  Rows3,
  SearchX,
  Workflow,
} from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { CatalogLayerId, CatalogTableDetail } from "@/lib/types";

import { CatalogError } from "./catalog-error";
import { CatalogNav, CatalogSearch } from "./catalog-header";
import { catalogHref, formatCount, GROUP_LABELS, layerStyle } from "./catalog-style";
import { DataPreview } from "./data-preview";
import { RuleChip, testName } from "./rule-chip";
import { RulesDialog } from "./rules-dialog";
import { useCatalogQuery } from "./use-catalog-query";

/** Best guess of a table's layer from its name, for "Built from" links (the API has the final say). */
function guessLayer(name: string): CatalogLayerId | null {
  const n = name.toUpperCase();
  if (n.startsWith("BRZ_")) return "bronze";
  if (n.startsWith("SLV_")) return n.endsWith("_REJECTED") ? "silver_rejected" : "silver_clean";
  if (/^(DIM|FCT|RPT)_/.test(n)) return "gold";
  return null;
}

function typeBadgeClass(type: string | null): string {
  const t = (type ?? "").toUpperCase();
  if (t.startsWith("NUMBER") || t.startsWith("FLOAT") || t.startsWith("INTEGER")) {
    return "border-blue-200 bg-blue-50 text-blue-700";
  }
  if (t.startsWith("DATE") || t.startsWith("TIMESTAMP")) {
    return "border-violet-200 bg-violet-50 text-violet-700";
  }
  if (t.includes("CHAR") || t.startsWith("CLOB")) return "border-slate-200 bg-slate-50 text-slate-700";
  return "border-slate-200 bg-white text-slate-500";
}

function Stat({
  icon: Icon,
  label,
  value,
}: {
  icon: React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
  label: string;
  value: string;
}) {
  return (
    <div className="flex items-center gap-2.5 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2">
      <Icon className="size-4 text-slate-400" aria-hidden />
      <div>
        <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</div>
        <div className="text-sm font-semibold tabular-nums text-slate-900">{value}</div>
      </div>
    </div>
  );
}

/** Like Stat, but a button: the "Rules / tests" card opens the list of all rules. */
function StatButton({
  icon: Icon,
  label,
  value,
  ariaLabel,
  onClick,
}: {
  icon: React.ComponentType<{ className?: string; "aria-hidden"?: boolean }>;
  label: string;
  value: string;
  ariaLabel: string;
  onClick: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={ariaLabel}
      aria-haspopup="dialog"
      className="group flex cursor-pointer items-center gap-2.5 rounded-lg border border-slate-200 bg-slate-50/60 px-3 py-2 text-left outline-none transition-colors hover:border-violet-300 hover:bg-violet-50/60 focus-visible:border-violet-400 focus-visible:ring-3 focus-visible:ring-violet-500/25"
    >
      <Icon className="size-4 text-slate-400 group-hover:text-violet-600" aria-hidden />
      <div>
        <div className="text-[11px] font-medium uppercase tracking-wide text-slate-500">{label}</div>
        <div className="text-sm font-semibold tabular-nums text-slate-900">{value}</div>
      </div>
      <ChevronRight
        className="size-4 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-violet-600"
        aria-hidden
      />
    </button>
  );
}

function DetailSkeleton() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading table">
      <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
        <Skeleton className="h-6 w-56" />
        <Skeleton className="h-4 w-full max-w-xl" />
        <div className="flex gap-3">
          <Skeleton className="h-12 w-28" />
          <Skeleton className="h-12 w-28" />
          <Skeleton className="h-12 w-28" />
        </div>
        <Skeleton className="h-6 w-72" />
      </div>
      <div className="space-y-2 rounded-2xl border border-slate-200 bg-white p-5">
        {Array.from({ length: 6 }, (_, i) => (
          <Skeleton key={i} className="h-8 w-full" />
        ))}
      </div>
    </div>
  );
}

function BuiltFrom({ detail }: { detail: CatalogTableDetail }) {
  return (
    <div className="space-y-2">
      <h2 className="flex items-center gap-1.5 text-xs font-medium uppercase tracking-wide text-slate-500">
        <Workflow className="size-3.5" aria-hidden />
        Built from
      </h2>
      {detail.depends_on.length === 0 ? (
        <p className="flex items-center gap-1.5 text-sm text-slate-500">
          {detail.layer === "bronze" ? (
            <>
              <FileSpreadsheet className="size-4 text-slate-400" aria-hidden />
              Loaded straight from an uploaded file
            </>
          ) : (
            "No upstream tables (generated by the pipeline)"
          )}
        </p>
      ) : (
        <ul className="flex flex-wrap gap-2">
          {detail.depends_on.map((dep) => {
            const depLayer = guessLayer(dep);
            const style = layerStyle(depLayer);
            return (
              <li key={dep}>
                <Link
                  href={catalogHref(depLayer, dep)}
                  className="group inline-flex h-7 items-center gap-1.5 rounded-full border border-slate-200 bg-white pr-2 pl-2.5 font-mono text-xs font-medium text-slate-700 shadow-xs outline-none transition-colors hover:border-slate-300 hover:bg-slate-50 hover:text-slate-900 focus-visible:ring-3 focus-visible:ring-slate-900/15"
                >
                  <span className={cn("size-2 rounded-full", style.bar)} aria-hidden />
                  {dep}
                  <ArrowUpRight
                    className="size-3.5 text-slate-400 group-hover:text-slate-700"
                    aria-hidden
                  />
                </Link>
              </li>
            );
          })}
        </ul>
      )}
    </div>
  );
}

/** Level 3: one table with its columns, rules and upstream tables. */
export function TableDetail({ name, layerHint }: { name: string; layerHint: string | null }) {
  const load = useCallback(() => api.catalogTable(name), [name]);
  const { data, error, loading, retry } = useCatalogQuery(`table:${name}`, load);
  const [search, setSearch] = useState("");
  const [rulesOpen, setRulesOpen] = useState(false);

  const layerId = data?.layer ?? layerHint ?? guessLayer(name);
  const style = layerStyle(layerId);
  const layerName = data?.layer_name ?? style.label;

  const columns = useMemo(() => {
    const all = (data?.columns ?? []).map((c, i) => ({ ...c, position: i + 1 }));
    const q = search.trim().toLowerCase();
    if (!q) return all;
    return all.filter(
      (c) =>
        c.name.toLowerCase().includes(q) ||
        (c.type ?? "").toLowerCase().includes(q) ||
        c.description.toLowerCase().includes(q) ||
        c.rules.some(
          (r) => (r.rule_id ?? "").toLowerCase().includes(q) || r.label.toLowerCase().includes(q),
        ),
    );
  }, [data, search]);

  const ruleCount = data
    ? data.table_rules.length + data.columns.reduce((n, c) => n + c.rules.length, 0)
    : 0;

  const crumbs = [
    { label: "Data catalog", href: catalogHref() },
    ...(layerId ? [{ label: layerName, href: catalogHref(layerId) }] : []),
    { label: data?.name ?? name.toUpperCase(), mono: true },
  ];

  return (
    <div className="space-y-6">
      <CatalogNav backHref={catalogHref(layerId)} crumbs={crumbs} />

      {error ? (
        <CatalogError error={error} onRetry={retry} title={`Could not load ${name}`} />
      ) : loading || !data ? (
        <DetailSkeleton />
      ) : (
        <>
          {/* Header */}
          <section className="relative overflow-hidden rounded-2xl border border-slate-200 bg-white p-5 pt-6 shadow-xs">
            <span className={cn("absolute inset-x-0 top-0 h-1.5", style.bar)} aria-hidden />
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="font-mono text-xl font-semibold tracking-tight break-all text-slate-900 sm:text-2xl">
                {data.name}
              </h1>
              <Badge variant="outline" className={style.badge}>
                {data.layer_name}
              </Badge>
              {data.group && (
                <Badge variant="secondary">{GROUP_LABELS[data.group] ?? data.group}</Badge>
              )}
            </div>
            <p className="mt-1 text-xs text-slate-400">
              dbt name <code className="font-mono text-slate-500">{data.model}</code>
            </p>
            <p className="mt-3 max-w-3xl text-sm leading-relaxed text-slate-600">
              {data.description || <span className="italic text-slate-400">No description</span>}
            </p>

            <div className="mt-4 flex flex-wrap gap-3">
              <Stat icon={Rows3} label="Rows" value={formatCount(data.row_count)} />
              <Stat icon={Columns3} label="Columns" value={formatCount(data.columns.length)} />
              <StatButton
                icon={ListChecks}
                label="Rules / tests"
                value={formatCount(ruleCount)}
                ariaLabel={`Show all ${ruleCount} rules`}
                onClick={() => setRulesOpen(true)}
              />
            </div>

            <div className="mt-5 border-t border-slate-100 pt-4">
              <BuiltFrom detail={data} />
            </div>
          </section>
          <RulesDialog detail={data} open={rulesOpen} onOpenChange={setRulesOpen} />

          {/* Columns */}
          <section aria-labelledby="columns-title" className="space-y-3">
            <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
              <div>
                <h2 id="columns-title" className="text-lg font-semibold text-slate-900">
                  Columns
                </h2>
                <p className="text-sm text-slate-500">
                  Chips are the data tests on each column.{" "}
                  <span className="font-mono text-xs font-semibold text-violet-700">R001</span>{" "}
                  style chips are business rules; an amber dot at the end means &ldquo;warning
                  only&rdquo;. The dot in front is the last test result (green passed, amber bad
                  rows reported, red failed).
                </p>
              </div>
              {data.columns.length > 0 && (
                <CatalogSearch
                  value={search}
                  onChange={setSearch}
                  placeholder="Search columns"
                  label={`Search the columns of ${data.name}`}
                />
              )}
            </div>

            <div className="overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
              {columns.length === 0 ? (
                <div className="flex flex-col items-center gap-2 p-8 text-center">
                  <SearchX className="size-6 text-slate-400" aria-hidden />
                  <p className="text-sm text-slate-600">
                    {data.columns.length === 0 ? (
                      "This table has no columns in the catalog."
                    ) : (
                      <>
                        No column matches{" "}
                        <span className="font-medium text-slate-900">
                          &ldquo;{search.trim()}&rdquo;
                        </span>
                      </>
                    )}
                  </p>
                  {data.columns.length > 0 && (
                    <Button variant="outline" size="sm" onClick={() => setSearch("")}>
                      Clear search
                    </Button>
                  )}
                </div>
              ) : (
                <Table className="min-w-[44rem]">
                  <TableHeader className="bg-slate-50/80">
                    <TableRow className="hover:bg-transparent">
                      <TableHead className="w-12 pl-4 text-right text-xs text-slate-500">#</TableHead>
                      <TableHead className="text-xs text-slate-500">Column</TableHead>
                      <TableHead className="text-xs text-slate-500">Type</TableHead>
                      <TableHead className="text-xs text-slate-500">Description</TableHead>
                      <TableHead className="pr-4 text-xs text-slate-500">Rules</TableHead>
                    </TableRow>
                  </TableHeader>
                  <TableBody>
                    {columns.map((c) => (
                      <TableRow key={c.name} className="align-top">
                        <TableCell className="pl-4 text-right text-xs tabular-nums text-slate-400">
                          {c.position}
                        </TableCell>
                        <TableCell className="font-mono text-xs font-semibold text-slate-900">
                          {c.name}
                        </TableCell>
                        <TableCell>
                          {c.type ? (
                            <Badge
                              variant="outline"
                              className={cn("h-5 font-mono text-[10px]", typeBadgeClass(c.type))}
                            >
                              {c.type}
                            </Badge>
                          ) : (
                            <span className="text-slate-400">-</span>
                          )}
                        </TableCell>
                        <TableCell className="min-w-56 text-sm leading-snug whitespace-normal text-slate-600">
                          {c.description || <span className="italic text-slate-400">-</span>}
                        </TableCell>
                        <TableCell className="pr-4 whitespace-normal">
                          {c.rules.length === 0 ? (
                            <span className="text-slate-300">-</span>
                          ) : (
                            <div className="flex max-w-72 flex-wrap gap-1">
                              {c.rules.map((r, i) => (
                                <RuleChip key={`${r.test}-${r.rule_id ?? ""}-${i}`} rule={r} />
                              ))}
                            </div>
                          )}
                        </TableCell>
                      </TableRow>
                    ))}
                  </TableBody>
                </Table>
              )}
            </div>
            <p className="sr-only" role="status" aria-live="polite">
              {search.trim() ? `${columns.length} of ${data.columns.length} columns shown` : ""}
            </p>
          </section>

          {/* Table rules */}
          <section aria-labelledby="table-rules-title" className="space-y-3">
            <div>
              <h2 id="table-rules-title" className="text-lg font-semibold text-slate-900">
                Table rules
              </h2>
              <p className="text-sm text-slate-500">Tests that check whole rows, not a single column.</p>
            </div>
            {data.table_rules.length === 0 ? (
              <div className="rounded-xl border border-dashed border-slate-300 bg-white p-4 text-sm text-slate-500">
                No table-level rules on this table.
              </div>
            ) : (
              <ul className="divide-y divide-slate-100 overflow-hidden rounded-2xl border border-slate-200 bg-white shadow-xs">
                {data.table_rules.map((r, i) => {
                  const warn = r.severity.toLowerCase().startsWith("warn");
                  return (
                    <li
                      key={`${r.test}-${r.rule_id ?? ""}-${i}`}
                      className="flex flex-col gap-2 px-4 py-3 sm:flex-row sm:items-center sm:gap-3"
                    >
                      <div className="flex shrink-0 items-center gap-2 sm:w-20">
                        {r.rule_id ? (
                          <RuleChip rule={r} />
                        ) : (
                          <span className="text-xs text-slate-400">Test</span>
                        )}
                      </div>
                      <div className="min-w-0 flex-1">
                        <div className="text-sm text-slate-800">{r.label}</div>
                        <div className="font-mono text-[11px] text-slate-400">{testName(r.test)}</div>
                      </div>
                      <Badge
                        variant="outline"
                        className={cn(
                          "self-start capitalize sm:self-center",
                          warn
                            ? "border-amber-200 bg-amber-50 text-amber-800"
                            : "border-slate-200 bg-slate-50 text-slate-700",
                        )}
                      >
                        {warn ? "Warning only" : "Must pass"}
                      </Badge>
                    </li>
                  );
                })}
              </ul>
            )}
          </section>

          {/* Data preview: its own request, so everything above shows without waiting for it */}
          <DataPreview key={data.name} table={data.name} rowCount={data.row_count} />
        </>
      )}
    </div>
  );
}
