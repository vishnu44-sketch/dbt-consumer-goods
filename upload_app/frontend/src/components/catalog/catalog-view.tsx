"use client";

import { useSearchParams } from "next/navigation";

import { Skeleton } from "@/components/ui/skeleton";

import { LayerOverview } from "./layer-overview";
import { LayerTables } from "./layer-tables";
import { TableDetail } from "./table-detail";

/**
 * Data catalog drill-down. Static export = one page, so the level lives in the query string:
 *   /catalog/                              -> layers
 *   /catalog/?layer=gold                   -> tables of a layer
 *   /catalog/?layer=gold&table=FCT_SALES   -> columns of a table
 * Navigation uses router.push / <Link>, so browser back/forward work. The `key`s reset the
 * search box when the level changes. useSearchParams needs a <Suspense> boundary (see the page).
 */
export function CatalogView() {
  const params = useSearchParams();
  const layer = params.get("layer");
  const table = params.get("table");

  if (table) return <TableDetail key={`t:${table}`} name={table} layerHint={layer} />;
  if (layer) return <LayerTables key={`l:${layer}`} layerId={layer} />;
  return <LayerOverview />;
}

/** Fallback while the query string is read (static export renders this first). */
export function CatalogFallback() {
  return (
    <div className="space-y-6" aria-busy="true" aria-label="Loading the data catalog">
      <Skeleton className="h-5 w-40" />
      <div className="space-y-2">
        <Skeleton className="h-8 w-48" />
        <Skeleton className="h-4 w-full max-w-xl" />
      </div>
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {Array.from({ length: 4 }, (_, i) => (
          <Skeleton key={i} className="h-48 rounded-2xl" />
        ))}
      </div>
    </div>
  );
}
