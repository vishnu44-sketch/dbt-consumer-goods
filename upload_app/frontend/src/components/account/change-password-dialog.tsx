"use client";

import { useState } from "react";
import { AlertCircle, Loader2 } from "lucide-react";
import { toast } from "sonner";

import { PasswordInput } from "@/components/password-input";
import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import { Label } from "@/components/ui/label";
import { api } from "@/lib/api";
import { MIN_PASSWORD_LENGTH } from "@/lib/roles";

interface ChangePasswordDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}

/** "Change password" for the signed-in user: current, new and confirm. */
export function ChangePasswordDialog({ open, onOpenChange }: ChangePasswordDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="sm:max-w-md">
        {/* the form lives inside the content, so its state resets every time the dialog opens */}
        <ChangePasswordForm onDone={() => onOpenChange(false)} />
      </DialogContent>
    </Dialog>
  );
}

function ChangePasswordForm({ onDone }: { onDone: () => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const tooShort = next.length < MIN_PASSWORD_LENGTH;
  const mismatch = next !== confirm;
  const showLength = tooShort && (submitted || next.length > 0);
  const showMismatch = mismatch && (submitted || confirm.length > 0);
  const missingCurrent = submitted && current.length === 0;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitted(true);
    if (!current || tooShort || mismatch) return;
    setSaving(true);
    setError(null);
    try {
      await api.changePassword(current, next);
      toast.success("Your password was changed");
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the password.");
      setSaving(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Change password</DialogTitle>
        <DialogDescription>
          Enter your current password, then choose a new one of at least {MIN_PASSWORD_LENGTH}{" "}
          characters.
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
        <Label htmlFor="cp-current">Current password</Label>
        <PasswordInput
          id="cp-current"
          autoComplete="current-password"
          autoFocus
          value={current}
          onChange={(e) => setCurrent(e.target.value)}
          disabled={saving}
          aria-invalid={missingCurrent ? true : undefined}
          aria-describedby={missingCurrent ? "cp-current-hint" : undefined}
        />
        {missingCurrent && (
          <p id="cp-current-hint" className="text-xs text-red-600">
            Enter your current password.
          </p>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="cp-new">New password</Label>
        <PasswordInput
          id="cp-new"
          autoComplete="new-password"
          value={next}
          onChange={(e) => setNext(e.target.value)}
          disabled={saving}
          aria-invalid={showLength ? true : undefined}
          aria-describedby="cp-new-hint"
        />
        <p id="cp-new-hint" className={showLength ? "text-xs text-red-600" : "text-xs text-slate-500"}>
          At least {MIN_PASSWORD_LENGTH} characters.
        </p>
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="cp-confirm">Confirm new password</Label>
        <PasswordInput
          id="cp-confirm"
          autoComplete="new-password"
          value={confirm}
          onChange={(e) => setConfirm(e.target.value)}
          disabled={saving}
          aria-invalid={showMismatch ? true : undefined}
          aria-describedby={showMismatch ? "cp-confirm-hint" : undefined}
        />
        {showMismatch && (
          <p id="cp-confirm-hint" className="text-xs text-red-600">
            The two passwords do not match.
          </p>
        )}
      </div>

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline" disabled={saving}>
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={saving}>
          {saving && <Loader2 className="animate-spin" aria-hidden />}
          {saving ? "Saving..." : "Change password"}
        </Button>
      </DialogFooter>
    </form>
  );
}
