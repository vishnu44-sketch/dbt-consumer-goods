"use client";

import { useCallback, useEffect, useState } from "react";

interface Settled<T> {
  key: string;
  data: T | null;
  error: unknown;
}

export interface CatalogQuery<T> {
  data: T | null;
  error: unknown;
  loading: boolean;
  retry: () => void;
}

/**
 * Loads data for `key` with `load` (wrap it in useCallback keyed on the same inputs).
 * The result is tagged with the key it belongs to, so a new key shows "loading" right away
 * without resetting state inside the effect, and late answers for an old key are ignored.
 */
export function useCatalogQuery<T>(key: string, load: () => Promise<T>): CatalogQuery<T> {
  const [attempt, setAttempt] = useState(0);
  const fullKey = `${key}#${attempt}`;
  const [settled, setSettled] = useState<Settled<T> | null>(null);

  useEffect(() => {
    let cancelled = false;
    load().then(
      (data) => {
        if (!cancelled) setSettled({ key: fullKey, data, error: null });
      },
      (error: unknown) => {
        if (!cancelled) setSettled({ key: fullKey, data: null, error: error ?? new Error("Failed") });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [fullKey, load]);

  const retry = useCallback(() => setAttempt((a) => a + 1), []);

  const current = settled?.key === fullKey ? settled : null;
  return {
    data: current?.data ?? null,
    error: current?.error ?? null,
    loading: current === null,
    retry,
  };
}
