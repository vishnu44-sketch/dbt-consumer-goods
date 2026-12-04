"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { CircleAlert, RefreshCw } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { UploadLogEntry } from "@/lib/types";

import { LogFilters, type StatusFilter } from "./log-filters";
import { LogStats } from "./log-stats";
import { LogTable } from "./log-table";

const LIMIT = 50;

function newestFirst(a: UploadLogEntry, b: UploadLogEntry): number {
  return b.uploaded_at.localeCompare(a.uploaded_at) || b.id - a.id;
}

export function UploadLogView() {
  const [entries, setEntries] = useState<UploadLogEntry[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [now, setNow] = useState(0);

  const [search, setSearch] = useState("");
  const [status, setStatus] = useState<StatusFilter>("ALL");
  const [source, setSource] = useState<string | null>(null);

  // Load (and reload when reloadKey changes). State is only set in the async callbacks.
  useEffect(() => {
    let cancelled = false;
    api.log(LIMIT).then(
      (data) => {
        if (cancelled) return;
        setEntries([...data].sort(newestFirst));
        setNow(Date.now());
        setError(null);
        setLoading(false);
      },
      (err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Could not load the upload log.");
        setLoading(false);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  // Keep the "2 h ago" labels fresh.
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 60_000);
    return () => clearInterval(id);
  }, []);

  const refresh = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadKey((k) => k + 1);
  }, []);

  const clearFilters = useCallback(() => {
    setSearch("");
    setStatus("ALL");
    setSource(null);
  }, []);

  const all = useMemo(() => entries ?? [], [entries]);

  const sources = useMemo(
    () => Array.from(new Set(all.map((e) => e.source))).sort((a, b) => a.localeCompare(b)),
    [all],
  );

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return all.filter(
      (e) =>
        (status === "ALL" || e.status === status) &&
        (source === null || e.source === source) &&
        (q === "" ||
          e.original_name.toLowerCase().includes(q) ||
          e.uploaded_by.toLowerCase().includes(q)),
    );
  }, [all, search, status, source]);

  const filtered = search.trim() !== "" || status !== "ALL" || source !== null;
  const firstLoad = loading && entries === null;
  const failedEmpty = error !== null && entries === null;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Upload log</h1>
          <p className="mt-1 text-sm text-slate-500">
            Every file that was checked, sent or refused.
          </p>
        </div>
        <Button
          variant="outline"
          className="self-start bg-white sm:self-auto"
          onClick={refresh}
          disabled={loading}
        >
          <RefreshCw className={cn(loading && "animate-spin")} aria-hidden />
          {loading ? "Refreshing" : "Refresh"}
        </Button>
      </div>

      <LogStats entries={all} loading={firstLoad} />

      {error && (
        <Alert variant="destructive" className="border-red-200 bg-red-50">
          <CircleAlert />
          <AlertTitle>Could not load the upload log</AlertTitle>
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
          <LogFilters
            search={search}
            onSearchChange={setSearch}
            status={status}
            onStatusChange={setStatus}
            source={source}
            onSourceChange={setSource}
            sources={sources}
            onClear={clearFilters}
            disabled={firstLoad}
          />

          <Card
            className={cn(
              "gap-0 py-0 transition-opacity",
              loading && !firstLoad && "opacity-60",
            )}
            aria-busy={loading}
          >
            <LogTable
              entries={visible}
              loading={firstLoad}
              filtered={filtered}
              now={now}
              onClearFilters={clearFilters}
            />
          </Card>

          {!firstLoad && all.length > 0 && (
            <p className="text-xs text-slate-500">
              Showing {visible.length} of {all.length} {all.length === 1 ? "upload" : "uploads"}
              {all.length >= LIMIT && ` (latest ${LIMIT} only)`}
            </p>
          )}
        </div>
      )}
    </div>
  );
}
