import { Eye } from "lucide-react";

import { Table, TableBody, TableCell, TableHead, TableHeader, TableRow } from "@/components/ui/table";
import type { CheckSummary } from "@/lib/types";

/** First rows of the checked file, horizontally scrollable. */
export function PreviewTable({ summary }: { summary: CheckSummary }) {
  const { columns, preview, rows } = summary;

  return (
    <section className="rounded-xl border border-slate-200 bg-white">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 px-4 py-3">
        <div className="flex items-center gap-2">
          <Eye className="size-4 text-slate-500" aria-hidden />
          <h3 className="text-sm font-semibold text-slate-900">Preview</h3>
        </div>
        {preview.length > 0 && (
          <span className="text-xs text-slate-500">
            First {preview.length} of {rows.toLocaleString()} rows
          </span>
        )}
      </div>

      {preview.length === 0 || columns.length === 0 ? (
        <p className="px-4 py-6 text-center text-sm text-slate-500">
          No preview available - the file could not be read.
        </p>
      ) : (
        <Table>
          <TableHeader>
            <TableRow className="bg-slate-50 hover:bg-slate-50">
              <TableHead className="w-10 text-right text-xs text-slate-400">#</TableHead>
              {columns.map((col) => (
                <TableHead key={col} className="font-mono text-xs whitespace-nowrap text-slate-700">
                  {col}
                </TableHead>
              ))}
            </TableRow>
          </TableHeader>
          <TableBody>
            {preview.map((row, i) => (
              <TableRow key={i}>
                <TableCell className="text-right text-xs text-slate-400 tabular-nums">{i + 1}</TableCell>
                {columns.map((col) => {
                  const value = row[col];
                  return (
                    <TableCell key={col} className="text-xs whitespace-nowrap text-slate-700">
                      {value === null || value === undefined || value === "" ? (
                        <span className="text-slate-300">-</span>
                      ) : (
                        String(value)
                      )}
                    </TableCell>
                  );
                })}
              </TableRow>
            ))}
          </TableBody>
        </Table>
      )}
    </section>
  );
}
