"use client";

import { KeyRound, Pencil, SearchX, UserCheck, UserX, Users } from "lucide-react";

import { formatDateTime, formatFullDateTime } from "@/components/log/format";
import { RoleBadge } from "@/components/role-badge";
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
import { cn } from "@/lib/utils";
import type { AdminUser } from "@/lib/types";

const COLUMNS = 7;

const dateFormat = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "short",
  year: "numeric",
});

function formatDate(iso: string): string {
  const d = new Date(iso);
  return Number.isNaN(d.getTime()) ? iso : dateFormat.format(d);
}

export type UserAction = "edit" | "reset" | "toggle";

function SkeletonRows({ count = 4 }: { count?: number }) {
  return (
    <>
      {Array.from({ length: count }, (_, i) => (
        <TableRow key={i} className="hover:bg-transparent">
          <TableCell className="pl-4">
            <Skeleton className="h-4 w-24" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-32" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-5 w-16 rounded-full" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-5 w-16 rounded-full" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-32" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-24" />
            <Skeleton className="mt-1.5 h-3 w-16" />
          </TableCell>
          <TableCell className="pr-4">
            <div className="flex justify-end gap-1">
              <Skeleton className="size-7 rounded-md" />
              <Skeleton className="size-7 rounded-md" />
              <Skeleton className="size-7 rounded-md" />
            </div>
          </TableCell>
        </TableRow>
      ))}
    </>
  );
}

function EmptyState({ filtered, onClear }: { filtered: boolean; onClear: () => void }) {
  const Icon = filtered ? SearchX : Users;
  return (
    <TableRow className="hover:bg-transparent">
      <TableCell colSpan={COLUMNS} className="py-14">
        <div className="flex flex-col items-center gap-2 text-center whitespace-normal">
          <span className="flex size-12 items-center justify-center rounded-full bg-slate-100 text-slate-400">
            <Icon className="size-6" aria-hidden />
          </span>
          <p className="mt-1 font-medium text-slate-900">
            {filtered ? "No users match your filters" : "No users yet"}
          </p>
          <p className="max-w-sm text-sm text-slate-500">
            {filtered
              ? "Try another search word or role."
              : "Use “Add user” to create the first account."}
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

function StatusPill({ active }: { active: boolean }) {
  return (
    <Badge
      variant="outline"
      className={cn(
        "gap-1.5",
        active
          ? "border-emerald-200 bg-emerald-50 text-emerald-700"
          : "border-slate-200 bg-slate-100 text-slate-500",
      )}
    >
      <span
        className={cn("size-1.5 rounded-full", active ? "bg-emerald-500" : "bg-slate-400")}
        aria-hidden
      />
      {active ? "Active" : "Disabled"}
    </Badge>
  );
}

/**
 * Icon button with a tooltip. A disabled one uses aria-disabled (not `disabled`) so it stays
 * focusable and hoverable, and its tooltip can explain why.
 */
function ActionButton({
  label,
  tooltip,
  disabled,
  onClick,
  className,
  children,
}: {
  label: string;
  tooltip?: string;
  disabled?: boolean;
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
          aria-disabled={disabled || undefined}
          onClick={disabled ? undefined : onClick}
          className={cn(
            "text-slate-500 hover:text-slate-900",
            disabled ? "cursor-not-allowed opacity-40 hover:bg-transparent hover:text-slate-500" : className,
          )}
        >
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{tooltip ?? label}</TooltipContent>
    </Tooltip>
  );
}

export function UsersTable({
  users,
  loading,
  filtered,
  currentUsername,
  onAction,
  onClearFilters,
}: {
  users: AdminUser[];
  loading: boolean;
  filtered: boolean;
  /** the signed-in admin: cannot disable themselves */
  currentUsername: string | undefined;
  onAction: (action: UserAction, user: AdminUser) => void;
  onClearFilters: () => void;
}) {
  return (
    <Table className="min-w-[860px]">
      <TableHeader>
        <TableRow className="bg-slate-50/80 hover:bg-slate-50/80">
          <TableHead className="pl-4">Username</TableHead>
          <TableHead>Name</TableHead>
          <TableHead>Role</TableHead>
          <TableHead>Status</TableHead>
          <TableHead>Last login</TableHead>
          <TableHead>Created</TableHead>
          <TableHead className="pr-4 text-right">
            <span className="sr-only">Actions</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {loading ? (
          <SkeletonRows />
        ) : users.length === 0 ? (
          <EmptyState filtered={filtered} onClear={onClearFilters} />
        ) : (
          users.map((u) => {
            const isSelf = u.username === currentUsername;
            const name = u.full_name || u.username;
            return (
              <TableRow key={u.username} className={cn(!u.is_active && "bg-slate-50/60")}>
                <TableCell className="pl-4">
                  <span
                    className={cn(
                      "font-mono text-[13px]",
                      u.is_active ? "text-slate-900" : "text-slate-500",
                    )}
                  >
                    {u.username}
                  </span>
                  {isSelf && (
                    <Badge variant="secondary" className="ml-2 h-4 px-1.5 text-[10px]">
                      You
                    </Badge>
                  )}
                </TableCell>
                <TableCell className="max-w-56">
                  <div
                    className={cn("truncate", u.is_active ? "text-slate-700" : "text-slate-500")}
                    title={u.full_name}
                  >
                    {u.full_name || <span className="text-slate-400">-</span>}
                  </div>
                </TableCell>
                <TableCell>
                  <RoleBadge role={u.role} />
                </TableCell>
                <TableCell>
                  <StatusPill active={u.is_active} />
                </TableCell>
                <TableCell>
                  {u.last_login ? (
                    <Tooltip>
                      <TooltipTrigger asChild>
                        <time dateTime={u.last_login} className="cursor-default text-slate-700">
                          {formatDateTime(u.last_login)}
                        </time>
                      </TooltipTrigger>
                      <TooltipContent>{formatFullDateTime(u.last_login)}</TooltipContent>
                    </Tooltip>
                  ) : (
                    <span className="text-slate-400">Never</span>
                  )}
                </TableCell>
                <TableCell>
                  <time dateTime={u.created_at} className="block text-slate-700">
                    {formatDate(u.created_at)}
                  </time>
                  {u.created_by && (
                    <span className="block text-xs text-slate-500">by {u.created_by}</span>
                  )}
                </TableCell>
                <TableCell className="pr-4">
                  <div className="flex justify-end gap-0.5">
                    <ActionButton label={`Edit ${name}`} tooltip="Edit" onClick={() => onAction("edit", u)}>
                      <Pencil aria-hidden />
                    </ActionButton>
                    <ActionButton
                      label={`Reset password for ${name}`}
                      tooltip="Reset password"
                      onClick={() => onAction("reset", u)}
                    >
                      <KeyRound aria-hidden />
                    </ActionButton>
                    {u.is_active ? (
                      <ActionButton
                        label={`Disable ${name}`}
                        tooltip={isSelf ? "You cannot disable your own account" : "Disable"}
                        disabled={isSelf}
                        onClick={() => onAction("toggle", u)}
                        className="hover:bg-red-50 hover:text-red-700"
                      >
                        <UserX aria-hidden />
                      </ActionButton>
                    ) : (
                      <ActionButton
                        label={`Enable ${name}`}
                        tooltip="Enable"
                        onClick={() => onAction("toggle", u)}
                        className="hover:bg-emerald-50 hover:text-emerald-700"
                      >
                        <UserCheck aria-hidden />
                      </ActionButton>
                    )}
                  </div>
                </TableCell>
              </TableRow>
            );
          })
        )}
      </TableBody>
    </Table>
  );
}
