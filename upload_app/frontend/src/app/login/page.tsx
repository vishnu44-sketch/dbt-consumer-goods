import { Suspense } from "react";
import type { Metadata } from "next";
import { Loader2, UploadCloud } from "lucide-react";

import { LoginForm } from "@/components/login/login-form";
import { Card, CardContent, CardDescription, CardHeader, CardTitle } from "@/components/ui/card";

export const metadata: Metadata = {
  title: "Sign in | Data Upload",
};

function FormFallback() {
  return (
    <div className="flex justify-center py-8 text-muted-foreground">
      <Loader2 className="size-5 animate-spin" aria-hidden />
      <span className="sr-only">Loading sign in form</span>
    </div>
  );
}

export default function LoginPage() {
  return (
    <main className="relative flex min-h-screen flex-1 items-center justify-center overflow-hidden bg-gradient-to-br from-slate-50 via-slate-100 to-slate-200 px-4 py-12">
      {/* soft dot pattern + glow, purely decorative */}
      <div
        aria-hidden
        className="pointer-events-none absolute inset-0 bg-[radial-gradient(circle,rgb(148_163_184/0.35)_1px,transparent_1px)] [mask-image:radial-gradient(ellipse_at_center,black_40%,transparent_75%)] bg-[size:22px_22px]"
      />
      <div
        aria-hidden
        className="pointer-events-none absolute -top-40 left-1/2 size-[36rem] -translate-x-1/2 rounded-full bg-sky-200/30 blur-3xl"
      />

      <div className="relative w-full max-w-sm">
        <Card className="shadow-xl shadow-slate-900/5 [--card-spacing:--spacing(6)]">
          <CardHeader className="justify-items-center gap-2 text-center">
            <span className="mb-2 flex size-12 items-center justify-center rounded-xl bg-slate-900 text-white shadow-md shadow-slate-900/20">
              <UploadCloud className="size-6" aria-hidden />
            </span>
            <CardTitle>
              <h1 className="text-xl font-semibold tracking-tight text-slate-900">Data Upload</h1>
            </CardTitle>
            <CardDescription>Sign in to upload and check your data files</CardDescription>
          </CardHeader>
          <CardContent>
            <Suspense fallback={<FormFallback />}>
              <LoginForm />
            </Suspense>
          </CardContent>
        </Card>

        <p className="mt-6 text-center text-xs text-slate-500">
          Accounts are created by the administrator.
        </p>
      </div>
    </main>
  );
}
