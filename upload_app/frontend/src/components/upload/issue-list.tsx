"use client";

import { useState } from "react";
import { CircleX, TriangleAlert } from "lucide-react";

import { Button } from "@/components/ui/button";
import { cn } from "@/lib/utils";
import type { Issue } from "@/lib/types";

import { humanize } from "./format";

/** Friendly names for the backend's check identifiers. Unknown ones are humanized. */
const CHECK_LABELS: Record<string, string> = {
  file_type: "File type",
  file_open: "File cannot be opened",
  file_size: "File size",
  header: "Column names",
  column_order: "Column order",
  date_format: "Dates",
  number_format: "Numbers",
  text_length: "Text too long",
  empty_file: "Empty file",
};

const PREVIEW_PER_GROUP = 5;

type Tone = "error" | "warning";

const TONES: Record<
  Tone,
  { box: string; head: string; count: string; chip: string; Icon: typeof CircleX }
> = {
  error: {
    box: "border-red-200 bg-red-50/40",
    head: "text-red-800",
    count: "bg-red-100 text-red-700",
    chip: "border-red-200 bg-white text-red-700",
    Icon: CircleX,
  },
  warning: {
    box: "border-amber-200 bg-amber-50/40",
    head: "text-amber-800",
    count: "bg-amber-100 text-amber-800",
    chip: "border-amber-200 bg-white text-amber-800",
    Icon: TriangleAlert,
  },
};

function groupByCheck(issues: Issue[]): Array<[string, Issue[]]> {
  const groups = new Map<string, Issue[]>();
  for (const issue of issues) {
    const list = groups.get(issue.check);
    if (list) list.push(issue);
    else groups.set(issue.check, [issue]);
  }
  return [...groups.entries()];
}

function IssueGroup({ check, issues, tone }: { check: string; issues: Issue[]; tone: Tone }) {
  const [expanded, setExpanded] = useState(false);
  const t = TONES[tone];
  const shown = expanded ? issues : issues.slice(0, PREVIEW_PER_GROUP);
  const hidden = issues.length - shown.length;

  return (
    <div className="space-y-2">
      <div className="flex items-center gap-2">
        <h4 className={cn("text-sm font-semibold", t.head)}>{CHECK_LABELS[check] ?? humanize(check)}</h4>
        <span className={cn("rounded-full px-1.5 py-px text-[11px] font-semibold", t.count)}>
          {issues.length}
        </span>
      </div>
      <ul className="space-y-1.5">
        {shown.map((issue, i) => (
          <li
            key={`${issue.row ?? "f"}-${issue.column ?? ""}-${i}`}
            className="flex flex-col gap-1.5 rounded-md border border-slate-200 bg-white px-3 py-2 sm:flex-row sm:items-start sm:gap-3"
          >
            <div className="flex shrink-0 flex-wrap items-center gap-1.5 sm:w-48">
              <span
                className={cn(
                  "rounded border px-1.5 py-px text-[11px] font-semibold whitespace-nowrap",
                  t.chip,
                )}
              >
                {issue.row != null ? `Row ${issue.row}` : "Whole file"}
              </span>
              {issue.column && (
                <span className="truncate rounded bg-slate-100 px-1.5 py-px font-mono text-[11px] text-slate-700">
                  {issue.column}
                </span>
              )}
            </div>
            <p className="text-sm text-slate-700">{issue.message}</p>
          </li>
        ))}
      </ul>
      {issues.length > PREVIEW_PER_GROUP && (
        <Button variant="ghost" size="sm" onClick={() => setExpanded((v) => !v)}>
          {expanded ? "Show fewer" : `Show ${hidden} more`}
        </Button>
      )}
    </div>
  );
}

/** Errors or warnings, grouped by check name. Renders nothing when the list is empty. */
export function IssueList({ issues, tone }: { issues: Issue[]; tone: Tone }) {
  if (issues.length === 0) return null;
  const t = TONES[tone];
  const groups = groupByCheck(issues);
  const title =
    tone === "error"
      ? `${issues.length} ${issues.length === 1 ? "error" : "errors"} - must be fixed`
      : `${issues.length} ${issues.length === 1 ? "warning" : "warnings"} - please read`;

  return (
    <section className={cn("space-y-4 rounded-xl border p-4", t.box)}>
      <div className={cn("flex items-center gap-2 font-semibold", t.head)}>
        <t.Icon className="size-4" aria-hidden />
        <h3 className="text-sm">{title}</h3>
      </div>
      {groups.map(([check, list]) => (
        <IssueGroup key={check} check={check} issues={list} tone={tone} />
      ))}
    </section>
  );
}
