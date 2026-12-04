"""Create (or update) an upload app user in the Oracle table APP_USERS, or list the users.

The password is asked twice and never shown; it cannot be given on the command line.
Uses the Oracle login from the root .env, like the backend.

    cd upload_app
    ..\\.venv\\Scripts\\python.exe create_user.py --username vishnu --full-name "Vishnu" --role admin
    ..\\.venv\\Scripts\\python.exe create_user.py --list

Roles: admin (everything + manage users), uploader (check + send files), viewer (read-only).
If the user exists already, its password and role (and full name, if given) are updated after a
confirmation question (--yes skips it).
"""

from __future__ import annotations

import argparse
import getpass
import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
if str(APP_DIR) not in sys.path:
    sys.path.insert(0, str(APP_DIR))

from backend.passwords import (ROLES, hash_password, normalize_username, password_problem,  # noqa: E402
                               username_problem)
from backend.settings import ROOT  # noqa: E402
from backend.user_store import OracleUserStore, UserExists  # noqa: E402


def ask_password() -> str:
    for _ in range(3):
        first = getpass.getpass("Password (min 8 characters): ")
        problem = password_problem(first)
        if problem:
            print(problem)
            continue
        if getpass.getpass("Password again: ") != first:
            print("The two passwords are not the same. Please try again.")
            continue
        return first
    sys.exit("No password set.")


def list_users(store) -> None:
    users = store.list()
    if not users:
        print("No users yet. Create the first admin with --username ... --role admin")
        return
    print(f"{'USERNAME':<20} {'FULL NAME':<25} {'ROLE':<9} {'ACTIVE':<7} {'LAST LOGIN':<26} CREATED BY")
    for u in users:
        print(f"{u['username']:<20} {(u['full_name'] or '')[:25]:<25} {u['role']:<9} "
              f"{'yes' if u['is_active'] else 'NO':<7} {u['last_login'] or '-':<26} {u['created_by'] or ''}")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Create or update an upload app user (Oracle APP_USERS).")
    parser.add_argument("--username", help="3-50 characters: letters, digits, . _ - (stored in lower case)")
    parser.add_argument("--full-name", help="shown in the app (default: the username)")
    parser.add_argument("--role", choices=ROLES, default="uploader", help="default: uploader")
    parser.add_argument("--yes", action="store_true", help="update an existing user without asking")
    parser.add_argument("--list", action="store_true", help="list the users and stop")
    args = parser.parse_args(argv)

    store = OracleUserStore(env_file=ROOT / ".env")
    try:
        store.init()
    except Exception as exc:
        print(f"Could not reach the database: {str(exc).splitlines()[0]}", file=sys.stderr)
        return 2

    if args.list:
        list_users(store)
        return 0

    if not args.username:
        parser.error("--username is needed (or use --list)")
    username = normalize_username(args.username)
    problem = username_problem(username)
    if problem:
        parser.error(problem)
    full_name = (args.full_name or "").strip()
    if len(full_name) > 100:
        parser.error("--full-name can be at most 100 characters")

    existing = store.get(username)
    if existing:
        print(f"User '{username}' exists already (role {existing['role']}, "
              f"{'active' if existing['is_active'] else 'DISABLED'}).")
        if (existing["role"] == "admin" and existing["is_active"] and args.role != "admin"
                and store.count_active_admins() <= 1):
            print("This is the last active admin - its role cannot be changed. At least one active admin is needed.")
            return 1
        if not args.yes and input(f"Set a new password and role '{args.role}'? [y/N] ").strip().lower() not in ("y", "yes"):
            print("Nothing changed.")
            return 1

    password_hash = hash_password(ask_password())

    if existing:
        store.set_password(username, password_hash)
        store.update(username, role=args.role, full_name=full_name or None)
        print(f"Updated user '{username}' (role {args.role}).")
        if not existing["is_active"]:
            print("Note: this account is disabled - an admin can enable it again on the Users page.")
    else:
        try:
            store.create(username=username, full_name=full_name or username, role=args.role,
                         password_hash=password_hash, created_by="create_user.py")
        except UserExists:
            print(f"User '{username}' was created by someone else just now. Run the command again.")
            return 1
        print(f"Created user '{username}' (role {args.role}).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
