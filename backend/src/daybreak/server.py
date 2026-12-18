"""FastAPI server: the platform API, app hosting, the data API and the web UI."""
import asyncio
import json
import mimetypes
import os
import shutil
import socket
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, StreamingResponse
from langchain_core.messages import AIMessage, AIMessageChunk, BaseMessage, HumanMessage, ToolMessage
from pydantic import BaseModel, Field

from daybreak.app_sandbox import APP_HEADERS, PAGE_HEADERS, AppSessions, SandboxOrigin, app_page
from daybreak.appstore import AppStore, Blocked, NotFound
from daybreak.browser_check import BrowserChecker
from daybreak.catalogue import load_catalogue
from daybreak.db import open_database
from daybreak.objects import open_object_store
from daybreak.config import Settings, load_settings
from daybreak.delivery import build_outbox
from daybreak.enterprise_data import USERS, AccessDenied, BadQuery, EnterpriseData
from daybreak.persistence import memory_namespace, open_persistence
from daybreak.recipe import Recipe, RecipeError, from_template, legacy_recipe, normalize, stale_parts
from daybreak.runtime_calls import RuntimeCaller, data_gate
from daybreak.sign_in import COOKIE, SESSION_SECONDS, LoginSessions

SDK = Path(__file__).parent / "sdk" / "daybreak.js"


class Platform:
    def __init__(self, settings: Settings, judge=None, checkpointer=None, data_tools=None, store=None,
                 lantern_agent_run=None, message_reviewer=None):
        self.settings = settings
        self.store = AppStore(settings.data_dir, settings.slots,
                              open_database(settings.database_url, settings.data_dir, settings.registry_schema),
                              open_object_store(settings))
        self.logins = LoginSessions(self.store.db)
        self.app_sessions = AppSessions(self.store.db)
        self.data = EnterpriseData(settings.data_dir / "enterprise.db")
        self.catalogue = load_catalogue(settings.catalogue_dir, settings.skills_dir)
        self.caller = RuntimeCaller(self.catalogue, settings, self.data)
        self.browser = (None if settings.browser_check == "off"
                        else BrowserChecker(self.data, required=settings.browser_check == "required",
                                       caller=self.caller, catalogue=self.catalogue))
        self._judge = judge
        self.checkpointer = checkpointer
        self.lg_store = store  # LangGraph store: per-owner builder memory
        self._data_tools = data_tools  # injectable for tests
        # Lanterns: persistent agents. agent_run is injectable for tests; the scheduler starts in the lifespan.
        from daybreak.lanterns import LanternRunner, LanternStore
        self.lanterns = LanternStore(self.store, settings.secret_key, settings.secret_key_fallbacks)
        self.outbox = build_outbox(settings, self.lanterns)
        self.lanterns.outbox = self.outbox
        if lantern_agent_run is None:
            from daybreak.lantern_agent import make_agent_run
            lantern_agent_run = make_agent_run(self)
        if message_reviewer is None:
            from daybreak.message_review import LazyReviewer
            message_reviewer = LazyReviewer(settings)
        from daybreak.lantern_watches import LanternWatches
        self.watches = LanternWatches(self.lanterns, self.data)
        self.lantern_runner = LanternRunner(self.lanterns, lantern_agent_run, settings.lantern_timeout, message_reviewer,
                                            self.watches)
        self.scheduler = None

    @property
    def judge(self):
        if self._judge is None:
            from daybreak.judge import LLMJudge
            self._judge = LLMJudge(self.settings)
        return self._judge

    def recipe_of(self, app: dict) -> Recipe:
        """The app's draft recipe; a legacy app (no stored recipe) gets the legacy recipe."""
        return Recipe.from_json(app["recipe"]) if app["recipe"] is not None else legacy_recipe(self.catalogue)

    def version_recipe_of(self, app_id: str, n: int) -> Recipe:
        raw = self.store.version_recipe(app_id, n)
        return Recipe.from_json(raw) if raw is not None else legacy_recipe(self.catalogue)

    def stale(self, recipe: Recipe) -> list[str]:
        return stale_parts(self.catalogue, recipe, self.settings)

    async def data_tools_for(self, owner: str) -> list:
        if self._data_tools is not None:
            return self._data_tools
        from daybreak.builder import data_tools
        return await data_tools(owner, self.settings)


