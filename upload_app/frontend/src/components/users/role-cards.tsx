import { Eye, ShieldCheck, Upload } from "lucide-react";

import { ROLE_INFO } from "@/lib/roles";
import { cn } from "@/lib/utils";
import type { Role } from "@/lib/types";

const CARDS: { role: Role; Icon: typeof Eye; tone: string; detail: string }[] = [
  {
    role: "admin",
    Icon: ShieldCheck,
    tone: "bg-violet-50 text-violet-700 ring-violet-200",
    detail: "Can do everything, including uploads, and add or change users.",
  },
  {
    role: "uploader",
    Icon: Upload,
    tone: "bg-sky-50 text-sky-700 ring-sky-200",
    detail: "Can check files and send them to the pipeline.",
  },
  {
    role: "viewer",
    Icon: Eye,
    tone: "bg-slate-100 text-slate-600 ring-slate-200",
    detail: "Can see the upload log and the data catalog only.",
  },
];

/** What each role may do, shown above the user table. */
export function RoleCards() {
  return (
    <section aria-label="What each role can do" className="grid gap-3 sm:grid-cols-3">
      {CARDS.map(({ role, Icon, tone, detail }) => (
        <div
          key={role}
          className="flex items-start gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-xs"
        >
          <span
            className={cn("flex size-9 shrink-0 items-center justify-center rounded-lg ring-1", tone)}
          >
            <Icon className="size-4" aria-hidden />
          </span>
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-slate-900">{ROLE_INFO[role].label}</h2>
            <p className="mt-0.5 text-sm text-slate-500">{detail}</p>
          </div>
        </div>
      ))}
    </section>
  );
}
