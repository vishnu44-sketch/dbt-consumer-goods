"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { CircleAlert, Info, Plus, RefreshCw } from "lucide-react";
import { toast } from "sonner";

import { useAuth } from "@/components/auth-provider";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import { isAdmin } from "@/lib/roles";
import { cn } from "@/lib/utils";
import type { BusinessRule } from "@/lib/types";

import { DeleteRuleDialog } from "./delete-rule-dialog";
import { RuleFormDialog } from "./rule-form-dialog";
import { resultText, TYPE_LABELS } from "./rule-style";
import { RulesFilters, type LayerFilter, type ResultFilter } from "./rules-filters";
import { RulesTable, type RuleAction } from "./rules-table";
import { ViewSqlDialog } from "./view-sql-dialog";

type DialogKind = "add" | RuleAction;

function byRule(a: BusinessRule, b: BusinessRule): number {
  return a.rule_id.localeCompare(b.rule_id) || a.name.localeCompare(b.name);
}

function matchesResult(rule: BusinessRule, filter: ResultFilter): boolean {
  const status = rule.last_result.status;
  if (filter === "ALL") return true;
  if (filter === "pass") return status === "pass";
  if (filter === "not_run") return status === "not_run";
  return status === "warn" || status === "fail" || status === "error";
}

export function RulesView() {
  const { user } = useAuth();
  const canEdit = isAdmin(user?.role);

  const [rules, setRules] = useState<BusinessRule[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [search, setSearch] = useState("");
  const [layer, setLayer] = useState<LayerFilter>("ALL");
  const [result, setResult] = useState<ResultFilter>("ALL");

  // `target` is kept after a dialog closes, so its content does not vanish during the animation.
  const [dialog, setDialog] = useState<DialogKind | null>(null);
  const [target, setTarget] = useState<BusinessRule | null>(null);
  const [busyNames, setBusyNames] = useState<ReadonlySet<string>>(new Set());

  // Load (and reload when reloadKey changes). State is only set in the async callbacks.
  useEffect(() => {
    let cancelled = false;
    api.rules().then(
      (data) => {
        if (cancelled) return;
        setRules([...data].sort(byRule));
        setError(null);
        setLoading(false);
      },
      (err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Could not load the rules.");
        setLoading(false);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const refresh = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadKey((k) => k + 1);
  }, []);

  const clearFilters = useCallback(() => {
    setSearch("");
    setLayer("ALL");
    setResult("ALL");
  }, []);

  const upsert = useCallback((changed: BusinessRule) => {
    setRules((current) =>
      [...(current ?? []).filter((r) => r.name !== changed.name), changed].sort(byRule),
    );
  }, []);

  const remove = useCallback((deleted: BusinessRule) => {
    setRules((current) => (current ?? []).filter((r) => r.name !== deleted.name));
  }, []);

  const openDialog = useCallback((kind: DialogKind, rule: BusinessRule | null) => {
    setTarget(rule);
    setDialog(kind);
  }, []);

  const onOpenChange = useCallback((open: boolean) => {
    if (!open) setDialog(null);
  }, []);

  const toggle = useCallback(
    async (rule: BusinessRule, enabled: boolean) => {
      setBusyNames((names) => new Set(names).add(rule.name));
      try {
        upsert(await api.ruleSetEnabled(rule.name, enabled));
        toast.success(
          enabled ? `Rule ${rule.rule_id} switched on` : `Rule ${rule.rule_id} switched off`,
          {
            description: enabled
              ? "It runs again with the next dbt test."
              : "dbt skips it from the next run on.",
          },
        );
      } catch (err) {
        toast.error(err instanceof Error ? err.message : "Could not change the rule.");
      } finally {
        setBusyNames((names) => {
          const next = new Set(names);
          next.delete(rule.name);
          return next;
        });
      }
    },
    [upsert],
  );

  const all = useMemo(() => rules ?? [], [rules]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return all.filter(
      (r) =>
        (layer === "ALL" || r.layer === layer) &&
        matchesResult(r, result) &&
        (q === "" ||
          [r.rule_id, r.description, r.table, r.column ?? "", TYPE_LABELS[r.rule_type], resultText(r.last_result)]
            .join(" ")
            .toLowerCase()
            .includes(q)),
    );
  }, [all, search, layer, result]);

  const filtered = search.trim() !== "" || layer !== "ALL" || result !== "ALL";
  const firstLoad = loading && rules === null;
  const failedEmpty = error !== null && rules === null;
  const enabledCount = all.filter((r) => r.enabled).length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Business rules</h1>
          <p className="mt-1 text-sm text-slate-500">
            Rules are saved as dbt test files and run with every dbt test.
          </p>
        </div>
        <div className="flex gap-2 self-start sm:self-auto">
          <Button
            variant="outline"
            className="bg-white"
            onClick={refresh}
            disabled={loading}
            aria-label="Refresh the rule list"
          >
            <RefreshCw className={cn(loading && "animate-spin")} aria-hidden />
            <span className="hidden sm:inline">{loading ? "Refreshing" : "Refresh"}</span>
          </Button>
          {canEdit && (
            <Button onClick={() => openDialog("add", null)}>
              <Plus aria-hidden />
              Add rule
            </Button>
          )}
        </div>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl border border-sky-200 bg-sky-50 px-4 py-3 text-sm text-sky-900">
        <Info className="mt-0.5 size-4 shrink-0 text-sky-600" aria-hidden />
        <p>A rule reports bad rows (pass / fail). It runs on the next pipeline run.</p>
      </div>

      {error && (
        <Alert variant="destructive" className="border-red-200 bg-red-50">
          <CircleAlert />
          <AlertTitle>Could not load the rules</AlertTitle>
          <AlertDescription>
            <p>{error}</p>
            <Button
              variant="outline"
              size="sm"
              className="mt-2 bg-white"
              onClick={refresh}
              disabled={loading}
            >
              <RefreshCw className={cn(loading && "animate-spin")} aria-hidden />
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {!failedEmpty && (
        <div className="space-y-3">
          <RulesFilters
            search={search}
            onSearchChange={setSearch}
            layer={layer}
            onLayerChange={setLayer}
            result={result}
            onResultChange={setResult}
            onClear={clearFilters}
            disabled={firstLoad}
          />

          <Card
            className={cn("gap-0 py-0 transition-opacity", loading && !firstLoad && "opacity-60")}
            aria-busy={loading}
          >
            <RulesTable
              rules={visible}
              loading={firstLoad}
              filtered={filtered}
              canEdit={canEdit}
              busyNames={busyNames}
              onToggle={toggle}
              onAction={openDialog}
              onClearFilters={clearFilters}
            />
          </Card>

          {!firstLoad && all.length > 0 && (
            <p className="text-xs text-slate-500">
              Showing {visible.length} of {all.length} {all.length === 1 ? "rule" : "rules"} (
              {enabledCount} enabled)
            </p>
          )}
        </div>
      )}

      <ViewSqlDialog rule={target} open={dialog === "sql"} onOpenChange={onOpenChange} />
      {canEdit && (
        <>
          <RuleFormDialog
            // "add" opens with target = null; kept while the dialog closes, so the title does not flip
            rule={target}
            open={dialog === "add" || dialog === "edit"}
            onOpenChange={onOpenChange}
            onSaved={upsert}
          />
          <DeleteRuleDialog
            rule={target}
            open={dialog === "delete"}
            onOpenChange={onOpenChange}
            onDeleted={remove}
          />
        </>
      )}
    </div>
  );
}
