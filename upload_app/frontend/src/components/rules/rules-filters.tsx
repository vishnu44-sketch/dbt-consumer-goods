"use client";

import { Search, X } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { cn } from "@/lib/utils";
import type { RuleLayer } from "@/lib/types";

export type LayerFilter = "ALL" | RuleLayer;
export type ResultFilter = "ALL" | "pass" | "bad" | "not_run";

const LAYER_OPTIONS: { value: LayerFilter; label: string; dot?: string }[] = [
  { value: "ALL", label: "All layers" },
  { value: "bronze", label: "Bronze", dot: "bg-amber-700" },
  { value: "silver", label: "Silver", dot: "bg-slate-400" },
  { value: "gold", label: "Gold", dot: "bg-yellow-400" },
];

const RESULT_OPTIONS: { value: ResultFilter; label: string; dot?: string }[] = [
  { value: "ALL", label: "All results" },
  { value: "pass", label: "Pass", dot: "bg-emerald-500" },
  { value: "bad", label: "Bad rows", dot: "bg-red-500" },
  { value: "not_run", label: "Not run", dot: "bg-slate-300" },
];

function ButtonGroup<T extends string>({
  label,
  options,
  value,
  onChange,
  disabled,
}: {
  label: string;
  options: { value: T; label: string; dot?: string }[];
  value: T;
  onChange: (value: T) => void;
  disabled?: boolean;
}) {
  return (
    <div
      role="group"
      aria-label={label}
      className="inline-flex flex-wrap items-center gap-1 rounded-lg border bg-white p-0.5"
    >
      {options.map((option) => {
        const selected = value === option.value;
        return (
          <Button
            key={option.value}
            type="button"
            size="sm"
            variant={selected ? "default" : "ghost"}
            aria-pressed={selected}
            onClick={() => onChange(option.value)}
            disabled={disabled}
            className={cn(!selected && "text-slate-600")}
          >
            {option.dot && <span className={cn("size-1.5 rounded-full", option.dot)} aria-hidden />}
            {option.label}
          </Button>
        );
      })}
    </div>
  );
}

/** Search box + layer and last-result filters, same style as the users page. */
export function RulesFilters({
  search,
  onSearchChange,
  layer,
  onLayerChange,
  result,
  onResultChange,
  onClear,
  disabled,
}: {
  search: string;
  onSearchChange: (value: string) => void;
  layer: LayerFilter;
  onLayerChange: (value: LayerFilter) => void;
  result: ResultFilter;
  onResultChange: (value: ResultFilter) => void;
  onClear: () => void;
  disabled?: boolean;
}) {
  const active = search.trim() !== "" || layer !== "ALL" || result !== "ALL";

  return (
    <div className="flex flex-col gap-3 xl:flex-row xl:items-center">
      <div className="relative w-full xl:max-w-xs">
        <Search
          className="pointer-events-none absolute top-1/2 left-2.5 size-4 -translate-y-1/2 text-slate-400"
          aria-hidden
        />
        <Input
          type="search"
          value={search}
          onChange={(e) => onSearchChange(e.target.value)}
          placeholder="Search rule, table or column"
          aria-label="Search rule, table or column"
          className="bg-white pl-8"
          disabled={disabled}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <ButtonGroup
          label="Filter by layer"
          options={LAYER_OPTIONS}
          value={layer}
          onChange={onLayerChange}
          disabled={disabled}
        />
        <ButtonGroup
          label="Filter by last result"
          options={RESULT_OPTIONS}
          value={result}
          onChange={onResultChange}
          disabled={disabled}
        />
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
