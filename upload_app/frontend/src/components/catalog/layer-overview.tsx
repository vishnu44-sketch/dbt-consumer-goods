"use client";

import Link from "next/link";
import { ChevronRight, Table2 } from "lucide-react";

import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { CatalogLayer } from "@/lib/types";

import { CatalogError } from "./catalog-error";
import { CatalogNav } from "./catalog-header";
import { catalogHref, layerStyle } from "./catalog-style";
import { useCatalogQuery } from "./use-catalog-query";

const GRID = "grid grid-cols-1 items-stretch gap-4 sm:grid-cols-2 xl:grid-cols-4";

const loadLayers = () => api.catalogLayers();

function LayerCard({ layer }: { layer: CatalogLayer }) {
  const style = layerStyle(layer.id);
  const { Icon } = style;

  return (
    <Link
      href={catalogHref(layer.id)}
      className={cn(
        "group relative flex h-full flex-col overflow-hidden rounded-2xl border border-slate-200 bg-white p-5 pt-6 shadow-xs outline-none transition-all hover:-translate-y-0.5 hover:shadow-md focus-visible:ring-3",
        style.hover,
      )}
    >
      <span className={cn("absolute inset-x-0 top-0 h-1.5", style.bar)} aria-hidden />
      <span className={cn("flex size-10 items-center justify-center rounded-xl", style.tile)}>
        <Icon className="size-5" aria-hidden />
      </span>
      <h2 className="mt-4 font-semibold text-slate-900">{layer.name}</h2>
      <p
        className="mt-1 line-clamp-4 text-sm leading-snug text-slate-500"
        title={layer.description}
      >
        {layer.description}
      </p>
      <div className="mt-auto flex items-center justify-between pt-5 text-sm">
        <span className="inline-flex items-center gap-1.5 font-medium text-slate-700">
          <Table2 className="size-4 text-slate-400" aria-hidden />
          {layer.table_count} {layer.table_count === 1 ? "table" : "tables"}
        </span>
        <span className="inline-flex items-center gap-0.5 text-xs font-medium text-slate-500 group-hover:text-slate-900">
          View tables
          <ChevronRight
            className="size-4 transition-transform group-hover:translate-x-0.5"
            aria-hidden
          />
        </span>
      </div>
    </Link>
  );
}

function LayerSkeleton() {
  return (
    <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
      <Skeleton className="size-10 rounded-xl" />
      <Skeleton className="h-4 w-28" />
      <div className="space-y-2">
        <Skeleton className="h-3 w-full" />
        <Skeleton className="h-3 w-4/5" />
        <Skeleton className="h-3 w-3/5" />
      </div>
      <Skeleton className="h-4 w-20" />
    </div>
  );
}

/** Level 1: the four layers of the pipeline. */
export function LayerOverview() {
  const { data, error, loading, retry } = useCatalogQuery("layers", loadLayers);

  return (
    <div className="space-y-6">
      <CatalogNav crumbs={[{ label: "Data catalog" }]} />

      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Data catalog</h1>
        <p className="max-w-2xl text-sm text-slate-500">
          Every table the pipeline builds in Oracle, layer by layer: raw data lands in Bronze, is
          checked and cleaned in Silver, and is shaped for reporting in Gold. Pick a layer to see
          its tables.
        </p>
      </div>

      {error ? (
        <CatalogError error={error} onRetry={retry} />
      ) : loading || !data ? (
        <div className={GRID} aria-busy="true" aria-label="Loading layers">
          {Array.from({ length: 4 }, (_, i) => (
            <LayerSkeleton key={i} />
          ))}
        </div>
      ) : data.length === 0 ? (
        <div className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">
          The catalog has no layers yet.
        </div>
      ) : (
        <ol className={GRID} aria-label="Layers">
          {data.map((layer) => (
            <li key={layer.id}>
              <LayerCard layer={layer} />
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}
