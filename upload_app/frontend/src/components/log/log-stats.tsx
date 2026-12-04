import { CircleCheck, CircleX, Files, TriangleAlert } from "lucide-react";

import { Card } from "@/components/ui/card";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import type { CheckStatus, UploadLogEntry } from "@/lib/types";

import { formatNumber } from "./format";

const STATS = [
  {
    key: "total",
    label: "Total uploads",
    Icon: Files,
    tone: "bg-slate-100 text-slate-700",
  },
  { key: "OK", label: "OK", Icon: CircleCheck, tone: "bg-emerald-50 text-emerald-600" },
  { key: "WARNING", label: "Warnings", Icon: TriangleAlert, tone: "bg-amber-50 text-amber-600" },
  { key: "REFUSED", label: "Refused", Icon: CircleX, tone: "bg-red-50 text-red-600" },
] as const;

export function LogStats({
  entries,
  loading,
}: {
  entries: UploadLogEntry[];
  loading: boolean;
}) {
  const counts: Record<"total" | CheckStatus, number> = {
    total: entries.length,
    OK: 0,
    WARNING: 0,
    REFUSED: 0,
  };
  for (const e of entries) counts[e.status] += 1;

  return (
    <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
      {STATS.map(({ key, label, Icon, tone }) => (
        <Card key={key} className="flex-row items-center gap-3 px-4">
          <span
            className={cn("flex size-10 shrink-0 items-center justify-center rounded-lg", tone)}
          >
            <Icon className="size-5" aria-hidden />
          </span>
          <div className="min-w-0">
            <div className="truncate text-xs font-medium text-slate-500 sm:text-sm">{label}</div>
            {loading ? (
              <Skeleton className="mt-1 h-7 w-10" />
            ) : (
              <div className="text-2xl font-semibold tabular-nums tracking-tight text-slate-900">
                {formatNumber(counts[key])}
              </div>
            )}
          </div>
        </Card>
      ))}
    </div>
  );
}
