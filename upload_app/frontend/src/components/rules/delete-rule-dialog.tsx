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
import type { BusinessRule } from "@/lib/types";

/** Confirmation before a rule (its dbt test file) is deleted. */
export function DeleteRuleDialog({
  rule,
  open,
  onOpenChange,
  onDeleted,
}: {
  rule: BusinessRule | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onDeleted: (rule: BusinessRule) => void;
}) {
  return (
    <AlertDialog open={open} onOpenChange={onOpenChange}>
      <AlertDialogContent>
        {rule && (
          <DeleteBody
            rule={rule}
            onDone={() => {
              onDeleted(rule);
              onOpenChange(false);
            }}
          />
        )}
      </AlertDialogContent>
    </AlertDialog>
  );
}

function DeleteBody({ rule, onDone }: { rule: BusinessRule; onDone: () => void }) {
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function handleConfirm() {
    setSaving(true);
    setError(null);
    try {
      await api.ruleDelete(rule.name);
      toast.success(`Rule ${rule.rule_id} deleted`);
      onDone();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not delete the rule.");
      setSaving(false);
    }
  }

  return (
    <>
      <AlertDialogHeader>
        <AlertDialogTitle>Delete rule {rule.rule_id}?</AlertDialogTitle>
        <AlertDialogDescription>
          <span className="font-medium text-slate-900">{rule.description}</span> will no longer be
          checked: its dbt test file is removed. To pause the rule instead, switch “Enabled” off.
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
          Delete rule
        </Button>
      </AlertDialogFooter>
    </>
  );
}
