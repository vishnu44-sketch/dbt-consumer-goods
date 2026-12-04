import type { Role } from "@/lib/types";

export const ROLES: Role[] = ["admin", "uploader", "viewer"];

/** Roles that may check and send files. */
export const UPLOAD_ROLES: Role[] = ["admin", "uploader"];

export const ROLE_INFO: Record<Role, { label: string; description: string }> = {
  admin: { label: "Admin", description: "Everything, plus manage users" },
  uploader: { label: "Uploader", description: "Check and send files" },
  viewer: { label: "Viewer", description: "See the upload log and data catalog only" },
};

export function roleLabel(role: Role | string): string {
  return ROLE_INFO[role as Role]?.label ?? role;
}

export function canUpload(role: Role | undefined | null): boolean {
  return role === "admin" || role === "uploader";
}

export function isAdmin(role: Role | undefined | null): boolean {
  return role === "admin";
}

/** Same rule as the backend: 3-50 letters, digits, dot, underscore or dash. */
export const USERNAME_PATTERN = /^[A-Za-z0-9._-]{3,50}$/;

export const MIN_PASSWORD_LENGTH = 8;
