"use client";

import { AppShell } from "@/components/app-shell";
import { RequireAuth } from "@/components/require-auth";
import { UsersView } from "@/components/users/users-view";

export default function UsersPage() {
  return (
    <RequireAuth role="admin">
      <AppShell>
        <UsersView />
      </AppShell>
    </RequireAuth>
  );
}
