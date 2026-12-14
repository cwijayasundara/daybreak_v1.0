"""HTTP API for Lanterns, the inbox and approvals."""
from __future__ import annotations

import logging

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from daybreak.appstore import Blocked, NotFound
from daybreak.slack_interactions import SlackInteractions, SlackRequestRejected, verify
from daybreak.lanterns import LanternError, WebhookRejected, describe_schedule


class NewLantern(BaseModel):
    name: str
    instructions: str
    schedule: dict | None = None
    triggers: list[str] | None = None
    max_runs_per_day: int = 24


class LanternUpdate(BaseModel):
    name: str | None = None
    instructions: str | None = None
    schedule: dict | None = None
    triggers: list[str] | None = None
    max_runs_per_day: int | None = None
    status: str | None = None


class Text(BaseModel):
    text: str


class NewWatch(BaseModel):
    name: str
    query: dict
    every_minutes: int = 15
    wake_on: str = "any_change"


log = logging.getLogger("daybreak.api")


def _handle_slack(handler, body, ts, sig):
    try:
        log.info("slack interaction: %s", handler.handle(body, ts, sig))
    except SlackRequestRejected as e:
        log.warning("slack interaction rejected: %s", e)
    except Exception:
        log.exception("slack interaction failed")


class NotificationPrefs(BaseModel):
    email: bool | None = None
    slack: bool | None = None
    approvals: bool | None = None
    schedule: dict | None = None     # digest (off|hourly|daily), digest_at, tz, quiet_start, quiet_end
    instant: dict[str, bool] | None = None   # Lantern id -> skip my digest for its messages


class Decision(BaseModel):
    approve: bool


