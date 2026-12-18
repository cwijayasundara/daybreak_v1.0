"""Keeps running apps apart from the platform.

App code is written by other people (and by a model), and runs in the browser of whoever opens it. So it never gets
the viewer's session:

- /apps/<id>/live/ (also slot/<n>/ and v/<n>/) is a platform page. It checks the viewer's cookie, and holds only a
  sandboxed iframe.
- The frame loads /apps/run/<token>/f/..., the app's files. They are served with a CSP `sandbox` without
  allow-same-origin, so the app has its own opaque origin even if that address is opened directly: no platform
  cookies, storage or pages.
- The token is the app's only credential. It names one viewer and one running app, reaches only the read-only runtime
  API at /apps/run/<token>/api/..., expires, and ends at sign-out. Access is re-checked on every request.
"""
import hashlib
import html
import secrets
import time
from urllib.parse import quote

SESSION_SECONDS = 12 * 3600
RUN_PREFIX = "/apps/run/"
SANDBOX = "allow-scripts allow-forms allow-modals allow-downloads"   # never allow-same-origin
APP_CSP = ("default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
           "img-src 'self' data:; connect-src 'self'; form-action 'none'; base-uri 'none'; frame-ancestors 'self'; "
           f"sandbox {SANDBOX}")
APP_HEADERS = {"Content-Security-Policy": APP_CSP, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer",
               "X-Content-Type-Options": "nosniff"}
PAGE_HEADERS = {"Content-Security-Policy": "default-src 'none'; frame-src 'self'; style-src 'unsafe-inline'; "
                                           "base-uri 'none'; frame-ancestors 'self'",
                "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}


def app_page(name: str, token: str, path: str, query: str) -> str:
    """The platform page around a running app. The token stays out of the address bar, so a copied link is safe."""
    src = f"{RUN_PREFIX}{token}/f/{quote(path)}" + (f"?{query}" if query else "")
    title = html.escape(name)
    return (f'<!doctype html><html lang="en"><head><meta charset="utf-8">'
            f'<meta name="viewport" content="width=device-width, initial-scale=1"><title>{title}</title>'
            f"<style>html,body{{margin:0;height:100%}}iframe{{display:block;border:0;width:100%;height:100%}}</style>"
            f'</head><body><iframe title="{title}" sandbox="{SANDBOX}" src="{html.escape(src)}"></iframe></body></html>')


class AppSessions:
    """Tokens for running apps. Only hashes are stored; rows live in the platform database, so any server can check one."""

    def __init__(self, db):
        self.db = db

    @staticmethod
    def _hash(token: str) -> str:
        return hashlib.sha256(token.encode()).hexdigest()

    def open(self, user_id: str, app_id: str, place: str, n: int) -> str:
        now = time.time()
        self.db.execute("DELETE FROM app_sessions WHERE expires_at <= ?", (now,))
        token = secrets.token_urlsafe(32)
        self.db.execute("INSERT INTO app_sessions (token_hash, user_id, app_id, place, n, expires_at) VALUES (?,?,?,?,?,?)",
                        (self._hash(token), user_id, app_id, place, n, now + SESSION_SECONDS))
        return token

    def find(self, token: str) -> dict | None:
        rows = self.db.execute("SELECT user_id, app_id, place, n FROM app_sessions WHERE token_hash = ? AND expires_at > ?",
                               (self._hash(token), time.time()))
        return rows[0] if rows else None

    def end_all(self, user_id: str) -> None:
        self.db.execute("DELETE FROM app_sessions WHERE user_id = ?", (user_id,))


class SandboxOrigin:
    """Cross-origin rules for sandboxed pages, whose origin is "null" (ASGI middleware).

    The run prefix answers any origin: it ignores cookies, and the token in the path is the credential. The platform
    API refuses the "null" origin outright, in case a browser ever attached the viewer's cookie to such a request."""

    CORS = [(b"access-control-allow-origin", b"*")]
    PREFLIGHT = [*CORS, (b"access-control-allow-methods", b"GET, POST"), (b"access-control-allow-headers", b"content-type"),
                 (b"access-control-max-age", b"600")]

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        if path.startswith("/api/") and dict(scope["headers"]).get(b"origin") == b"null":
            return await self._reply(send, 403, [(b"content-type", b"application/json")],
                                     b'{"detail": "apps cannot use the platform API; use the daybreak SDK"}')
        if not path.startswith((RUN_PREFIX, "/sdk/")):
            return await self.app(scope, receive, send)
        if scope["method"] == "OPTIONS":
            return await self._reply(send, 204, self.PREFLIGHT, b"")

        async def send_with_cors(message):
            if message["type"] == "http.response.start":
                message = {**message, "headers": [*message["headers"], *self.CORS]}
            await send(message)
        await self.app(scope, receive, send_with_cors)

    @staticmethod
    async def _reply(send, status: int, headers: list, body: bytes) -> None:
        await send({"type": "http.response.start", "status": status, "headers": headers})
        await send({"type": "http.response.body", "body": body})
