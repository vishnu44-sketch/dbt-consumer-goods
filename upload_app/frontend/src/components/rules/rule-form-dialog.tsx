"use client";

import { useEffect, useMemo, useState } from "react";
import {
  AlertCircle,
  AlertTriangle,
  CheckCircle2,
  ChevronRight,
  Loader2,
  Play,
  RefreshCw,
  Save,
  X,
} from "lucide-react";
import { toast } from "sonner";

import { Alert, AlertDescription } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Collapsible, CollapsibleContent, CollapsibleTrigger } from "@/components/ui/collapsible";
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
import {
  Select,
  SelectContent,
  SelectGroup,
  SelectItem,
  SelectLabel,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Skeleton } from "@/components/ui/skeleton";
import { api, ApiError } from "@/lib/api";
import { cn } from "@/lib/utils";
import type {
  BusinessRule,
  RuleCell,
  RuleColumn,
  RuleInput,
  RuleLayer,
  RuleOptions,
  RuleParams,
  RulePreview,
  RuleSeverity,
  RuleType,
} from "@/lib/types";

import { formatNumber } from "./rule-style";

const CONDITION_EXAMPLES = [
  "ship_date >= order_date",
  "qty > 0 and unit_price > 0",
  "upper(is_active) in ('Y', 'N')",
  "nvl(qty_rejected, 0) <= qty_produced",
];

interface RuleFormDialogProps {
  /** null = add a new rule; a rule = edit it */
  rule: BusinessRule | null;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onSaved: (rule: BusinessRule) => void;
}

export function RuleFormDialog({ rule, open, onOpenChange, onSaved }: RuleFormDialogProps) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange}>
      <DialogContent className="max-h-[calc(100dvh-2rem)] overflow-y-auto sm:max-w-2xl">
        {/* inside the content: the form state resets every time the dialog opens */}
        <RuleForm
          rule={rule}
          onSaved={(saved) => {
            onSaved(saved);
            onOpenChange(false);
          }}
        />
      </DialogContent>
    </Dialog>
  );
}

function Field({
  id,
  label,
  hint,
  error,
  className,
  children,
}: {
  id: string;
  label: string;
  hint?: React.ReactNode;
  error?: string | null;
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <div className={cn("flex min-w-0 flex-col gap-2", className)}>
      <Label htmlFor={id}>{label}</Label>
      {children}
      {(error || hint) && (
        <p id={`${id}-hint`} className={cn("text-xs", error ? "text-red-600" : "text-slate-500")}>
          {error || hint}
        </p>
      )}
    </div>
  );
}

