"use client";

import { Search, X } from "lucide-react";

import { roleDotClass } from "@/components/role-badge";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { ROLE_INFO, ROLES } from "@/lib/roles";
import { cn } from "@/lib/utils";
import type { Role } from "@/lib/types";

export type RoleFilter = "ALL" | Role;

interface UsersFiltersProps {
  search: string;
  onSearchChange: (value: string) => void;
  role: RoleFilter;
  onRoleChange: (value: RoleFilter) => void;
  onClear: () => void;
  disabled?: boolean;
}

const OPTIONS: { value: RoleFilter; label: string }[] = [
  { value: "ALL", label: "All" },
  ...ROLES.map((r) => ({ value: r, label: ROLE_INFO[r].label })),
];

/** Search box + role filter, same style as the upload log filters. */
export function UsersFilters({
  search,
  onSearchChange,
  role,
  onRoleChange,
  onClear,
  disabled,
}: UsersFiltersProps) {
  const active = search.trim() !== "" || role !== "ALL";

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
          placeholder="Search username or name"
          aria-label="Search username or name"
          className="bg-white pl-8"
          disabled={disabled}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div
          role="group"
          aria-label="Filter by role"
          className="inline-flex items-center gap-1 rounded-lg border bg-white p-0.5"
        >
          {OPTIONS.map(({ value, label }) => {
            const selected = role === value;
            return (
              <Button
                key={value}
                type="button"
                size="sm"
                variant={selected ? "default" : "ghost"}
                aria-pressed={selected}
                onClick={() => onRoleChange(value)}
                disabled={disabled}
                className={cn(!selected && "text-slate-600")}
              >
                {value !== "ALL" && (
                  <span className={cn("size-1.5 rounded-full", roleDotClass(value))} aria-hidden />
                )}
                {label}
              </Button>
            );
          })}
        </div>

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
