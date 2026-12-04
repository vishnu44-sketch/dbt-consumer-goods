"use client";

import { CircleX, DatabaseZap, RotateCcw } from "lucide-react";

import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { ApiError } from "@/lib/api";

function messageOf(error: unknown): string {
  if (error instanceof Error && error.message) return error.message;
  return "Something went wrong.";
}

/** Error box with a retry button. A 503 means the catalog is not built yet: explain how to fix it. */
export function CatalogError({
  error,
  onRetry,
  title = "Could not load the data catalog",
}: {
  error: unknown;
  onRetry: () => void;
  title?: string;
}) {
  const notReady = error instanceof ApiError && error.status === 503;

  if (notReady) {
    return (
      <Alert className="border-amber-200 bg-amber-50 px-4 py-3 text-amber-900">
        <DatabaseZap />
        <AlertTitle>The data catalog is not ready yet</AlertTitle>
        <AlertDescription className="space-y-3 text-amber-800">
          <p>{messageOf(error)}</p>
          <p>
            Build it once by running{" "}
            <code className="rounded bg-white/80 px-1.5 py-0.5 font-mono text-xs text-amber-900 ring-1 ring-amber-200">
              .\run_demo.ps1
            </code>{" "}
            in the project folder, then try again.
          </p>
          <Button
            size="sm"
            variant="outline"
            className="border-amber-300 bg-white"
            onClick={onRetry}
          >
            <RotateCcw />
            Try again
          </Button>
        </AlertDescription>
      </Alert>
    );
  }

  return (
    <Alert variant="destructive" className="border-red-200 bg-red-50 px-4 py-3">
      <CircleX />
      <AlertTitle>{title}</AlertTitle>
      <AlertDescription className="space-y-3">
        <p>{messageOf(error)}</p>
        <Button size="sm" variant="outline" className="bg-white" onClick={onRetry}>
          <RotateCcw />
          Try again
        </Button>
      </AlertDescription>
    </Alert>
  );
}
