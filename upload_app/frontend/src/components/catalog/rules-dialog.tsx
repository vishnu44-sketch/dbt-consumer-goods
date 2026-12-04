"use client";

import { useMemo, useState } from "react";
import { ListChecks, SearchX } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { cn } from "@/lib/utils";
import type { CatalogRule, CatalogTableDetail } from "@/lib/types";

import { CatalogSearch } from "./catalog-header";
import { testName } from "./rule-chip";
import { ResultBadge, resultRank, resultText } from "./rule-result";

const SEARCH_FROM = 10; // show a search box when a table has more rules than this

interface RuleRow {
  rule: CatalogRule;
  column: string | null; // null = whole table
  order: number; // column position; table rules come last
}

function isWarn(rule: CatalogRule): boolean {
  return rule.severity.toLowerCase().startsWith("warn");
}

/** "R001 Quantity must be > 0" -> "Quantity must be > 0" (the rule id has its own chip). */
function ruleText(rule: CatalogRule): string {
  if (rule.rule_id && rule.label.startsWith(rule.rule_id)) {
    return rule.label.slice(rule.rule_id.length).replace(/^[\s:-]+/, "") || rule.label;
  }
  return rule.label;
}

function formatRunAt(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return iso;
  return new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeStyle: "short" }).format(date);
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** "5 rules: 3 passed, 2 with warnings". */
function summaryText(rows: RuleRow[]): string {
  const count = (pred: (r: RuleRow) => boolean) => rows.filter(pred).length;
  const status = (s: string) => (r: RuleRow) => r.rule.result.status === s;
  const parts: string[] = [];
  const passed = count(status("pass"));
  const warned = count(status("warn"));
  const failed = count(status("fail"));
  const errors = count(status("error"));
  const skipped = count(status("skipped"));
  const notRun = count(status("not_run"));
  if (passed) parts.push(`${passed} passed`);
  if (warned) parts.push(`${warned} with ${warned === 1 ? "a warning" : "warnings"}`);
  if (failed) parts.push(`${failed} failed`);
  if (errors) parts.push(`${errors} could not run (error)`);
  if (skipped) parts.push(`${skipped} skipped`);
  if (notRun) parts.push(notRun === rows.length ? "not run yet" : `${notRun} not run`);
  return `${plural(rows.length, "rule")}${parts.length ? `: ${parts.join(", ")}` : ""}`;
}

