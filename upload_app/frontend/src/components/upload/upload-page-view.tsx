"use client";

import { useEffect, useState } from "react";
import { CircleX, RotateCcw, Table2 } from "lucide-react";

import { Alert, AlertAction, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { api } from "@/lib/api";
import type { Source } from "@/lib/types";

import { errorText } from "./format";
import { SourceUploadCard } from "./source-upload-card";

// items-stretch: every card in a row gets the height of the tallest one (the card is h-full)
const GRID = "grid grid-cols-1 items-stretch gap-4 md:grid-cols-2 xl:grid-cols-3";

function CardSkeleton() {
  return (
    <div className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5">
      <div className="flex gap-3">
        <Skeleton className="size-10 rounded-xl" />
        <div className="flex-1 space-y-2">
          <Skeleton className="h-4 w-32" />
          <Skeleton className="h-3 w-full" />
          <Skeleton className="h-6 w-36 rounded-md" />
        </div>
      </div>
      <Skeleton className="h-8 w-full rounded-lg" />
      <Skeleton className="h-28 w-full rounded-xl" />
      <Skeleton className="h-8 w-full rounded-lg" />
    </div>
  );
}

/** Upload page body: one card per file type, each with its own upload, check and send. */
export function UploadPageView() {
  const [sources, setSources] = useState<Source[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  useEffect(() => {
    let cancelled = false;
    api.sources().then(
      (list) => {
        if (!cancelled) setSources(list);
      },
      (err) => {
        if (!cancelled) setError(errorText(err));
      },
    );
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  function retry() {
    setSources(null);
    setError(null);
    setReloadKey((k) => k + 1);
  }

  return (
    <div className="space-y-6">
      <div className="space-y-1">
        <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Upload a file</h1>
        <p className="max-w-2xl text-sm text-slate-500">
          Pick the file type, upload your file in that box and check it. Download the template to
          get the right columns. Only files that pass the check are sent to the pipeline.
        </p>
      </div>

      {error ? (
        <Alert variant="destructive">
          <CircleX />
          <AlertTitle>Could not load the file types</AlertTitle>
          <AlertDescription>{error}</AlertDescription>
          <AlertAction>
            <Button size="sm" variant="outline" onClick={retry}>
              <RotateCcw />
              Try again
            </Button>
          </AlertAction>
        </Alert>
      ) : sources === null ? (
        <div className={GRID} aria-busy="true" aria-label="Loading file types">
          {Array.from({ length: 5 }, (_, i) => (
            <CardSkeleton key={i} />
          ))}
        </div>
      ) : sources.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-xl border border-dashed border-slate-300 bg-white px-6 py-10 text-center">
          <span className="flex size-10 items-center justify-center rounded-xl bg-slate-100 text-slate-500">
            <Table2 className="size-5" aria-hidden />
          </span>
          <p className="text-sm font-medium text-slate-700">No upload sources yet</p>
          <p className="max-w-sm text-sm text-slate-500">
            Add a <code className="font-mono text-xs">BRZ_</code> table in the database and it
            will show up here.
          </p>
        </div>
      ) : (
        <div className={GRID}>
          {sources.map((source) => (
            <SourceUploadCard key={source.id} source={source} />
          ))}
        </div>
      )}
    </div>
  );
}
