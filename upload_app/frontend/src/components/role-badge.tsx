import { Badge } from "@/components/ui/badge";
import { roleLabel } from "@/lib/roles";
import { cn } from "@/lib/utils";
import type { Role } from "@/lib/types";

const ROLE_STYLE: Record<Role, string> = {
  admin: "border-violet-200 bg-violet-50 text-violet-700",
  uploader: "border-sky-200 bg-sky-50 text-sky-700",
  viewer: "border-slate-200 bg-slate-100 text-slate-600",
};

export function roleDotClass(role: Role): string {
  return { admin: "bg-violet-500", uploader: "bg-sky-500", viewer: "bg-slate-400" }[role];
}

/** "Admin" / "Uploader" / "Viewer" with one colour per role. */
export function RoleBadge({ role, className }: { role: Role; className?: string }) {
  return (
    <Badge variant="outline" className={cn(ROLE_STYLE[role] ?? ROLE_STYLE.viewer, className)}>
      {roleLabel(role)}
    </Badge>
  );
}
