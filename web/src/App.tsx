import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { api, lanternApi, streamChat, type App as AppT, type AssistantItem, type AuditEntry, type CatalogueT, type ChatItem, type Lantern, type User, type Version } from "./api";
import { Composer } from "./Composer";
import { Inbox, LanternDetail, LanternList, NewLantern } from "./Lanterns";
import { LoadoutTab } from "./LoadoutTab";

const PRINCIPALS = ["alice", "bob", "carol", "sales", "support", "everyone"];

export default function App() {
  const [me, setMe] = useState<User | null | undefined>(undefined);
  const [apps, setApps] = useState<AppT[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [models, setModels] = useState<{ main_model: string; judge_model: string; persistence: string } | null>(null);

  const [view, setView] = useState<"apps" | "compose" | "lanterns" | "inbox">("apps");
  const [catalogue, setCatalogue] = useState<CatalogueT | null>(null);
  const [catalogueError, setCatalogueError] = useState("");
  // The composer's description, sent as the new app's first builder message once its Builder mounts.
  const [firstMessage, setFirstMessage] = useState<{ appId: string; text: string } | null>(null);
  const [lanterns, setLanterns] = useState<Lantern[]>([]);
  const [lanternSel, setLanternSel] = useState<string | "new" | null>(null);
  const [unread, setUnread] = useState(0);

  const refreshApps = useCallback(async () => setApps(await api.apps()), []);
  const refreshLanterns = useCallback(async () => {
    const [ls, inbox] = await Promise.all([lanternApi.list(), lanternApi.inbox()]);
    setLanterns(ls); setUnread(inbox.unread);
  }, []);
  useEffect(() => {
    if (!me) return;
    refreshLanterns();
    const t = setInterval(refreshLanterns, 10000);
    return () => clearInterval(t);
  }, [me, refreshLanterns]);
  useEffect(() => { api.me().then(setMe).catch(() => setMe(null)); }, []);
  useEffect(() => {
    if (!me) return;
    refreshApps();
    api.config().then(setModels);
  }, [me, refreshApps]);
  useEffect(() => {  // fresh on every visit: availability (e.g. a connected Slack) can change
    if (view !== "compose") return;
    setCatalogueError("");
    api.catalogue().then(setCatalogue).catch((e) => setCatalogueError((e as Error).message));
  }, [view]);

  if (me === undefined) return <div className="center muted">Loading…</div>;
  if (me === null) return <Login onLogin={(u) => { setMe(u); setSelected(null); }} />;

  const mine = apps.filter((a) => a.is_owner);
  const shared = apps.filter((a) => !a.is_owner);
  const current = apps.find((a) => a.id === selected) ?? null;
  const currentLantern = lanterns.find((l) => l.id === lanternSel) ?? null;

  return (
    <div className="shell">
      <header className="topbar">
        <div className="brand">Daybreak</div>
        {models && (
          <div className="models">
            <span className="chip" title="Builder model">builder · {models.main_model}</span>
            <span className="chip" title="Pre-publish reviewer">reviewer · {models.judge_model}</span>
            <span className="chip" title="Conversations and builder memory">state · {models.persistence}</span>
          </div>
        )}
        <div className="who">
          <span>{me.name} <span className="muted">· {me.regions.join(", ")}</span></span>
          <button className="link" onClick={async () => { await api.logout(); setMe(null); setApps([]); setLanterns([]); setLanternSel(null); setView("apps"); }}>Switch user</button>
        </div>
      </header>
      <aside className="sidebar">
        <nav className="nav">
          <button className={view === "apps" || view === "compose" ? "active" : ""} onClick={() => setView("apps")}>Apps</button>
          <button className={view === "lanterns" ? "active" : ""} onClick={() => setView("lanterns")}>Lanterns</button>
          <button className={view === "inbox" ? "active" : ""} onClick={() => setView("inbox")}>
            Inbox{unread > 0 && <span className="count">{unread}</span>}
          </button>
        </nav>
        {(view === "apps" || view === "compose") && (
          <>
            <button className="primary wide" aria-pressed={view === "compose"}
              onClick={() => { setSelected(null); setView("compose"); }}>+ New app</button>
            <AppList title="My apps" apps={mine} selected={selected} onSelect={(id) => { setSelected(id); setView("apps"); }} />
            <AppList title="Shared with me" apps={shared} selected={selected} onSelect={(id) => { setSelected(id); setView("apps"); }}
              empty="Nothing shared with you yet." />
            <Memory refreshKey={apps} />
          </>
        )}
        {view === "lanterns" && (
          <LanternList lanterns={lanterns} selected={lanternSel} onSelect={setLanternSel} onNew={() => setLanternSel("new")} />
        )}
        {view === "inbox" && (
          <div className="muted small pad">Messages from Lanterns (yours, and others' once their owners approve) and requests waiting for you.</div>
        )}
      </aside>
      <main className="main">
        {view === "apps" && !current && <Welcome />}
        {view === "compose" && (catalogue
          ? <Composer catalogue={catalogue} onCancel={() => setView("apps")} onCreated={async (a, text) => {
              setFirstMessage({ appId: a.id, text });
              await refreshApps();
              setSelected(a.id);
              setView("apps");
            }} />
          : <div className="center muted">{catalogueError || "Loading the catalogue…"}</div>)}
        {view === "apps" && current && current.is_owner && (
          <Builder key={current.id} app={current} onChange={refreshApps}
            firstMessage={firstMessage?.appId === current.id ? firstMessage.text : undefined}
            onFirstSent={() => setFirstMessage(null)} />
        )}
        {view === "apps" && current && !current.is_owner && <LiveViewer app={current} />}
        {view === "lanterns" && lanternSel === "new" && (
          <NewLantern onCancel={() => setLanternSel(null)} onCreated={async (l) => { await refreshLanterns(); setLanternSel(l.id); }} />
        )}
        {view === "lanterns" && currentLantern && <LanternDetail key={currentLantern.id} lantern={currentLantern} onChange={refreshLanterns} />}
        {view === "lanterns" && !lanternSel && <LanternsWelcome />}
        {view === "inbox" && <Inbox onChange={refreshLanterns} />}
      </main>
    </div>
  );
}

function Login({ onLogin }: { onLogin: (u: User) => void }) {
  const [users, setUsers] = useState<{ id: string; name: string; title: string }[]>([]);
  useEffect(() => { api.users().then(setUsers); }, []);
  return (
    <div className="center">
      <div className="card login">
        <h1>Daybreak</h1>
        <p className="muted">Build internal apps on company data. Dev sign-in: pick who you are.</p>
        {users.map((u) => (
          <button key={u.id} className="user" onClick={async () => onLogin(await api.login(u.id))}>
            <strong>{u.name}</strong><span className="muted">{u.title}</span>
          </button>
        ))}
      </div>
    </div>
  );
}

function Welcome() {
  return (
    <div className="center">
      <div className="card welcome">
        <h2>Describe an app, get a live one</h2>
        <ol>
          <li>Create an app and tell the builder what you need.</li>
          <li>It writes a spec, builds the app on your data, and stages it in a preview slot.</li>
          <li>An independent reviewer checks every version before it can go live.</li>
          <li>Publish, share with people or groups, roll back any time. Everyone sees only the data they are allowed to.</li>
        </ol>
      </div>
    </div>
  );
}

function LanternsWelcome() {
  return (
    <div className="center">
      <div className="card welcome">
        <h2>Lanterns keep working while you're away</h2>
        <ol>
          <li>Tell a Lantern what to watch, in plain words, and when to wake up.</li>
          <li>It reads company data as you, remembers what it learned, and tells you only what matters.</li>
          <li>Messages to others, publishing and sharing wait in your inbox for approval.</li>
          <li>Every wake-up is in its run history, with what it looked at and what it did.</li>
        </ol>
      </div>
    </div>
  );
}

function AppList({ title, apps, selected, onSelect, empty }: {
  title: string; apps: AppT[]; selected: string | null; onSelect: (id: string) => void; empty?: string;
}) {
  return (
    <section className="applist">
      <h3>{title}</h3>
      {apps.length === 0 && <div className="muted small">{empty ?? "None yet."}</div>}
      {apps.map((a) => (
        <button key={a.id} className={"appitem" + (a.id === selected ? " active" : "")} onClick={() => onSelect(a.id)}>
          <span>{a.name}</span>
          {a.published_version != null ? <span className="badge live">live v{a.published_version}</span>
            : <span className="badge">draft</span>}
          {a.is_owner && a.stale && <span className="badge stale" title="A part of this app's loadout is stale: replace it before the next build">stale</span>}
          {!a.is_owner && <span className="muted small block">by {a.owner_name}</span>}
        </button>
      ))}
    </section>
  );
}

function Memory({ refreshKey }: { refreshKey: unknown }) {
  const [items, setItems] = useState<{ path: string; content: string; updated_at: string | null }[]>([]);
  const [open, setOpen] = useState(false);
  useEffect(() => { api.memory().then(setItems).catch(() => setItems([])); }, [refreshKey]);
  return (
    <section className="applist memory">
      <h3>Builder memory</h3>
      <div className="muted small">What the builder remembers about you across all your apps. Only you can see it.</div>
      {items.length === 0 ? <div className="muted small">Nothing yet.</div> : (
        <>
          <button className="link small" onClick={() => setOpen(!open)}>{open ? "Hide" : "Show"} ({items.length} file{items.length === 1 ? "" : "s"})</button>
          {open && items.map((m) => (
            <div key={m.path}><div className="small"><code>{m.path}</code></div><pre>{m.content}</pre></div>
          ))}
          <button className="link small" onClick={async () => {
            if (confirm("Clear everything the builder remembers about you?")) { await api.clearMemory(); setItems([]); }
          }}>Clear memory</button>
        </>
      )}
    </section>
  );
}

// /apps/... is a platform page that runs the app in its own sandboxed frame (backend app_sandbox.py),
// so these iframes need no sandbox attribute.
function LiveViewer({ app }: { app: AppT }) {
  return (
    <div className="live">
      <div className="livebar">
        <strong>{app.name}</strong> <span className="muted">by {app.owner_name} · v{app.published_version}</span>
        <a className="link" href={`/apps/${app.id}/live/`} target="_blank" rel="noreferrer">Open in new tab ↗</a>
      </div>
      <iframe title={app.name} src={`/apps/${app.id}/live/`} />
    </div>
  );
}

// ---------------- builder ----------------

function Builder({ app: initial, onChange, firstMessage, onFirstSent }: {
  app: AppT; onChange: () => void; firstMessage?: string; onFirstSent?: () => void;
}) {
  const [app, setApp] = useState(initial);
  const [mode, setMode] = useState<"build" | "loadout">("build");
  const [newSuggestions, setNewSuggestions] = useState(0);
  const firstSent = useRef(false);
  const [items, setItems] = useState<ChatItem[]>([]);
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [tab, setTab] = useState<"preview" | "versions" | "share" | "activity">("preview");
  const [slot, setSlot] = useState(1);
  const [pinned, setPinned] = useState<number | null>(null);
  const [frameKey, setFrameKey] = useState(0);

  const reload = useCallback(async () => {
    const a = await api.app(app.id);
    setApp(a);
    onChange();
    return a;
  }, [app.id, onChange]);

  useEffect(() => {
    // A brand-new app from the composer has no history; loading it would race the first message's stream.
    if (firstMessage && !firstSent.current) {
      firstSent.current = true;
      onFirstSent?.();
      send(firstMessage);
      return;
    }
    if (!firstSent.current) api.messages(app.id).then(setItems);
  }, [app.id]);

  const slotVersion = app.slots?.[String(slot)];
  const shownVersion = pinned ?? slotVersion ?? null;
  const version = app.versions?.find((v) => v.n === shownVersion) ?? null;
  const src = pinned != null ? `/apps/${app.id}/v/${pinned}/` : slotVersion != null ? `/apps/${app.id}/slot/${slot}/` : null;

  async function send(message?: string) {
    const text = (message ?? draft).trim();
    if (!text || busy) return;
    if (message === undefined) setDraft("");
    setError(""); setBusy(true);
    setItems((xs) => [...xs, { role: "user", text }, { role: "assistant", text: "", tool_calls: [] }]);
    const patchLast = (f: (m: AssistantItem) => void) =>
      setItems((xs) => {
        const copy = xs.slice();
        for (let i = copy.length - 1; i >= 0; i--) {
          const m = copy[i];
          if (m.role === "assistant") { const n = { ...m, tool_calls: [...(m.tool_calls ?? [])] }; f(n); copy[i] = n; break; }
        }
        return copy;
      });
    try {
      await streamChat(app.id, text, (e) => {
        if (e.type === "token") patchLast((m) => { m.text += e.text; });
        else if (e.type === "tool_call") {
          setItems((xs) => [...xs, { role: "assistant", text: "", tool_calls: [{ name: e.name, args: e.args }] }]);
        } else if (e.type === "tool_result") {
          setItems((xs) => [...xs, { role: "tool", name: e.name, text: e.text }, { role: "assistant", text: "", tool_calls: [] }]);
        } else if (e.type === "staged") {
          reload().then((a) => {
            const filled = Object.entries(a.slots ?? {});
            const latest = filled.sort((x, y) => y[1] - x[1])[0];
            if (latest) setSlot(Number(latest[0]));
            setPinned(null); setFrameKey((k) => k + 1); setTab("preview");
          });
        } else if (e.type === "suggestion") setNewSuggestions((n) => n + 1);
        else if (e.type === "error") setError(e.message);
      });
    } catch (err) {
      setError((err as Error).message);
    } finally {
      setBusy(false);
      setItems((xs) => xs.filter((m) => !(m.role === "assistant" && !m.text && !(m.tool_calls ?? []).length)));
      reload();
    }
  }

  return (
    <div className="builder-shell">
      <nav className="tabs modetabs" role="tablist" aria-label={`${app.name} views`}>
        <button role="tab" aria-selected={mode === "build"} className={mode === "build" ? "active" : ""} onClick={() => setMode("build")}>Build</button>
        <button role="tab" aria-selected={mode === "loadout"} className={mode === "loadout" ? "active" : ""}
          onClick={() => { setMode("loadout"); setNewSuggestions(0); }}>
          Loadout{newSuggestions > 0 && <span className="count" aria-label={`${newSuggestions} new suggestions`}>{newSuggestions}</span>}
          {app.stale && <span className="badge stale">stale</span>}
        </button>
      </nav>
      {/* Kept mounted so unsaved loadout edits survive a trip to the Build tab. */}
      <div className="loadout-wrap" hidden={mode !== "loadout"}>
        <LoadoutTab app={app} active={mode === "loadout"} refreshKey={newSuggestions} onChange={reload} />
      </div>
    <div className="builder" hidden={mode !== "build"}>
      <section className="chat">
        <div className="chathead">
          <strong>{app.name}</strong>
          {app.published_version != null
            ? <a className="badge live" href={`/apps/${app.id}/live/`} target="_blank" rel="noreferrer">live v{app.published_version} ↗</a>
            : <span className="badge">draft</span>}
        </div>
        <Transcript items={items} busy={busy} />
        {error && <div className="error">{error}</div>}
        <div className="composer">
          <textarea
            placeholder={items.length ? "Ask for a change…" : "Describe the app you need, who it is for, and what it should show."}
            value={draft} onChange={(e) => setDraft(e.target.value)}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }}
            disabled={busy}
          />
          <button className="primary" onClick={() => send()} disabled={busy || !draft.trim()}>{busy ? "Building…" : "Send"}</button>
        </div>
      </section>

      <section className="workbench">
        <nav className="tabs">
          {(["preview", "versions", "share", "activity"] as const).map((t) => (
            <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>
          ))}
        </nav>
        {tab === "preview" && (
          <div className="preview">
            <div className="slots">
              <span className="muted small">Staging slots</span>
              {Array.from({ length: 11 }, (_, i) => i + 1).map((s) => {
                const v = app.slots?.[String(s)];
                return (
                  <button key={s} className={"slot" + (s === slot && pinned == null ? " active" : "") + (v ? " filled" : "")}
                    title={v ? `v${v}` : "empty"} onClick={() => { setSlot(s); setPinned(null); }}>{s}</button>
                );
              })}
              {pinned != null && <span className="chip">viewing v{pinned} <button className="link" onClick={() => setPinned(null)}>×</button></span>}
              {src && <a className="link right" href={src} target="_blank" rel="noreferrer">Open ↗</a>}
            </div>
            {src ? <iframe key={src + frameKey} title="preview" src={src} />
              : <div className="center muted">Nothing staged here yet. Ask the builder for an app.</div>}
            {version && <ReviewCard app={app} version={version} onApp={(a) => { setApp(a); onChange(); }} />}
          </div>
        )}
        {tab === "versions" && <Versions app={app} onApp={(a) => { setApp(a); onChange(); }}
          onView={(n) => { setPinned(n); setTab("preview"); }} />}
        {tab === "share" && <Share app={app} onApp={(a) => { setApp(a); onChange(); }} />}
        {tab === "activity" && <Activity appId={app.id} />}
      </section>
    </div>
    </div>
  );
}

