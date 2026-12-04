"use client";

import { useState } from "react";
import { Check, Copy, KeyRound, Wand2 } from "lucide-react";
import { toast } from "sonner";

import { PasswordInput } from "@/components/password-input";
import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { generatePassword } from "@/lib/password";
import { MIN_PASSWORD_LENGTH } from "@/lib/roles";

/** Why a new password + confirmation cannot be used yet (null = fine). */
export function newPasswordError(password: string, confirm: string): string | null {
  if (password.length < MIN_PASSWORD_LENGTH) {
    return `The password needs at least ${MIN_PASSWORD_LENGTH} characters.`;
  }
  if (password !== confirm) return "The two passwords do not match.";
  return null;
}

interface NewPasswordFieldsProps {
  idPrefix: string;
  password: string;
  confirm: string;
  onPasswordChange: (value: string) => void;
  onConfirmChange: (value: string) => void;
  /** Show the length / match messages even for untouched fields (after a submit attempt). */
  showErrors: boolean;
  disabled?: boolean;
  label?: string;
}

/** Password + confirm, with a "Generate" button that fills both and shows the password once. */
export function NewPasswordFields({
  idPrefix,
  password,
  confirm,
  onPasswordChange,
  onConfirmChange,
  showErrors,
  disabled,
  label = "Password",
}: NewPasswordFieldsProps) {
  const [generated, setGenerated] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const passwordId = `${idPrefix}-password`;
  const confirmId = `${idPrefix}-confirm`;
  const hintId = `${idPrefix}-password-hint`;
  const confirmHintId = `${idPrefix}-confirm-hint`;

  const tooShort = password.length < MIN_PASSWORD_LENGTH;
  const showLength = tooShort && (showErrors || password.length > 0);
  const mismatch = password !== confirm;
  const showMismatch = mismatch && (showErrors || confirm.length > 0);

  function handleGenerate() {
    const value = generatePassword();
    onPasswordChange(value);
    onConfirmChange(value);
    setGenerated(value);
    setCopied(false);
  }

  function handleManualChange(value: string, apply: (v: string) => void) {
    apply(value);
    setGenerated(null);
  }

  async function handleCopy() {
    if (!generated) return;
    try {
      await navigator.clipboard.writeText(generated);
      setCopied(true);
      toast.success("Password copied");
    } catch {
      toast.error("Could not copy. Select the password and copy it by hand.");
    }
  }

  return (
    <div className="flex flex-col gap-4">
      <div className="flex flex-col gap-2">
        <div className="flex items-center justify-between gap-2">
          <Label htmlFor={passwordId}>{label}</Label>
          <Button
            type="button"
            variant="ghost"
            size="xs"
            onClick={handleGenerate}
            disabled={disabled}
            className="text-slate-600"
          >
            <Wand2 aria-hidden />
            Generate
          </Button>
        </div>
        <PasswordInput
          id={passwordId}
          autoComplete="new-password"
          value={password}
          onChange={(e) => handleManualChange(e.target.value, onPasswordChange)}
          disabled={disabled}
          aria-invalid={showLength ? true : undefined}
          aria-describedby={hintId}
        />
        <p id={hintId} className={showLength ? "text-xs text-red-600" : "text-xs text-slate-500"}>
          At least {MIN_PASSWORD_LENGTH} characters.
        </p>
      </div>

      {generated && (
        <div
          role="status"
          className="flex flex-col gap-2 rounded-lg border border-emerald-200 bg-emerald-50 p-3"
        >
          <p className="flex items-center gap-1.5 text-xs font-medium text-emerald-800">
            <KeyRound className="size-3.5" aria-hidden />
            New password. Copy it now and give it to the person; it is shown only once.
          </p>
          <div className="flex items-center gap-2">
            <code className="min-w-0 flex-1 truncate rounded-md border border-emerald-200 bg-white px-2 py-1 font-mono text-sm text-slate-900 select-all">
              {generated}
            </code>
            <Button
              type="button"
              variant="outline"
              size="sm"
              className="bg-white"
              onClick={handleCopy}
              disabled={disabled}
            >
              {copied ? <Check aria-hidden /> : <Copy aria-hidden />}
              {copied ? "Copied" : "Copy"}
            </Button>
          </div>
        </div>
      )}

      <div className="flex flex-col gap-2">
        <Label htmlFor={confirmId}>Confirm password</Label>
        <PasswordInput
          id={confirmId}
          autoComplete="new-password"
          value={confirm}
          onChange={(e) => handleManualChange(e.target.value, onConfirmChange)}
          disabled={disabled}
          aria-invalid={showMismatch ? true : undefined}
          aria-describedby={showMismatch ? confirmHintId : undefined}
        />
        {showMismatch && (
          <p id={confirmHintId} className="text-xs text-red-600">
            The two passwords do not match.
          </p>
        )}
      </div>
    </div>
  );
}
