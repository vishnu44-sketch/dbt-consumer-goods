"use client";

import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { CircleAlert, MailPlus, RefreshCw, Users } from "lucide-react";
import { toast } from "sonner";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { MailRecipient } from "@/lib/types";

import { DeleteRecipientDialog } from "./delete-recipient-dialog";
import { MailEventsCard } from "./mail-events-card";
import { RecipientDialog } from "./recipient-dialog";
import { RecipientsTable, type RecipientAction, type RecipientToggle } from "./recipients-table";

type DialogKind = "add" | RecipientAction;

function byEmail(a: MailRecipient, b: MailRecipient): number {
  return a.email.localeCompare(b.email);
}

const TOGGLE_TEXT: Record<RecipientToggle, [on: string, off: string]> = {
  on_success: ["gets a mail when the files are OK", "no longer gets a mail when the files are OK"],
  on_failure: ["gets a mail when a column is missing", "no longer gets a mail when a column is missing"],
  is_active: ["is active again", "is paused: no pipeline mails"],
};

function ErrorAlert({
  title,
  message,
  loading,
  onRetry,
}: {
  title: string;
  message: string;
  loading: boolean;
  onRetry: () => void;
}) {
  return (
    <Alert variant="destructive" className="border-red-200 bg-red-50">
      <CircleAlert />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription>
        <p>{message}</p>
        <Button variant="outline" size="sm" className="mt-2 bg-white" onClick={onRetry} disabled={loading}>
          <RefreshCw className={cn(loading && "animate-spin")} aria-hidden />
          Try again
        </Button>
      </AlertDescription>
    </Alert>
  );
}

export function MailView() {
  const [recipients, setRecipients] = useState<MailRecipient[] | null>(null);
  const [recipientsError, setRecipientsError] = useState<string | null>(null);
  const [loadingRecipients, setLoadingRecipients] = useState(true);
  const [reloadKey, setReloadKey] = useState(0);

  const [pending, setPending] = useState<ReadonlySet<number>>(() => new Set());
  const pendingRef = useRef(new Set<number>());

  // `target` is kept after a dialog closes, so its content does not vanish during the animation.
  const [dialog, setDialog] = useState<DialogKind | null>(null);
  const [target, setTarget] = useState<MailRecipient | null>(null);

  // Load (and reload when reloadKey changes). State is only set in the async callbacks.
  useEffect(() => {
    let cancelled = false;
    api.mailRecipients().then(
      (data) => {
        if (cancelled) return;
        setRecipients([...data].sort(byEmail));
        setRecipientsError(null);
        setLoadingRecipients(false);
      },
      (err: unknown) => {
        if (cancelled) return;
        setRecipientsError(err instanceof Error ? err.message : "Could not load the recipients.");
        setLoadingRecipients(false);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const loading = loadingRecipients;

  const refresh = useCallback(() => {
    setLoadingRecipients(true);
    setRecipientsError(null);
    setReloadKey((k) => k + 1);
  }, []);

  /** Put a created or changed recipient into the list. */
  const upsert = useCallback((changed: MailRecipient) => {
    setRecipients((current) => {
      const others = (current ?? []).filter((r) => r.id !== changed.id);
      return [...others, changed].sort(byEmail);
    });
  }, []);

  const remove = useCallback((gone: MailRecipient) => {
    setRecipients((current) => (current ?? []).filter((r) => r.id !== gone.id));
  }, []);

  const setBusy = useCallback((id: number, busy: boolean) => {
    if (busy) pendingRef.current.add(id);
    else pendingRef.current.delete(id);
    setPending(new Set(pendingRef.current));
  }, []);

  /** Inline switch: show the change at once, save it, and undo it if the save fails. */
  const toggle = useCallback(
    async (recipient: MailRecipient, key: RecipientToggle, value: boolean) => {
      if (pendingRef.current.has(recipient.id)) return;
      setBusy(recipient.id, true);
      upsert({ ...recipient, [key]: value });
      try {
        const saved = await api.mailUpdateRecipient(recipient.id, { [key]: value });
        upsert(saved);
        const [on, off] = TOGGLE_TEXT[key];
        toast.success(`${saved.email} ${value ? on : off}`);
      } catch (err) {
        upsert(recipient);
        toast.error("Change not saved", {
          description: err instanceof Error ? err.message : "Please try again.",
        });
      } finally {
        setBusy(recipient.id, false);
      }
    },
    [setBusy, upsert],
  );

  const openDialog = useCallback((kind: DialogKind, recipient: MailRecipient | null) => {
    setTarget(recipient);
    setDialog(kind);
  }, []);

  const onOpenChange = useCallback((open: boolean) => {
    if (!open) setDialog(null);
  }, []);

  const all = useMemo(() => recipients ?? [], [recipients]);
  const activeCount = all.filter((r) => r.is_active).length;
  const firstRecipients = loadingRecipients && recipients === null;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Mail notifications</h1>
          <p className="mt-1 text-sm text-slate-500">
            Who gets a mail when the pipeline checks the files.
          </p>
        </div>
        <Button
          variant="outline"
          className="self-start bg-white sm:self-auto"
          onClick={refresh}
          disabled={loading}
          aria-label="Refresh the mail settings"
        >
          <RefreshCw className={cn(loading && "animate-spin")} aria-hidden />
          <span className="hidden sm:inline">{loading ? "Refreshing" : "Refresh"}</span>
        </Button>
      </div>

      <MailEventsCard />

      {/* recipients */}
      <section aria-labelledby="recipients-title" className="space-y-3">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
          <div className="flex items-start gap-3">
            <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-slate-100 text-slate-600 ring-1 ring-slate-200">
              <Users className="size-4" aria-hidden />
            </span>
            <div>
              <h2 id="recipients-title" className="text-base font-semibold text-slate-900">
                Recipients
              </h2>
              <p className="mt-0.5 text-sm text-slate-500">
                Switch per person which mails they get. Changes are saved right away.
              </p>
            </div>
          </div>
          <Button
            onClick={() => openDialog("add", null)}
            disabled={recipients === null}
            className="self-start sm:self-auto"
          >
            <MailPlus aria-hidden />
            Add recipient
          </Button>
        </div>

        {recipientsError && (
          <ErrorAlert
            title="Could not load the recipients"
            message={recipientsError}
            loading={loading}
            onRetry={refresh}
          />
        )}

        {!(recipientsError && recipients === null) && (
          <>
            <Card
              className={cn(
                "gap-0 py-0 transition-opacity",
                loadingRecipients && !firstRecipients && "opacity-60",
              )}
              aria-busy={loadingRecipients}
            >
              <RecipientsTable
                recipients={all}
                loading={firstRecipients}
                pending={pending}
                onToggle={toggle}
                onAction={openDialog}
                onAdd={() => openDialog("add", null)}
              />
            </Card>
            {!firstRecipients && all.length > 0 && (
              <p className="text-xs text-slate-500">
                {all.length} {all.length === 1 ? "recipient" : "recipients"} ({activeCount} active)
              </p>
            )}
          </>
        )}
      </section>

      <RecipientDialog
        recipient={target}
        open={dialog === "add" || dialog === "edit"}
        onOpenChange={onOpenChange}
        onSaved={upsert}
      />
      <DeleteRecipientDialog
        recipient={target}
        open={dialog === "delete"}
        onOpenChange={onOpenChange}
        onDeleted={remove}
      />
    </div>
  );
}
