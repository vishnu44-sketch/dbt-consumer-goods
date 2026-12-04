"use client";

import { useState } from "react";
import { AlertCircle, Loader2, Trash2 } from "lucide-react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import {
  AlertDialog,
  AlertDialogCancel,
  AlertDialogContent,
  AlertDialogDescription,
  AlertDialogFooter,
  AlertDialogHeader,
  AlertDialogTitle,
} from "@/components/ui/alert-dialog";
import { Button } from "@/components/ui/button";
import { api } from "@/lib/api";
import type { MailRecipient } from "@/lib/types";

interface DeleteRecipientDialogProps {
  recipient: MailRecipient | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDeleted: (recipient: MailRecipient) => void;
}

/** Confirmation before a recipient is removed from the list. */
export function DeleteRecipientDialog({
  recipient,
  open,
  onOpenChange,
  onDeleted,
}: DeleteRecipientDialogProps) {
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        {recipient && (
          <DeleteBody
            recipient={recipient}
            onDone={() => {
              onDeleted(recipient);
              onOpenChange(false);
            }}
          />
        )}
      </AlertDialogContent>
    </AlertDialog>
  );
}

function DeleteBody({ recipient, onDone }: { recipient: MailRecipient; onDone: () => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleConfirm() {
    setSaving(true);
    setError(null);
    try {
      await api.mailDeleteRecipient(recipient.id);
      toast.success(`${recipient.email} deleted`);
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the recipient.");
      setSaving(false);
    }
  }

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>Delete this recipient?</AlertDialogTitle>
        <AlertDialogDescription>
          <span className="font-medium break-all text-slate-900">{recipient.email}</span> will no
          longer get pipeline mails. You can add the address again later. To pause the mails
          instead, switch “Active” off.
        </AlertDialogDescription>
      </AlertDialogHeader>

      <div aria-live="assertive" aria-atomic="true">
        {error && (
          <Alert variant="destructive" className="border-red-200 bg-red-50">
            <AlertCircle aria-hidden />
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
      </div>

      <AlertDialogFooter>
        <AlertDialogCancel disabled={saving}>Cancel</AlertDialogCancel>
        {/* a plain button (not AlertDialogAction) so the dialog stays open while deleting */}
        <Button type="button" variant="destructive" onClick={handleConfirm} disabled={saving}>
          {saving ? <Loader2 className="animate-spin" aria-hidden /> : <Trash2 aria-hidden />}
          Delete recipient
        </Button>
      </AlertDialogFooter>
    </>
  );
}