/** All rules of one table with their last `dbt test` result. */
export function RulesDialog({
  detail,
  open,
  onOpenChange,
}: {
  detail: CatalogTableDetail;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [search, setSearch] = useState("");

  const rows = useMemo<RuleRow[]>(() => {
    const all: RuleRow[] = [
      ...detail.columns.flatMap((c, i) =>
        c.rules.map((rule) => ({ rule, column: rule.column ?? c.name, order: i })),
      ),
      ...detail.table_rules.map((rule) => ({ rule, column: null, order: detail.columns.length })),
    ];
    // stable sort: failing / warning first, then column order
    return all
      .map((row, i) => ({ row, i }))
      .sort(
        (a, b) =>
          resultRank(a.row.rule.result.status) - resultRank(b.row.rule.result.status) ||
          a.row.order - b.row.order ||
          a.i - b.i,
      )
      .map(({ row }) => row);
  }, [detail]);

  const shown = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q) return rows;
    return rows.filter(({ rule, column }) =>
      [column ?? "whole table", rule.rule_id ?? "", rule.label, rule.test, resultText(rule.result)]
        .join(" ")
        .toLowerCase()
        .includes(q),
    );
  }, [rows, search]);

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!next) setSearch("");
        onOpenChange(next);
      }}
    >
      <DialogContent className="flex max-h-[90vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-4xl">
        <DialogHeader className="gap-1 border-b border-slate-200 px-5 py-4 pr-12">
          <div className="flex items-center gap-2">
            <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-violet-50 text-violet-700">
              <ListChecks className="size-4" aria-hidden />
            </span>
            <DialogTitle className="text-lg font-semibold break-all text-slate-900">
              Rules on <span className="font-mono">{detail.name}</span>
            </DialogTitle>
          </div>
          <DialogDescription className="text-sm text-slate-500">
            {detail.tests_run_at
              ? `Last test run: ${formatRunAt(detail.tests_run_at)}`
              : "Tests have not been run yet - run .\\run_demo.ps1"}
          </DialogDescription>
        </DialogHeader>

        <div className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-4">
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <p className="text-sm font-medium text-slate-700">{summaryText(rows)}</p>
            {rows.length > SEARCH_FROM && (
              <CatalogSearch
                value={search}
                onChange={setSearch}
                placeholder="Search rules"
                label={`Search the rules of ${detail.name}`}
              />
            )}
          </div>

          {rows.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-white p-6 text-center text-sm text-slate-500">
              This table has no rules.
            </div>
          ) : shown.length === 0 ? (
            <div className="flex flex-col items-center gap-2 rounded-xl border border-slate-200 p-6 text-center">
              <SearchX className="size-6 text-slate-400" aria-hidden />
              <p className="text-sm text-slate-600">
                No rule matches{" "}
                <span className="font-medium text-slate-900">&ldquo;{search.trim()}&rdquo;</span>
              </p>
            </div>
          ) : (
            <div className="overflow-hidden rounded-xl border border-slate-200">
              <Table className="min-w-[46rem]">
                <TableHeader className="bg-slate-50/80">
                  <TableRow className="hover:bg-transparent">
                    <TableHead className="w-10 pl-3 text-right text-xs text-slate-500">#</TableHead>
                    <TableHead className="text-xs text-slate-500">Column</TableHead>
                    <TableHead className="text-xs text-slate-500">Rule</TableHead>
                    <TableHead className="text-xs text-slate-500">Type</TableHead>
                    <TableHead className="pr-3 text-xs text-slate-500">Last result</TableHead>
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {shown.map(({ rule, column }, i) => {
                    const warn = isWarn(rule);
                    return (
                      <TableRow key={`${rule.test}-${column ?? ""}-${i}`} className="align-top">
                        <TableCell className="pl-3 text-right text-xs tabular-nums text-slate-400">
                          {i + 1}
                        </TableCell>
                        <TableCell className="text-xs">
                          {column ? (
                            <span className="font-mono font-semibold text-slate-900">{column}</span>
                          ) : (
                            <span className="italic text-slate-500">whole table</span>
                          )}
                        </TableCell>
                        <TableCell className="min-w-64 whitespace-normal">
                          <div className="flex items-start gap-2">
                            {rule.rule_id && (
                              <span className="inline-flex h-5 shrink-0 items-center rounded-md border border-violet-200 bg-violet-50 px-1.5 font-mono text-[11px] font-semibold text-violet-700">
                                {rule.rule_id}
                              </span>
                            )}
                            <div className="min-w-0">
                              <div className="text-sm leading-snug text-slate-800">{ruleText(rule)}</div>
                              <div className="font-mono text-[11px] break-all text-slate-400">
                                {testName(rule.test)}
                              </div>
                            </div>
                          </div>
                        </TableCell>
                        <TableCell>
                          <Badge
                            variant="outline"
                            title={warn ? "Only reported - bad rows do not stop the run" : "Must pass"}
                            className={cn(
                              warn
                                ? "border-amber-200 bg-amber-50 text-amber-800"
                                : "border-slate-200 bg-slate-50 text-slate-700",
                            )}
                          >
                            {warn ? "Warning" : "Error"}
                          </Badge>
                          <div className="mt-0.5 text-[11px] text-slate-400">
                            {warn ? "only reported" : "must pass"}
                          </div>
                        </TableCell>
                        <TableCell className="pr-3">
                          <ResultBadge result={rule.result} />
                        </TableCell>
                      </TableRow>
                    );
                  })}
                </TableBody>
              </Table>
            </div>
          )}
          <p className="sr-only" role="status" aria-live="polite">
            {search.trim() ? `${shown.length} of ${rows.length} rules shown` : ""}
          </p>
        </div>
      </DialogContent>
    </Dialog>
  );
}
