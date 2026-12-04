"use client";

import { useState } from "react";
import { AlertCircle, Loader2, UserPlus } from "lucide-react";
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
import { api, ApiError } from "@/lib/api";
import { ROLE_INFO, USERNAME_PATTERN } from "@/lib/roles";
import type { AdminUser, Role } from "@/lib/types";

import { NewPasswordFields, newPasswordError } from "./new-password-fields";
import { RoleSelect } from "./role-select";

interface AddUserDialogProps {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onCreated: (user: AdminUser) => void;
}

export function AddUserDialog({ open, onOpenChange, onCreated }: AddUserDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-lg">
        {/* inside the content: the form state resets every time the dialog opens */}
        <AddUserForm
          onCreated={(user) => {
            onCreated(user);
            onOpenChange(false);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

function AddUserForm({ onCreated }: { onCreated: (user: AdminUser) => void }) {
  const [fullName, setFullName] = useState("");
  const [username, setUsername] = useState("");
  const [role, setRole] = useState<Role>("viewer");
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [submitted, setSubmitted] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [usernameTaken, setUsernameTaken] = useState(false);

  const trimmedName = fullName.trim();
  // the backend stores usernames in lower case (sign-in is case-insensitive)
  const trimmedUsername = username.trim().toLowerCase();
  const nameMissing = trimmedName === "";
  const usernameInvalid = !USERNAME_PATTERN.test(trimmedUsername);
  const showNameError = submitted && nameMissing;
  const showUsernameError = (submitted || trimmedUsername.length > 0) && usernameInvalid;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitted(true);
    if (nameMissing || usernameInvalid || newPasswordError(password, confirm)) return;
    setSaving(true);
    setError(null);
    setUsernameTaken(false);
    try {
      const created = await api.adminCreateUser({
        username: trimmedUsername,
        full_name: trimmedName,
        role,
        password,
      });
      toast.success(`User ${created.username} created`, {
        description: `${created.full_name} can now sign in as ${ROLE_INFO[created.role].label.toLowerCase()}.`,
      });
      onCreated(created);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not create the user.");
      setUsernameTaken(err instanceof ApiError && err.status === 409);
      setSaving(false);
    }
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="grid gap-4">
      <DialogHeader>
        <DialogTitle>Add user</DialogTitle>
        <DialogDescription>
          Create an account and choose what this person can do. Give them the password yourself.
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
        <Label htmlFor="add-full-name">Full name</Label>
        <Input
          id="add-full-name"
          autoComplete="off"
          autoFocus
          value={fullName}
          onChange={(e) => setFullName(e.target.value)}
          disabled={saving}
          placeholder="e.g. Asha Kumar"
          aria-invalid={showNameError ? true : undefined}
          aria-describedby={showNameError ? "add-full-name-hint" : undefined}
        />
        {showNameError && (
          <p id="add-full-name-hint" className="text-xs text-red-600">
            Enter the person&apos;s name.
          </p>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="add-username">Username</Label>
        <Input
          id="add-username"
          autoComplete="off"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          value={username}
          onChange={(e) => {
            setUsername(e.target.value);
            setUsernameTaken(false);
          }}
          disabled={saving}
          placeholder="e.g. asha.kumar"
          className="font-mono"
          aria-invalid={showUsernameError || usernameTaken ? true : undefined}
          aria-describedby="add-username-hint"
        />
        <p
          id="add-username-hint"
          className={
            showUsernameError || usernameTaken ? "text-xs text-red-600" : "text-xs text-slate-500"
          }
        >
          {usernameTaken
            ? "This username is already used. Choose another one."
            : "3-50 characters: letters, digits, dot (.), underscore (_) or dash (-). Saved in lower case; used to sign in."}
        </p>
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="add-role">Role</Label>
        <RoleSelect
          id="add-role"
          value={role}
          onChange={setRole}
          disabled={saving}
          aria-describedby="add-role-hint"
        />
        <p id="add-role-hint" className="text-xs text-slate-500">
          {ROLE_INFO[role].description}.
        </p>
      </div>

      <NewPasswordFields
        idPrefix="add"
        password={password}
        confirm={confirm}
        onPasswordChange={setPassword}
        onConfirmChange={setConfirm}
        showErrors={submitted}
        disabled={saving}
      />

      <DialogFooter>
        <DialogClose asChild>
          <Button type="button" variant="outline" disabled={saving}>
            Cancel
          </Button>
        </DialogClose>
        <Button type="submit" disabled={saving}>
          {saving ? <Loader2 className="animate-spin" aria-hidden /> : <UserPlus aria-hidden />}
          {saving ? "Creating..." : "Create user"}
        </Button>
      </DialogFooter>
    </form>
  );
}
