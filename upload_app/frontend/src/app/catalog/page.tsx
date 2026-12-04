"use client";

import { Suspense } from "react";

import { AppShell } from "@/components/app-shell";
import { CatalogFallback, CatalogView } from "@/components/catalog/catalog-view";
import { RequireAuth } from "@/components/require-auth";

export default function CatalogPage() {
  return (
    <RequireAuth>
      <AppShell>
        <Suspense fallback={<CatalogFallback />}>
          <CatalogView />
        </Suspense>
      </AppShell>
    </RequireAuth>
  );
}
