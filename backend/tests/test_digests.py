from datetime import datetime, timezone

import pytest

from daybreak.delivery import Directory, Outbox, RetryLater, next_digest, quiet_until, validate_schedule
from daybreak.lanterns import LanternStore
from test_delivery import FakeEmail, FakeSlack


def ts(y, mo, d, h, mi=0, tz=timezone.utc):
    return datetime(y, mo, d, h, mi, tzinfo=tz).timestamp()


NOW = ts(2026, 12, 14, 10, 30)      # Monday 10:30 UTC (London is on GMT in December)


@pytest.fixture
def env(store):
    lanterns = LanternStore(store)
    email, slack = FakeEmail(), FakeSlack()
    outbox = Outbox(lanterns, Directory({"alice": "U_ALICE", "bob": "U_BOB"}), email, slack)
    lanterns.outbox = outbox
    outbox.set_prefs("alice", email=True, slack=True)
    lantern = lanterns.create("alice", "W", "x")
    return lanterns, outbox, email, slack, lantern


def run(outbox, now):
    out = {}
    for d in outbox.claim(now=now):
        s = outbox.deliver(d, now=now)
        out[s] = out.get(s, 0) + 1
    for batch in outbox.claim_digests(now=now):
        s = "digest_" + outbox.deliver_digest(batch, now=now)
        out[s] = out.get(s, 0) + 1
    return out


def post(lanterns, lantern, title, now, body="body"):
    mid = lanterns._x("INSERT INTO lantern_messages (lantern_id, recipient, title, body, created_at) "
                      "VALUES (?,?,?,?,?) RETURNING id", (lantern["id"], "alice", title, body, now))[0]["id"]
    lanterns.outbox.on_message(mid, now=now)
    return mid


def test_schedule_maths():
    london = {"digest": "daily", "digest_at": "08:00", "tz": "Europe/London", "quiet_start": "22:00", "quiet_end": "07:00"}
    assert next_digest(london, NOW) == ts(2026, 12, 15, 8)
    assert next_digest({**london, "digest": "hourly"}, NOW) == ts(2026, 12, 14, 11)
    assert next_digest({**london, "digest": "off"}, NOW) is None
    assert quiet_until(london, NOW) is None
    assert quiet_until(london, ts(2026, 12, 14, 23)) == ts(2026, 12, 15, 7)        # before midnight
    assert quiet_until(london, ts(2026, 12, 15, 3)) == ts(2026, 12, 15, 7)         # after midnight
    lunch = {**london, "quiet_start": "12:00", "quiet_end": "13:00"}
    assert quiet_until(lunch, ts(2026, 12, 14, 12, 30)) == ts(2026, 12, 14, 13)
    ny = {**london, "tz": "America/New_York"}                                       # EST = UTC-5
    assert quiet_until(ny, ts(2026, 12, 15, 4)) == ts(2026, 12, 15, 12)             # 23:00 local -> 07:00 local
    summer = {**london, "digest_at": "08:00"}                                       # BST = UTC+1
    assert next_digest(summer, ts(2026, 7, 1, 12)) == ts(2026, 7, 2, 7)
    for bad in ({"digest": "weekly"}, {"digest_at": "8am"}, {"tz": "Mars/Base"},
                {"quiet_start": "22:00"}, {"quiet_start": "07:00", "quiet_end": "07:00"}):
        with pytest.raises(ValueError):
            validate_schedule(bad)


def test_daily_digest_bundles_messages_into_one_send_per_channel(env):
    lanterns, outbox, email, slack, lantern = env
    outbox.set_schedule("alice", {"digest": "daily", "digest_at": "08:00", "tz": "Europe/London"}, now=NOW)
    for i in range(3):
        post(lanterns, lantern, f"Deal {i}", NOW + i, body=f"SO-{i} closed")
    assert run(outbox, NOW + 60) == {}                                    # held until 08:00 tomorrow
    assert {r["status"] for r in outbox.recent("alice")} == {"held"}
    assert run(outbox, ts(2026, 12, 15, 8)) == {"digest_sent": 2}
    assert len(email.sent) == 1 and len(slack.sent) == 1
    assert email.sent[0]["subject"] == "[Daybreak] Digest: 3 new messages"
    assert all(f"Deal {i}" in email.sent[0]["text"] and f"SO-{i} closed" in email.sent[0]["text"] for i in range(3))
    assert slack.sent[0]["text"].startswith("*Daybreak digest: 3 new messages*")
    assert {r["status"] for r in outbox.recent("alice")} == {"sent"}
    assert run(outbox, ts(2026, 12, 16, 8)) == {}                         # nothing new, nothing sent


