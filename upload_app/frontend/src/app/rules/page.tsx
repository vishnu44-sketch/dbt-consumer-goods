"use client";

import { AppShell } from "@/components/app-shell";
import { RequireAuth } from "@/components/require-auth";
import { RulesView } from "@/components/rules/rules-view";

export default function RulesPage() {
  return (
    <RequireAuth>
      <AppShell>
        <RulesView />
      </AppShell>
    </RequireAuth>
  );
}
