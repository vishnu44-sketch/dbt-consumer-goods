"use client";

import { useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { Dialog as DialogPrimitive } from "radix-ui";
import {
  FileUp,
  History,
  KeyRound,
  Library,
  ListChecks,
  LogOut,
  Mail,
  Menu,
  UploadCloud,
  Users,
  X,
} from "lucide-react";

import { ChangePasswordDialog } from "@/components/account/change-password-dialog";
import { useAuth } from "@/components/auth-provider";
import { RoleBadge } from "@/components/role-badge";
import { Avatar, AvatarFallback } from "@/components/ui/avatar";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Tooltip, TooltipContent, TooltipTrigger } from "@/components/ui/tooltip";
import { USE_MOCK } from "@/lib/config";
import { isAdmin } from "@/lib/roles";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/upload/", label: "Upload", Icon: FileUp, adminOnly: false },
  { href: "/log/", label: "Upload log", Icon: History, adminOnly: false },
  { href: "/catalog/", label: "Data catalog", Icon: Library, adminOnly: false },
  { href: "/rules/", label: "Rules", Icon: ListChecks, adminOnly: false },
  { href: "/users/", label: "Users", Icon: Users, adminOnly: true },
  { href: "/mail/", label: "Mail", Icon: Mail, adminOnly: true },
];

function initials(name: string): string {
  const parts = name.trim().split(/[\s._-]+/).filter(Boolean);
  const letters = parts.length > 1 ? parts[0][0] + parts[1][0] : name.slice(0, 2);
  return letters.toUpperCase();
}

/** "/upload/" and "/upload" are the same page (trailingSlash export). */
function stripSlash(path: string): string {
  return path.length > 1 ? path.replace(/\/+$/, "") : path;
}

function DemoBadge() {
  if (!USE_MOCK) return null;
  return (
    <Tooltip>
      <TooltipTrigger asChild>
        <Badge
          variant="outline"
          tabIndex={0}
          className="border-amber-300 bg-amber-50 text-amber-700"
        >
          Demo mode
        </Badge>
      </TooltipTrigger>
      <TooltipContent>Fake backend: nothing is really uploaded</TooltipContent>
    </Tooltip>
  );
}

function Brand() {
  return (
    <Link
      href="/upload/"
      className="flex items-center gap-2.5 rounded-md font-semibold text-slate-900 outline-none focus-visible:ring-3 focus-visible:ring-slate-900/15"
    >
      <span className="flex size-8 items-center justify-center rounded-lg bg-slate-900 text-white">
        <UploadCloud className="size-4" aria-hidden />
      </span>
      <span>Data Upload</span>
    </Link>
  );
}

/** Logo, navigation links and the user block; used by the desktop sidebar and the mobile drawer. */
function SidebarContent({
  onNavigate,
  onChangePassword,
}: {
  onNavigate?: () => void;
  onChangePassword: () => void;
}) {
  const pathname = stripSlash(usePathname() ?? "/");
  const router = useRouter();
  const { user, logout } = useAuth();

  async function handleLogout() {
    onNavigate?.();
    await logout();
    router.replace("/login");
  }

  const displayName = user ? user.full_name?.trim() || user.username : "";
  const items = NAV.filter((item) => !item.adminOnly || isAdmin(user?.role));

  return (
    <div className="flex h-full flex-col">
      <div
        className={cn(
          "flex h-16 shrink-0 items-center gap-2 border-b border-slate-200 px-4",
          onNavigate && "pr-12", // room for the drawer's close button
        )}
      >
        <Brand />
      </div>

      <nav aria-label="Main" className="flex-1 space-y-1 overflow-y-auto p-3">
        {items.map(({ href, label, Icon }) => {
          const base = stripSlash(href);
          const active = pathname === base || pathname.startsWith(`${base}/`);
          return (
            <Link
              key={href}
              href={href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cn(
                "group flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium outline-none transition-colors focus-visible:ring-3 focus-visible:ring-slate-900/15",
                active
                  ? "bg-slate-900 text-white shadow-xs"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900",
              )}
            >
              <Icon
                className={cn(
                  "size-4 shrink-0",
                  active ? "text-white" : "text-slate-400 group-hover:text-slate-700",
                )}
                aria-hidden
              />
              {label}
            </Link>
          );
        })}
      </nav>

      {USE_MOCK && (
        <div className="shrink-0 px-5 pb-3">
          <DemoBadge />
        </div>
      )}

      {user && (
        <div className="shrink-0 space-y-2 border-t border-slate-200 p-3">
          <div className="flex items-center gap-2.5 rounded-lg px-2 py-1.5">
            <Avatar className="size-8">
              <AvatarFallback className="bg-slate-200 text-xs font-medium text-slate-700">
                {initials(displayName)}
              </AvatarFallback>
            </Avatar>
            <div className="min-w-0 flex-1">
              <div
                className="truncate text-sm font-medium text-slate-900"
                title={displayName === user.username ? user.username : `${displayName} (${user.username})`}
              >
                {displayName}
              </div>
              <RoleBadge role={user.role} className="mt-0.5 h-4 px-1.5 text-[10px]" />
            </div>
          </div>
          <Button
            variant="ghost"
            className="w-full justify-start gap-3 px-3 text-slate-600 hover:text-slate-900"
            onClick={() => {
              onNavigate?.();
              onChangePassword();
            }}
          >
            <KeyRound aria-hidden />
            Change password
          </Button>
          <Button
            variant="ghost"
            className="w-full justify-start gap-3 px-3 text-slate-600 hover:text-slate-900"
            onClick={handleLogout}
          >
            <LogOut aria-hidden />
            Log out
          </Button>
        </div>
      )}
    </div>
  );
}