def test_approvals_skip_the_digest_but_respect_quiet_hours(env):
    lanterns, outbox, email, slack, lantern = env
    outbox.set_schedule("alice", {"digest": "daily", "tz": "Europe/London", "quiet_start": "22:00",
                                  "quiet_end": "07:00"}, now=NOW)
    lanterns.request_approval(lantern["id"], None, "share_app", {"app_id": "a", "principal": "sales"}, "r", now=NOW)
    assert run(outbox, NOW) == {"sent": 2}                                # daytime: right away
    late = ts(2026, 12, 14, 23)
    lanterns.request_approval(lantern["id"], None, "share_app", {"app_id": "b", "principal": "sales"}, "r", now=late)
    lanterns._x("UPDATE deliveries SET next_attempt_at = ? WHERE status = 'pending'", (late,))
    assert run(outbox, late) == {"deferred": 2}
    assert run(outbox, ts(2026, 12, 15, 6, 59)) == {}
    assert run(outbox, ts(2026, 12, 15, 7)) == {"sent": 2}
    assert max(r["attempts"] for r in outbox.recent("alice")) == 1          # waiting is not an attempt


def test_instant_messages_wait_for_the_end_of_quiet_hours(env):
    lanterns, outbox, email, _, lantern = env
    outbox.set_schedule("alice", {"tz": "Europe/London", "quiet_start": "22:00", "quiet_end": "07:00"}, now=NOW)
    night = ts(2026, 12, 14, 23, 15)
    post(lanterns, lantern, "Late deal", night)
    assert run(outbox, night) == {"deferred": 2}
    assert email.sent == []
    assert run(outbox, ts(2026, 12, 15, 7)) == {"sent": 2}


def test_turning_quiet_hours_off_releases_what_was_waiting(env):
    lanterns, outbox, email, _, lantern = env
    outbox.set_schedule("alice", {"tz": "Europe/London", "quiet_start": "22:00", "quiet_end": "07:00"}, now=NOW)
    night = ts(2026, 12, 14, 23, 15)
    post(lanterns, lantern, "Late deal", night)
    assert run(outbox, night) == {"deferred": 2}
    assert {r["last_error"] for r in outbox.recent("alice")} == {"waiting for quiet hours to end"}
    outbox.set_schedule("alice", {"quiet_start": None, "quiet_end": None}, now=night + 60)
    assert run(outbox, night + 61) == {"sent": 2}


def test_a_digest_due_in_quiet_hours_waits_too(env):
    lanterns, outbox, email, _, lantern = env
    outbox.set_schedule("alice", {"digest": "daily", "digest_at": "06:00", "tz": "Europe/London",
                                  "quiet_start": "22:00", "quiet_end": "07:00"}, now=NOW)
    post(lanterns, lantern, "One", NOW)
    assert run(outbox, ts(2026, 12, 15, 6)) == {"digest_deferred": 2}
    assert run(outbox, ts(2026, 12, 15, 7)) == {"digest_sent": 2}


def test_changing_settings_moves_held_messages(env):
    lanterns, outbox, email, _, lantern = env
    outbox.set_schedule("alice", {"digest": "daily", "digest_at": "08:00", "tz": "UTC"}, now=NOW)
    post(lanterns, lantern, "Held", NOW)
    outbox.set_schedule("alice", {"digest": "hourly"}, now=NOW + 1)
    assert run(outbox, ts(2026, 12, 14, 11)) == {"digest_sent": 2}
    post(lanterns, lantern, "Held again", NOW + 3700)
    outbox.set_schedule("alice", {"digest": "off"}, now=NOW + 3701)        # back to instant: released at once
    assert run(outbox, NOW + 3702) == {"sent": 2}


def test_digest_rechecks_each_item_and_retries_as_a_batch(env):
    lanterns, outbox, email, slack, lantern = env
    outbox.set_prefs("alice", slack=False)
    outbox.set_schedule("alice", {"digest": "hourly", "tz": "UTC"}, now=NOW)
    post(lanterns, lantern, "Keep", NOW)
    gone = post(lanterns, lantern, "Gone", NOW)
    lanterns._x("DELETE FROM lantern_messages WHERE id = ?", (gone,))
    email.fail = RetryLater("SMTP down")
    hour = ts(2026, 12, 14, 11)
    assert run(outbox, hour) == {"digest_retry": 1}
    email.fail = None
    assert run(outbox, hour + 30) == {}                                   # backing off
    assert run(outbox, hour + 61) == {"digest_sent": 1}
    assert "Keep" in email.sent[0]["text"] and "Gone" not in email.sent[0]["text"]
    assert email.sent[0]["subject"] == "[Daybreak] Digest: 1 new message"
    assert sorted(r["status"] for r in outbox.recent("alice")) == ["sent", "skipped"]


