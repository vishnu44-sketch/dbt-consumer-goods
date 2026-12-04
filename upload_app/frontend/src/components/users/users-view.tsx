"use client";

import { useCallback, useEffect, useMemo, useState } from "react";
import { CircleAlert, RefreshCw, UserPlus } from "lucide-react";

import { useAuth } from "@/components/auth-provider";
import { Alert, AlertDescription, AlertTitle } from "@/components/ui/alert";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { api } from "@/lib/api";
import { cn } from "@/lib/utils";
import type { AdminUser } from "@/lib/types";

import { AddUserDialog } from "./add-user-dialog";
import { EditUserDialog } from "./edit-user-dialog";
import { ResetPasswordDialog } from "./reset-password-dialog";
import { RoleCards } from "./role-cards";
import { ToggleActiveDialog } from "./toggle-active-dialog";
import { UsersFilters, type RoleFilter } from "./users-filters";
import { UsersTable, type UserAction } from "./users-table";

type DialogKind = "add" | UserAction;

function byUsername(a: AdminUser, b: AdminUser): number {
  return a.username.localeCompare(b.username);
}

export function UsersView() {
  const { user: me, updateUser } = useAuth();

  const [users, setUsers] = useState<AdminUser[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);

  const [search, setSearch] = useState("");
  const [role, setRole] = useState<RoleFilter>("ALL");

  // `target` is kept after a dialog closes, so its content does not vanish during the animation.
  const [dialog, setDialog] = useState<DialogKind | null>(null);
  const [target, setTarget] = useState<AdminUser | null>(null);

  // Load (and reload when reloadKey changes). State is only set in the async callbacks.
  useEffect(() => {
    let cancelled = false;
    api.adminUsers().then(
      (data) => {
        if (cancelled) return;
        setUsers([...data].sort(byUsername));
        setError(null);
        setLoading(false);
      },
      (err: unknown) => {
        if (cancelled) return;
        setError(err instanceof Error ? err.message : "Could not load the users.");
        setLoading(false);
      },
    );
    return () => {
      cancelled = true;
    };
  }, [reloadKey]);

  const refresh = useCallback(() => {
    setLoading(true);
    setError(null);
    setReloadKey((k) => k + 1);
  }, []);

  const clearFilters = useCallback(() => {
    setSearch("");
    setRole("ALL");
  }, []);

  /** Put a created or changed user into the list (and the sidebar, when it is me). */
  const upsert = useCallback(
    (changed: AdminUser) => {
      setUsers((current) => {
        const list = current ?? [];
        const others = list.filter((u) => u.username !== changed.username);
        return [...others, changed].sort(byUsername);
      });
      if (me && changed.username === me.username) {
        updateUser({ full_name: changed.full_name, role: changed.role });
      }
    },
    [me, updateUser],
  );

  const openDialog = useCallback((kind: DialogKind, user: AdminUser | null) => {
    setTarget(user);
    setDialog(kind);
  }, []);

  const onOpenChange = useCallback((open: boolean) => {
    if (!open) setDialog(null);
  }, []);

  const all = useMemo(() => users ?? [], [users]);

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return all.filter(
      (u) =>
        (role === "ALL" || u.role === role) &&
        (q === "" ||
          u.username.toLowerCase().includes(q) ||
          u.full_name.toLowerCase().includes(q)),
    );
  }, [all, search, role]);

  const filtered = search.trim() !== "" || role !== "ALL";
  const firstLoad = loading && users === null;
  const failedEmpty = error !== null && users === null;
  const activeCount = all.filter((u) => u.is_active).length;

  return (
    <div className="space-y-6">
      <div className="flex flex-col gap-4 sm:flex-row sm:items-end sm:justify-between">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight text-slate-900">Users</h1>
          <p className="mt-1 text-sm text-slate-500">
            Create accounts and choose what each person can do.
          </p>
        </div>
        <div className="flex gap-2 self-start sm:self-auto">
          <Button
            variant="outline"
            className="bg-white"
            onClick={refresh}
            disabled={loading}
            aria-label="Refresh the user list"
          >
            <RefreshCw className={cn(loading && "animate-spin")} aria-hidden />
            <span className="hidden sm:inline">{loading ? "Refreshing" : "Refresh"}</span>
          </Button>
          <Button onClick={() => openDialog("add", null)}>
            <UserPlus aria-hidden />
            Add user
          </Button>
        </div>
      </div>

      <RoleCards />

      {error && (
        <Alert variant="destructive" className="border-red-200 bg-red-50">
          <CircleAlert />
          <AlertTitle>Could not load the users</AlertTitle>
          <AlertDescription>
            <p>{error}</p>
            <Button
              variant="outline"
              size="sm"
              className="mt-2 bg-white"
              onClick={refresh}
              disabled={loading}
            >
              <RefreshCw className={cn(loading && "animate-spin")} aria-hidden />
              Try again
            </Button>
          </AlertDescription>
        </Alert>
      )}

      {!failedEmpty && (
        <div className="space-y-3">
          <UsersFilters
            search={search}
            onSearchChange={setSearch}
            role={role}
            onRoleChange={setRole}
            onClear={clearFilters}
            disabled={firstLoad}
          />

          <Card
            className={cn("gap-0 py-0 transition-opacity", loading && !firstLoad && "opacity-60")}
            aria-busy={loading}
          >
            <UsersTable
              users={visible}
              loading={firstLoad}
              filtered={filtered}
              currentUsername={me?.username}
              onAction={openDialog}
              onClearFilters={clearFilters}
            />
          </Card>

          {!firstLoad && all.length > 0 && (
            <p className="text-xs text-slate-500">
              Showing {visible.length} of {all.length} {all.length === 1 ? "user" : "users"} (
              {activeCount} active)
            </p>
          )}
        </div>
      )}

      <AddUserDialog open={dialog === "add"} onOpenChange={onOpenChange} onCreated={upsert} />
      <EditUserDialog
        user={target}
        currentUsername={me?.username}
        open={dialog === "edit"}
        onOpenChange={onOpenChange}
        onSaved={upsert}
        onToggleActive={(u) => openDialog("toggle", u)}
      />
      <ResetPasswordDialog user={target} open={dialog === "reset"} onOpenChange={onOpenChange} />
      <ToggleActiveDialog
        user={target}
        open={dialog === "toggle"}
        onOpenChange={onOpenChange}
        onChanged={upsert}
      />
    </div>
  );
}