/**
 * Layout of every logged-in page: a fixed left sidebar on large screens, a top bar with a
 * menu button (opening the same navigation as a drawer) on small screens.
 */
export function AppShell({ children }: { children: React.ReactNode }) {
  const [menuOpen, setMenuOpen] = useState(false);
  const [passwordOpen, setPasswordOpen] = useState(false);
  const openPassword = () => setPasswordOpen(true);

  return (
    <div className="min-h-screen bg-slate-50">
      {/* Desktop sidebar */}
      <aside className="fixed inset-y-0 left-0 z-30 hidden w-60 border-r border-slate-200 bg-white lg:block">
        <SidebarContent onChangePassword={openPassword} />
      </aside>

      {/* Mobile top bar + drawer */}
      <DialogPrimitive.Root open={menuOpen} onOpenChange={setMenuOpen}>
        <header className="sticky top-0 z-40 flex h-14 items-center gap-3 border-b border-slate-200 bg-white/90 px-4 backdrop-blur lg:hidden">
          <DialogPrimitive.Trigger asChild>
            <Button variant="ghost" size="icon" aria-label="Open menu">
              <Menu />
            </Button>
          </DialogPrimitive.Trigger>
          <Brand />
          <span className="ml-auto">
            <DemoBadge />
          </span>
        </header>

        <DialogPrimitive.Portal>
          <DialogPrimitive.Overlay className="fixed inset-0 z-50 bg-slate-900/20 backdrop-blur-xs data-[state=closed]:animate-out data-[state=closed]:fade-out-0 data-[state=open]:animate-in data-[state=open]:fade-in-0 lg:hidden" />
          <DialogPrimitive.Content
            aria-describedby={undefined}
            className="fixed inset-y-0 left-0 z-50 w-72 max-w-[85vw] bg-white shadow-xl outline-none data-[state=closed]:animate-out data-[state=closed]:slide-out-to-left data-[state=open]:animate-in data-[state=open]:slide-in-from-left lg:hidden"
          >
            <DialogPrimitive.Title className="sr-only">Navigation</DialogPrimitive.Title>
            <SidebarContent
              onNavigate={() => setMenuOpen(false)}
              onChangePassword={openPassword}
            />
            <DialogPrimitive.Close asChild>
              <Button
                variant="ghost"
                size="icon-sm"
                className="absolute top-4 right-3"
                aria-label="Close menu"
              >
                <X />
              </Button>
            </DialogPrimitive.Close>
          </DialogPrimitive.Content>
        </DialogPrimitive.Portal>
      </DialogPrimitive.Root>

      <div className="lg:pl-60">
        <main className="mx-auto w-full max-w-6xl px-4 py-8 sm:px-6 lg:px-8">{children}</main>
      </div>

      {/* outside the drawer, so it stays open after the mobile menu closes */}
      <ChangePasswordDialog open={passwordOpen} onOpenChange={setPasswordOpen} />
    </div>
  );
}
