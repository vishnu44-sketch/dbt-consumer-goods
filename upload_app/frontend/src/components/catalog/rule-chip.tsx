"use client";

import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { CatalogRule } from "@/lib/types";

import { ResultDot, resultText } from "./rule-result";

function isWarn(rule: CatalogRule): boolean {
  return rule.severity.toLowerCase().startsWith("warn");
}

/** Readable test name: "accepted_values" -> "accepted values". */
export function testName(test: string): string {
  return test.replace(/_/g, " ");
}

/**
 * Small chip for one data test. Business rules (rule_id, e.g. "R001") are highlighted and
 * explain themselves in a tooltip; other tests show their label. A small dot in front shows
 * the last test result (green passed, amber bad rows reported, red failed); warn-only tests
 * get an amber dot at the end.
 */
export function RuleChip({ rule }: { rule: CatalogRule }) {
  const warn = isWarn(rule);
  const ran = rule.result && rule.result.status !== "not_run";
  const lastRun = ran ? ` - last test: ${resultText(rule.result)}` : "";
  const dot = warn && (
    <>
      <span className="size-1.5 shrink-0 rounded-full bg-amber-500" aria-hidden />
      <span className="sr-only">(warning only)</span>
    </>
  );

  if (rule.rule_id) {
    return (
      <Tooltip>
        <TooltipTrigger asChild>
          <span
            tabIndex={0}
            className="inline-flex h-5 cursor-default items-center gap-1 rounded-md border border-violet-200 bg-violet-50 px-1.5 font-mono text-[11px] font-semibold text-violet-700 outline-none focus-visible:ring-3 focus-visible:ring-violet-500/25"
          >
            <ResultDot rule={rule} />
            {rule.rule_id}
            {dot}
            <span className="sr-only">: {rule.label}</span>
          </span>
        </TooltipTrigger>
        <TooltipContent className="max-w-xs">
          <span className="font-semibold">{rule.rule_id}</span> - {rule.label}
          <span className="mt-0.5 block opacity-70">
            {testName(rule.test)}
            {warn ? " - warning only" : ""}
            {lastRun}
          </span>
        </TooltipContent>
      </Tooltip>
    );
  }

  return (
    <span
      title={`${rule.label} (${testName(rule.test)}${warn ? ", warning only" : ""})${lastRun}`}
      className={cn(
        "inline-flex h-5 max-w-56 items-center gap-1 rounded-md border px-1.5 text-[11px] font-medium",
        "border-slate-200 bg-slate-50 text-slate-600",
      )}
    >
      <ResultDot rule={rule} />
      <span className="truncate">{rule.label}</span>
      {dot}
    </span>
  );
}
