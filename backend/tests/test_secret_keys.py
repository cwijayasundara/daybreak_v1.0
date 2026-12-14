import time

import pytest

from daybreak.lanterns import LanternStore, WebhookRejected, sign
from daybreak.secret_keys import (FALLBACKS, PRIMARY, SecretBox, SecretKeyError, finish, fingerprint, main,
                                  promote, read_env, reencrypt, stage, status, write_env)

OLD, NEW = "old-key-" + "a" * 40, "new-key-" + "b" * 40


def test_box_encrypts_with_primary_and_reads_fallbacks():
    sealed_old = SecretBox(OLD).seal("whsec_1")
    box = SecretBox(NEW, [OLD])
    assert box.open(sealed_old) == "whsec_1" and box.key_of(sealed_old) == "fallback"
    sealed_new = box.seal("whsec_2")
    assert box.key_of(sealed_new) == "primary" and SecretBox(OLD).open(sealed_new) is None
    rotated = box.rotate(sealed_old)
    assert SecretBox(NEW).open(rotated) == "whsec_1"
    assert SecretBox(NEW).open(sealed_old) is None
    assert box.rotate(SecretBox("other-key").seal("x")) is None
    assert fingerprint(NEW) != fingerprint(OLD) and len(fingerprint(NEW)) == 8 and NEW not in fingerprint(NEW)


def test_env_editing_keeps_everything_else(tmp_path):
    env = tmp_path / ".env"
    env.write_text("# comment\nOPENAI_API_KEY=sk-keep\nDAYBREAK_SECRET_KEY=" + OLD + "\n")
    env.chmod(0o600)
    fp = stage(env)
    values = read_env(env)
    assert values["OPENAI_API_KEY"] == "sk-keep" and values[PRIMARY] == OLD
    [staged] = values[FALLBACKS].split(",")
    assert fingerprint(staged) == fp
    assert promote(env) == (fingerprint(OLD), fp)
    values = read_env(env)
    assert values[PRIMARY] == staged and values[FALLBACKS] == OLD
    assert "# comment" in env.read_text() and (env.stat().st_mode & 0o777) == 0o600
    with pytest.raises(SecretKeyError):
        promote(tmp_path / "missing.env")


def test_full_rotation_keeps_signed_webhooks_working(store, tmp_path, capsys):
    env = tmp_path / ".env"
    write_env(env, {PRIMARY: OLD})

    def lanterns():  # what a (re)started server would load from .env
        v = read_env(env)
        return LanternStore(store, v.get(PRIMARY), tuple(k for k in v.get(FALLBACKS, "").split(",") if k))

    def deliver(ls, lid, secret, n):
        body, ts = f'{{"n": {n}}}'.encode(), str(int(time.time()))
        return ls.receive_webhook(lid, None, body, "application/json", signature=f"v1={sign(secret, ts, body)}",
                                  timestamp=ts)

    ls = lanterns()
    a = ls.create("alice", "A", "x")
    b = ls.create("bob", "B", "x")
    sa = ls.issue_signing_secret(a["id"], "alice")
    sb = ls.issue_signing_secret(b["id"], "bob")
    sb2 = ls.issue_signing_secret(b["id"], "bob")            # b also has a previous secret in its grace period
    assert status(store.db, ls.box)["primary"] == 3

    stage(env)
    ls = lanterns()                                          # servers restarted: they can read the new key
    assert deliver(ls, a["id"], sa, 1)["accepted"]
    promote(env)
    ls = lanterns()
    assert status(store.db, ls.box) == {"primary": 0, "fallback": 3, "unreadable": 0, "unreadable_items": []}
    assert deliver(ls, a["id"], sa, 2)["accepted"]           # still verifies through the fallback
    with pytest.raises(SecretKeyError, match="reencrypt first"):
        finish(env, store.db)                                # nothing dropped while the old key is still needed
    assert reencrypt(store.db, ls.box) == {"reencrypted": 3, "already_primary": 0, "unreadable": 0}
    assert reencrypt(store.db, ls.box) == {"reencrypted": 0, "already_primary": 3, "unreadable": 0}
    assert finish(env, store.db) == 1
    ls = lanterns()
    assert ls.box.fallbacks == []
    assert deliver(ls, a["id"], sa, 3)["accepted"] and deliver(ls, b["id"], sb2, 4)["accepted"]
    assert deliver(ls, b["id"], sb, 5)["accepted"]           # b's previous secret survived the rotation too
    # the old key alone can no longer read anything
    with pytest.raises(WebhookRejected):
        deliver(LanternStore(store, OLD), a["id"], sa, 6)
    assert OLD not in capsys.readouterr().out


def test_unreadable_secrets_are_reported_and_finish_can_force(store, tmp_path):
    env = tmp_path / ".env"
    write_env(env, {PRIMARY: NEW})
    stray = LanternStore(store, "lost-key")
    lid = stray.create("alice", "Lost", "x")["id"]
    stray.issue_signing_secret(lid, "alice")
    box = SecretBox(NEW)
    st = status(store.db, box)
    assert st["unreadable"] == 1 and lid in st["unreadable_items"][0]
    assert reencrypt(store.db, box)["unreadable"] == 1
    with pytest.raises(SecretKeyError):
        finish(env, store.db)
    write_env(env, {FALLBACKS: "something"})
    assert finish(env, store.db, force=True) == 1


def test_cli_never_prints_keys(tmp_path, capsys, settings, monkeypatch):
    env = tmp_path / ".env"
    write_env(env, {PRIMARY: OLD})
    for cmd in ("status", "stage", "promote", "reencrypt", "status", "finish", "status"):
        main([cmd, "--env-file", str(env)])
    out = capsys.readouterr().out
    values = read_env(env)
    assert OLD not in out and values[PRIMARY] not in out
    assert "dropped 1 fallback" in out and FALLBACKS not in values
    assert f"primary key: {fingerprint(values[PRIMARY])}; fallbacks: none" in out
