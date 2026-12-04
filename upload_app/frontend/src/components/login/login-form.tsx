"use client";

import { useEffect, useId, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { AlertCircle, Eye, EyeOff, Info, Loader2, LogIn } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { ApiError } from "@/lib/api";
import { USE_MOCK } from "@/lib/config";

import { safeNextPath } from "./safe-next";

export function LoginForm() {
  const router = useRouter();
  const searchParams = useSearchParams();
  const target = safeNextPath(searchParams.get("next"));
  const { user, loading, login } = useAuth();

  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<{ title: string; message: string } | null>(null);

  const errorId = useId();

  // Already logged in (on page load, or right after a successful sign-in): leave.
  useEffect(() => {
    if (!loading && user) router.replace(target);
  }, [loading, user, router, target]);

  const canSubmit = username.trim().length > 0 && password.length > 0 && !submitting;

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!canSubmit) return;
    setSubmitting(true);
    setError(null);
    try {
      await login(username.trim(), password);
      router.replace(target);
      // keep `submitting` true: the page is navigating away
    } catch (err) {
      const message = err instanceof Error ? err.message : "Sign in failed. Please try again.";
      const status = err instanceof ApiError ? err.status : 0;
      setError({
        title:
          status === 403 ? "Account disabled" : status === 401 ? "Sign in failed" : "Cannot sign in",
        message,
      });
      setPassword("");
      setSubmitting(false);
    }
  }

  if (loading || user) {
    return (
      <div
        role="status"
        aria-live="polite"
        className="flex flex-col items-center gap-3 py-8 text-sm text-muted-foreground"
      >
        <Loader2 className="size-5 animate-spin" aria-hidden />
        {user ? "Signed in. Redirecting..." : "Checking your session..."}
      </div>
    );
  }

  return (
    <form onSubmit={handleSubmit} noValidate className="flex flex-col gap-5">
      {USE_MOCK && (
        <Alert role="status" className="border-sky-200 bg-sky-50 text-sky-900">
          <Info aria-hidden />
          <AlertDescription className="text-sky-800">
            Demo: <strong>admin</strong> / <strong>vishnu</strong> / <strong>viewer</strong>,
            password <strong>demo1234</strong>
          </AlertDescription>
        </Alert>
      )}

      <div aria-live="assertive" aria-atomic="true">
        {error && (
          <Alert variant="destructive" id={errorId} className="border-destructive/30 bg-red-50">
            <AlertCircle aria-hidden />
            <AlertTitle>{error.title}</AlertTitle>
            <AlertDescription>{error.message}</AlertDescription>
          </Alert>
        )}
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="username">Username</Label>
        <Input
          id="username"
          name="username"
          type="text"
          autoComplete="username"
          autoCapitalize="none"
          autoCorrect="off"
          spellCheck={false}
          autoFocus
          required
          value={username}
          onChange={(e) => setUsername(e.target.value)}
          disabled={submitting}
          aria-invalid={error ? true : undefined}
          aria-describedby={error ? errorId : undefined}
          className="h-10"
        />
      </div>

      <div className="flex flex-col gap-2">
        <Label htmlFor="password">Password</Label>
        <div className="relative">
          <Input
            id="password"
            name="password"
            type={showPassword ? "text" : "password"}
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            disabled={submitting}
            aria-invalid={error ? true : undefined}
            aria-describedby={error ? errorId : undefined}
            className="h-10 pr-10"
          />
          <Button
            type="button"
            variant="ghost"
            size="icon-sm"
            onClick={() => setShowPassword((v) => !v)}
            disabled={submitting}
            aria-label={showPassword ? "Hide password" : "Show password"}
            aria-pressed={showPassword}
            aria-controls="password"
            className="absolute top-1/2 right-1.5 -translate-y-1/2 text-muted-foreground hover:text-foreground"
          >
            {showPassword ? <EyeOff aria-hidden /> : <Eye aria-hidden />}
          </Button>
        </div>
      </div>

      <Button type="submit" size="lg" className="h-10 w-full" disabled={!canSubmit}>
        {submitting ? (
          <>
            <Loader2 className="animate-spin" aria-hidden />
            Signing in...
          </>
        ) : (
          <>
            <LogIn aria-hidden />
            Sign in
          </>
        )}
      </Button>
    </form>
  );
}
