"use client";

import { Code2 } from "lucide-react";

import {
  Dialog,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import type { BusinessRule } from "@/lib/types";

import { RuleIdChip } from "./rule-style";

/** The dbt test file of a rule, read-only. */
export function ViewSqlDialog({
  rule,
  open,
  onOpenChange,
}: {
  rule: BusinessRule | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="flex max-h-[90vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-3xl">
        {rule && (
          <>
            <DialogHeader className="gap-1 border-b border-slate-200 px-5 py-4 pr-12">
              <div className="flex items-center gap-2">
                <span className="flex size-8 shrink-0 items-center justify-center rounded-lg bg-violet-50 text-violet-700">
                  <Code2 className="size-4" aria-hidden />
                </span>
                <DialogTitle className="flex min-w-0 items-center gap-2 text-lg font-semibold text-slate-900">
                  <RuleIdChip id={rule.rule_id} />
                  <span className="truncate">{rule.description || rule.name}</span>
                </DialogTitle>
              </div>
              <DialogDescription className="font-mono text-xs break-all text-slate-500">
                dbt_project\tests\business_rules\{rule.name}.sql
              </DialogDescription>
            </DialogHeader>
            <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
              <pre className="overflow-x-auto rounded-xl border border-slate-200 bg-slate-950 p-4 font-mono text-xs leading-relaxed text-slate-100">
                {rule.file || rule.sql}
              </pre>
              <p className="mt-3 text-xs text-slate-500">
                The query returns the bad rows. 0 rows = PASS.
                {!rule.enabled && " This rule is switched off (enabled=false), so dbt skips it."}
              </p>
            </div>
          </>
        )}
      </DialogContent>
    </Dialog>
  );
}
