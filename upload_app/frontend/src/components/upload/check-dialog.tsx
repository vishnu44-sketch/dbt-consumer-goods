"use client";

import { useRef, useState } from "react";
import Link from "next/link";
import { toast } from "sonner";
import {
  Archive,
  CalendarDays,
  CircleCheck,
  CircleX,
  History,
  LoaderCircle,
  Rows3,
  Send,
  TriangleAlert,
} from "lucide-react";

import { StatusBadge } from "@/components/status-badge";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { CheckResult, CheckStatus, SendResult, Source } from "@/lib/types";

import { ColumnMatchView } from "./column-match";
import { errorText, formatBytes, formatDate } from "./format";
import { IssueList } from "./issue-list";
import { PreviewTable } from "./preview-table";
import { SourceIcon } from "./source-visuals";

const BANNERS: Record<
  CheckStatus,
  { title: string; text: string; box: string; icon: string; Icon: typeof CircleCheck }
> = {
  OK: {
    title: "OK, ready to send",
    text: "No problems found. Have a quick look at the preview, then send the file.",
    box: "border-emerald-200 bg-emerald-50",
    icon: "bg-emerald-600 text-white",
    Icon: CircleCheck,
  },
  WARNING: {
    title: "Ready to send - the columns differ a little from the expected layout",
    text: "The file can be sent, but its columns are not exactly as expected. Please read below first.",
    box: "border-amber-200 bg-amber-50",
    icon: "bg-amber-500 text-white",
    Icon: TriangleAlert,
  },
  REFUSED: {
    title: "Refused - please fix the file and upload again",
    text: "The file has errors that must be fixed before it can be sent. Nothing was saved.",
    box: "border-red-200 bg-red-50",
    icon: "bg-red-600 text-white",
    Icon: CircleX,
  },
};

function Stat({
  label,
  value,
  Icon,
  tone,
}: {
  label: string;
  value: string;
  Icon: typeof CircleCheck;
  tone?: "red" | "amber";
}) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-3 py-2.5">
      <div className="flex items-center gap-1.5 text-xs text-slate-500">
        <Icon className="size-3.5" aria-hidden />
        {label}
      </div>
      <div
        className={cn(
          "mt-1 truncate text-lg font-semibold tabular-nums text-slate-900",
          tone === "red" && "text-red-700",
          tone === "amber" && "text-amber-700",
        )}
      >
        {value}
      </div>
    </div>
  );
}

function SentPanel({ sent }: { sent: SendResult }) {
  return (
    <section
      className="space-y-3 rounded-xl border border-emerald-200 bg-emerald-50 p-4 sm:p-5"
      role="status"
      aria-live="polite"
    >
      <div className="flex items-start gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-full bg-emerald-600 text-white">
          <CircleCheck className="size-5" aria-hidden />
        </span>
        <div className="min-w-0 space-y-1">
          <h3 className="text-lg font-semibold text-slate-900">Sent to the pipeline</h3>
          <p className="text-sm text-slate-700">
            Saved for the pipeline as{" "}
            <code className="rounded bg-white px-1.5 py-0.5 font-mono text-[13px] text-slate-900 ring-1 ring-emerald-200">
              {sent.stored_name}
            </code>
          </p>
        </div>
      </div>
      <div className="space-y-1">
        <div className="text-xs font-medium text-slate-500">Full path</div>
        <code className="block rounded-md bg-white px-3 py-2 font-mono text-xs break-all text-slate-800 ring-1 ring-emerald-200">
          {sent.stored_path}
        </code>
      </div>
      {sent.archived_as ? (
        <p className="flex items-start gap-2 text-sm text-slate-700">
          <Archive className="mt-0.5 size-4 shrink-0 text-slate-500" aria-hidden />
          <span>
            Previous file kept as{" "}
            <code className="font-mono text-[13px] break-all text-slate-900">{sent.archived_as}</code>
          </span>
        </p>
      ) : (
        <p className="text-sm text-slate-600">There was no previous file for this type.</p>
      )}
    </section>
  );
}

/**
 * Popup with the full check result and the "Send to pipeline" action.
 * Mount with `key={result.check_id}` so the confirm tick resets for every new check.
 */
