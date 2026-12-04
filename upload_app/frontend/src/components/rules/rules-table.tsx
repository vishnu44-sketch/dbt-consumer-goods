"use client";

import { Code2, ListChecks, Pencil, SearchX, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import type { BusinessRule } from "@/lib/types";

import { LastResult, LayerBadge, RuleIdChip, SeverityBadge, TYPE_LABELS } from "./rule-style";

const COLUMNS = 10;

export type RuleAction = "sql" | "edit" | "delete";

function SkeletonRows({ count = 5 }: { count?: number }) {
  return (
    <>
      {Array.from({ length: count }, (_, i) => (
        <TableRow key={i} className="hover:bg-transparent">
          <TableCell className="pl-4">
            <Skeleton className="h-5 w-11 rounded-md" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-56" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-5 w-14 rounded-full" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-32" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-20" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-20" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-5 w-14 rounded-full" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-5 w-9 rounded-full" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-20" />
          </TableCell>
          <TableCell className="pr-4">
            <div className="flex justify-end gap-1">
              <Skeleton className="size-7 rounded-md" />
            </div>
          </TableCell>
        </TableRow>
      ))}
    </>
  );
}

function EmptyState({
  filtered,
  canEdit,
  onClear,
}: {
  filtered: boolean;
  canEdit: boolean;
  onClear: () => void;
}) {
  const Icon = filtered ? SearchX : ListChecks;
  return (
    <TableRow className="hover:bg-transparent">
      <TableCell colSpan={COLUMNS} className="py-14">
        <div className="flex flex-col items-center gap-2 text-center whitespace-normal">
          <span className="flex size-12 items-center justify-center rounded-full bg-slate-100 text-slate-400">
            <Icon className="size-6" aria-hidden />
          </span>
          <p className="mt-1 font-medium text-slate-900">
            {filtered ? "No rules match your filters" : "No rules yet"}
          </p>
          <p className="max-w-sm text-sm text-slate-500">
            {filtered
              ? "Try another search word, layer or result."
              : canEdit
                ? "Use “Add rule” to create the first business rule."
                : "An administrator can add business rules here."}
          </p>
          {filtered && (
            <Button variant="outline" size="sm" className="mt-2" onClick={onClear}>
              Clear filters
            </Button>
          )}
        </div>
      </TableCell>
    </TableRow>
  );
}

function ActionButton({
  label,
  tooltip,
  onClick,
  className,
  children,
}: {
  label: string;
  tooltip: string;
  onClick: () => void;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Button
          type="button"
          variant="ghost"
          size="icon-sm"
          aria-label={label}
          onClick={onClick}
          className={cn("text-slate-500 hover:text-slate-900", className)}
        >
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{tooltip}</TooltipContent>
    </Tooltip>
  );
}

export function RulesTable({
  rules,
  loading,
  filtered,
  canEdit,
  busyNames,
  onToggle,
  onAction,
  onClearFilters,
}: {
  rules: BusinessRule[];
  loading: boolean;
  filtered: boolean;
  /** admins: enable switch, edit and delete */
  canEdit: boolean;
  /** rules whose switch is being saved right now */
  busyNames: ReadonlySet<string>;
  onToggle: (rule: BusinessRule, enabled: boolean) => void;
  onAction: (action: RuleAction, rule: BusinessRule) => void;
  onClearFilters: () => void;
}) {
  return (
    <Table className="min-w-[1080px]">
      <TableHeader>
        <TableRow className="bg-slate-50/80 hover:bg-slate-50/80">
          <TableHead className="pl-4">Rule</TableHead>
          <TableHead>Description</TableHead>
          <TableHead>Layer</TableHead>
          <TableHead>Table</TableHead>
          <TableHead>Column</TableHead>
          <TableHead>Type</TableHead>
          <TableHead>Severity</TableHead>
          <TableHead>Enabled</TableHead>
          <TableHead>Last result</TableHead>
          <TableHead className="pr-4 text-right">
            <span className="sr-only">Actions</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {loading ? (
          <SkeletonRows />
        ) : rules.length === 0 ? (
          <EmptyState filtered={filtered} canEdit={canEdit} onClear={onClearFilters} />
        ) : (
          rules.map((rule) => (
            <TableRow key={rule.name} className={cn(!rule.enabled && "bg-slate-50/60")}>
              <TableCell className="pl-4">
                <RuleIdChip id={rule.rule_id} className={cn(!rule.enabled && "opacity-60")} />
              </TableCell>
              <TableCell className="max-w-72 min-w-56 whitespace-normal">
                <div
                  className={cn(
                    "text-sm leading-snug",
                    rule.enabled ? "text-slate-800" : "text-slate-500",
                  )}
                >
                  {rule.description || <span className="text-slate-400">No description</span>}
                </div>
                {rule.created_by && rule.created_by !== "system" && (
                  <div className="mt-0.5 text-[11px] text-slate-400">added by {rule.created_by}</div>
                )}
              </TableCell>
              <TableCell>
                <LayerBadge layer={rule.layer} />
              </TableCell>
              <TableCell>
                <span className="font-mono text-xs text-slate-800">{rule.table || "-"}</span>
              </TableCell>
              <TableCell>
                {rule.column ? (
                  <span className="font-mono text-xs text-slate-700">{rule.column}</span>
                ) : (
                  <span className="text-xs italic text-slate-400">whole row</span>
                )}
              </TableCell>
              <TableCell className="text-xs text-slate-700">{TYPE_LABELS[rule.rule_type]}</TableCell>
              <TableCell>
                <SeverityBadge severity={rule.severity} />
              </TableCell>
              <TableCell>
                {canEdit ? (
                  <Switch
                    checked={rule.enabled}
                    disabled={busyNames.has(rule.name)}
                    onCheckedChange={(checked) => onToggle(rule, checked)}
                    aria-label={`${rule.rule_id} ${rule.description} enabled`}
                  />
                ) : (
                  <span className={cn("text-xs", rule.enabled ? "text-slate-700" : "text-slate-400")}>
                    {rule.enabled ? "On" : "Off"}
                  </span>
                )}
              </TableCell>
              <TableCell>
                <div className={cn(!rule.enabled && "opacity-60")}>
                  <LastResult result={rule.last_result} />
                </div>
                {!rule.enabled && <div className="mt-0.5 text-[11px] text-slate-400">switched off</div>}
              </TableCell>
              <TableCell className="pr-4">
                <div className="flex justify-end gap-0.5">
                  <ActionButton
                    label={`View the SQL of ${rule.rule_id}`}
                    tooltip="View SQL"
                    onClick={() => onAction("sql", rule)}
                  >
                    <Code2 aria-hidden />
                  </ActionButton>
                  {canEdit && rule.editable && (
                    <ActionButton
                      label={`Edit ${rule.rule_id}`}
                      tooltip="Edit"
                      onClick={() => onAction("edit", rule)}
                    >
                      <Pencil aria-hidden />
                    </ActionButton>
                  )}
                  {canEdit && rule.deletable && (
                    <ActionButton
                      label={`Delete ${rule.rule_id}`}
                      tooltip="Delete"
                      onClick={() => onAction("delete", rule)}
                      className="hover:bg-red-50 hover:text-red-700"
                    >
                      <Trash2 aria-hidden />
                    </ActionButton>
                  )}
                </div>
              </TableCell>
            </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  );
}