def register(api: FastAPI, P, current_user) -> None:
    def guarded(fn):
        try:
            return fn()
        except LanternError as e:
            raise HTTPException(400, str(e))
        except Blocked as e:
            raise HTTPException(409, str(e))
        except NotFound:
            raise HTTPException(404, "not found")

    def owned(lid: str, request: Request, user: dict = Depends(current_user)) -> dict:
        try:
            lantern = P(request).lanterns.get(lid)
        except NotFound:
            raise HTTPException(404, "no such Lantern")
        if lantern["owner"] != user["id"] or lantern["status"] == "retired":
            raise HTTPException(404, "no such Lantern")
        return lantern

    def view(request: Request, lantern: dict) -> dict:
        p = P(request)
        ls = p.lanterns
        last = ls.runs(lantern["id"], limit=1)
        import time
        return {**lantern, "schedule_text": describe_schedule(lantern["schedule"]),
                "running": p.lantern_runner.running(lantern["id"]),
                "runs_24h": ls.runs_since(lantern["id"], time.time() - 86400),
                "last_run": ({k: last[0][k] for k in ("id", "trigger", "status", "started_at", "finished_at", "summary", "error")}
                             if last else None),
                "pending_approvals": sum(1 for a in ls.approvals_for(lantern["id"]) if a["status"] == "pending"),
                "webhook": {**ls.webhook_info(lantern["id"]), "path": f"/api/hooks/lanterns/{lantern['id']}"},
                "watches": len(p.watches.list(lantern["id"])),
                "pending_events": len(ls.pending_events(lantern["id"]))}

    def poke(request: Request) -> None:
        if P(request).scheduler is not None:
            P(request).scheduler.poke()

    @api.get("/api/lanterns")
    def list_lanterns(request: Request, user: dict = Depends(current_user)):
        return [view(request, x) for x in P(request).lanterns.list(user["id"])]

    @api.post("/api/lanterns")
    def create_lantern(body: NewLantern, request: Request, user: dict = Depends(current_user)):
        lantern = guarded(lambda: P(request).lanterns.create(
            user["id"], body.name, body.instructions, body.schedule, body.triggers, body.max_runs_per_day))
        return view(request, lantern)

    @api.get("/api/lanterns/{lid}")
    def get_lantern(request: Request, lantern: dict = Depends(owned)):
        return view(request, lantern)

    @api.post("/api/lanterns/{lid}/update")
    def update_lantern(body: LanternUpdate, request: Request, lantern: dict = Depends(owned),
                       user: dict = Depends(current_user)):
        updated = guarded(lambda: P(request).lanterns.update(lantern["id"], user["id"], **body.model_dump()))
        poke(request)
        return view(request, updated) if updated["status"] != "retired" else {"retired": True}

    @api.post("/api/lanterns/{lid}/run")
    def run_now(request: Request, lantern: dict = Depends(owned), user: dict = Depends(current_user)):
        if lantern["status"] != "active":
            raise HTTPException(409, "the Lantern is paused; resume it first")
        P(request).lanterns.add_event(lantern["id"], "manual", {"by": user["id"]})
        poke(request)
        return view(request, P(request).lanterns.get(lantern["id"]))

    @api.post("/api/lanterns/{lid}/message")
    def message(body: Text, request: Request, lantern: dict = Depends(owned), user: dict = Depends(current_user)):
        text = body.text.strip()
        if not text:
            raise HTTPException(400, "empty message")
        if "messages" not in lantern["triggers"]:
            raise HTTPException(409, "this Lantern does not take messages (turn on the messages trigger)")
        P(request).lanterns.add_event(lantern["id"], "message", {"text": text[:4000]}, wake=lantern["status"] == "active")
        poke(request)
        return view(request, P(request).lanterns.get(lantern["id"]))

    @api.get("/api/lanterns/{lid}/runs")
    def runs(request: Request, limit: int = 20, lantern: dict = Depends(owned)):
        return P(request).lanterns.runs(lantern["id"], limit=min(limit, 100))

    @api.get("/api/lanterns/{lid}/activity")
    def activity(request: Request, lantern: dict = Depends(owned)):
        ls = P(request).lanterns
        return {"messages": ls.messages_from(lantern["id"]), "approvals": ls.approvals_for(lantern["id"]),
                "pending_events": ls.pending_events(lantern["id"])}

    @api.get("/api/lanterns/{lid}/memory")
    async def memory(request: Request, lantern: dict = Depends(owned)):
        store = P(request).lg_store
        if store is None:
            return []
        items = await store.asearch(("daybreak", "lanterns", lantern["id"], "memories"), limit=100)
        out = []
        for it in items:
            content = it.value.get("content", "")
            out.append({"path": "/memories" + (it.key if it.key.startswith("/") else "/" + it.key),
                        "content": "\n".join(content) if isinstance(content, list) else str(content)})
        return out

    @api.get("/api/lanterns/{lid}/watches")
    def watches(request: Request, lantern: dict = Depends(owned)):
        return P(request).watches.list(lantern["id"])

    @api.post("/api/lanterns/{lid}/watches")
    def add_watch(body: NewWatch, request: Request, lantern: dict = Depends(owned)):
        return guarded(lambda: P(request).watches.add(lantern["id"], body.name, body.query, body.every_minutes,
                                                      body.wake_on, created_by="owner"))

    @api.post("/api/lanterns/{lid}/watches/{watch_id}/delete")
    def remove_watch(watch_id: int, request: Request, lantern: dict = Depends(owned), user: dict = Depends(current_user)):
        guarded(lambda: P(request).watches.remove(lantern["id"], watch_id, user["id"]))
        return P(request).watches.list(lantern["id"])

    @api.post("/api/lanterns/{lid}/webhook/token")
    def issue_token(request: Request, lantern: dict = Depends(owned), user: dict = Depends(current_user)):
        """Issue (or replace) the webhook token. It is returned once and never shown again."""
        token = P(request).lanterns.issue_webhook_token(lantern["id"], user["id"])
        return {"token": token, "path": f"/api/hooks/lanterns/{lantern['id']}",
                "lantern": view(request, P(request).lanterns.get(lantern["id"]))}

    @api.post("/api/lanterns/{lid}/webhook/secret")
    def issue_secret(request: Request, lantern: dict = Depends(owned), user: dict = Depends(current_user)):
        """Switch to signed payloads (or rotate the signing secret). Returned once, stored encrypted."""
        secret = guarded(lambda: P(request).lanterns.issue_signing_secret(lantern["id"], user["id"]))
        return {"secret": secret, "path": f"/api/hooks/lanterns/{lantern['id']}",
                "lantern": view(request, P(request).lanterns.get(lantern["id"]))}

    @api.post("/api/lanterns/{lid}/webhook/revoke")
    def revoke_token(request: Request, lantern: dict = Depends(owned), user: dict = Depends(current_user)):
        P(request).lanterns.revoke_webhook(lantern["id"], user["id"])
        return view(request, P(request).lanterns.get(lantern["id"]))

    @api.post("/api/hooks/lanterns/{lid}", status_code=202)
    async def receive_hook(lid: str, request: Request):
        """For outside systems: no session. Either a bearer token, or (signed mode) X-Daybreak-Timestamp plus
        X-Daybreak-Signature: v1=HMAC-SHA256(secret, "<timestamp>.<raw body>"). Body: JSON or text, up to 64 KB."""
        auth = request.headers.get("authorization", "")
        token = auth[7:].strip() if auth.lower().startswith("bearer ") else None
        if int(request.headers.get("content-length") or 0) > 65_536 * 2:
            return JSONResponse({"detail": "payload too large"}, status_code=413)
        body = await request.body()
        try:
            out = P(request).lanterns.receive_webhook(
                lid, token, body, request.headers.get("content-type", ""),
                request.headers.get("x-daybreak-source") or request.headers.get("user-agent", ""),
                request.headers.get("idempotency-key"),
                signature=request.headers.get("x-daybreak-signature"),
                timestamp=request.headers.get("x-daybreak-timestamp"))
        except WebhookRejected as e:
            return JSONResponse({"detail": str(e)}, status_code=e.status)
        poke(request)
        return out

    @api.post("/api/slack/interactions", include_in_schema=False)
    async def slack_interactions(request: Request, background: BackgroundTasks):
        """Slack button clicks. Verified by Slack's signature; acknowledged at once, decided in the background."""
        s = P(request).settings
        if not (s.slack_signing_secret and P(request).outbox.slack):
            raise HTTPException(404, "Not Found")
        body = await request.body()
        if len(body) > 64 * 1024:
            raise HTTPException(413, "too large")
        handler = SlackInteractions(P(request).lanterns, P(request).outbox, s.slack_signing_secret, s.slack_team_id)
        ts, sig = request.headers.get("x-slack-request-timestamp"), request.headers.get("x-slack-signature")
        try:
            verify(s.slack_signing_secret, ts, body, sig)   # cheap check up front: forged requests get 401 now
        except SlackRequestRejected:
            raise HTTPException(401, "invalid signature")
        background.add_task(run_in_threadpool, _handle_slack, handler, body, ts, sig)
        return Response(status_code=200)

    @api.get("/api/me/notifications")
    def get_notifications(request: Request, user: dict = Depends(current_user)):
        o = P(request).outbox
        return {**o.prefs(user["id"]), "recent": o.recent(user["id"])}

    @api.post("/api/me/notifications")
    def set_notifications(request: Request, body: NotificationPrefs, user: dict = Depends(current_user)):
        o = P(request).outbox
        try:
            o.set_prefs(user["id"], body.email, body.slack, body.approvals)
            if body.schedule is not None:
                o.set_schedule(user["id"], body.schedule)
            for lid, on in (body.instant or {}).items():
                o.set_instant(user, lid, bool(on))
        except LookupError:
            raise HTTPException(404, "Not Found")
        except ValueError as e:
            raise HTTPException(400, str(e))
        return {**o.prefs(user["id"]), "recent": o.recent(user["id"])}

    @api.get("/api/inbox")
    def inbox(request: Request, user: dict = Depends(current_user)):
        ls = P(request).lanterns
        messages = ls.inbox(user)
        approvals = ls.approvals(user["id"], status="pending")
        return {"messages": messages, "approvals": approvals,
                "unread": sum(1 for m in messages if not m["is_read"]) + len(approvals)}

    @api.post("/api/inbox/{message_id}/read")
    def read(message_id: int, request: Request, user: dict = Depends(current_user)):
        guarded(lambda: P(request).lanterns.mark_read(message_id, user))
        return {"ok": True}

    @api.get("/api/approvals")
    def approvals(request: Request, status: str | None = None, user: dict = Depends(current_user)):
        return P(request).lanterns.approvals(user["id"], status=status)

    @api.post("/api/approvals/{approval_id}/decide")
    def decide(approval_id: int, body: Decision, request: Request, user: dict = Depends(current_user)):
        return guarded(lambda: P(request).lanterns.decide(approval_id, user, body.approve))
