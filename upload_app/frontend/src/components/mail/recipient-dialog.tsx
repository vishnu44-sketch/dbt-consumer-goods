"use client";

import { useState } from "react";
import { AlertCircle, Loader2, MailPlus, Save } from "lucide-react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { api, ApiError } from "@/lib/api";
import type { MailRecipient } from "@/lib/types";

/** Same check as the backend: one address, something@domain.tld. */
export const EMAIL_PATTERN = /^[^@\s<>,;"']+@[^@\s<>,;"']+\.[A-Za-z]{2,}$/;

interface RecipientDialogProps {
  /** null = add a new recipient; otherwise edit this one */
  recipient: MailRecipient | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: (recipient: MailRecipient) => void;
}

export function RecipientDialog({ recipient, open, onOpenChange, onSaved }: RecipientDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        {/* inside the content: the form state resets every time the dialog opens */}
        <RecipientForm
          recipient={recipient}
          onSaved={(saved) => {
            onSaved(saved);
            onOpenChange(false);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

function RecipientForm({
  recipient,
  onSaved,
}: {
  recipient: MailRecipient | null;
  onSaved: (recipient: MailRecipient) => void;
}) {
  const editing = recipient !== null;
  const [email, setEmail] = useState(recipient?.email ?? "");
  const [name, setName] = useState(recipient?.name ?? "");
  const [onSuccess, setOnSuccess] = useState(recipient?.on_success ?? true);
  const [onFailure, setOnFailure] = useState(recipient?.on_failure ?? true);
  const [submitted, setSubmitted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [taken, setTaken] = useState(false);

  const trimmedEmail = email.trim().toLowerCase();
  const emailInvalid = !editing && !EMAIL_PATTERN.test(trimmedEmail);
  const showEmailError = !editing && submitted && emailInvalid;
  const noEvent = !onSuccess && !onFailure;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitted(true);
    if (emailInvalid) return;
    setSaving(true);
    setError(null);
    setTaken(false);
    try {
      const saved = editing
        ? await api.mailUpdateRecipient(recipient.id, {
            name: name.trim(),
            on_success: onSuccess,
            on_failure: onFailure,
          })
        : await api.mailAddRecipient({
            email: trimmedEmail,
            name: name.trim(),
            on_success: onSuccess,
            on_failure: onFailure,
          });
      toast.success(editing ? `${saved.email} saved` : `${saved.email} added`, {
        description: editing ? undefined : "They will get the pipeline mails from now on.",
      });
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the recipient.");
      setTaken(err instanceof ApiError && err.status === 409);
      setSaving(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>{editing ? "Edit recipient" : "Add recipient"}</DialogTitle>
        <DialogDescription>
          {editing
            ? "Change the name or which mails this person gets. To change the address, delete the recipient and add it again."
            : "This person gets a mail each time the pipeline checks the files."}
        </DialogDescription>
      </DialogHeader>

      <div aria-live="assertive" aria-atomic="true">
        {error && (
          <Alert variant="destructive" className="border-red-200 bg-red-50">
            <AlertCircle aria-hidden />
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="recipient-email">Email</Label>
        <Input
          id="recipient-email"
          type="email"
          inputMode="email"
          autoComplete="off"
          autoCapitalize="none"
          spellCheck={false}
          autoFocus={!editing}
          readOnly={editing}
          value={email}
          onChange={(e) => {
            setEmail(e.target.value);
            setTaken(false);
          }}
          disabled={saving}
          placeholder="e.g. plant.manager@company.com"
          className={editing ? "bg-slate-50 text-slate-600" : undefined}
          aria-invalid={showEmailError || taken ? true : undefined}
          aria-describedby={showEmailError || taken ? "recipient-email-hint" : undefined}
        />
        {(showEmailError || taken) && (
          <p id="recipient-email-hint" className="text-xs text-red-600">
            {taken ? "This address is already in the list." : "Enter one valid email address."}
          </p>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="recipient-name">
          Name <span className="font-normal text-slate-400">(optional)</span>
        </Label>
        <Input
          id="recipient-name"
          autoComplete="off"
          autoFocus={editing}
          maxLength={100}
          value={name}
          onChange={(e) => setName(e.target.value)}
          disabled={saving}
          placeholder="e.g. Plant manager"
        />
      </div>

      <fieldset className="grid gap-3 rounded-lg border border-slate-200 p-3">
        <legend className="px-1 text-sm font-medium text-slate-900">Send a mail when</legend>
        <label className="flex items-start gap-3 text-sm">
          <Checkbox
            checked={onSuccess}
            onCheckedChange={(v) => setOnSuccess(v === true)}
            disabled={saving}
            className="mt-0.5"
          />
          <span>
            <span className="font-medium text-slate-900">Files OK</span>
            <span className="block text-xs text-slate-500">The pipeline continues (all green).</span>
          </span>
        </label>
        <label className="flex items-start gap-3 text-sm">
          <Checkbox
            checked={onFailure}
            onCheckedChange={(v) => setOnFailure(v === true)}
            disabled={saving}
            className="mt-0.5"
          />
          <span>
            <span className="font-medium text-slate-900">Column missing</span>
            <span className="block text-xs text-slate-500">The pipeline stops (missing columns in red).</span>
          </span>
        </label>
        {noEvent && (
          <p className="text-xs text-amber-700">
            With both off, this person gets no pipeline mails (only test mails).
          </p>
        )}
      </fieldset>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline" disabled={saving}>
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={saving}>
          {saving ? (
            <Loader2 className="animate-spin" aria-hidden />
          ) : editing ? (
            <Save aria-hidden />
          ) : (
            <MailPlus aria-hidden />
          )}
          {saving ? "Saving..." : editing ? "Save" : "Add recipient"}
        </Button>
      </DialogFooter>
    </form>
  );
}
