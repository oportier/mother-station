"""Password protection of the web interface: one station password, session cookies."""

from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from pathlib import Path

ITERATIONS = 200_000
SESSION_DAYS = 30
COOKIE_NAME = "ms_session"


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or os.urandom(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, ITERATIONS)
    return f"pbkdf2_sha256${ITERATIONS}${salt.hex()}${digest.hex()}"


def check_password(password: str, stored: str) -> bool:
    try:
        _, iterations, salt, digest = stored.strip().split("$")
        computed = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), int(iterations))
        return hmac.compare_digest(computed.hex(), digest)
    except (ValueError, TypeError):
        return False


def write_password(path: Path, password: str) -> None:
    if len(password) < 8:
        raise ValueError("the password must have at least 8 characters")
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(hash_password(password) + "\n")
    os.chmod(tmp, 0o600)
    tmp.replace(path)


class Sessions:
    def __init__(self, password_file: Path):
        self.password_file = password_file
        self._sessions: dict[str, float] = {}
        self._failures: list[float] = []

    @property
    def configured(self) -> bool:
        return self.password_file.is_file() and self.password_file.read_text().strip() != ""

    def throttled(self) -> bool:
        now = time.time()
        self._failures = [f for f in self._failures if now - f < 300]
        return len(self._failures) >= 10

    def login(self, password: str) -> str | None:
        if not self.configured or self.throttled():
            return None
        if not check_password(password, self.password_file.read_text()):
            self._failures.append(time.time())
            return None
        token = secrets.token_urlsafe(32)
        self._sessions[token] = time.time() + SESSION_DAYS * 86400
        return token

    def valid(self, token: str | None) -> bool:
        if not token:
            return False
        expiry = self._sessions.get(token)
        if expiry is None or expiry < time.time():
            self._sessions.pop(token, None)
            return False
        return True

    def logout(self, token: str | None) -> None:
        self._sessions.pop(token or "", None)