function ColumnSelect({
  id,
  columns,
  value,
  onChange,
  disabled,
  invalid,
  placeholder = "Choose a column",
}: {
  id: string;
  columns: RuleColumn[];
  value: string;
  onChange: (value: string) => void;
  disabled?: boolean;
  invalid?: boolean;
  placeholder?: string;
}) {
  return (
    <Select value={value} onValueChange={onChange} disabled={disabled || columns.length === 0}>
      <SelectTrigger id={id} className="w-full bg-white font-mono text-xs" aria-invalid={invalid || undefined}>
        <SelectValue placeholder={<span className="font-sans text-sm">{placeholder}</span>} />
      </SelectTrigger>
      <SelectContent position="popper" className="max-h-72 w-(--radix-select-trigger-width)">
        {columns.map((c) => (
          <SelectItem key={c.name} value={c.name} className="font-mono text-xs">
            {c.name}
            {c.type && <span className="font-sans text-[11px] text-muted-foreground">{c.type}</span>}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}

/** Allowed values as chips: Enter or a comma adds the typed value. */
function ValuesInput({
  id,
  values,
  onChange,
  numeric,
  disabled,
  invalid,
}: {
  id: string;
  values: string[];
  onChange: (values: string[]) => void;
  numeric: boolean;
  disabled?: boolean;
  invalid?: boolean;
}) {
  const [draft, setDraft] = useState("");

  function add(text: string) {
    const parts = text
      .split(",")
      .map((p) => p.trim())
      .filter((p) => p !== "" && !values.includes(p));
    if (parts.length > 0) onChange([...values, ...Array.from(new Set(parts))]);
    setDraft("");
  }

  return (
    <div
      className={cn(
        "flex min-h-8 flex-wrap items-center gap-1.5 rounded-lg border border-input bg-white px-1.5 py-1 focus-within:border-ring focus-within:ring-3 focus-within:ring-ring/50",
        invalid && "border-destructive ring-3 ring-destructive/20",
        disabled && "opacity-50",
      )}
    >
      {values.map((value) => (
        <span
          key={value}
          className="inline-flex h-6 items-center gap-1 rounded-md border border-slate-200 bg-slate-50 pr-0.5 pl-2 font-mono text-xs text-slate-800"
        >
          {value}
          <button
            type="button"
            onClick={() => onChange(values.filter((v) => v !== value))}
            disabled={disabled}
            aria-label={`Remove ${value}`}
            className="flex size-4 items-center justify-center rounded text-slate-400 outline-none hover:bg-slate-200 hover:text-slate-700 focus-visible:ring-2 focus-visible:ring-slate-900/20"
          >
            <X className="size-3" aria-hidden />
          </button>
        </span>
      ))}
      <input
        id={id}
        value={draft}
        inputMode={numeric ? "decimal" : undefined}
        onChange={(e) => (e.target.value.includes(",") ? add(e.target.value) : setDraft(e.target.value))}
        onKeyDown={(e) => {
          if (e.key === "Enter") {
            e.preventDefault();
            add(draft);
          } else if (e.key === "Backspace" && draft === "" && values.length > 0) {
            onChange(values.slice(0, -1));
          }
        }}
        onBlur={() => add(draft)}
        disabled={disabled}
        autoComplete="off"
        spellCheck={false}
        placeholder={values.length === 0 ? "Type a value and press Enter" : "Add another"}
        aria-describedby={`${id}-hint`}
        className="h-6 min-w-32 flex-1 bg-transparent px-1 text-sm outline-none placeholder:text-muted-foreground"
      />
    </div>
  );
}

function cellText(value: RuleCell | undefined): React.ReactNode {
  if (value === null || value === undefined || value === "") {
    return <span className="italic text-slate-400">empty</span>;
  }
  return String(value);
}

function PreviewResult({ preview, severity }: { preview: RulePreview; severity: RuleSeverity }) {
  const clean = preview.bad_rows === 0;
  const tone = clean
    ? "border-emerald-200 bg-emerald-50 text-emerald-900"
    : severity === "warn"
      ? "border-amber-200 bg-amber-50 text-amber-900"
      : "border-red-200 bg-red-50 text-red-900";
  const Icon = clean ? CheckCircle2 : AlertTriangle;
  const columns =
    preview.columns.length > 0 ? preview.columns : Object.keys(preview.sample[0] ?? {});

  return (
    <div className="space-y-3" role="status" aria-live="polite">
      <div className={cn("flex items-start gap-2.5 rounded-lg border px-3 py-2.5", tone)}>
        <Icon className="mt-0.5 size-4 shrink-0" aria-hidden />
        <div className="min-w-0 text-sm">
          <p className="font-semibold">
            {formatNumber(preview.bad_rows)} of {formatNumber(preview.total_rows)} rows{" "}
            {preview.bad_rows === 1 ? "breaks" : "break"} this rule
          </p>
          <p className="mt-0.5 text-xs opacity-80">
            {clean
              ? "The rule would PASS on the data that is loaded now."
              : severity === "warn"
                ? "The rule would report these rows as a warning."
                : "The rule would FAIL on the data that is loaded now."}
          </p>
        </div>
      </div>

      {preview.sample.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-slate-600">
            {preview.sample.length < preview.bad_rows
              ? `First ${preview.sample.length} bad rows`
              : "The bad rows"}
          </p>
          <div className="max-h-56 overflow-auto rounded-lg border border-slate-200">
            <table className="w-full text-left text-xs">
              <thead className="sticky top-0 bg-slate-50 text-slate-500">
                <tr>
                  {columns.map((c) => (
                    <th key={c} className="px-2 py-1.5 font-mono font-medium whitespace-nowrap">
                      {c}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {preview.sample.map((row, i) => (
                  <tr key={i}>
                    {columns.map((c) => (
                      <td key={c} className="max-w-48 truncate px-2 py-1 whitespace-nowrap text-slate-700">
                        {cellText(row[c])}
                      </td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}

      <Collapsible>
        <CollapsibleTrigger className="group flex items-center gap-1 rounded text-xs font-medium text-slate-600 outline-none hover:text-slate-900 focus-visible:ring-3 focus-visible:ring-slate-900/15">
          <ChevronRight className="size-3.5 transition-transform group-data-[state=open]:rotate-90" aria-hidden />
          Generated SQL
        </CollapsibleTrigger>
        <CollapsibleContent>
          <pre className="mt-2 overflow-x-auto rounded-lg border border-slate-200 bg-slate-950 p-3 font-mono text-xs leading-relaxed text-slate-100">
            {preview.sql}
          </pre>
        </CollapsibleContent>
      </Collapsible>
    </div>
  );
}

function text(value: string | number | undefined): string {
  return value === undefined || value === null ? "" : String(value);
}

function RuleForm({ rule, onSaved }: { rule: BusinessRule | null; onSaved: (rule: BusinessRule) => void }) {
  const editing = rule !== null;

  const [options, setOptions] = useState<RuleOptions | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [optionsKey, setOptionsKey] = useState(0);

  const [layer, setLayer] = useState<RuleLayer>(rule?.layer || "silver");
  const [table, setTable] = useState(rule?.table ?? "");
  const [column, setColumn] = useState(rule?.column ?? "");
  const [ruleType, setRuleType] = useState<RuleType>(rule?.rule_type ?? "not_null");
  const [min, setMin] = useState(text(rule?.params?.min));
  const [max, setMax] = useState(text(rule?.params?.max));
  const [values, setValues] = useState<string[]>((rule?.params?.values ?? []).map(String));
  const [toTable, setToTable] = useState(rule?.params?.to_table ?? "");
  const [toColumn, setToColumn] = useState(rule?.params?.to_column ?? "");
  const [condition, setCondition] = useState(rule?.params?.condition ?? "");
  const [description, setDescription] = useState(rule?.description ?? "");
  const [severity, setSeverity] = useState<RuleSeverity>(rule?.severity ?? "error");

  const [preview, setPreview] = useState<{ key: string; result: RulePreview } | null>(null);
  const [previewing, setPreviewing] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [checked, setChecked] = useState(false); // Preview was pressed: show the missing fields
  const [submitted, setSubmitted] = useState(false);

  // Load the tables, columns and rule types. State is only set in the async callbacks.
  useEffect(() => {
    let cancelled = false;
    api.ruleOptions().then(
      (data) => {
        if (cancelled) return;
        setOptions(data);
        setLoadError(null);
      },
      (err: unknown) => {
        if (cancelled) return;
        setLoadError(err instanceof Error ? err.message : "Could not load the tables.");
      },
    );
    return () => {
      cancelled = true;
    };
  }, [optionsKey]);

  const allTables = useMemo(() => (options?.layers ?? []).flatMap((l) => l.tables), [options]);
  const layerTables = options?.layers.find((l) => l.id === layer)?.tables ?? [];
  const tableInfo = layerTables.find((t) => t.name === table);
  const columns = tableInfo?.columns ?? [];
  const columnInfo = columns.find((c) => c.name === column);
  const typeInfo = options?.rule_types.find((t) => t.id === ruleType);
  const needsColumn = typeInfo?.needs_column ?? ruleType !== "custom";
  const otherColumns = allTables.find((t) => t.name === toTable)?.columns ?? [];
  const kind = columnInfo?.kind ?? "text";
  const ruleId = editing ? rule.rule_id : (options?.next_rule_id ?? "");
  const busy = previewing || saving;

  // what is still missing before the rule can be previewed (first problem per field)
  const problems = {
    table: tableInfo ? null : "Choose a table.",
    column: !needsColumn || columnInfo ? null : "Choose the column the rule checks.",
    params:
      ruleType === "between"
        ? !columnInfo || kind === "number" || kind === "date"
          ? min.trim() === "" && max.trim() === ""
            ? "Enter a minimum, a maximum or both."
            : null
          : "A min / max rule needs a number or date column."
        : ruleType === "accepted_values"
          ? values.length === 0
            ? "Enter at least one allowed value."
            : null
          : ruleType === "relationships"
            ? toTable === "" || toColumn === ""
              ? "Choose the other table and its column."
              : null
            : ruleType === "custom"
              ? condition.trim() === ""
                ? "Enter the condition."
                : null
              : null,
  };
  const incomplete = Boolean(problems.table || problems.column || problems.params);

  function params(): RuleParams {
    const value = (raw: string) => (kind === "number" && raw.trim() !== "" && Number.isFinite(Number(raw)) ? Number(raw) : raw.trim());
    switch (ruleType) {
      case "between":
        return {
          ...(min.trim() !== "" ? { min: value(min) } : {}),
          ...(max.trim() !== "" ? { max: value(max) } : {}),
        };
      case "accepted_values":
        return { values: values.map(value) };
      case "relationships":
        return { to_table: toTable, to_column: toColumn };
      case "custom":
        return { condition: condition.trim() };
      default:
        return {};
    }
  }

  function input(): RuleInput {
    return {
      ...(editing ? {} : { rule_id: ruleId }),
      table,
      column: needsColumn ? column : null,
      rule_type: ruleType,
      params: params(),
      description: description.trim(),
      severity,
    };
  }

  // the preview belongs to exactly these inputs; any change makes it stale
  const previewKey = JSON.stringify([table, needsColumn ? column : null, ruleType, params()]);
  const previewed = preview !== null && preview.key === previewKey;
  const descriptionMissing = description.trim() === "";

  async function handlePreview() {
    setChecked(true);
    if (incomplete) return;
    setPreviewing(true);
    setError(null);
    const key = previewKey;
    try {
      const result = await api.rulePreview(input());
      setPreview({ key, result });
    } catch (err) {
      setPreview(null);
      setError(err instanceof Error ? err.message : "Could not preview the rule.");
    } finally {
      setPreviewing(false);
    }
  }

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setSubmitted(true);
    if (!previewed || descriptionMissing) return;
    setSaving(true);
    setError(null);
    try {
      const saved = editing ? await api.ruleUpdate(rule.name, input()) : await api.ruleCreate(input());
      toast.success(`Rule ${saved.rule_id} saved - it will run with the next dbt test`);
      onSaved(saved);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save the rule.");
      // someone else took the id meanwhile: fetch the next free one
      if (err instanceof ApiError && err.status === 409) setOptionsKey((k) => k + 1);
      setSaving(false);
    }
  }

  const header = (
    <DialogHeader>
      <DialogTitle>{editing ? `Edit rule ${rule.rule_id}` : "Add rule"}</DialogTitle>
      <DialogDescription>
        Describe what good data looks like. The rule is saved as a dbt test file and reports the rows
        that break it.
      </DialogDescription>
    </DialogHeader>
  );

  if (loadError && !options) {
    return (
      <div className="grid gap-4">
        {header}
        <Alert variant="destructive" className="border-red-200 bg-red-50">
          <AlertCircle aria-hidden />
          <AlertDescription>
            <p>{loadError}</p>
            <Button
              variant="outline"
              size="sm"
              className="mt-2 bg-white"
              onClick={() => {
                setLoadError(null);
                setOptionsKey((k) => k + 1);
              }}
            >
              <RefreshCw aria-hidden />
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      </div>
    );
  }

  if (!options) {
    return (
      <div className="grid gap-4" aria-busy>
        {header}
        <Skeleton className="h-8 w-full" />
        <Skeleton className="h-8 w-full" />
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-20 w-full" />
      </div>
    );
  }

  const inputType = kind === "date" ? "date" : kind === "number" ? "number" : "text";

  return (
    <form onSubmit={handleSubmit} noValidate className="grid min-w-0 gap-4">
      {header}

      <div className="grid gap-4 sm:grid-cols-[7rem_9rem_minmax(0,1fr)]">
        <Field id="rule-id" label="Rule id">
          <Input id="rule-id" value={ruleId} readOnly tabIndex={-1} className="bg-slate-50 font-mono" />
        </Field>

        <Field id="rule-layer" label="Layer">
          <Select
            value={layer}
            onValueChange={(v) => {
              setLayer(v as RuleLayer);
              setTable("");
              setColumn("");
            }}
            disabled={busy || editing}
          >
            <SelectTrigger id="rule-layer" className="w-full bg-white">
              <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper" className="w-(--radix-select-trigger-width)">
              {options.layers.map((l) => (
                <SelectItem key={l.id} value={l.id}>
                  {l.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>

        <Field id="rule-table" label="Table" error={checked ? problems.table : null}>
          <Select
            value={table}
            onValueChange={(v) => {
              setTable(v);
              setColumn("");
            }}
            disabled={busy || layerTables.length === 0}
          >
            <SelectTrigger
              id="rule-table"
              className="w-full bg-white font-mono text-xs"
              aria-invalid={(checked && problems.table !== null) || undefined}
            >
              <SelectValue
                placeholder={
                  <span className="font-sans text-sm">
                    {layerTables.length === 0 ? "No tables in this layer" : "Choose a table"}
                  </span>
                }
              />
            </SelectTrigger>
            <SelectContent position="popper" className="max-h-72 w-(--radix-select-trigger-width)">
              {layerTables.map((t) => (
                <SelectItem key={t.name} value={t.name} className="font-mono text-xs">
                  {t.name}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      </div>

      <div className="grid gap-4 sm:grid-cols-2">
        <Field id="rule-type" label="Rule type" hint={typeInfo?.help}>
          <Select value={ruleType} onValueChange={(v) => setRuleType(v as RuleType)} disabled={busy}>
            <SelectTrigger id="rule-type" className="w-full bg-white" aria-describedby="rule-type-hint">
              <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper" className="w-(--radix-select-trigger-width)">
              {options.rule_types.map((t) => (
                <SelectItem key={t.id} value={t.id}>
                  {t.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>

        {needsColumn && (
          <Field
            id="rule-column"
            label="Column"
            error={checked ? problems.column : null}
            hint={tableInfo ? undefined : "Choose a table first."}
          >
            <ColumnSelect
              id="rule-column"
              columns={columns}
              value={column}
              onChange={setColumn}
              disabled={busy}
              invalid={checked && problems.column !== null}
            />
          </Field>
        )}
      </div>

      {ruleType === "between" && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field id="rule-min" label="Minimum" hint="Leave empty for no lower limit.">
            <Input
              id="rule-min"
              type={inputType}
              step="any"
              value={min}
              onChange={(e) => setMin(e.target.value)}
              disabled={busy}
              placeholder={kind === "date" ? undefined : "e.g. 0"}
              aria-invalid={(checked && problems.params !== null) || undefined}
            />
          </Field>
          <Field
            id="rule-max"
            label="Maximum"
            error={checked ? problems.params : null}
            hint="Leave empty for no upper limit."
          >
            <Input
              id="rule-max"
              type={inputType}
              step="any"
              value={max}
              onChange={(e) => setMax(e.target.value)}
              disabled={busy}
              placeholder={kind === "date" ? undefined : "e.g. 50"}
              aria-invalid={(checked && problems.params !== null) || undefined}
            />
          </Field>
        </div>
      )}

      {ruleType === "accepted_values" && (
        <Field
          id="rule-values"
          label="Allowed values"
          error={checked ? problems.params : null}
          hint="Press Enter or type a comma after each value. Every other value is a bad row."
        >
          <ValuesInput
            id="rule-values"
            values={values}
            onChange={setValues}
            numeric={kind === "number"}
            disabled={busy}
            invalid={checked && problems.params !== null}
          />
        </Field>
      )}

      {ruleType === "relationships" && (
        <div className="grid gap-4 sm:grid-cols-2">
          <Field id="rule-to-table" label="Other table" hint="Where the value must exist.">
            <Select
              value={toTable}
              onValueChange={(v) => {
                setToTable(v);
                setToColumn("");
              }}
              disabled={busy}
            >
              <SelectTrigger
                id="rule-to-table"
                className="w-full bg-white font-mono text-xs"
                aria-invalid={(checked && toTable === "") || undefined}
              >
                <SelectValue placeholder={<span className="font-sans text-sm">Choose a table</span>} />
              </SelectTrigger>
              <SelectContent position="popper" className="max-h-72 w-(--radix-select-trigger-width)">
                {options.layers
                  .filter((l) => l.tables.length > 0)
                  .map((l) => (
                    <SelectGroup key={l.id}>
                      <SelectLabel>{l.name}</SelectLabel>
                      {l.tables.map((t) => (
                        <SelectItem key={t.name} value={t.name} className="font-mono text-xs">
                          {t.name}
                        </SelectItem>
                      ))}
                    </SelectGroup>
                  ))}
              </SelectContent>
            </Select>
          </Field>
          <Field id="rule-to-column" label="Column in the other table" error={checked ? problems.params : null}>
            <ColumnSelect
              id="rule-to-column"
              columns={otherColumns}
              value={toColumn}
              onChange={setToColumn}
              disabled={busy}
              invalid={checked && problems.params !== null}
            />
          </Field>
        </div>
      )}

      {ruleType === "custom" && (
        <Field
          id="rule-condition"
          label="Condition that must be true for a good row"
          error={checked ? problems.params : null}
          hint={
            <>
              Use the columns of the table
              {columns.length > 0 && (
                <>
                  {" "}
                  (<span className="font-mono">{columns.map((c) => c.name).join(", ")}</span>)
                </>
              )}
              , values and operators. Not allowed: semicolons, comments and words like select or
              delete. Max 500 characters.
            </>
          }
        >
          <textarea
            id="rule-condition"
            value={condition}
            onChange={(e) => setCondition(e.target.value)}
            disabled={busy}
            rows={3}
            maxLength={500}
            spellCheck={false}
            placeholder="e.g. ship_date >= order_date"
            aria-invalid={(checked && problems.params !== null) || undefined}
            aria-describedby="rule-condition-hint"
            className="w-full min-w-0 rounded-lg border border-input bg-white px-2.5 py-1.5 font-mono text-xs leading-relaxed outline-none transition-colors placeholder:font-sans placeholder:text-sm placeholder:text-muted-foreground focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 disabled:cursor-not-allowed disabled:opacity-50 aria-invalid:border-destructive aria-invalid:ring-3 aria-invalid:ring-destructive/20"
          />
          <div className="flex flex-wrap items-center gap-1.5 text-xs text-slate-500">
            Examples:
            {CONDITION_EXAMPLES.map((example) => (
              <button
                key={example}
                type="button"
                onClick={() => setCondition(example)}
                disabled={busy}
                className="rounded-md border border-slate-200 bg-slate-50 px-1.5 py-0.5 font-mono text-[11px] text-slate-700 outline-none hover:border-slate-300 hover:bg-slate-100 focus-visible:ring-3 focus-visible:ring-slate-900/15"
              >
                {example}
              </button>
            ))}
          </div>
        </Field>
      )}

      <div className="grid gap-4 sm:grid-cols-[minmax(0,1fr)_11rem]">
        <Field
          id="rule-description"
          label="Description"
          error={submitted && descriptionMissing ? "Describe the rule in one sentence." : null}
          hint="Shown in the rule list and the test summary."
        >
          <Input
            id="rule-description"
            value={description}
            onChange={(e) => setDescription(e.target.value)}
            disabled={saving}
            maxLength={200}
            autoComplete="off"
            placeholder="e.g. Discount must not be more than 50%"
            aria-invalid={(submitted && descriptionMissing) || undefined}
            aria-describedby="rule-description-hint"
          />
        </Field>

        <Field
          id="rule-severity"
          label="Severity"
          hint={options.severities.find((s) => s.id === severity)?.help}
        >
          <Select value={severity} onValueChange={(v) => setSeverity(v as RuleSeverity)} disabled={saving}>
            <SelectTrigger id="rule-severity" className="w-full bg-white" aria-describedby="rule-severity-hint">
              <SelectValue />
            </SelectTrigger>
            <SelectContent position="popper" className="w-(--radix-select-trigger-width)">
              {options.severities.map((s) => (
                <SelectItem key={s.id} value={s.id}>
                  {s.id === "error" ? "Error = must pass" : s.label}
                </SelectItem>
              ))}
            </SelectContent>
          </Select>
        </Field>
      </div>

      <div aria-live="assertive" aria-atomic="true">
        {error && (
          <Alert variant="destructive" className="border-red-200 bg-red-50">
            <AlertCircle aria-hidden />
            <AlertDescription>{error}</AlertDescription>
          </Alert>
        )}
      </div>

      {previewed && preview && <PreviewResult preview={preview.result} severity={severity} />}

      <DialogFooter className="items-center">
        <p className="mr-auto text-xs text-slate-500">
          {previewed
            ? "Preview done - you can save the rule."
            : preview
              ? "The rule changed - preview it again to save."
              : "Preview the rule to see how many rows break it, then save."}
        </p>
        <DialogClose asChild>
          <Button type="button" variant="outline" disabled={saving}>
            Cancel
          </Button>
        </DialogClose>
        <Button type="button" variant="outline" onClick={handlePreview} disabled={busy}>
          {previewing ? <Loader2 className="animate-spin" aria-hidden /> : <Play aria-hidden />}
          {previewing ? "Checking..." : "Preview"}
        </Button>
        <Button type="submit" disabled={!previewed || busy}>
          {saving ? <Loader2 className="animate-spin" aria-hidden /> : <Save aria-hidden />}
          {saving ? "Saving..." : "Save rule"}
        </Button>
      </DialogFooter>
    </form>
  );
}