def test_digest_turned_off_channel_skips(env):
    lanterns, outbox, email, slack, lantern = env
    outbox.set_schedule("alice", {"digest": "hourly", "tz": "UTC"}, now=NOW)
    post(lanterns, lantern, "x", NOW)
    outbox.set_prefs("alice", slack=False)
    assert run(outbox, ts(2026, 12, 14, 11)) == {"digest_sent": 1, "digest_skipped": 1}
    assert slack.sent == []


def test_link_mode_digest_has_titles_only(env):
    lanterns, outbox, email, slack, lantern = env
    outbox.content = "link"
    outbox.set_schedule("alice", {"digest": "hourly", "tz": "UTC"}, now=NOW)
    post(lanterns, lantern, "Totals", NOW, body="EMEA $3.9M")
    run(outbox, ts(2026, 12, 14, 11))
    assert "Totals" in email.sent[0]["text"] and "EMEA $3.9M" not in email.sent[0]["text"]
    assert "EMEA $3.9M" not in slack.sent[0]["text"]


def test_per_lantern_override_skips_the_digest_but_not_quiet_hours(env):
    lanterns, outbox, email, slack, lantern = env
    urgent = lanterns.create("alice", "Urgent", "x")
    outbox.set_schedule("alice", {"digest": "daily", "digest_at": "08:00", "tz": "Europe/London",
                                  "quiet_start": "22:00", "quiet_end": "07:00"}, now=NOW)
    alice = {"id": "alice", "groups": ["sales", "support", "everyone"]}
    assert [x["name"] for x in outbox.set_instant(alice, urgent["id"], True, now=NOW)] == ["Urgent"]
    post(lanterns, lantern, "Routine", NOW)
    post(lanterns, urgent, "Outage", NOW)
    assert run(outbox, NOW + 1) == {"sent": 2}                            # the urgent one, by email and Slack
    assert "Outage" in email.sent[0]["subject"]
    night = ts(2026, 12, 14, 23)
    post(lanterns, urgent, "Night outage", night)
    assert run(outbox, night) == {"deferred": 2}                          # quiet hours still apply
    assert run(outbox, ts(2026, 12, 15, 7)) == {"sent": 2}
    assert run(outbox, ts(2026, 12, 15, 8)) == {"digest_sent": 2}         # the routine one, in the digest
    assert "Routine" in email.sent[-1]["text"] and "Outage" not in email.sent[-1]["text"]


def test_turning_an_override_on_releases_what_was_held(env):
    lanterns, outbox, email, _, lantern = env
    outbox.set_schedule("alice", {"digest": "daily", "tz": "UTC"}, now=NOW)
    other = lanterns.create("alice", "Other", "x")
    post(lanterns, lantern, "From W", NOW)
    post(lanterns, other, "From Other", NOW)
    outbox.set_instant({"id": "alice", "groups": []}, lantern["id"], True, now=NOW + 5)
    assert run(outbox, NOW + 6) == {"sent": 2}
    assert {r["status"] for r in outbox.recent("alice") if r["status"] != "sent"} == {"held"}
    outbox.set_instant({"id": "alice", "groups": []}, lantern["id"], False, now=NOW + 7)
    post(lanterns, lantern, "From W again", NOW + 8)
    assert run(outbox, NOW + 9) == {}                                     # back in the digest


def test_overrides_are_the_recipients_choice_and_need_a_connection(env):
    lanterns, outbox, email, slack, lantern = env
    bob = {"id": "bob", "groups": ["sales", "everyone"]}
    with pytest.raises(LookupError):
        outbox.set_instant(bob, lantern["id"], True)                      # alice's Lantern has never messaged bob
    with pytest.raises(LookupError):
        outbox.set_instant(bob, "ln-nope", True)
    lanterns.post_message(lantern["id"], "sales", "Team note", "x")       # now it has, through his group
    assert outbox.set_instant(bob, lantern["id"], True)[0]["id"] == lantern["id"]
    assert outbox.instant_lanterns("alice") == []                         # bob's choice does not touch alice's
