"use client";

import { ChevronDown, Database, Search, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import {
  DropdownMenu,
  DropdownMenuContent,
  DropdownMenuLabel,
  DropdownMenuRadioGroup,
  DropdownMenuRadioItem,
  DropdownMenuSeparator,
  DropdownMenuTrigger,
} from "@/components/ui/dropdown-menu";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { CheckStatus } from "@/lib/types";

import { sourceLabel } from "./format";

export type StatusFilter = "ALL" | CheckStatus;

const STATUS_OPTIONS: { value: StatusFilter; label: string; dot?: string }[] = [
  { value: "ALL", label: "All" },
  { value: "OK", label: "OK", dot: "bg-emerald-500" },
  { value: "WARNING", label: "Warning", dot: "bg-amber-500" },
  { value: "REFUSED", label: "Refused", dot: "bg-red-500" },
];

const ALL_SOURCES = "__all__";

export interface LogFiltersProps {
  search: string;
  onSearchChange: (value: string) => void;
  status: StatusFilter;
  onStatusChange: (value: StatusFilter) => void;
  source: string | null;
  onSourceChange: (value: string | null) => void;
  sources: string[];
  onClear: () => void;
  disabled?: boolean;
}

export function LogFilters({
  search,
  onSearchChange,
  status,
  onStatusChange,
  source,
  onSourceChange,
  sources,
  onClear,
  disabled,
}: LogFiltersProps) {
  const active = search.trim() !== "" || status !== "ALL" || source !== null;

  return (
    <div className="flex flex-col gap-3 lg:flex-row lg:items-center">
      <div className="relative w-full lg:max-w-xs">
        <Search
          className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-slate-400"
          aria-hidden
        />
        <Input
          type="search"
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          placeholder="Search file name or uploader"
          aria-label="Search file name or uploader"
          className="bg-white pl-8"
          disabled={disabled}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div
          role="group"
          aria-label="Filter by status"
          className="inline-flex items-center gap-1 rounded-lg border bg-white p-0.5"
        >
          {STATUS_OPTIONS.map(({ value, label, dot }) => {
            const selected = status === value;
            return (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={selected ? "default" : "ghost"}
                aria-pressed={selected}
                onClick={() => onStatusChange(value)}
                disabled={disabled}
                className={cn(!selected && "text-slate-600")}
              >
                {dot && <span className={cn("size-1.5 rounded-full", dot)} aria-hidden />}
                {label}
              </Button>
            );
          })}
        </div>

        <DropdownMenu>
          <DropdownMenuTrigger asChild>
            <Button
              type="button"
              variant="outline"
              className="bg-white"
              disabled={disabled}
              aria-label="Filter by source"
            >
              <Database className="text-slate-500" aria-hidden />
              {source ? sourceLabel(source) : "All sources"}
              <ChevronDown className="text-slate-400" aria-hidden />
            </Button>
          </DropdownMenuTrigger>
          <DropdownMenuContent align="start" className="w-48">
            <DropdownMenuLabel>Source</DropdownMenuLabel>
            <DropdownMenuSeparator />
            <DropdownMenuRadioGroup
              value={source ?? ALL_SOURCES}
              onValueChange={(v) => onSourceChange(v === ALL_SOURCES ? null : v)}
            >
              <DropdownMenuRadioItem value={ALL_SOURCES}>All sources</DropdownMenuRadioItem>
              {sources.map((s) => (
                <DropdownMenuRadioItem key={s} value={s}>
                  {sourceLabel(s)}
                </DropdownMenuRadioItem>
              ))}
            </DropdownMenuRadioGroup>
          </DropdownMenuContent>
        </DropdownMenu>

        {active && (
          <Button
            type="button"
            variant="ghost"
            onClick={onClear}
            className="text-slate-500"
            disabled={disabled}
          >
            <X aria-hidden />
            Clear filters
          </Button>
        )}
      </div>
    </div>
  );
}
