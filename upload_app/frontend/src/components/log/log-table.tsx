"use client";

import { FileX, Inbox, SearchX } from "lucide-react";

import { StatusBadge } from "@/components/status-badge";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "@/components/ui/table";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import type { UploadLogEntry } from "@/lib/types";

import {
  formatDateTime,
  formatFullDateTime,
  formatNumber,
  formatRelative,
  sourceLabel,
} from "./format";

const COLUMNS = 6;

function SkeletonRows({ count = 6 }: { count?: number }) {
  return (
    <>
      {Array.from({ length: count }, (_, i) => (
        <TableRow key={i} className="hover:bg-transparent">
          <TableCell>
            <Skeleton className="h-4 w-32" />
            <Skeleton className="mt-1.5 h-3 w-14" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-5 w-20 rounded-full" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-44" />
            <Skeleton className="mt-1.5 h-3 w-56" />
          </TableCell>
          <TableCell>
            <div className="flex items-center gap-2">
              <Skeleton className="size-6 rounded-full" />
              <Skeleton className="h-4 w-14" />
            </div>
          </TableCell>
          <TableCell>
            <Skeleton className="ml-auto h-4 w-10" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-5 w-16 rounded-full" />
          </TableCell>
        </TableRow>
      ))}
    </>
  );
}

function EmptyState({ filtered, onClear }: { filtered: boolean; onClear: () => void }) {
  const Icon = filtered ? SearchX : Inbox;
  return (
    <TableRow className="hover:bg-transparent">
      <TableCell colSpan={COLUMNS} className="py-14">
        <div className="flex flex-col items-center gap-2 text-center whitespace-normal">
          <span className="flex size-12 items-center justify-center rounded-full bg-slate-100 text-slate-400">
            <Icon className="size-6" aria-hidden />
          </span>
          <p className="mt-1 font-medium text-slate-900">
            {filtered ? "No uploads match your filters" : "No uploads yet"}
          </p>
          <p className="max-w-sm text-sm text-slate-500">
            {filtered
              ? "Try another search word, status or source."
              : "Files appear here as soon as someone checks and sends them."}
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

function initials(name: string): string {
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  const letters = parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2);
  return letters.toUpperCase();
}

export function LogTable({
  entries,
  loading,
  filtered,
  now,
  onClearFilters,
}: {
  entries: UploadLogEntry[];
  loading: boolean;
  /** true when filters are active (changes the empty-state text) */
  filtered: boolean;
  /** reference time (ms) for the "2 h ago" labels */
  now: number;
  onClearFilters: () => void;
}) {
  return (
    <Table className="min-w-[760px]">
      <TableHeader>
        <TableRow className="bg-slate-50/80 hover:bg-slate-50/80">
          <TableHead className="pl-4">Time</TableHead>
          <TableHead>Source</TableHead>
          <TableHead>File</TableHead>
          <TableHead>Uploaded by</TableHead>
          <TableHead className="text-right">Rows</TableHead>
          <TableHead className="pr-4">Status</TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {loading ? (
          <SkeletonRows />
        ) : entries.length === 0 ? (
          <EmptyState filtered={filtered} onClear={onClearFilters} />
        ) : (
          entries.map((e) => (
            <TableRow key={e.id}>
              <TableCell className="pl-4 align-top">
                <Tooltip>
                  <TooltipTrigger asChild>
                    <time dateTime={e.uploaded_at} className="cursor-default">
                      <span className="block font-medium text-slate-900">
                        {formatDateTime(e.uploaded_at)}
                      </span>
                      <span className="block text-xs text-slate-500">
                        {formatRelative(e.uploaded_at, now)}
                      </span>
                    </time>
                  </TooltipTrigger>
                  <TooltipContent>{formatFullDateTime(e.uploaded_at)}</TooltipContent>
                </Tooltip>
              </TableCell>
              <TableCell className="align-top">
                <Badge variant="secondary" className="font-medium">
                  {sourceLabel(e.source)}
                </Badge>
              </TableCell>
              <TableCell className="max-w-80 align-top">
                <div className="truncate font-medium text-slate-900" title={e.original_name}>
                  {e.original_name}
                </div>
                {e.stored_name ? (
                  <div
                    className="truncate font-mono text-xs text-slate-500"
                    title={e.stored_name}
                  >
                    {e.stored_name}
                  </div>
                ) : (
                  <div className="flex items-center gap-1 text-xs text-slate-400 italic">
                    <FileX className="size-3" aria-hidden />
                    Not stored (refused)
                  </div>
                )}
              </TableCell>
              <TableCell className="align-top">
                <div className="flex items-center gap-2">
                  <Avatar className="size-6">
                    <AvatarFallback className="bg-slate-200 text-[10px] font-medium text-slate-700">
                      {initials(e.uploaded_by)}
                    </AvatarFallback>
                  </Avatar>
                  <span className="text-slate-700">{e.uploaded_by}</span>
                </div>
              </TableCell>
              <TableCell className="text-right align-top tabular-nums text-slate-700">
                {formatNumber(e.row_count)}
              </TableCell>
              <TableCell className="pr-4 align-top">
                <StatusBadge status={e.status} />
              </TableCell>
            </TableRow>
          ))
        )}
      </TableBody>
    </Table>
  );
}