def create_app(settings: Settings | None = None, platform: Platform | None = None) -> FastAPI:
    settings = settings or load_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if platform is not None:
            app.state.platform = platform
            yield
            return
        async with open_persistence(settings) as (saver, store):
            p = app.state.platform = Platform(settings, checkpointer=saver, store=store)
            loop_task = None
            if settings.lanterns == "on":
                from daybreak.lanterns import LanternScheduler
                p.scheduler = LanternScheduler(p.lantern_runner, tick=settings.lantern_tick)
                loop_task = asyncio.create_task(p.scheduler.serve())
            print(startup_summary(settings, p), flush=True)
            try:
                yield
            finally:
                if loop_task:
                    loop_task.cancel()
                    await p.scheduler.drain()
                p.store.db.close()

    api = FastAPI(title="Daybreak", lifespan=lifespan)
    api.add_middleware(SandboxOrigin)

    def P(request: Request) -> Platform:
        return request.app.state.platform

    def current_user(request: Request) -> dict:
        user = P(request).logins.user_of(request.cookies.get(COOKIE))
        if user not in USERS:
            raise HTTPException(401, "not signed in")
        return EnterpriseData.user(user)

    def owned_app(app_id: str, request: Request, user: dict = Depends(current_user)) -> dict:
        try:
            app = P(request).store.get_app(app_id)
        except NotFound:
            raise HTTPException(404, "no such app")
        if app["owner"] != user["id"]:
            raise HTTPException(403, "only the owner can do that")
        return app

    # ---- identity (dev sign-in; swap for SSO) ----
    class Login(BaseModel):
        user: str

    @api.get("/api/users")
    def users(request: Request):
        if not P(request).settings.dev_login:
            return []
        return [{"id": k, "name": v["name"], "title": v["title"]} for k, v in USERS.items()]

    @api.post("/api/login")
    def login(body: Login, request: Request, response: Response):
        p = P(request)
        if not p.settings.dev_login:
            raise HTTPException(403, "password-free sign-in is off on this server (DAYBREAK_DEV_LOGIN)")
        if body.user not in USERS:
            raise HTTPException(400, "unknown user")
        response.set_cookie(COOKIE, p.logins.open(body.user), max_age=SESSION_SECONDS, httponly=True, samesite="lax",
                            secure=p.settings.public_url.startswith("https://"))
        return EnterpriseData.user(body.user)

    @api.post("/api/logout")
    def logout(request: Request, response: Response):
        p, token = P(request), request.cookies.get(COOKIE)
        if user := p.logins.user_of(token):
            p.logins.end(token)
            p.app_sessions.end_all(user)   # apps left open in other tabs stop reading data too
        response.delete_cookie(COOKIE)
        return {"ok": True}

    @api.get("/api/me")
    def me(user: dict = Depends(current_user)):
        return user

    # ---- builder memory (long-term, per person, across all their apps) ----
    @api.get("/api/me/memory")
    async def my_memory(request: Request, user: dict = Depends(current_user)):
        store = P(request).lg_store
        if store is None:
            return []
        items = await store.asearch(memory_namespace(user["id"]), limit=100)
        out = []
        for it in items:
            content = it.value.get("content", "")
            out.append({"path": "/memories" + (it.key if it.key.startswith("/") else "/" + it.key),
                        "content": "\n".join(content) if isinstance(content, list) else str(content),
                        "updated_at": it.updated_at.isoformat() if it.updated_at else None})
        return out

    @api.post("/api/me/memory/clear")
    async def clear_memory(request: Request, user: dict = Depends(current_user)):
        p = P(request)
        if p.lg_store is None:
            return {"cleared": 0}
        ns = memory_namespace(user["id"])
        items = await p.lg_store.asearch(ns, limit=1000)
        for it in items:
            await p.lg_store.adelete(ns, it.key)
        p.store.audit(user["id"], None, "memory_clear", {"items": len(items)})
        return {"cleared": len(items)}

    @api.get("/api/config")
    def config(request: Request, user: dict = Depends(current_user)):
        s = P(request).settings
        return {"main_model": s.main_model, "judge_model": s.judge_model, "slots": s.slots,
                "persistence": "postgres" if s.database_url else "sqlite",
                "registry": P(request).store.db.kind, "objects": P(request).store.objects.kind,
                "lantern_model": s.lantern_model, "lanterns": s.lanterns}

    # ---- apps ----
    class NewApp(BaseModel):
        name: str
        description: str = ""
        template: str | None = None
        recipe: dict | None = None

    def app_view(p: Platform, app: dict, user: dict) -> dict:
        out = {**app, "is_owner": app["owner"] == user["id"],
               "owner_name": USERS.get(app["owner"], {}).get("name", app["owner"]),
               "template": (app["recipe"] or {}).get("template") or "legacy",
               "stale": bool(p.stale(p.recipe_of(app)))}
        if not out["is_owner"]:
            out.pop("recipe", None)  # the draft recipe is the owner's business
        else:
            out["versions"] = p.store.versions(app["id"])
            out["slots"] = p.store.slots_of(app["id"])
            out["building"] = p.store.run_active(app["id"])
        return out

    @api.get("/api/apps")
    def list_apps(request: Request, user: dict = Depends(current_user)):
        p = P(request)
        return [app_view(p, a, user) for a in p.store.list_apps()
                if p.store.can_view(a, user["id"], user["groups"])
                and (a["owner"] == user["id"] or a["published_version"] is not None)]

    @api.post("/api/apps")
    def new_app(body: NewApp, request: Request, user: dict = Depends(current_user)):
        p = P(request)
        try:
            # Neither template nor recipe: the app stays legacy (recipe NULL).
            raw = body.recipe if body.recipe is not None else (
                from_template(p.catalogue, body.template).to_json() if body.template is not None else None)
            recipe = None if raw is None else normalize(p.catalogue, raw, p.settings).to_json()
            return app_view(p, p.store.create_app(user["id"], body.name, body.description, recipe=recipe), user)
        except (Blocked, RecipeError) as e:
            raise HTTPException(400, str(e))

    @api.get("/api/apps/{app_id}")
    def get_app(app_id: str, request: Request, user: dict = Depends(current_user)):
        p = P(request)
        try:
            app = p.store.get_app(app_id)
        except NotFound:
            raise HTTPException(404, "no such app")
        if not p.store.can_view(app, user["id"], user["groups"]):
            raise HTTPException(404, "no such app")
        return app_view(p, app, user)

    # ---- recipes: the parts an app is built from ----
    @api.get("/api/catalogue")
    def catalogue(request: Request, user: dict = Depends(current_user)):
        return P(request).catalogue.public(P(request).settings)

    def recipe_view(p: Platform, app: dict) -> dict:
        r = p.recipe_of(app)
        pub = p.catalogue.public(p.settings)
        cost = {f"{kind}:{e['id']}": e["tokens"]
                for kind, key in (("server", "servers"), ("skill", "skills"), ("prompt", "prompts")) for e in pub[key]}
        parts = [f"server:{s}" for s in r.servers] + [f"skill:{k}" for k in r.skills] + [f"prompt:{r.prompt}"]
        return {"recipe": r.to_json(), "stale": p.stale(r), "suggestions": p.store.suggestions(app["id"]),
                "tokens": sum(cost.get(part, 0) for part in parts)}

    def save_recipe(p: Platform, app: dict, raw: dict, user: dict) -> None:
        """Validate and store a draft recipe. Parts of the stored draft that are stale now may stay; nothing new may."""
        allow = frozenset(p.stale(p.recipe_of(app)))
        try:
            recipe = normalize(p.catalogue, raw, p.settings, allow)
        except RecipeError as e:
            raise HTTPException(400, str(e))
        p.store.set_draft_recipe(app["id"], recipe.to_json(), user["id"])

    @api.get("/api/apps/{app_id}/recipe")
    def get_recipe(request: Request, app: dict = Depends(owned_app)):
        return recipe_view(P(request), app)

    @api.put("/api/apps/{app_id}/recipe")
    def put_recipe(request: Request, body: dict = Body(...), app: dict = Depends(owned_app),
                   user: dict = Depends(current_user)):
        p = P(request)
        if p.store.run_active(app["id"]):
            raise HTTPException(409, "the builder is working on this app")
        save_recipe(p, app, body, user)
        return recipe_view(p, p.store.get_app(app["id"]))

    class SuggestionAction(BaseModel):
        accept: bool

    @api.post("/api/apps/{app_id}/suggestions/{sid}")
    def resolve_suggestion(sid: int, body: SuggestionAction, request: Request, app: dict = Depends(owned_app),
                           user: dict = Depends(current_user)):
        p = P(request)
        s = next((x for x in p.store.suggestions(app["id"]) if x["id"] == sid), None)
        if s is None:
            raise HTTPException(404, "no such suggestion")
        if body.accept:
            draft = p.recipe_of(app).to_json()
            if s["kind"] == "server":
                server = p.catalogue.servers.get(s["part_id"])
                suggested = s["tools"] or ([t.name for t in server.tools] if server else [])
                existing = draft["servers"].get(s["part_id"], [])
                draft["servers"][s["part_id"]] = list(dict.fromkeys([*existing, *suggested]))  # union, in order
            elif s["kind"] == "skill":
                draft["skills"].append(s["part_id"])
            else:
                draft["prompt"] = s["part_id"]
            save_recipe(p, app, draft, user)  # 400 if the part is unavailable; the suggestion stays pending
        try:
            p.store.resolve_suggestion(app["id"], sid, "accepted" if body.accept else "dismissed")
        except NotFound:
            raise HTTPException(404, "no such suggestion")
        return recipe_view(p, p.store.get_app(app["id"]))

    @api.get("/api/apps/{app_id}/audit")
    def audit(request: Request, app: dict = Depends(owned_app)):
        return P(request).store.audit_log(app["id"])

    class VersionAction(BaseModel):
        version: int
        force: bool = False

    class ShareAction(BaseModel):
        principal: str

    def guarded(fn):
        try:
            return fn()
        except Blocked as e:
            raise HTTPException(409, str(e))
        except NotFound as e:
            raise HTTPException(404, f"not found: {e}")

    def stale_warning(p: Platform, out: dict, app_id: str, n: int) -> dict:
        """Publishing or rolling back to a version with stale parts is allowed, with a warning."""
        raw = p.store.version_recipe(app_id, n)
        stale = p.stale(Recipe.from_json(raw)) if raw is not None else []
        if stale:
            out["warning"] = "stale parts: " + ", ".join(stale)
        return out

    def app_event(p: Platform, app: dict, kind: str, payload: dict) -> None:
        """Wake the owner's Lanterns that watch their apps."""
        if p.lanterns.emit_app_event(app["owner"], kind, {"app_id": app["id"], "app_name": app["name"], **payload}):
            if p.scheduler is not None:
                p.scheduler.poke()

    @api.post("/api/apps/{app_id}/publish")
    def publish(body: VersionAction, request: Request, app: dict = Depends(owned_app), user: dict = Depends(current_user)):
        p = P(request)
        out = app_view(p, guarded(lambda: p.store.publish(app["id"], body.version, user["id"], body.force)), user)
        stale_warning(p, out, app["id"], body.version)
        app_event(p, app, "app_published", {"version": body.version})
        return out

    @api.post("/api/apps/{app_id}/rollback")
    def rollback(body: VersionAction, request: Request, app: dict = Depends(owned_app), user: dict = Depends(current_user)):
        p = P(request)
        out = app_view(p, guarded(lambda: p.store.rollback(app["id"], body.version, user["id"])), user)
        stale_warning(p, out, app["id"], body.version)
        app_event(p, app, "app_rolled_back", {"version": body.version})
        return out

    @api.post("/api/apps/{app_id}/share")
    def share(body: ShareAction, request: Request, app: dict = Depends(owned_app), user: dict = Depends(current_user)):
        p = P(request)
        principal = body.principal.strip()
        groups = {g for u in USERS.values() for g in u["groups"]}
        if principal not in USERS and principal not in groups:
            raise HTTPException(400, f"unknown user or group {principal!r}")
        out = app_view(p, guarded(lambda: p.store.share(app["id"], principal, user["id"])), user)
        app_event(p, app, "app_shared", {"principal": principal})
        return out

    @api.post("/api/apps/{app_id}/unshare")
    def unshare(body: ShareAction, request: Request, app: dict = Depends(owned_app), user: dict = Depends(current_user)):
        p = P(request)
        return app_view(p, guarded(lambda: p.store.unshare(app["id"], body.principal, user["id"])), user)

    # ---- builder conversation ----
    def thread(app_id: str) -> dict:
        return {"configurable": {"thread_id": f"app:{app_id}"}, "recursion_limit": 150}

    def msg_view(m: BaseMessage) -> dict | None:
        if isinstance(m, HumanMessage):
            return {"role": "user", "text": m.text if isinstance(m.text, str) else m.text()}
        if isinstance(m, AIMessage):
            text = m.text if isinstance(m.text, str) else m.text()
            return {"role": "assistant", "text": text,
                    "tool_calls": [{"name": t["name"], "args": t["args"]} for t in m.tool_calls]}
        if isinstance(m, ToolMessage):
            content = m.content if isinstance(m.content, str) else json.dumps(m.content)
            return {"role": "tool", "name": m.name, "text": content[:4000]}
        return None

    @api.get("/api/apps/{app_id}/messages")
    async def messages(request: Request, app: dict = Depends(owned_app), user: dict = Depends(current_user)):
        p = P(request)
        if p.checkpointer is None:
            return []
        # Rebuild state through the graph: raw checkpoints do not carry the full message list.
        from daybreak.builder import make_builder
        agent = await make_builder(app, user["name"], p.store, None, p.settings, p.checkpointer, [], None, p.lg_store,
                                   recipe=p.recipe_of(app), catalogue=p.catalogue)
        state = await agent.aget_state(thread(app["id"]))
        return [v for v in (msg_view(m) for m in state.values.get("messages", [])) if v]

    class Chat(BaseModel):
        message: str

    def suggestion_of(content: str) -> dict | None:
        """The suggestion row a suggest_part result carries (None for an error)."""
        try:
            return json.loads(content).get("suggestion")
        except (ValueError, AttributeError):
            return None

    @api.post("/api/apps/{app_id}/chat")
    async def chat(body: Chat, request: Request, app: dict = Depends(owned_app), user: dict = Depends(current_user)):
        p = P(request)
        recipe = p.recipe_of(app)
        stale = p.stale(recipe)
        if stale:
            raise HTTPException(409, "replace stale parts first: " + ", ".join(stale))
        holder = f"{socket.gethostname()}:{os.getpid()}:{uuid.uuid4().hex[:8]}"
        if not p.store.acquire_run(app["id"], holder):
            raise HTTPException(409, "the builder is already working on this app")
        p.store.audit(user["id"], app["id"], "chat", {"chars": len(body.message)})

        async def keep_lease():
            # Renew well before expiry; if this server dies, the lease lapses and another run can start.
            while True:
                await asyncio.sleep(p.store.LEASE_SECONDS / 4)
                await asyncio.to_thread(p.store.renew_run, app["id"], holder)

        async def events():
            def sse(obj: dict) -> str:
                return f"data: {json.dumps(obj, default=str)}\n\n"
            renewer = asyncio.create_task(keep_lease())
            try:
                from daybreak import builder
                tools = (p._data_tools if p._data_tools is not None  # injected by tests
                         else await builder.recipe_tools(app["owner"], recipe, p.catalogue, p.settings))
                # The builder edits a scratch checkout of the draft; whatever it wrote is committed back at the end,
                # even if the run fails, so no work is lost and any server can pick up the next run.
                with p.store.checkout(app["id"]) as workspace:
                    try:
                        agent = await builder.make_builder(app, user["name"], p.store, p.judge, p.settings,
                                                           p.checkpointer, tools, p.browser, p.lg_store, workspace,
                                                           recipe=recipe, catalogue=p.catalogue)
                        async for mode, chunk in agent.astream(
                                {"messages": [{"role": "user", "content": body.message}]},
                                config=thread(app["id"]), stream_mode=["messages", "updates"]):
                            if mode == "messages":
                                msg, meta = chunk
                                # Only the builder's own model node: the judge runs inside a tool and must not leak into chat.
                                if isinstance(msg, AIMessageChunk) and meta.get("langgraph_node") == "model":
                                    text = msg.text if isinstance(msg.text, str) else msg.text()
                                    if text:
                                        yield sse({"type": "token", "text": text})
                            elif mode == "updates":
                                for update in (chunk or {}).values():
                                    for m in (update or {}).get("messages", []) if isinstance(update, dict) else []:
                                        if isinstance(m, AIMessage) and m.tool_calls:
                                            for t in m.tool_calls:
                                                yield sse({"type": "tool_call", "name": t["name"], "args": t["args"]})
                                        elif isinstance(m, ToolMessage):
                                            content = m.content if isinstance(m.content, str) else json.dumps(m.content)
                                            yield sse({"type": "tool_result", "name": m.name, "text": content[:4000]})
                                            if m.name == "stage_preview":
                                                yield sse({"type": "staged"})
                                            elif m.name == "suggest_part" and (row := suggestion_of(content)):
                                                yield sse({"type": "suggestion", "suggestion": row})
                    finally:
                        shutil.rmtree(builder.run_skills_dir(workspace), ignore_errors=True)
                        p.store.commit_workspace(app["id"], workspace)
                yield sse({"type": "done"})
            except Exception as e:  # surface failures to the UI instead of a dead stream
                yield sse({"type": "error", "message": f"{type(e).__name__}: {e}"})
            finally:
                renewer.cancel()
                p.store.release_run(app["id"], holder)

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    # ---- data API: as the signed-in person (the platform's own pages) ----
    class Query(BaseModel):
        dataset: str
        filters: dict | None = None
        groupBy: list[str] | None = None
        metrics: list[dict] | None = None
        orderBy: list[dict] | None = None
        limit: int = 200

    def running_version(p: Platform, app_id: str, where: str, n: int, user: dict) -> int:
        """The version a running app is served from, if this viewer may reach it (as the file routes decide).
        Any failure is 404 "no such app", so nothing is revealed about apps the viewer can't see."""
        try:
            app = p.store.get_app(app_id)
            if where == "live":
                if p.store.can_view(app, user["id"], user["groups"]) and app["published_version"] is not None:
                    return app["published_version"]
            elif app["owner"] == user["id"]:
                slots = p.store.slots_of(app_id) if where == "slot" else {}
                if n in slots:
                    return slots[n]
                if where == "v":
                    return p.store.version(app_id, n)["n"]
        except NotFound:
            pass
        raise HTTPException(404, "no such app")

    def data_call(fn):
        try:
            return fn()
        except AccessDenied as e:
            raise HTTPException(403, str(e))
        except BadQuery as e:
            raise HTTPException(400, str(e))

    def audited(p: Platform, user: dict, app_id: str | None, call: str, dataset: str | None, fn):
        """Run a data read and record who read which dataset, and the outcome. Never the filters or the rows."""
        status = 500
        try:
            out = fn()
            status = 200
            return out
        except HTTPException as e:
            status = e.status_code
            raise
        finally:
            p.store.audit(user["id"], app_id, "app_data" if app_id else "data_read",
                          {"call": call, "dataset": dataset and dataset[:100], "status": status})

    @api.get("/api/data/datasets")
    def datasets(request: Request, user: dict = Depends(current_user)):
        p = P(request)
        return audited(p, user, None, "datasets", None, lambda: data_call(lambda: p.data.list_datasets(user["id"])))

    @api.get("/api/data/describe/{dataset}")
    def describe(dataset: str, request: Request, user: dict = Depends(current_user)):
        p = P(request)
        return audited(p, user, None, "describe", dataset,
                       lambda: data_call(lambda: p.data.describe(user["id"], dataset)))

    @api.post("/api/data/query")
    def query(q: Query, request: Request, user: dict = Depends(current_user)):
        p = P(request)
        return audited(p, user, None, "query", q.dataset, lambda: data_call(lambda: p.data.query(
            user["id"], q.dataset, q.filters, q.groupBy, q.metrics, q.orderBy, q.limit)))

    # ---- runtime API for running apps: the token in the path says who is viewing and which app this is ----
    class AppSession(BaseModel):
        user: dict
        app_id: str
        version: int

    def app_session(token: str, request: Request) -> AppSession:
        p = P(request)
        found = p.app_sessions.find(token)
        if found is None or found["user_id"] not in USERS:
            raise HTTPException(401, "this app's session has ended; reload the page")
        user = EnterpriseData.user(found["user_id"])
        version = running_version(p, found["app_id"], found["place"], found["n"], user)   # access may have changed
        return AppSession(user=user, app_id=found["app_id"], version=version)

    def gated_data(request: Request, s: AppSession, call: str, dataset: str | None, fn):
        """If the version has a recipe, the recipe must allow the matching enterprise-data tool."""
        p = P(request)

        def read():
            raw = p.store.version_recipe(s.app_id, s.version)
            path = f"/api/data/{call}" + (f"/{dataset}" if call == "describe" else "")
            reason = data_gate(p.catalogue, None if raw is None else Recipe.from_json(raw), path)
            if reason:
                raise HTTPException(403, reason)
            return data_call(fn)
        return audited(p, s.user, s.app_id, call, dataset, read)

    @api.get("/apps/run/{token}/api/me")
    def app_me(s: AppSession = Depends(app_session)):
        return s.user

    @api.get("/apps/run/{token}/api/data/datasets")
    def app_datasets(request: Request, s: AppSession = Depends(app_session)):
        return gated_data(request, s, "datasets", None, lambda: P(request).data.list_datasets(s.user["id"]))

    @api.get("/apps/run/{token}/api/data/describe/{dataset}")
    def app_describe(dataset: str, request: Request, s: AppSession = Depends(app_session)):
        return gated_data(request, s, "describe", dataset,
                          lambda: P(request).data.describe(s.user["id"], dataset))

    @api.post("/apps/run/{token}/api/data/query")
    def app_query(q: Query, request: Request, s: AppSession = Depends(app_session)):
        return gated_data(request, s, "query", q.dataset, lambda: P(request).data.query(
            s.user["id"], q.dataset, q.filters, q.groupBy, q.metrics, q.orderBy, q.limit))

    class Call(BaseModel):
        server: str
        tool: str
        args: dict = Field(default_factory=dict)

    @api.post("/apps/run/{token}/api/call")
    async def app_call(body: Call, request: Request, s: AppSession = Depends(app_session)):
        p = P(request)
        status, result = await p.caller.call(s.user, p.version_recipe_of(s.app_id, s.version), body.server, body.tool,
                                             body.args)
        p.store.audit(s.user["id"], s.app_id, "app_call", {"server": body.server, "tool": body.tool, "status": status})
        return JSONResponse(result, status_code=status)

    # ---- hosting ----
    from daybreak import lanterns_api
    lanterns_api.register(api, P, current_user)

    @api.get("/sdk/daybreak.js")
    @api.get("/sdk/vibe.js")  # apps published before the rename
    def sdk():
        return FileResponse(SDK, media_type="text/javascript")

    @api.get("/apps/run/{token}/f/{path:path}")
    def app_file(path: str, request: Request, s: AppSession = Depends(app_session)):
        found = P(request).store.read_version_file(s.app_id, s.version, path)
        if found is None:
            raise HTTPException(404, "not found")
        name, data = found
        return Response(data, media_type=mimetypes.guess_type(name)[0] or "application/octet-stream", headers=APP_HEADERS)

    def open_app(request: Request, user: dict, app: dict, place: str, n: int, version: int, path: str) -> Response:
        """The platform page that runs the app in a sandboxed frame. App code is never served from here."""
        p = P(request)
        if p.store.read_version_file(app["id"], version, path) is None:
            raise HTTPException(404, "not found")
        token = p.app_sessions.open(user["id"], app["id"], place, n)
        return HTMLResponse(app_page(app["name"], token, path, request.url.query), headers=PAGE_HEADERS)

    @api.get("/api/apps/{app_id}/versions/{n}/screenshots/{name}")
    def screenshot(app_id: str, n: int, name: str, request: Request, app: dict = Depends(owned_app)):
        if name not in {"owner.png", "restricted.png", "denied.png"}:
            raise HTTPException(404, "not found")
        data = P(request).store.get_check_artifact(app_id, n, name)
        if data is None:
            raise HTTPException(404, "no screenshot")
        return Response(data, media_type="image/png", headers={"Cache-Control": "no-store"})

    @api.get("/apps/{app_id}/slot/{slot}/{path:path}")
    def slot_file(app_id: str, slot: int, path: str, request: Request, app: dict = Depends(owned_app),
                  user: dict = Depends(current_user)):
        n = P(request).store.slots_of(app_id).get(slot)
        if n is None:
            raise HTTPException(404, "nothing staged in that slot")
        return open_app(request, user, app, "slot", slot, n, path)

    @api.get("/apps/{app_id}/v/{n}/{path:path}")
    def version_file(app_id: str, n: int, path: str, request: Request, app: dict = Depends(owned_app),
                     user: dict = Depends(current_user)):
        return open_app(request, user, app, "v", n, n, path)

    @api.get("/apps/{app_id}/live/{path:path}")
    def live_file(app_id: str, path: str, request: Request, user: dict = Depends(current_user)):
        p = P(request)
        try:
            app = p.store.get_app(app_id)
        except NotFound:
            raise HTTPException(404, "no such app")
        if not p.store.can_view(app, user["id"], user["groups"]) or app["published_version"] is None:
            raise HTTPException(404, "no such app")
        return open_app(request, user, app, "live", 0, app["published_version"], path)

    # ---- web UI (built by `npm run build` in web/) ----
    @api.get("/{path:path}", include_in_schema=False)
    def web(path: str):
        dist = settings.web_dist
        if not dist.exists():
            return Response("Web UI not built. Run: cd web && npm install && npm run build", media_type="text/plain")
        target = (dist / path).resolve()
        if path and target.is_relative_to(dist.resolve()) and target.is_file():
            return FileResponse(target)
        return FileResponse(dist / "index.html")

    return api