function Transcript({ items, busy }: { items: ChatItem[]; busy: boolean }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ behavior: "smooth" }); }, [items]);
  return (
    <div className="transcript">
      {items.length === 0 && <div className="muted small pad">The builder reads your data, writes a spec, builds, and stages the app for review.</div>}
      {items.map((m, i) => {
        if (m.role === "tool") return <ToolResult key={i} name={m.name} text={m.text} />;
        return (
          <div key={i} className={"msg " + m.role}>
            {m.text && <div className="bubble">{m.text}</div>}
            {(m.tool_calls ?? []).map((t, j) => (
              <div key={j} className="toolcall">⚙ {t.name} <code>{summarizeArgs(t.args)}</code></div>
            ))}
          </div>
        );
      })}
      {busy && <div className="muted small pad">Working…</div>}
      <div ref={end} />
    </div>
  );
}

function summarizeArgs(args: unknown): string {
  if (!args || typeof args !== "object") return "";
  const a = args as Record<string, unknown>;
  const key = a.file_path ?? a.path ?? a.dataset ?? a.note ?? a.pattern;
  return key ? String(key) : JSON.stringify(a).slice(0, 80);
}

function ToolResult({ name, text }: { name: string; text: string }) {
  const [open, setOpen] = useState(false);
  let headline = "";
  if (name === "stage_preview") {
    try {
      const r = JSON.parse(text);
      headline = `v${r.version} → slot ${r.slot} · checks ${r.checks.passed ? "passed" : "failed"} · review ${r.verdict.pass ? "passed" : "not passed"}`;
    } catch { /* fall through */ }
  }
  return (
    <div className="toolresult">
      <button className="link small" onClick={() => setOpen(!open)}>{open ? "▾" : "▸"} {name}{headline && `: ${headline}`}</button>
      {open && <pre>{text}</pre>}
    </div>
  );
}

