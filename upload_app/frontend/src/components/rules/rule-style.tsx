import { AlertTriangle, CheckCircle2, CircleSlash, XCircle } from "lucide-react";

import { layerStyle } from "@/components/catalog/catalog-style";
import { Badge } from "@/components/ui/badge";
import { cn } from "@/lib/utils";
import type { BusinessRule, RuleLastResult, RuleLayer, RuleType } from "@/lib/types";

export const TYPE_LABELS: Record<RuleType, string> = {
  not_null: "Not empty",
  unique: "Unique",
  between: "Between",
  accepted_values: "Allowed values",
  relationships: "Exists in other table",
  custom: "Custom",
};

export const LAYER_LABELS: Record<RuleLayer, string> = {
  bronze: "Bronze",
  silver: "Silver",
  gold: "Gold",
};

const numberFormat = new Intl.NumberFormat("en-GB");

export function formatNumber(n: number): string {
  return numberFormat.format(n);
}

/** "1 bad row" / "1,204 bad rows". */
export function badRowsText(n: number | null): string {
  const count = n ?? 0;
  return `${formatNumber(count)} bad row${count === 1 ? "" : "s"}`;
}

/** Plain text of the last result (also used by the search box). */
export function resultText(result: RuleLastResult): string {
  switch (result.status) {
    case "pass":
      return "PASS";
    case "warn":
    case "fail":
      return badRowsText(result.failures);
    case "error":
      return "Error";
    default:
      return "Not run yet";
  }
}

/** The violet "R013" chip. */
export function RuleIdChip({ id, className }: { id: string; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex h-5 shrink-0 items-center rounded-md border border-violet-200 bg-violet-50 px-1.5 font-mono text-[11px] font-semibold text-violet-700",
        className,
      )}
    >
      {id || "-"}
    </span>
  );
}

export function LayerBadge({ layer }: { layer: BusinessRule["layer"] }) {
  if (!layer) return <span className="text-slate-400">-</span>;
  // the catalog calls the clean silver tables "silver_clean"; same colours here
  const style = layerStyle(layer === "silver" ? "silver_clean" : layer);
  return (
    <Badge variant="outline" className={style.badge}>
      {LAYER_LABELS[layer]}
    </Badge>
  );
}

export function SeverityBadge({ severity }: { severity: BusinessRule["severity"] }) {
  const warn = severity === "warn";
  return (
    <div>
      <Badge
        variant="outline"
        className={cn(
          warn
            ? "border-amber-200 bg-amber-50 text-amber-800"
            : "border-slate-200 bg-slate-50 text-slate-700",
        )}
      >
        {warn ? "Warning" : "Error"}
      </Badge>
      <div className="mt-0.5 text-[11px] text-slate-400">{warn ? "only reported" : "must pass"}</div>
    </div>
  );
}

export function LastResult({ result }: { result: RuleLastResult }) {
  const base = "inline-flex items-center gap-1 text-xs font-medium whitespace-nowrap";
  switch (result.status) {
    case "pass":
      return (
        <span className={cn(base, "text-emerald-700")}>
          <CheckCircle2 className="size-4 text-emerald-600" aria-hidden />
          PASS
        </span>
      );
    case "warn":
      return (
        <span className={cn(base, "text-amber-800")} title={result.message ?? undefined}>
          <AlertTriangle className="size-4 text-amber-500" aria-hidden />
          {badRowsText(result.failures)}
        </span>
      );
    case "fail":
      return (
        <span className={cn(base, "text-red-700")} title={result.message ?? undefined}>
          <XCircle className="size-4 text-red-600" aria-hidden />
          {badRowsText(result.failures)}
        </span>
      );
    case "error":
      return (
        <span
          className={cn(base, "text-red-700")}
          title={result.message ?? "The test could not run (no message from dbt)."}
        >
          <XCircle className="size-4 text-red-600" aria-hidden />
          Error
        </span>
      );
    default:
      return (
        <span className={cn(base, "text-slate-500")}>
          <CircleSlash className="size-4 text-slate-400" aria-hidden />
          Not run yet
        </span>
      );
  }
}
