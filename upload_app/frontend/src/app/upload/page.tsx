"use client";

import { AppShell } from "@/components/app-shell";
import { RequireAuth } from "@/components/require-auth";
import { UploadPageView } from "@/components/upload/upload-page-view";
import { UPLOAD_ROLES } from "@/lib/roles";

export default function UploadPage() {
  return (
    <RequireAuth role={UPLOAD_ROLES}>
      <AppShell>
        <UploadPageView />
      </AppShell>
    </RequireAuth>
  );
}