function ReviewCard({ app, version, onApp }: { app: AppT; version: Version; onApp: (a: AppT) => void }) {
  const [error, setError] = useState("");
  const [warning, setWarning] = useState("");
  const isLive = app.published_version === version.n;
  const checks = version.checks;
  const verdict = version.verdict;
  const canForce = !!checks?.passed && !!verdict && !verdict.pass && app.shares.length === 0;
  async function act(force = false) {
    setError("");
    try { const a = await api.publish(app.id, version.n, force); onApp(a); setWarning(a.warning ?? ""); }
    catch (e) { setError((e as Error).message); }
  }
  return (
    <div className="review">
      <div className="reviewhead">
        <strong>v{version.n}</strong> <span className="muted">{version.note}</span>
        {isLive ? <span className="badge live">live</span> : (
          <span className="right">
            {verdict?.pass && checks?.passed && <button className="primary" onClick={() => act()}>Publish v{version.n}</button>}
            {canForce && <button className="danger" onClick={() => act(true)} title="Private apps only">Publish anyway</button>}
          </span>
        )}
      </div>
      <div className="reviewgrid">
        <div>
          <div className={"status " + (checks?.passed ? "ok" : "bad")}>Platform checks {checks?.passed ? "passed" : "failed"}</div>
          <IssueList issues={checks?.issues ?? []} />
        </div>
        <div>
          <div className={"status " + (verdict?.pass ? "ok" : "bad")}>
            Review {verdict ? (verdict.pass ? "passed" : "not passed") : "pending"}
            {verdict && verdict.score != null && <span className="muted"> · score {verdict.score.toFixed(2)}</span>}
          </div>
          {verdict?.summary && <p className="small">{verdict.summary}</p>}
          <IssueList issues={verdict?.issues ?? []} />
          {verdict?.judge_model && <div className="muted small">Reviewer: {verdict.judge_model}</div>}
        </div>
      </div>
      {checks?.browser && <BrowserPanel appId={app.id} n={version.n} browser={checks.browser} />}
      {warning && <div className="notice">Published with a warning: {warning}</div>}
      {error && <div className="error">{error}</div>}
    </div>
  );
}

