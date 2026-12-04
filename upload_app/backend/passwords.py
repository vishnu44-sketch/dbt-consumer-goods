"""Password and username rules. Passwords are only ever stored as bcrypt hashes - never in plain text."""

import re

import bcrypt

ROUNDS = 12                 # bcrypt cost (the tests lower it to run faster)
MIN_LENGTH = 8
MAX_BYTES = 72              # bcrypt only uses the first 72 bytes, so longer passwords are refused
ROLES = ("admin", "uploader", "viewer")
USERNAME_RE = re.compile(r"^[A-Za-z0-9._-]{3,50}$")

_dummy_hash: bytes | None = None


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=ROUNDS)).decode("ascii")


def verify_password(password: str, password_hash: str | None) -> bool:
    """bcrypt.checkpw compares in constant time. Without a hash (unknown user) a dummy hash is
    checked anyway, so a wrong username takes as long as a wrong password."""
    global _dummy_hash
    data = (password or "").encode("utf-8")
    if len(data) > MAX_BYTES:       # can never match: such passwords are refused when they are set
        password_hash, data = None, data[:MAX_BYTES]
    if not password_hash:
        if _dummy_hash is None:
            _dummy_hash = bcrypt.hashpw(b"dummy-password", bcrypt.gensalt(rounds=ROUNDS))
        bcrypt.checkpw(data, _dummy_hash)
        return False
    try:
        return bcrypt.checkpw(data, password_hash.encode("ascii"))
    except ValueError:      # not a bcrypt hash
        return False


def password_problem(password: str | None) -> str | None:
    """None if the password is fine, else a message for the user."""
    if not password or len(password) < MIN_LENGTH:
        return f"The password must be at least {MIN_LENGTH} characters."
    if len(password.encode("utf-8")) > MAX_BYTES:
        return f"The password is too long (max {MAX_BYTES} characters)."
    return None


def normalize_username(username: str | None) -> str:
    return (username or "").strip().lower()


def username_problem(username: str) -> str | None:
    if not USERNAME_RE.match(username or ""):
        return "The username must be 3-50 characters: letters, digits, dot, underscore or dash only."
    return None


def role_problem(role: str | None) -> str | None:
    if role not in ROLES:
        return f"The role must be one of: {', '.join(ROLES)}."
    return None
