"use client";

import { useEffect } from "react";
import { usePathname, useRouter } from "next/navigation";
import { ShieldAlert } from "lucide-react";

import { AppShell } from "@/components/app-shell";
import { useAuth } from "@/components/auth-provider";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Skeleton } from "@/components/ui/skeleton";
import { roleLabel } from "@/lib/roles";
import type { Role } from "@/lib/types";

function LoadingSkeleton() {
  return (
    <div className="min-h-screen bg-slate-50">
      {/* same frame as AppShell: sidebar on large screens, top bar on small ones */}
      <div className="fixed inset-y-0 left-0 hidden w-60 border-r border-slate-200 bg-white lg:block" />
      <div className="h-14 border-b border-slate-200 bg-white lg:hidden" />
      <div className="lg:pl-60">
        <div className="mx-auto w-full max-w-6xl space-y-4 px-4 py-8 sm:px-6 lg:px-8">
          <Skeleton className="h-8 w-48" />
          <Skeleton className="h-4 w-80" />
          <Skeleton className="h-64 w-full" />
        </div>
      </div>
    </div>
  );
}

/**
 * Renders children only for a logged-in user; otherwise redirects to /login.
 * With `role` (one role or a list), a logged-in user with another role sees an explanation
 * (inside the AppShell, so navigation stays available) instead of the children.
 *
 * Use it as the outermost wrapper of a page:
 *   <RequireAuth role={UPLOAD_ROLES}><AppShell>...</AppShell></RequireAuth>
 */
export function RequireAuth({
  children,
  role,
}: {
  children: React.ReactNode;
  role?: Role | Role[];
}) {
  const { user, loading } = useAuth();
  const router = useRouter();
  const pathname = usePathname();

  useEffect(() => {
    if (!loading && !user) router.replace(`/login?next=${encodeURIComponent(pathname)}`);
  }, [loading, user, router, pathname]);

  if (loading || !user) return <LoadingSkeleton />;

  const allowed = role === undefined ? null : Array.isArray(role) ? role : [role];
  if (allowed && !allowed.includes(user.role)) {
    const uploadPage = allowed.includes("uploader");
    return (
      <AppShell>
        <Alert className="border-amber-200 bg-amber-50 text-amber-900">
          <ShieldAlert />
          <AlertTitle>
            {uploadPage ? "Only uploaders can upload files" : "Only administrators can manage users"}
          </AlertTitle>
          <AlertDescription className="text-amber-800">
            You are logged in as <strong>{user.full_name || user.username}</strong> with the{" "}
            {roleLabel(user.role).toLowerCase()} role. You can still look at the upload log and
            the data catalog.
          </AlertDescription>
        </Alert>
      </AppShell>
    );
  }

  return <>{children}</>;
}
