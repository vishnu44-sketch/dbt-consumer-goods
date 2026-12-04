"use client";

import { AlertTriangle, CheckCircle2, CircleSlash, XCircle } from "lucide-react";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { CatalogRule, CatalogRuleResult, CatalogRuleStatus } from "@/lib/types";

/** "1 bad row" / "3 bad rows". */
export function badRows(failures: number | null): string {
  const n = failures ?? 0;
  return `${n.toLocaleString("en-GB")} bad row${n === 1 ? "" : "s"}`;
}

/** Short plain-English text of a result, e.g. "Passed", "3 bad rows", "Not run". */
export function resultText(result: CatalogRuleResult): string {
  switch (result.status) {
    case "pass":
      return "Passed";
    case "warn":
    case "fail":
      return badRows(result.failures);
    case "error":
      return "Error";
    case "skipped":
      return "Skipped";
    default:
      return "Not run";
  }
}

/** Sort rank: failed / errored first, then warnings, then the rest. */
export function resultRank(status: CatalogRuleStatus): number {
  if (status === "fail" || status === "error") return 0;
  if (status === "warn") return 1;
  return 2;
}

/** Tiny coloured dot of the last result (nothing when the rule was not run). */
export function ResultDot({ rule }: { rule: CatalogRule }) {
  const status = rule.result?.status ?? "not_run";
  if (status === "not_run" || status === "skipped") return null;
  const colour =
    status === "pass" ? "bg-emerald-500" : status === "warn" ? "bg-amber-500" : "bg-red-500";
  return (
    <>
      <span className={cn("size-1.5 shrink-0 rounded-full", colour)} aria-hidden />
      <span className="sr-only">(last test: {resultText(rule.result)})</span>
    </>
  );
}

/** The "Last result" cell of the rules popup. */
export function ResultBadge({ result }: { result: CatalogRuleResult }) {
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
          {badRows(result.failures)}
        </span>
      );
    case "fail":
      return (
        <span className={cn(base, "text-red-700")} title={result.message ?? undefined}>
          <XCircle className="size-4 text-red-600" aria-hidden />
          {badRows(result.failures)}
        </span>
      );
    case "error":
      return (
        <Tooltip>
          <TooltipTrigger asChild>
            <span
              tabIndex={0}
              className={cn(
                base,
                "cursor-help rounded text-red-700 underline decoration-red-300 decoration-dotted underline-offset-2 outline-none focus-visible:ring-3 focus-visible:ring-red-500/25",
              )}
            >
              <XCircle className="size-4 text-red-600" aria-hidden />
              Error
              <span className="sr-only">: {result.message ?? "no message"}</span>
            </span>
          </TooltipTrigger>
          <TooltipContent className="max-w-sm break-words">
            {result.message ?? "The test could not run (no message from dbt)."}
          </TooltipContent>
        </Tooltip>
      );
    default:
      return (
        <span className={cn(base, "text-slate-500")}>
          <CircleSlash className="size-4 text-slate-400" aria-hidden />
          {result.status === "skipped" ? "Skipped" : "Not run"}
        </span>
      );
  }
}
