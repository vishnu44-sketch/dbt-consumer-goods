"use client";

import { useState } from "react";
import { AlertCircle, Loader2, UserCheck, UserX } from "lucide-react";
import { toast } from "sonner";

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
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { api } from "@/lib/api";
import { ROLE_INFO } from "@/lib/roles";
import type { AdminUser, Role, UserChanges } from "@/lib/types";

import { RoleSelect } from "./role-select";

interface EditUserDialogProps {
  user: AdminUser | null;
  /** the signed-in admin: cannot change their own role or disable themselves */
  currentUsername: string | undefined;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: (user: AdminUser) => void;
  /** open the disable/enable confirmation for this user */
  onToggleActive: (user: AdminUser) => void;
}

const SELF_LOCK = "You cannot change your own role or disable yourself, so you never lock yourself out.";

export function EditUserDialog({
  user,
  currentUsername,
  open,
  onOpenChange,
  onSaved,
  onToggleActive,
}: EditUserDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-md">
        {user && (
          <EditUserForm
            user={user}
            isSelf={user.username === currentUsername}
            onSaved={(updated) => {
              onSaved(updated);
              onOpenChange(false);
            }}
            onClose={() => onOpenChange(false)}
            onToggleActive={() => onToggleActive(user)}
          />
        )}
      </DialogContent>
    </Dialog>
  );
}

function EditUserForm({
  user,
  isSelf,
  onSaved,
  onClose,
  onToggleActive,
}: {
  user: AdminUser;
  isSelf: boolean;
  onSaved: (user: AdminUser) => void;
  onClose: () => void;
  onToggleActive: () => void;
}) {
  const [fullName, setFullName] = useState(user.full_name);
  const [role, setRole] = useState<Role>(user.role);
  const [submitted, setSubmitted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const trimmedName = fullName.trim();
  const nameMissing = trimmedName === "";
  const showNameError = submitted && nameMissing;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitted(true);
    if (nameMissing) return;
    const changes: UserChanges = {};
    if (trimmedName !== user.full_name) changes.full_name = trimmedName;
    if (role !== user.role) changes.role = role;
    if (Object.keys(changes).length === 0) {
      onClose();
      return;
    }
    setSaving(true);
    setError(null);
    try {
      const updated = await api.adminUpdateUser(user.username, changes);
      toast.success(`Changes saved for ${user.username}`);
      onSaved(updated);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the changes.");
      setSaving(false);
    }
  }

  const roleSelect = (
    <RoleSelect
      id="edit-role"
      value={role}
      onChange={setRole}
      disabled={saving || isSelf}
      aria-describedby="edit-role-hint"
    />
  );

  return (
    <form onSubmit={handleSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Edit user</DialogTitle>
        <DialogDescription>
          Change the name or role of <span className="font-mono text-slate-900">{user.username}</span>.
          The username cannot be changed.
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
        <Label htmlFor="edit-full-name">Full name</Label>
        <Input
          id="edit-full-name"
          autoComplete="off"
          autoFocus
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
          disabled={saving}
          aria-invalid={showNameError ? true : undefined}
          aria-describedby={showNameError ? "edit-full-name-hint" : undefined}
        />
        {showNameError && (
          <p id="edit-full-name-hint" className="text-xs text-red-600">
            Enter the person&apos;s name.
          </p>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="edit-role">Role</Label>
        {isSelf ? (
          <Tooltip>
            {/* the select is disabled: this wrapper keeps the tooltip reachable */}
            <TooltipTrigger asChild>
              <div tabIndex={0} className="rounded-lg outline-none focus-visible:ring-3 focus-visible:ring-slate-900/15">
                {roleSelect}
              </div>
            </TooltipTrigger>
            <TooltipContent>{SELF_LOCK}</TooltipContent>
          </Tooltip>
        ) : (
          roleSelect
        )}
        <p id="edit-role-hint" className="text-xs text-slate-500">
          {isSelf ? "This is you: another admin must change your role." : `${ROLE_INFO[role].description}.`}
        </p>
      </div>

      <div className="flex flex-col gap-3 rounded-lg border border-slate-200 bg-slate-50 p-3 sm:flex-row sm:items-center sm:justify-between">
        <div className="min-w-0">
          <p className="text-sm font-medium text-slate-900">
            {user.is_active ? "Account is active" : "Account is disabled"}
          </p>
          <p className="text-xs text-slate-500">
            {user.is_active
              ? "Disabled users cannot log in. Their history is kept."
              : "This person cannot log in until you enable the account."}
          </p>
        </div>
        {user.is_active ? (
          <Tooltip>
            <TooltipTrigger asChild>
              <Button
                type="button"
                variant="outline"
                size="sm"
                className="shrink-0 bg-white text-red-700 hover:bg-red-50 hover:text-red-800 aria-disabled:cursor-not-allowed aria-disabled:opacity-50"
                aria-disabled={isSelf || saving || undefined}
                onClick={isSelf || saving ? undefined : onToggleActive}
              >
                <UserX aria-hidden />
                Disable
              </Button>
            </TooltipTrigger>
            <TooltipContent>
              {isSelf ? "You cannot disable your own account" : "Stop this person from logging in"}
            </TooltipContent>
          </Tooltip>
        ) : (
          <Button
            type="button"
            variant="outline"
            size="sm"
            className="shrink-0 bg-white text-emerald-700 hover:bg-emerald-50 hover:text-emerald-800"
            disabled={saving}
            onClick={onToggleActive}
          >
            <UserCheck aria-hidden />
            Enable
          </Button>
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
          {saving ? "Saving..." : "Save changes"}
        </Button>
      </DialogFooter>
    </form>
  );
}