function BrowserPanel({ appId, n, browser }: { appId: string; n: number; browser: NonNullable<Version["checks"]>["browser"] }) {
  if (!browser) return null;
  if (!browser.ran) return <div className="muted small">Browser check did not run.</div>;
  const limited = browser.restricted_viewer?.regions ?? [];
  const runs = [
    { key: "owner", label: "As you", run: browser.owner },
    { key: "restricted", label: `Viewer with less access (${limited.length ? limited.join(", ") : "no regions"})`, run: browser.restricted },
    { key: "denied", label: "Viewer without access", run: browser.denied },
  ] as const;
  return (
    <div className="browser">
      <div className="status">Browser check</div>
      <div className="shots">
        {runs.map(({ key, label, run }) => {
          if (!run) return null;
          const url = `/api/apps/${appId}/versions/${n}/screenshots/${key}.png`;
          const failed = run.page_errors.length > 0 || !!run.load_error || run.visible_chars === 0;
          return (
            <figure key={key} className={failed ? "bad" : ""}>
              {run.screenshot ? <a href={url} target="_blank" rel="noreferrer"><img src={url} alt={label} /></a>
                : <div className="noshot muted small">no screenshot</div>}
              <figcaption>
                <strong>{label}</strong>
                <span className="muted small"> · {run.data_calls.length} data call{run.data_calls.length === 1 ? "" : "s"}
                  {run.data_calls.length > 0 && ` (${[...new Set(run.data_calls.map((c) => c.status))].join(", ")})`}
                  {run.page_errors.length > 0 && ` · ${run.page_errors.length} uncaught error(s)`}</span>
              </figcaption>
            </figure>
          );
        })}
      </div>
    </div>
  );
}

