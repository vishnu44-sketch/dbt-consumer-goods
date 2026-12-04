"use client";

import { MailX, Pencil, Trash2 } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { Switch } from "@/components/ui/switch";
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
import type { MailRecipient, MailRecipientChanges } from "@/lib/types";

const COLUMNS = 6;

export type RecipientToggle = keyof Pick<MailRecipientChanges, "on_success" | "on_failure" | "is_active">;
export type RecipientAction = "edit" | "delete";

function SkeletonRows({ count = 3 }: { count?: number }) {
  return (
    <>
      {Array.from({ length: count }, (_, i) => (
        <TableRow key={i} className="hover:bg-transparent">
          <TableCell className="pl-4">
            <Skeleton className="h-4 w-44" />
          </TableCell>
          <TableCell>
            <Skeleton className="h-4 w-28" />
          </TableCell>
          {[0, 1, 2].map((j) => (
            <TableCell key={j} className="text-center">
              <Skeleton className="mx-auto h-5 w-9 rounded-full" />
            </TableCell>
          ))}
          <TableCell className="pr-4">
            <div className="flex justify-end gap-1">
              <Skeleton className="size-7 rounded-md" />
              <Skeleton className="size-7 rounded-md" />
            </div>
          </TableCell>
        </TableRow>
      ))}
    </>
  );
}

function EmptyState({ onAdd }: { onAdd: () => void }) {
  return (
    <TableRow className="hover:bg-transparent">
      <TableCell colSpan={COLUMNS} className="py-12">
        <div className="flex flex-col items-center gap-2 text-center whitespace-normal">
          <span className="flex size-12 items-center justify-center rounded-full bg-slate-100 text-slate-400">
            <MailX className="size-6" aria-hidden />
          </span>
          <p className="mt-1 font-medium text-slate-900">No recipients yet</p>
          <p className="max-w-sm text-sm text-slate-500">
            No recipients yet - add who should get the pipeline mails.
          </p>
          <Button variant="outline" size="sm" className="mt-2" onClick={onAdd}>
            Add recipient
          </Button>
        </div>
      </TableCell>
    </TableRow>
  );
}

function ActionButton({
  label,
  tooltip,
  onClick,
  className,
  children,
}: {
  label: string;
  tooltip: string;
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
          onClick={onClick}
          className={cn("text-slate-500 hover:text-slate-900", className)}
        >
          {children}
        </Button>
      </TooltipTrigger>
      <TooltipContent>{tooltip}</TooltipContent>
    </Tooltip>
  );
}

const TOGGLES: { key: RecipientToggle; label: (email: string) => string }[] = [
  { key: "on_success", label: (email) => `Mail ${email} when the files are OK` },
  { key: "on_failure", label: (email) => `Mail ${email} when a column is missing` },
  { key: "is_active", label: (email) => `${email} is active` },
];

export function RecipientsTable({
  recipients,
  loading,
  pending,
  onToggle,
  onAction,
  onAdd,
}: {
  recipients: MailRecipient[];
  loading: boolean;
  /** ids with a change on its way to the server (their switches wait) */
  pending: ReadonlySet<number>;
  onToggle: (recipient: MailRecipient, key: RecipientToggle, value: boolean) => void;
  onAction: (action: RecipientAction, recipient: MailRecipient) => void;
  onAdd: () => void;
}) {
  return (
    <Table className="min-w-[720px]">
      <TableHeader>
        <TableRow className="bg-slate-50/80 hover:bg-slate-50/80">
          <TableHead className="pl-4">Email</TableHead>
          <TableHead>Name</TableHead>
          <TableHead className="text-center">On success</TableHead>
          <TableHead className="text-center">On failure</TableHead>
          <TableHead className="text-center">Active</TableHead>
          <TableHead className="pr-4 text-right">
            <span className="sr-only">Actions</span>
          </TableHead>
        </TableRow>
      </TableHeader>
      <TableBody>
        {loading ? (
          <SkeletonRows />
        ) : recipients.length === 0 ? (
          <EmptyState onAdd={onAdd} />
        ) : (
          recipients.map((r) => {
            const busy = pending.has(r.id);
            return (
              <TableRow
                key={r.id}
                className={cn(!r.is_active && "bg-slate-50/60")}
                aria-busy={busy || undefined}
              >
                <TableCell className="max-w-72 pl-4">
                  <div
                    className={cn("truncate font-medium", r.is_active ? "text-slate-900" : "text-slate-500")}
                    title={r.email}
                  >
                    {r.email}
                  </div>
                  {r.created_by && (
                    <span className="block text-xs text-slate-500">added by {r.created_by}</span>
                  )}
                </TableCell>
                <TableCell className="max-w-48">
                  <div
                    className={cn("truncate", r.is_active ? "text-slate-700" : "text-slate-500")}
                    title={r.name}
                  >
                    {r.name || <span className="text-slate-400">-</span>}
                  </div>
                </TableCell>
                {TOGGLES.map(({ key, label }) => (
                  <TableCell key={key} className="text-center">
                    <Switch
                      checked={r[key]}
                      onCheckedChange={(v) => onToggle(r, key, v)}
                      disabled={busy}
                      aria-label={label(r.email)}
                      className={cn(
                        key === "on_success" && "data-[state=checked]:bg-emerald-600",
                        key === "on_failure" && "data-[state=checked]:bg-red-600",
                      )}
                    />
                  </TableCell>
                ))}
                <TableCell className="pr-4">
                  <div className="flex justify-end gap-0.5">
                    <ActionButton
                      label={`Edit ${r.email}`}
                      tooltip="Edit"
                      onClick={() => onAction("edit", r)}
                    >
                      <Pencil aria-hidden />
                    </ActionButton>
                    <ActionButton
                      label={`Delete ${r.email}`}
                      tooltip="Delete"
                      onClick={() => onAction("delete", r)}
                      className="hover:bg-red-50 hover:text-red-700"
                    >
                      <Trash2 aria-hidden />
                    </ActionButton>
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
