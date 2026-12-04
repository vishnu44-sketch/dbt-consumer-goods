const DEFAULT_TARGET = "/upload";

/**
 * Where to go after login. Only accepts an internal path ("/something"), never a
 * protocol-relative or backslash URL ("//evil.com", "/\evil.com") and never /login itself.
 */
export function safeNextPath(next: string | null | undefined): string {
  if (!next) return DEFAULT_TARGET;
  if (!next.startsWith("/")) return DEFAULT_TARGET;
  if (next.startsWith("//") || next.startsWith("/\\")) return DEFAULT_TARGET;
  // control characters / whitespace tricks
  if (/[\u0000-\u001f\u007f]/.test(next)) return DEFAULT_TARGET;
  if (next === "/login" || next.startsWith("/login?") || next.startsWith("/login/")) {
    return DEFAULT_TARGET;
  }
  return next;
}