function IssueList({ issues }: { issues: { severity: string; message: string; file?: string | null }[] }) {
  if (!issues.length) return null;
  return (
    <ul className="issues">
      {issues.map((i, k) => <li key={k} className={"sev-" + i.severity}><b>{i.severity}</b> {i.message}{i.file && <span className="muted"> ({i.file})</span>}</li>)}
    </ul>
  );
}

function Versions({ app, onApp, onView }: { app: AppT; onApp: (a: AppT) => void; onView: (n: number) => void }) {
  const [error, setError] = useState("");
  const [warning, setWarning] = useState("");
  const run = async (f: () => Promise<AppT>) => {
    setError(""); setWarning("");
    try { const a = await f(); onApp(a); setWarning(a.warning ?? ""); } catch (e) { setError((e as Error).message); }
  };
  const versions = app.versions ?? [];
  return (
    <div className="pane">
      {warning && <div className="notice">Done, with a warning: {warning}</div>}
      {error && <div className="error">{error}</div>}
      {versions.length === 0 && <div className="muted">No versions yet.</div>}
      <table className="versions">
        <thead><tr><th>Version</th><th>Note</th><th>Checks</th><th>Review</th><th /></tr></thead>
        <tbody>
          {versions.map((v) => {
            const live = app.published_version === v.n;
            return (
              <tr key={v.n} className={live ? "liverow" : ""}>
                <td>v{v.n} {live && <span className="badge live">live</span>}</td>
                <td>{v.note}<div className="muted small">{new Date(v.created_at * 1000).toLocaleString()}</div></td>
                <td>{v.checks?.passed ? "✓" : "✗"}</td>
                <td>{v.verdict ? (v.verdict.pass ? `✓ ${v.verdict.score.toFixed(2)}` : `✗ ${v.verdict.score?.toFixed?.(2) ?? ""}`) : "…"}</td>
                <td className="actions">
                  <button className="link" onClick={() => onView(v.n)}>View</button>
                  {!live && v.was_published && <button className="link" onClick={() => run(() => api.rollback(app.id, v.n))}>Roll back to this</button>}
                  {!live && !v.was_published && v.verdict?.pass && v.checks?.passed &&
                    <button className="link" onClick={() => run(() => api.publish(app.id, v.n))}>Publish</button>}
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

function Share({ app, onApp }: { app: AppT; onApp: (a: AppT) => void }) {
  const [who, setWho] = useState("sales");
  const [error, setError] = useState("");
  const options = useMemo(() => PRINCIPALS.filter((p) => p !== app.owner && !app.shares.includes(p)), [app]);
  const run = async (f: () => Promise<AppT>) => { setError(""); try { onApp(await f()); } catch (e) { setError((e as Error).message); } };
  return (
    <div className="pane">
      <p className="muted small">Apps are private until you share them. Viewers only ever see rows their own access allows,
        so the same app can show different numbers to different people.</p>
      {app.published_version == null && <p>Publish a reviewed version first; only live versions can be shared.</p>}
      <div className="row">
        <select value={who} onChange={(e) => setWho(e.target.value)}>
          {options.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
        <button className="primary" disabled={!options.length} onClick={() => run(() => api.share(app.id, who))}>Share</button>
      </div>
      {error && <div className="error">{error}</div>}
      <h4>Shared with</h4>
      {app.shares.length === 0 && <div className="muted small">Only you.</div>}
      <div className="row wrap">
        {app.shares.map((p) => (
          <span key={p} className="chip">{p} <button className="link" onClick={() => run(() => api.unshare(app.id, p))}>×</button></span>
        ))}
      </div>
      {app.published_version != null && (
        <p className="small">Live link: <a href={`/apps/${app.id}/live/`} target="_blank" rel="noreferrer">{location.origin}/apps/{app.id}/live/</a></p>
      )}
    </div>
  );
}

function Activity({ appId }: { appId: string }) {
  const [log, setLog] = useState<AuditEntry[]>([]);
  useEffect(() => { api.audit(appId).then(setLog); }, [appId]);
  return (
    <div className="pane">
      <table className="versions">
        <thead><tr><th>When</th><th>Who</th><th>What</th><th>Detail</th></tr></thead>
        <tbody>
          {log.map((e) => (
            <tr key={e.id}>
              <td className="small">{new Date(e.ts * 1000).toLocaleString()}</td>
              <td>{e.actor}</td><td>{e.action}</td>
              <td className="small muted">{JSON.stringify(e.detail)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
