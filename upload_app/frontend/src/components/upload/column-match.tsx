import { Check, Columns3, Plus, X } from "lucide-react";

import { cn } from "@/lib/utils";
import type { ColumnMatch } from "@/lib/types";

const CHIP = "inline-flex items-center gap-1 rounded-md border px-2 py-1 font-mono text-xs";

/** Match / unmatch view: every expected column as a chip, plus the extra columns. */
export function ColumnMatchView({ columns }: { columns: ColumnMatch | null | undefined }) {
  if (!columns) return null;
  const { expected, matched, missing, extra } = columns;
  const matchedSet = new Set(matched);
  const missingSet = new Set(missing);
  const allMatch = missing.length === 0 && matched.length === expected.length;

  return (
    <section className="rounded-xl border border-slate-200 bg-white p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Columns3 className="size-4 text-slate-500" aria-hidden />
          <h3 className="text-sm font-semibold text-slate-900">Columns</h3>
        </div>
        <span
          className={cn(
            "rounded-full px-2 py-0.5 text-xs font-semibold tabular-nums",
            allMatch ? "bg-emerald-100 text-emerald-800" : "bg-red-100 text-red-800",
          )}
        >
          {matched.length} of {expected.length} columns match
        </span>
      </div>

      <ul className="mt-3 flex flex-wrap gap-1.5" aria-label="Expected columns">
        {expected.map((name) => {
          const ok = matchedSet.has(name) && !missingSet.has(name);
          return (
            <li
              key={name}
              className={cn(
                CHIP,
                ok
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800"
                  : "border-red-200 bg-red-50 text-red-800",
              )}
            >
              {ok ? (
                <Check className="size-3.5 text-emerald-600" aria-hidden />
              ) : (
                <X className="size-3.5 text-red-600" aria-hidden />
              )}
              {name}
              <span className="sr-only">{ok ? "(found)" : "(missing)"}</span>
            </li>
          );
        })}
      </ul>

      {extra.length > 0 && (
        <div className="mt-3 border-t border-slate-100 pt-3">
          <p className="mb-1.5 text-xs text-slate-500">
            Columns in your file that are not expected (the pipeline ignores them):
          </p>
          <ul className="flex flex-wrap gap-1.5" aria-label="Extra columns">
            {extra.map((name) => (
              <li key={name} className={cn(CHIP, "border-amber-200 bg-amber-50 text-amber-800")}>
                <Plus className="size-3.5 text-amber-600" aria-hidden />
                {name}
                <span className="font-sans text-[11px] text-amber-700">extra (ignored)</span>
              </li>
            ))}
          </ul>
        </div>
      )}

      <div className="mt-3 flex flex-wrap gap-x-4 gap-y-1 text-[11px] text-slate-500">
        <span className="inline-flex items-center gap-1">
          <Check className="size-3 text-emerald-600" aria-hidden /> found in your file
        </span>
        <span className="inline-flex items-center gap-1">
          <X className="size-3 text-red-600" aria-hidden /> missing
        </span>
        {extra.length > 0 && (
          <span className="inline-flex items-center gap-1">
            <Plus className="size-3 text-amber-600" aria-hidden /> extra
          </span>
        )}
      </div>
    </section>
  );
}
