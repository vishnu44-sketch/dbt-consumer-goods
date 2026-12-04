"use client";

import { AppShell } from "@/components/app-shell";
import { MailView } from "@/components/mail/mail-view";
import { RequireAuth } from "@/components/require-auth";

export default function MailPage() {
  return (
    <RequireAuth role="admin">
      <AppShell>
        <MailView />
      </AppShell>
    </RequireAuth>
  );
}
