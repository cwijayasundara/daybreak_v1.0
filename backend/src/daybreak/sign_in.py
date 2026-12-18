"""Platform sign-in sessions.

The cookie holds a random token, not a user name, so it cannot be made up. Only its hash is stored; rows live in the
platform database, so any server can check one, and signing out ends it everywhere. Who may start a session is
decided by the sign-in route (today a password-free picker for local development; swap that for SSO).
"""
import hashlib
import secrets
import time

COOKIE = "daybreak_session"
SESSION_SECONDS = 12 * 3600


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class LoginSessions:
    def __init__(self, db):
        self.db = db

    def open(self, user_id: str) -> str:
        now = time.time()
        self.db.execute("DELETE FROM login_sessions WHERE expires_at <= ?", (now,))
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO login_sessions (token_hash, user_id, expires_at) VALUES (?,?,?)",
                        (_hash(token), user_id, now + SESSION_SECONDS))
        return token

    def user_of(self, token: str | None) -> str | None:
        if not token:
            return None
        rows = self.db.execute("SELECT user_id FROM login_sessions WHERE token_hash = ? AND expires_at > ?",
                               (_hash(token), time.time()))
        return rows[0]["user_id"] if rows else None

    def end(self, token: str) -> None:
        self.db.execute("DELETE FROM login_sessions WHERE token_hash = ?", (_hash(token),))
