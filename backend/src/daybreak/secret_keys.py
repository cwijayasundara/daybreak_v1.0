"""Server keys for secrets Daybreak must read back (webhook signing secrets), and their rotation.

DAYBREAK_SECRET_KEY encrypts. DAYBREAK_SECRET_KEY_FALLBACKS (comma-separated) lists other keys that may
decrypt but never encrypt: the previous key during a rotation, or the next key while servers learn it.

Rotation on one host (scripts/rotate-secret-key.sh does this):
    daybreak-secret-key stage       # new key generated, added as a fallback (every server can now read it)
    daybreak-secret-key promote     # new key encrypts; the old one becomes a fallback
    daybreak-secret-key reencrypt   # stored secrets re-encrypted under the new key
    (restart the backend)
    daybreak-secret-key finish      # old key removed, once nothing stored needs it

With several servers, restart (or redeploy) all of them after stage and after promote, so that no server
writes with a key another server cannot read. In production, keys usually live in a secret manager rather
than .env: set the same variables there and use status, reencrypt and finish; stage and promote edit .env.
Key values are never printed.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import secrets
import sys
import tempfile
import time
from pathlib import Path

PRIMARY = "DAYBREAK_SECRET_KEY"
FALLBACKS = "DAYBREAK_SECRET_KEY_FALLBACKS"


class SecretKeyError(Exception):
    pass


def _fernet(key: str):
    from cryptography.fernet import Fernet
    return Fernet(base64.urlsafe_b64encode(hashlib.sha256(key.encode()).digest()))


def fingerprint(key: str | None) -> str:
    """A short, non-reversible label for a key, safe to show (first 8 hex of SHA-256 of its derived key)."""
    return hashlib.sha256(b"daybreak-key-id:" + key.encode()).hexdigest()[:8] if key else "none"


class SecretBox:
    """Encrypts with the primary key; decrypts with the primary or any fallback."""

    def __init__(self, key: str | None, fallbacks: tuple[str, ...] | list[str] = ()):
        self.key = key or None
        self.fallbacks = [k for k in fallbacks if k and k != key]
        self._multi = None
        if self.key:
            from cryptography.fernet import MultiFernet
            self._multi = MultiFernet([_fernet(self.key), *(_fernet(k) for k in self.fallbacks)])

    @property
    def ready(self) -> bool:
        return self._multi is not None

    def seal(self, secret: str) -> str:
        if not self._multi:
            from daybreak.lanterns import LanternError
            raise LanternError("signed webhooks need DAYBREAK_SECRET_KEY set on the server (scripts/setup.sh adds one)")
        return self._multi.encrypt(secret.encode()).decode()

    def open(self, sealed: str) -> str | None:
        from cryptography.fernet import InvalidToken
        if not self._multi:
            return None
        try:
            return self._multi.decrypt(sealed.encode()).decode()
        except InvalidToken:        # sealed under a key this server does not have: unusable
            return None

    def key_of(self, sealed: str) -> str | None:
        """Which key can read this: "primary", "fallback", or None (unreadable)."""
        from cryptography.fernet import InvalidToken
        for label, key in (("primary", self.key), *(("fallback", k) for k in self.fallbacks)):
            if not key:
                continue
            try:
                _fernet(key).decrypt(sealed.encode())
                return label
            except InvalidToken:
                continue
        return None

    def rotate(self, sealed: str) -> str | None:
        """Re-encrypt under the primary key. None if no key can read it."""
        from cryptography.fernet import InvalidToken
        try:
            return self._multi.rotate(sealed.encode()).decode()
        except InvalidToken:
            return None


# ---------------------------------------------------------------- stored secrets

SEALED_COLUMNS = [("lantern_webhook_signing", "lantern_id", "secret_enc"),
                  ("lantern_webhook_signing", "lantern_id", "prev_secret_enc")]


def status(db, box: SecretBox) -> dict:
    out = {"primary": 0, "fallback": 0, "unreadable": 0, "unreadable_items": []}
    for table, pk, col in SEALED_COLUMNS:
        for r in db.execute(f"SELECT {pk} AS id, {col} AS v FROM {table} WHERE {col} IS NOT NULL"):
            where = box.key_of(r["v"])
            out[where or "unreadable"] += 1
            if where is None:
                out["unreadable_items"].append(f"{table}.{col} for {r['id']}")
    return out


def reencrypt(db, box: SecretBox) -> dict:
    """Re-encrypt every stored secret under the primary key. Safe to repeat."""
    if not box.ready:
        raise SecretKeyError(f"{PRIMARY} is not set")
    done = {"reencrypted": 0, "already_primary": 0, "unreadable": 0}
    for table, pk, col in SEALED_COLUMNS:
        for r in db.execute(f"SELECT {pk} AS id, {col} AS v FROM {table} WHERE {col} IS NOT NULL"):
            if box.key_of(r["v"]) == "primary":
                done["already_primary"] += 1
                continue
            new = box.rotate(r["v"])
            if new is None:
                done["unreadable"] += 1
                continue
            # only replace the exact value we read (a concurrent rotation of the same secret wins)
            db.execute(f"UPDATE {table} SET {col} = ? WHERE {pk} = ? AND {col} = ?", (new, r["id"], r["v"]))
            done["reencrypted"] += 1
    return done


# ---------------------------------------------------------------- .env editing (values never printed)

def read_env(path: Path) -> dict[str, str]:
    values = {}
    if path.exists():
        for line in path.read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                values[k.strip()] = v.strip()
    return values


def write_env(path: Path, updates: dict[str, str | None]) -> None:
    """Set (or, with None, remove) keys in a .env file, keeping everything else. Atomic, keeps permissions."""
    lines = path.read_text().splitlines() if path.exists() else []
    seen = set()
    out = []
    for line in lines:
        key = line.split("=", 1)[0].strip() if "=" in line and not line.lstrip().startswith("#") else None
        if key in updates:
            seen.add(key)
            if updates[key] is not None:
                out.append(f"{key}={updates[key]}")
            continue
        out.append(line)
    for k, v in updates.items():
        if k not in seen and v is not None:
            out.append(f"{k}={v}")
    mode = path.stat().st_mode & 0o777 if path.exists() else 0o600
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".env.")
    with os.fdopen(fd, "w") as f:
        f.write("\n".join(out) + "\n")
    os.chmod(tmp, mode)
    os.replace(tmp, path)


def split(v: str | None) -> list[str]:
    return [k.strip() for k in (v or "").split(",") if k.strip()]


def stage(env_path: Path) -> str:
    env = read_env(env_path)
    if not env.get(PRIMARY):
        raise SecretKeyError(f"{PRIMARY} is not set in {env_path}; run scripts/setup.sh first")
    fallbacks = split(env.get(FALLBACKS))
    new = secrets.token_urlsafe(48)
    write_env(env_path, {FALLBACKS: ",".join([*fallbacks, new])})
    return fingerprint(new)


def promote(env_path: Path) -> tuple[str, str]:
    """The most recently staged fallback becomes primary; the old primary becomes a fallback."""
    env = read_env(env_path)
    old, fallbacks = env.get(PRIMARY), split(env.get(FALLBACKS))
    if not old or not fallbacks:
        raise SecretKeyError("nothing staged: run stage first")
    new = fallbacks[-1]
    write_env(env_path, {PRIMARY: new, FALLBACKS: ",".join([*fallbacks[:-1], old])})
    return fingerprint(old), fingerprint(new)


def finish(env_path: Path, db, force: bool = False) -> int:
    """Drop all fallbacks, once every stored secret is readable with the primary key alone."""
    env = read_env(env_path)
    primary_only = SecretBox(env.get(PRIMARY))
    left = status(db, primary_only)
    if (left["fallback"] or left["unreadable"]) and not force:
        raise SecretKeyError(f"{left['unreadable']} stored secret(s) are not readable with the current key alone; "
                             f"run reencrypt first (or --force to drop them: their owners must issue new secrets)")
    dropped = len(split(env.get(FALLBACKS)))
    write_env(env_path, {FALLBACKS: None})
    return dropped


# ---------------------------------------------------------------- CLI

def main(argv: list[str] | None = None) -> None:
    from daybreak.config import BACKEND_ROOT, load_settings
    from daybreak.db import open_database

    p = argparse.ArgumentParser(prog="daybreak-secret-key", description=__doc__.split("\n\n")[0])
    p.add_argument("command", choices=["status", "stage", "promote", "reencrypt", "finish"])
    p.add_argument("--env-file", type=Path, default=BACKEND_ROOT.parent / ".env",
                   help="the .env holding the keys (default: project root .env)")
    p.add_argument("--force", action="store_true", help="finish even if some stored secrets become unreadable")
    a = p.parse_args(argv)

    def box_from_env() -> SecretBox:
        env = read_env(a.env_file)   # the file, not the process environment: it may have just been edited
        return SecretBox(env.get(PRIMARY) or os.environ.get(PRIMARY),
                         split(env.get(FALLBACKS) if PRIMARY in env else os.environ.get(FALLBACKS)))

    def database():
        s = load_settings()
        return open_database(s.database_url, s.data_dir, s.registry_schema)

    def audit(db, action: str, detail: dict) -> None:
        db.execute("INSERT INTO audit (ts, actor, app_id, action, detail) VALUES (?,?,?,?,?)",
                   (time.time(), "system", None, action, json.dumps(detail)))

    try:
        if a.command == "stage":
            print(f"staged new key {stage(a.env_file)} as a fallback in {a.env_file}.")
            print("Next: restart every backend so all of them can read it, then run: daybreak-secret-key promote")
        elif a.command == "promote":
            old, new = promote(a.env_file)
            print(f"key {new} now encrypts; previous key {old} kept as a fallback.")
            print("Next: restart every backend, then run: daybreak-secret-key reencrypt")
        elif a.command == "reencrypt":
            db = database()
            box = box_from_env()
            result = reencrypt(db, box)
            audit(db, "secret_key_reencrypt", {"key": fingerprint(box.key), **result})
            print(f"under key {fingerprint(box.key)}: {result['reencrypted']} re-encrypted, "
                  f"{result['already_primary']} already current, {result['unreadable']} unreadable.")
            if result["unreadable"]:
                print("Unreadable secrets were sealed with a key that is not configured; their owners must issue new ones.")
            print("Next: once every backend runs with the new key, run: daybreak-secret-key finish")
        elif a.command == "finish":
            db = database()
            dropped = finish(a.env_file, db, a.force)
            audit(db, "secret_key_finish", {"key": fingerprint(read_env(a.env_file).get(PRIMARY)), "dropped": dropped})
            print(f"dropped {dropped} fallback key(s). Restart every backend to forget them.")
        else:
            box = box_from_env()
            st = status(database(), box)
            print(f"primary key: {fingerprint(box.key)}; fallbacks: {', '.join(fingerprint(k) for k in box.fallbacks) or 'none'}")
            print(f"stored secrets: {st['primary']} under the primary key, {st['fallback']} under a fallback, "
                  f"{st['unreadable']} unreadable")
            for item in st["unreadable_items"]:
                print(f"  unreadable: {item}")
    except SecretKeyError as e:
        print(f"error: {e}", file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
