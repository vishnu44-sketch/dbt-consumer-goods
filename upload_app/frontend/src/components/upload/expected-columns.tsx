"use client";

import { ChevronDown, TableProperties } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
import { cn } from "@/lib/utils";
import type { ColumnType, Source } from "@/lib/types";

const TYPE_STYLES: Record<ColumnType, string> = {
  text: "border-slate-200 bg-slate-50 text-slate-700",
  number: "border-blue-200 bg-blue-50 text-blue-700",
  date: "border-violet-200 bg-violet-50 text-violet-700",
  code: "border-teal-200 bg-teal-50 text-teal-700",
};

/** Collapsible "Expected columns" list shown inside a source card. */
export function ExpectedColumns({ source }: { source: Source }) {
  const required = source.columns.filter((c) => c.required).length;

  return (
    <Collapsible className="rounded-lg border border-slate-200 bg-slate-50/60">
      <CollapsibleTrigger className="group/cols flex w-full items-center gap-2 rounded-lg px-3 py-2 text-left text-xs font-medium text-slate-600 outline-none hover:text-slate-900 focus-visible:ring-3 focus-visible:ring-slate-900/15">
        <TableProperties className="size-3.5 shrink-0" aria-hidden />
        <span className="flex-1">
          Expected columns <span className="text-slate-400">({source.columns.length})</span>
        </span>
        <ChevronDown
          className="size-3.5 shrink-0 transition-transform group-data-[state=open]/cols:rotate-180"
          aria-hidden
        />
      </CollapsibleTrigger>
      <CollapsibleContent>
        <div className="space-y-2 border-t border-slate-200 px-3 pt-2 pb-3">
          <p className="text-[11px] leading-snug text-slate-500">
            The first row of the file must have these column names. {required} of{" "}
            {source.columns.length} must always be filled in.
          </p>
          <ul className="space-y-1.5">
            {source.columns.map((col) => (
              <li key={col.name} className="rounded-md border border-slate-200 bg-white px-2 py-1.5">
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-xs font-medium text-slate-900">{col.name}</span>
                  <Badge
                    variant="outline"
                    className={cn("h-4 px-1.5 text-[10px] capitalize", TYPE_STYLES[col.type])}
                  >
                    {col.type}
                  </Badge>
                  <span
                    className={cn(
                      "ml-auto text-[10px] font-medium uppercase tracking-wide",
                      col.required ? "text-slate-700" : "text-slate-400",
                    )}
                  >
                    {col.required ? "Required" : "Optional"}
                  </span>
                </div>
                {col.description && (
                  <p className="mt-1 text-[11px] leading-snug text-slate-500">{col.description}</p>
                )}
                {col.pattern && (
                  <code
                    className="mt-1 block truncate font-mono text-[10px] text-slate-500"
                    title={`Values must match ${col.pattern}`}
                  >
                    {col.pattern}
                  </code>
                )}
              </li>
            ))}
          </ul>
        </div>
      </CollapsibleContent>
    </Collapsible>
  );
}
