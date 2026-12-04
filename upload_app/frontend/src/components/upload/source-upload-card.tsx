"use client";

import { useId, useRef, useState } from "react";
import {
  CircleCheck,
  CircleX,
  Clock,
  CloudUpload,
  Download,
  FileSpreadsheet,
  ListChecks,
  LoaderCircle,
  TriangleAlert,
  X,
} from "lucide-react";

import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { MAX_FILE_MB } from "@/lib/config";
import { cn } from "@/lib/utils";
import type { CheckResult, SendResult, Source } from "@/lib/types";

import { CheckDialog } from "./check-dialog";
import { ExpectedColumns } from "./expected-columns";
import { errorText, formatBytes, hasExtension, isTooBig, TOO_BIG_TEXT } from "./format";
import { FormatBadge, SourceIcon } from "./source-visuals";

const ACCEPT: Record<Source["format"], string> = {
  xlsx: ".xlsx,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
  csv: ".csv,text/csv",
};

/** Small "last result" badge shown at the bottom of the card. */
function LastResult({ result, sent }: { result: CheckResult; sent: SendResult | null }) {
  if (sent) {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700">
        <CircleCheck className="size-3.5" aria-hidden />
        Sent
      </span>
    );
  }
  if (result.status === "REFUSED") {
    return (
      <span className="inline-flex items-center gap-1.5 rounded-full border border-red-200 bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700">
        <CircleX className="size-3.5" aria-hidden />
        Refused
      </span>
    );
  }
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2 py-0.5 text-xs font-medium",
        result.status === "WARNING"
          ? "border-amber-200 bg-amber-50 text-amber-800"
          : "border-slate-200 bg-slate-100 text-slate-700",
      )}
    >
      <Clock className="size-3.5" aria-hidden />
      Checked - not sent
    </span>
  );
}

