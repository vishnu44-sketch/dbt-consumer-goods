"use client";

import { useCallback, useMemo, useState } from "react";
import Link from "next/link";
import { ChevronRight, Columns3, Rows3, SearchX } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { CatalogGroup, CatalogLayer, CatalogTable } from "@/lib/types";

import { CatalogError } from "./catalog-error";
import { CatalogNav, CatalogSearch } from "./catalog-header";
import {
  catalogHref,
  formatCount,
  GROUP_HINTS,
  GROUP_LABELS,
  layerStyle,
} from "./catalog-style";
import { useCatalogQuery } from "./use-catalog-query";

const GRID = "grid grid-cols-1 items-stretch gap-3 md:grid-cols-2 xl:grid-cols-3";
const GROUP_ORDER: CatalogGroup[] = ["dims", "facts", "reports"];

interface LayerData {
  layer: CatalogLayer | null;
  tables: CatalogTable[];
}

function TableCard({ table }: { table: CatalogTable }) {
  const style = layerStyle(table.layer);
  return (
    <Link
      href={catalogHref(table.layer, table.name)}
      className={cn(
        "group flex h-full flex-col rounded-xl border border-slate-200 bg-white p-4 shadow-xs outline-none transition-all hover:shadow-md focus-visible:ring-3",
        style.hover,
      )}
    >
      <div className="flex items-start gap-2">
        <span className={cn("mt-1.5 size-2 shrink-0 rounded-full", style.bar)} aria-hidden />
        <h3 className="min-w-0 flex-1 truncate font-mono text-sm font-semibold text-slate-900" title={table.name}>
          {table.name}
        </h3>
        <ChevronRight
          className="size-4 shrink-0 text-slate-300 transition-transform group-hover:translate-x-0.5 group-hover:text-slate-600"
          aria-hidden
        />
      </div>
      <p className="mt-1.5 line-clamp-2 text-sm leading-snug text-slate-500" title={table.description}>
        {table.description || <span className="italic text-slate-400">No description</span>}
      </p>
      <div className="mt-auto flex items-center gap-4 pt-3 text-xs text-slate-500">
        <span className="flex items-center gap-1.5">
          <Rows3 className="size-3.5 text-slate-400" aria-hidden />
          <span className="font-medium tabular-nums text-slate-700">{formatCount(table.row_count)}</span>
          rows
        </span>
        <span className="flex items-center gap-1.5">
          <Columns3 className="size-3.5 text-slate-400" aria-hidden />
          <span className="font-medium tabular-nums text-slate-700">{table.column_count}</span>
          columns
        </span>
      </div>
    </Link>
  );
}

function TablesSkeleton() {
  return (
    <div className={GRID} aria-busy="true" aria-label="Loading tables">
      {Array.from({ length: 6 }, (_, i) => (
        <div key={i} className="space-y-3 rounded-xl border border-slate-200 bg-white p-4">
          <Skeleton className="h-4 w-40" />
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-3 w-2/3" />
          <Skeleton className="h-3 w-32" />
        </div>
      ))}
    </div>
  );
}

function TableGrid({ tables }: { tables: CatalogTable[] }) {
  return (
    <ul className={GRID}>
      {tables.map((t) => (
        <li key={t.name}>
          <TableCard table={t} />
        </li>
      ))}
    </ul>
  );
}

/** Level 2: the tables of one layer (gold grouped into Dims / Facts / Reports). */
export function LayerTables({ layerId }: { layerId: string }) {
  const load = useCallback(async (): Promise<LayerData> => {
    const [layers, tables] = await Promise.all([api.catalogLayers(), api.catalogTables(layerId)]);
    return { layer: layers.find((l) => l.id === layerId) ?? null, tables };
  }, [layerId]);
  const { data, error, loading, retry } = useCatalogQuery(`layer:${layerId}`, load);
  const [search, setSearch] = useState("");

  const style = layerStyle(layerId);
  const { Icon } = style;
  const layerName = data?.layer?.name ?? style.label;

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    const tables = data?.tables ?? [];
    if (!q) return tables;
    return tables.filter(
      (t) =>
        t.name.toLowerCase().includes(q) ||
        t.model.toLowerCase().includes(q) ||
        t.description.toLowerCase().includes(q),
    );
  }, [data, search]);

  const grouped = layerId === "gold" || visible.some((t) => t.group !== null);
  const groups = useMemo(() => {
    if (!grouped) return [];
    const known = GROUP_ORDER.map((g) => ({
      key: g as string,
      label: GROUP_LABELS[g],
      hint: GROUP_HINTS[g] as string | undefined,
      tables: visible.filter((t) => t.group === g),
    }));
    const other = visible.filter((t) => !t.group || !GROUP_ORDER.includes(t.group));
    return [...known, { key: "other", label: "Other", hint: undefined, tables: other }].filter(
      (g) => g.tables.length > 0,
    );
  }, [grouped, visible]);

  return (
    <div className="space-y-6">
      <CatalogNav
        backHref={catalogHref()}
        crumbs={[{ label: "Data catalog", href: catalogHref() }, { label: layerName }]}
      />

      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div className="flex items-start gap-3">
          <span className={cn("flex size-11 shrink-0 items-center justify-center rounded-xl", style.tile)}>
            <Icon className="size-5" aria-hidden />
          </span>
          <div className="space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="text-2xl font-semibold tracking-tight text-slate-900">{layerName}</h1>
              {data && (
                <Badge variant="outline" className={style.badge}>
                  {data.tables.length} {data.tables.length === 1 ? "table" : "tables"}
                </Badge>
              )}
            </div>
            {loading ? (
              <Skeleton className="h-4 w-80 max-w-full" />
            ) : (
              data?.layer?.description && (
                <p className="max-w-2xl text-sm text-slate-500">{data.layer.description}</p>
              )
            )}
          </div>
        </div>
        {data && data.tables.length > 0 && (
          <CatalogSearch
            value={search}
            onChange={setSearch}
            placeholder="Search tables"
            label={`Search the tables of ${layerName}`}
          />
        )}
      </div>

      {error ? (
        <CatalogError error={error} onRetry={retry} title="Could not load the tables" />
      ) : loading || !data ? (
        <TablesSkeleton />
      ) : data.tables.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">
          This layer has no tables yet.
        </div>
      ) : visible.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-slate-300 bg-white p-8 text-center">
          <SearchX className="size-6 text-slate-400" aria-hidden />
          <p className="text-sm text-slate-600">
            No table matches <span className="font-medium text-slate-900">&ldquo;{search.trim()}&rdquo;</span>
          </p>
          <Button variant="outline" size="sm" onClick={() => setSearch("")}>
            Clear search
          </Button>
        </div>
      ) : grouped ? (
        <div className="space-y-8">
          {groups.map((g) => (
            <section key={g.key} aria-labelledby={`group-${g.key}`} className="space-y-3">
              <div className="flex items-baseline gap-2 border-b border-slate-200 pb-2">
                <h2 id={`group-${g.key}`} className="text-base font-semibold text-slate-900">
                  {g.label}
                </h2>
                <span className="text-sm text-slate-400">{g.tables.length}</span>
                {g.hint && <span className="hidden text-sm text-slate-500 sm:inline">- {g.hint}</span>}
              </div>
              <TableGrid tables={g.tables} />
            </section>
          ))}
        </div>
      ) : (
        <TableGrid tables={visible} />
      )}

      <p className="sr-only" role="status" aria-live="polite">
        {data && search.trim() ? `${visible.length} of ${data.tables.length} tables shown` : ""}
      </p>
    </div>
  );
}