def startup_summary(settings: Settings, p: "Platform") -> str:
    """What this server is running, printed once at startup (no secrets)."""
    o = p.outbox
    email = f"SMTP {settings.smtp_host}:{settings.smtp_port}" if o.email else "off (DAYBREAK_SMTP_HOST unset)"
    if o.email and settings.smtp_port == 1025:
        email += " (Mailpit: http://127.0.0.1:8025)"
    slack = ("on, with Approve/Reject buttons" if o.slack_interactive else "on") if o.slack else "off (no bot token)"
    lanterns = (f"running here, checking every {settings.lantern_tick:g}s (model {settings.lantern_model})"
                if settings.lanterns == "on" else "off on this server (DAYBREAK_LANTERNS=off)")
    lines = [
        "Daybreak is up",
        f"  builder model     {settings.main_model}",
        f"  reviewer model    {settings.judge_model}",
        f"  Lanterns          {lanterns}",
        f"  state             {'Postgres' if settings.database_url else 'SQLite'}; app files in "
        f"{'S3 bucket ' + settings.s3_bucket if settings.s3_bucket else 'a local folder'}",
        f"  email delivery    {email}",
        f"  Slack delivery    {slack}",
        f"  signed webhooks   {'available' if settings.secret_key else 'unavailable (no DAYBREAK_SECRET_KEY)'}",
    ]
    if not os.environ.get("OPENAI_API_KEY") and "openai:" in settings.main_model + settings.judge_model:
        lines.append("  WARNING           OPENAI_API_KEY is not set: building, review and Lanterns will fail")
    return "\n".join(lines)


def main() -> None:
    import uvicorn
    reload = os.environ.get("DAYBREAK_RELOAD") == "1"  # restart on code changes (development)
    uvicorn.run("daybreak.server:create_app", factory=True, host=os.environ.get("DAYBREAK_HOST", "127.0.0.1"),
                port=int(os.environ.get("DAYBREAK_PORT", "8000")), reload=reload,
                reload_dirs=[str(Path(__file__).parent)] if reload else None)
