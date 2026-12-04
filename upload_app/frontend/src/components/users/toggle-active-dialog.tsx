"use client";

import { useState } from "react";
import { AlertCircle, Loader2 } from "lucide-react";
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
import type { AdminUser } from "@/lib/types";

interface ToggleActiveDialogProps {
  user: AdminUser | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onChanged: (user: AdminUser) => void;
}

/** Confirmation before disabling (or enabling again) an account. */
export function ToggleActiveDialog({ user, open, onOpenChange, onChanged }: ToggleActiveDialogProps) {
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        {user && (
          <ToggleActiveBody
            user={user}
            onDone={(updated) => {
              onChanged(updated);
              onOpenChange(false);
            }}
          />
        )}
      </AlertDialogContent>
    </AlertDialog>
  );
}

function ToggleActiveBody({
  user,
  onDone,
}: {
  user: AdminUser;
  onDone: (user: AdminUser) => void;
}) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const disabling = user.is_active;
  const name = user.full_name || user.username;

  async function handleConfirm() {
    setSaving(true);
    setError(null);
    try {
      const updated = await api.adminUpdateUser(user.username, { is_active: !disabling });
      toast.success(disabling ? `${user.username} is disabled` : `${user.username} is enabled again`);
      onDone(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not change the account.");
      setSaving(false);
    }
  }

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>{disabling ? `Disable ${name}?` : `Enable ${name}?`}</AlertDialogTitle>
        <AlertDialogDescription>
          {disabling
            ? "Disabled users cannot log in. Their history is kept."
            : `${name} can log in again with their current password.`}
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
        {/* a plain button (not AlertDialogAction) so the dialog stays open while saving */}
        <Button
          type="button"
          variant={disabling ? "destructive" : "default"}
          onClick={handleConfirm}
          disabled={saving}
        >
          {saving && <Loader2 className="animate-spin" aria-hidden />}
          {disabling ? "Disable user" : "Enable user"}
        </Button>
      </AlertDialogFooter>
    </>
  );
}