/** One file type: its own upload area, Check button, result popup and last result. */
export function SourceUploadCard({ source }: { source: Source }) {
  const [file, setFile] = useState<File | null>(null);
  const [checking, setChecking] = useState(false);
  const [checkError, setCheckError] = useState<string | null>(null);
  const [result, setResult] = useState<CheckResult | null>(null);
  const [sent, setSent] = useState<SendResult | null>(null);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [downloading, setDownloading] = useState(false);

  const inputRef = useRef<HTMLInputElement>(null);
  const dragDepth = useRef(0);
  /** Increments on every new file/check so late answers from an old check are ignored. */
  const requestId = useRef(0);
  const baseId = useId();

  const tooBig = !!file && isTooBig(file);
  const wrongType = !!file && !hasExtension(file, source.format);
  const canCheck = !!file && !tooBig && !checking;

  function chooseFile(next: File | null) {
    requestId.current += 1;
    setFile(next);
    setChecking(false);
    setCheckError(null);
    setResult(null);
    setSent(null);
    setDialogOpen(false);
  }

  async function handleCheck() {
    if (!file || !canCheck) return;
    const id = ++requestId.current;
    setChecking(true);
    setCheckError(null);
    try {
      const answer = await api.check(source.id, file);
      if (id !== requestId.current) return;
      setResult(answer);
      setSent(null);
      setDialogOpen(true);
    } catch (err) {
      if (id === requestId.current) setCheckError(errorText(err));
    } finally {
      if (id === requestId.current) setChecking(false);
    }
  }

  async function handleDownloadTemplate() {
    if (downloading) return;
    setDownloading(true);
    try {
      await api.downloadTemplate(source.id);
    } catch (err) {
      toast.error(`Could not download the ${source.name} template`, {
        description: errorText(err),
      });
    } finally {
      setDownloading(false);
    }
  }

  /** React events bubble out of the (portalled) dialog too: only react to drags over the card itself. */
  function fromCard(e: React.DragEvent): boolean {
    return e.currentTarget.contains(e.target as Node);
  }

  function handleDragEnter(e: React.DragEvent) {
    if (!fromCard(e)) return;
    e.preventDefault();
    if (checking) return;
    dragDepth.current += 1;
    setDragging(true);
  }

  function handleDragLeave(e: React.DragEvent) {
    if (!fromCard(e)) return;
    e.preventDefault();
    dragDepth.current = Math.max(0, dragDepth.current - 1);
    if (dragDepth.current === 0) setDragging(false);
  }

  function handleDrop(e: React.DragEvent) {
    if (!fromCard(e)) return;
    e.preventDefault();
    dragDepth.current = 0;
    setDragging(false);
    if (checking) return;
    const dropped = e.dataTransfer.files?.[0];
    if (dropped) chooseFile(dropped);
  }

  const statusText = checking
    ? `Checking ${file?.name ?? "file"}...`
    : checkError
      ? `Check failed: ${checkError}`
      : sent
        ? `Sent to the pipeline as ${sent.stored_name}`
        : result
          ? result.status === "REFUSED"
            ? "Refused. Fix the file and upload it again."
            : "Checked, not sent yet."
          : "";

  return (
    <article
      aria-labelledby={`${baseId}-title`}
      onDragEnter={handleDragEnter}
      onDragOver={(e) => {
        if (!fromCard(e)) return;
        e.preventDefault();
        e.dataTransfer.dropEffect = checking ? "none" : "copy";
      }}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
      className={cn(
        "flex h-full flex-col gap-4 rounded-2xl border bg-white p-4 shadow-xs transition-all sm:p-5",
        dragging ? "border-slate-900 ring-2 ring-slate-900/15" : "border-slate-200",
        sent && !dragging && "border-emerald-200",
      )}
    >
      {/* Header */}
      <div className="flex items-start gap-3">
        <span className="flex size-10 shrink-0 items-center justify-center rounded-xl bg-slate-100 text-slate-700">
          <SourceIcon sourceId={source.id} className="size-5" />
        </span>
        <div className="min-w-0 flex-1 space-y-0.5">
          <div className="flex items-center justify-between gap-2">
            <h2
              id={`${baseId}-title`}
              className="truncate font-semibold text-slate-900"
              title={source.name}
            >
              {source.name}
            </h2>
            <FormatBadge format={source.format} />
          </div>
          {/* same height in every card (3 lines), full text on hover */}
          <p
            className="line-clamp-3 min-h-[4.125em] text-sm leading-snug text-slate-500"
            title={source.description}
          >
            {source.description}
          </p>
          <div className="pt-1">
            <Tooltip>
              <TooltipTrigger asChild>
                <Button
                  type="button"
                  variant="outline"
                  size="xs"
                  onClick={handleDownloadTemplate}
                  disabled={downloading}
                  aria-label={`Download the ${source.name} template`}
                >
                  {downloading ? <LoaderCircle className="animate-spin" /> : <Download />}
                  {downloading ? "Downloading..." : "Download template"}
                </Button>
              </TooltipTrigger>
              <TooltipContent>Excel file with the expected column names only</TooltipContent>
            </Tooltip>
          </div>
        </div>
      </div>

      <ExpectedColumns source={source} />

      {/* Action area (upload box, Check button, status): pushed to the bottom so it lines up
          across the cards of a row */}
      <div className="mt-auto flex flex-col gap-4">
        {/* Upload area */}
        <div
          className={cn(
            "rounded-xl border-2 border-dashed p-3 transition-colors",
            dragging ? "border-slate-900 bg-slate-100" : "border-slate-200 bg-slate-50/50",
            tooBig && !dragging && "border-red-200 bg-red-50/40",
          )}
        >
          {file ? (
            <div className="flex items-center gap-3">
              <span className="flex size-9 shrink-0 items-center justify-center rounded-md bg-white text-slate-600 ring-1 ring-slate-200">
                <FileSpreadsheet className="size-4.5" aria-hidden />
              </span>
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm font-medium text-slate-900" title={file.name}>
                  {file.name}
                </div>
                <div className="text-xs text-slate-500">{formatBytes(file.size)}</div>
              </div>
              <Button
                type="button"
                variant="ghost"
                size="icon-sm"
                onClick={() => chooseFile(null)}
                disabled={checking}
                aria-label={`Remove ${file.name}`}
              >
                <X />
              </Button>
            </div>
          ) : (
            <div className="flex flex-col items-center gap-1 py-2 text-center">
              <CloudUpload
                className={cn("size-6", dragging ? "text-slate-900" : "text-slate-400")}
                aria-hidden
              />
              <p className="text-sm font-medium text-slate-700">
                {dragging ? "Drop the file here" : "Drag a file onto this box"}
              </p>
              <p className="text-xs text-slate-500">
                {source.format.toUpperCase()} file, up to {MAX_FILE_MB} MB
              </p>
            </div>
          )}
          <div className="mt-3 flex justify-center">
            <Button
              type="button"
              variant="outline"
              size="sm"
              onClick={() => inputRef.current?.click()}
              disabled={checking}
              aria-describedby={`${baseId}-title`}
            >
              <CloudUpload />
              {file ? "Choose another file" : "Upload file"}
            </Button>
          </div>
          <input
            ref={inputRef}
            type="file"
            className="sr-only"
            tabIndex={-1}
            aria-label={`Choose a ${source.name} file`}
            accept={ACCEPT[source.format]}
            onChange={(e) => {
              const picked = e.target.files?.[0];
              if (picked) chooseFile(picked);
              e.target.value = ""; // allow picking the same file again
            }}
          />
        </div>

        {tooBig && (
          <p className="-mt-2 flex items-center gap-1.5 text-sm font-medium text-red-700">
            <CircleX className="size-4 shrink-0" aria-hidden />
            {TOO_BIG_TEXT}
          </p>
        )}
        {!tooBig && wrongType && (
          <p className="-mt-2 flex items-start gap-1.5 text-xs text-amber-700">
            <TriangleAlert className="mt-px size-3.5 shrink-0" aria-hidden />
            This is not a .{source.format} file, so the check will probably refuse it.
          </p>
        )}

        {checkError && (
          <p className="-mt-2 flex items-start gap-1.5 text-sm text-red-700">
            <CircleX className="mt-0.5 size-4 shrink-0" aria-hidden />
            <span>
              <span className="font-medium">The check did not finish.</span> {checkError}
            </span>
          </p>
        )}

        <div className="space-y-3">
          <Button className="w-full" onClick={handleCheck} disabled={!canCheck}>
            {checking ? <LoaderCircle className="animate-spin" /> : <ListChecks />}
            {checking ? "Checking..." : result ? "Check again" : "Check"}
          </Button>

          {result && !checking && (
            <div className="flex items-center justify-between gap-2 rounded-lg bg-slate-50 px-3 py-2">
              <LastResult result={result} sent={sent} />
              <Button
                variant="link"
                size="sm"
                className="h-auto px-0"
                onClick={() => setDialogOpen(true)}
              >
                View result
              </Button>
            </div>
          )}

          <p className="sr-only" role="status" aria-live="polite">
            {statusText}
          </p>
        </div>
      </div>

      {result && (
        <CheckDialog
          key={result.check_id}
          open={dialogOpen}
          onOpenChange={setDialogOpen}
          source={source}
          result={result}
          sent={sent}
          onSent={setSent}
        />
      )}
    </article>
  );
}
