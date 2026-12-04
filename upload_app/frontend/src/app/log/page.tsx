"use client";

import { AppShell } from "@/components/app-shell";
import { UploadLogView } from "@/components/log/upload-log-view";
import { RequireAuth } from "@/components/require-auth";

export default function LogPage() {
  return (
    <RequireAuth>
      <AppShell>
        <UploadLogView />
      </AppShell>
    </RequireAuth>
  );
}
