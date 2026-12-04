import { Ban, Crown, Layers, Sparkles, type LucideIcon } from "lucide-react";

import type { CatalogGroup, CatalogLayerId } from "@/lib/types";

export interface LayerStyle {
  /** Short name used when the API has not answered yet (breadcrumb, headings). */
  label: string;
  Icon: LucideIcon;
  /** Coloured bar / stripe. */
  bar: string;
  /** Icon tile. */
  tile: string;
  /** Small layer badge. */
  badge: string;
  /** Card hover border + focus ring. */
  hover: string;
}

/** Colour accent per layer: bronze amber-brown, silver slate, rejected red, gold yellow. */
export const LAYER_STYLES: Record<CatalogLayerId, LayerStyle> = {
  bronze: {
    label: "Bronze",
    Icon: Layers,
    bar: "bg-amber-700",
    tile: "bg-amber-100 text-amber-800",
    badge: "border-amber-300 bg-amber-50 text-amber-800",
    hover: "hover:border-amber-300 focus-visible:ring-amber-700/20",
  },
  silver_clean: {
    label: "Silver - clean",
    Icon: Sparkles,
    bar: "bg-slate-400",
    tile: "bg-slate-100 text-slate-700",
    badge: "border-slate-300 bg-slate-100 text-slate-700",
    hover: "hover:border-slate-400 focus-visible:ring-slate-500/20",
  },
  silver_rejected: {
    label: "Silver - rejected",
    Icon: Ban,
    bar: "bg-red-500",
    tile: "bg-red-50 text-red-700",
    badge: "border-red-200 bg-red-50 text-red-700",
    hover: "hover:border-red-300 focus-visible:ring-red-500/20",
  },
  gold: {
    label: "Gold",
    Icon: Crown,
    bar: "bg-yellow-400",
    tile: "bg-yellow-100 text-yellow-800",
    badge: "border-yellow-300 bg-yellow-50 text-yellow-800",
    hover: "hover:border-yellow-400 focus-visible:ring-yellow-500/25",
  },
};

const FALLBACK: LayerStyle = {
  label: "Layer",
  Icon: Layers,
  bar: "bg-slate-300",
  tile: "bg-slate-100 text-slate-700",
  badge: "border-slate-200 bg-slate-50 text-slate-700",
  hover: "hover:border-slate-300 focus-visible:ring-slate-500/20",
};

export function layerStyle(id: string | null | undefined): LayerStyle {
  return (id && LAYER_STYLES[id as CatalogLayerId]) || FALLBACK;
}

export const GROUP_LABELS: Record<CatalogGroup, string> = {
  dims: "Dims",
  facts: "Facts",
  reports: "Reports",
};

export const GROUP_HINTS: Record<CatalogGroup, string> = {
  dims: "Who, what and when: products, distributors, dates",
  facts: "One row per event: sales lines, batches, stock counts",
  reports: "Ready-made summaries for dashboards",
};

const numberFormat = new Intl.NumberFormat("en-GB");

/** 8611 -> "8,611"; null -> "-". */
export function formatCount(value: number | null | undefined): string {
  return value === null || value === undefined ? "-" : numberFormat.format(value);
}

/** URL of a catalog level (static export: one page, the level lives in query params). */
export function catalogHref(layer?: string | null, table?: string | null): string {
  const params = new URLSearchParams();
  if (layer) params.set("layer", layer);
  if (table) params.set("table", table);
  const query = params.toString();
  return query ? `/catalog/?${query}` : "/catalog/";
}
