"""Bank staff sign-in for the real app.

Bank employees do not sign in through Jinius. Their accounts live in a JSON file named by
PAYOTO_STAFF_FILE (kept out of git), one entry per username:

    {"maria": {"user_id": "u_bank_operator", "hash": "pbkdf2_sha256$600000$<salt hex>$<hash hex>"}}

user_id is u_bank_operator (can act) or u_bank_analyst (read-only). Add or reset an account with
    python -m app.shared.staff <file> <username> <u_bank_operator|u_bank_analyst>
which asks for the password and stores only its salted PBKDF2 hash. In a bank this would be the
staff directory's single sign-on; the screens and roles stay the same.
"""
import getpass
import hashlib
import hmac
import json
import os
import secrets
import sys

ITERATIONS = 600_000
STAFF_ROLES = ("u_bank_operator", "u_bank_analyst")
# Compared against when the username is unknown, so a wrong name takes as long as a wrong password.
_DUMMY = "pbkdf2_sha256$600000$00$00"


def hash_password(password: str, salt: bytes | None = None, iterations: int = ITERATIONS) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${salt.hex()}${digest.hex()}"


def _matches(password: str, stored: str) -> bool:
    try:
        algo, iterations, salt, digest = stored.split("$")
        if algo != "pbkdf2_sha256":
            return False
        got = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(got.hex(), digest)
    except ValueError:
        return False


def accounts() -> dict:
    path = os.environ.get("PAYOTO_STAFF_FILE", "")
    if not path or not os.path.exists(path):
        return {}
    with open(path) as f:
        return json.load(f)


def configured() -> bool:
    return bool(accounts())


def check(username: str, password: str) -> str | None:
    """The staff member's user_id when the password is right, else None."""
    entry = accounts().get(username.strip().lower())
    ok = _matches(password, entry["hash"] if entry else _DUMMY)
    if entry and ok and entry.get("user_id") in STAFF_ROLES:
        return entry["user_id"]
    return None


def main(argv: list[str]) -> None:
    if len(argv) != 3 or argv[2] not in STAFF_ROLES:
        sys.exit("usage: python -m app.shared.staff <file> <username> <u_bank_operator|u_bank_analyst>")
    path, username, user_id = argv
    password = getpass.getpass(f"Password for {username}: ")
    if len(password) < 12:
        sys.exit("Use at least 12 characters.")
    data = json.load(open(path)) if os.path.exists(path) else {}
    data[username.strip().lower()] = {"user_id": user_id, "hash": hash_password(password)}
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump(data, f, indent=2)
    print(f"Saved {username} as {user_id} in {path}")


if __name__ == "__main__":
    main(sys.argv[1:])