export function CheckDialog({
  open,
  onOpenChange,
  source,
  result,
  sent,
  onSent,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  source: Source;
  result: CheckResult;
  sent: SendResult | null;
  onSent: (sent: SendResult) => void;
}) {
  const [confirmed, setConfirmed] = useState(false);
  const [sending, setSending] = useState(false);
  const [sendError, setSendError] = useState<string | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);

  const banner = BANNERS[result.status];
  const { summary } = result;
  const refused = result.status === "REFUSED";
  const needsConfirm = result.status === "WARNING";
  const canSend = !sent && !refused && (!needsConfirm || confirmed) && !sending;

  async function handleSend() {
    if (!canSend) return;
    setSending(true);
    setSendError(null);
    try {
      const answer = await api.send(result.check_id);
      onSent(answer);
      toast.success(`${source.name}: file sent to the pipeline`, {
        description: `Saved as ${answer.stored_name}`,
      });
      bodyRef.current?.scrollTo({ top: 0, behavior: "smooth" });
    } catch (err) {
      setSendError(errorText(err));
    } finally {
      setSending(false);
    }
  }

  return (
    <Dialog
      open={open}
      onOpenChange={(next) => {
        if (!sending) onOpenChange(next);
      }}
    >
      <DialogContent className="flex max-h-[92vh] flex-col gap-0 overflow-hidden p-0 sm:max-w-4xl">
        <DialogHeader className="gap-1 border-b border-slate-200 px-5 py-4 pr-12">
          <div className="flex flex-wrap items-center gap-2">
            <span className="flex size-8 items-center justify-center rounded-lg bg-slate-100 text-slate-700">
              <SourceIcon sourceId={source.id} className="size-4" />
            </span>
            <DialogTitle className="text-lg font-semibold text-slate-900">{source.name}</DialogTitle>
            <StatusBadge status={result.status} />
          </div>
          <DialogDescription className="truncate text-sm text-slate-500" title={result.file_name}>
            <span className="font-medium text-slate-700">{result.file_name}</span>
            <span aria-hidden> · </span>
            {formatBytes(result.size_bytes)}
          </DialogDescription>
        </DialogHeader>

        <div ref={bodyRef} className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {sent && <SentPanel sent={sent} />}

          <div className={cn("flex items-start gap-3 rounded-xl border p-4", banner.box)}>
            <span
              className={cn("flex size-9 shrink-0 items-center justify-center rounded-full", banner.icon)}
            >
              <banner.Icon className="size-5" aria-hidden />
            </span>
            <div className="min-w-0 space-y-0.5">
              <h3 className="text-base font-semibold text-slate-900">{banner.title}</h3>
              <p className="text-sm text-slate-700">{banner.text}</p>
            </div>
          </div>

          <ColumnMatchView columns={result.columns} />

          <div className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-5">
            <Stat label="Rows" value={summary.rows.toLocaleString()} Icon={Rows3} />
            <Stat label="First date" value={formatDate(summary.min_date)} Icon={CalendarDays} />
            <Stat label="Last date" value={formatDate(summary.max_date)} Icon={CalendarDays} />
            <Stat
              label="Errors"
              value={String(result.errors.length)}
              Icon={CircleX}
              tone={result.errors.length > 0 ? "red" : undefined}
            />
            <Stat
              label="Warnings"
              value={String(result.warnings.length)}
              Icon={TriangleAlert}
              tone={result.warnings.length > 0 ? "amber" : undefined}
            />
          </div>

          <IssueList issues={result.errors} tone="error" />
          <IssueList issues={result.warnings} tone="warning" />

          <PreviewTable summary={summary} />
        </div>

        <div className="space-y-3 border-t border-slate-200 bg-slate-50 px-5 py-3">
          {sendError && (
            <Alert variant="destructive">
              <CircleX />
              <AlertTitle>Could not send the file</AlertTitle>
              <AlertDescription>{sendError}</AlertDescription>
            </Alert>
          )}
          <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
            <div className="min-w-0 text-sm text-slate-500">
              {sent ? (
                <span className="text-emerald-700">The file is saved. It will be loaded in the next run.</span>
              ) : refused ? (
                "Fix the errors in your file, then upload it again in the card."
              ) : needsConfirm ? (
                <div className="flex items-center gap-2">
                  <Checkbox
                    id={`confirm-${result.check_id}`}
                    checked={confirmed}
                    onCheckedChange={(v) => setConfirmed(v === true)}
                    disabled={sending}
                    className="border-amber-400"
                  />
                  <Label
                    htmlFor={`confirm-${result.check_id}`}
                    className="cursor-pointer font-medium text-amber-900"
                  >
                    I have read the warnings
                  </Label>
                </div>
              ) : (
                "The file will be saved in the pipeline folder for the next run."
              )}
            </div>
            <div className="flex shrink-0 flex-col-reverse gap-2 sm:flex-row">
              <DialogClose asChild>
                <Button variant="outline" disabled={sending}>
                  Close
                </Button>
              </DialogClose>
              {sent ? (
                <Button asChild>
                  <Link href="/log">
                    <History />
                    View upload log
                  </Link>
                </Button>
              ) : (
                <Button onClick={handleSend} disabled={!canSend}>
                  {sending ? <LoaderCircle className="animate-spin" /> : <Send />}
                  {sending ? "Sending..." : "Send to pipeline"}
                </Button>
              )}
            </div>
          </div>
        </div>
      </DialogContent>
    </Dialog>
  );
}
