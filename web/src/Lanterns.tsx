import { useCallback, useEffect, useState } from "react";
import { lanternApi, type Approval, type InboxMessage, type Lantern, type LanternRun, type Schedule, type Watch, type Notifications, type DeliverySchedule } from "./api";

const TZ = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";

const TEMPLATES: { name: string; instructions: string; schedule: Schedule; triggers: string[] }[] = [
  {
    name: "Morning sales pulse",
    instructions: "Every morning, check closed sales for the last 7 days against the 7 days before, by region and product. " +
      "Tell me only what moved by more than 10%, with the numbers. If nothing moved, stay quiet. Remember last week's totals.",
    schedule: { daily_at: "08:00", tz: TZ }, triggers: ["messages"],
  },
  {
    name: "Big-deal watcher",
    instructions: "Watch for newly closed orders over $50,000 in my regions. Tell me about each one once (customer, product, amount, rep). " +
      "Keep a note of which order ids you have already reported.",
    schedule: { every_minutes: 60 }, triggers: ["messages"],
  },
  {
    name: "App steward",
    instructions: "Look after my Daybreak apps. When one is published or rolled back, check that its data still makes sense and tell me if anything looks off. " +
      "If an app has a newer version that passed review and is not live, propose publishing it with a one-line reason.",
    schedule: { manual: true }, triggers: ["messages", "app_events"],
  },
];

export function when(ts: number | null | undefined): string {
  if (!ts) return "—";
  const d = new Date(ts * 1000), now = Date.now(), diff = (d.getTime() - now) / 1000;
  const abs = Math.abs(diff);
  const rel = abs < 60 ? "moments" : abs < 3600 ? `${Math.round(abs / 60)} min` : abs < 86400 ? `${Math.round(abs / 3600)} h` : `${Math.round(abs / 86400)} d`;
  return diff > 0 ? `in ${rel}` : rel === "moments" ? "just now" : `${rel} ago`;
}

// ---------------------------------------------------------------- list + create

export function LanternList({ lanterns, selected, onSelect, onNew }: {
  lanterns: Lantern[]; selected: string | null; onSelect: (id: string) => void; onNew: () => void;
}) {
  return (
    <>
      <button className="primary wide" onClick={onNew}>+ New Lantern</button>
      <section className="applist">
        <h3>My Lanterns</h3>
        {lanterns.length === 0 && <div className="muted small">None yet. A Lantern works for you on a schedule or when things happen.</div>}
        {lanterns.map((l) => (
          <button key={l.id} className={"appitem lantern-item" + (l.id === selected ? " active" : "")} onClick={() => onSelect(l.id)}>
            <span className="row">
              <span className={"dot " + (l.running ? "dot-run" : l.status === "paused" ? "dot-off" : l.last_run?.status === "error" ? "dot-bad" : "dot-on")} />
              <strong>{l.name}</strong>
              {l.pending_approvals > 0 && <span className="badge right">{l.pending_approvals}</span>}
            </span>
            <span className="muted small block">{l.status === "paused" ? "paused" : l.schedule_text}{l.last_run ? ` · ran ${when(l.last_run.started_at)}` : ""}</span>
          </button>
        ))}
      </section>
    </>
  );
}

function ScheduleEditor({ value, onChange }: { value: Schedule; onChange: (s: Schedule) => void }) {
  const kind = value.every_minutes ? "every" : value.daily_at ? "daily" : "manual";
  return (
    <div className="row wrap">
      <select value={kind} onChange={(e) => {
        const k = e.target.value;
        onChange(k === "every" ? { every_minutes: 60 } : k === "daily" ? { daily_at: "08:00", tz: TZ } : { manual: true });
      }}>
        <option value="manual">Only when asked or triggered</option>
        <option value="every">Every…</option>
        <option value="daily">Daily at…</option>
      </select>
      {kind === "every" && (
        <select value={value.every_minutes} onChange={(e) => onChange({ every_minutes: Number(e.target.value) })}>
          {[5, 15, 30, 60, 120, 240, 720].map((m) => <option key={m} value={m}>{m < 60 ? `${m} minutes` : `${m / 60} hour${m > 60 ? "s" : ""}`}</option>)}
        </select>
      )}
      {kind === "daily" && (
        <>
          <input type="time" value={value.daily_at} onChange={(e) => onChange({ daily_at: e.target.value, tz: value.tz || TZ })} />
          <span className="muted small">{value.tz || TZ}</span>
        </>
      )}
    </div>
  );
}

function TriggerEditor({ value, onChange }: { value: string[]; onChange: (t: string[]) => void }) {
  const toggle = (t: string) => onChange(value.includes(t) ? value.filter((x) => x !== t) : [...value, t]);
  return (
    <div className="row wrap">
      <label className="check"><input type="checkbox" checked={value.includes("messages")} onChange={() => toggle("messages")} /> Wake when I message it</label>
      <label className="check"><input type="checkbox" checked={value.includes("app_events")} onChange={() => toggle("app_events")} /> Wake when my apps are published, rolled back or shared</label>
    </div>
  );
}

export function NewLantern({ onCreated, onCancel }: { onCreated: (l: Lantern) => void; onCancel: () => void }) {
  const [name, setName] = useState("");
  const [instructions, setInstructions] = useState("");
  const [schedule, setSchedule] = useState<Schedule>({ manual: true });
  const [triggers, setTriggers] = useState<string[]>(["messages"]);
  const [budget, setBudget] = useState(24);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  return (
    <div className="page">
      <h2>New Lantern</h2>
      <p className="muted">A Lantern is an agent that keeps working for you: it wakes on a schedule or when something happens,
        reads company data as you, remembers what it learned, and reports to your inbox. Anything that reaches other people
        or changes what they see waits for your approval.</p>
      <div className="row wrap templates">
        <span className="muted small">Start from:</span>
        {TEMPLATES.map((t) => (
          <button key={t.name} className="chip-button" onClick={() => { setName(t.name); setInstructions(t.instructions); setSchedule(t.schedule); setTriggers(t.triggers); }}>{t.name}</button>
        ))}
      </div>
      <label className="field">Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="Morning sales pulse" /></label>
      <label className="field">What should it do?
        <textarea rows={6} value={instructions} onChange={(e) => setInstructions(e.target.value)}
          placeholder="Plain words: what to watch, what counts as worth telling you, when to stay quiet." />
      </label>
      <div className="field">When should it wake up?<ScheduleEditor value={schedule} onChange={setSchedule} /></div>
      <div className="field">Also wake it…<TriggerEditor value={triggers} onChange={setTriggers} /></div>
      <label className="field">Daily run budget
        <span className="row"><input type="number" min={1} max={288} value={budget} onChange={(e) => setBudget(Number(e.target.value))} style={{ width: 90 }} />
          <span className="muted small">runs per 24 hours, at most. Keeps cost bounded.</span></span>
      </label>
      {error && <div className="error">{error}</div>}
      <div className="row">
        <button className="primary" disabled={busy || !name.trim() || !instructions.trim()} onClick={async () => {
          setBusy(true); setError("");
          try { onCreated(await lanternApi.create({ name, instructions, schedule, triggers, max_runs_per_day: budget })); }
          catch (e) { setError(String((e as Error).message)); } finally { setBusy(false); }
        }}>Light it</button>
        <button className="link" onClick={onCancel}>Cancel</button>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- detail

export function LanternDetail({ lantern: initial, onChange }: { lantern: Lantern; onChange: () => void }) {
  const [l, setL] = useState(initial);
  const [runs, setRuns] = useState<LanternRun[]>([]);
  const [activity, setActivity] = useState<{ messages: InboxMessage[]; approvals: Approval[] } | null>(null);
  const [memory, setMemory] = useState<{ path: string; content: string }[]>([]);
  const [tab, setTab] = useState<"runs" | "sent" | "memory" | "watches" | "webhook" | "settings">("runs");
  const [text, setText] = useState("");
  const [error, setError] = useState("");

  const refresh = useCallback(async () => {
    const [fresh, r, a, m] = await Promise.all([lanternApi.get(l.id), lanternApi.runs(l.id), lanternApi.activity(l.id), lanternApi.memory(l.id)]);
    setL(fresh); setRuns(r); setActivity(a); setMemory(m);
  }, [l.id]);
  useEffect(() => { refresh(); }, [refresh]);
  const live = l.running || l.pending_events > 0;
  useEffect(() => {   // poll faster while it is working or about to
    const t = setInterval(refresh, live ? 2000 : 10000);
    return () => clearInterval(t);
  }, [refresh, live]);

  const act = async (fn: () => Promise<unknown>) => {
    setError("");
    try { await fn(); await refresh(); onChange(); } catch (e) { setError(String((e as Error).message)); }
  };

  return (
    <div className="page">
      <div className="row">
        <h2 style={{ margin: 0 }}>{l.name}</h2>
        <span className={"status " + (l.running ? "status-run" : l.status === "paused" ? "status-off" : "status-on")}>
          {l.running ? "working…" : l.pending_events > 0 && l.status === "active" ? "waking…" : l.status}
        </span>
        <span className="right row">
          <button className="secondary" disabled={l.status !== "active" || live} onClick={() => act(() => lanternApi.run(l.id))}>Run now</button>
          {l.status === "active"
            ? <button className="secondary" onClick={() => act(() => lanternApi.update(l.id, { status: "paused" }))}>Pause</button>
            : <button className="secondary" onClick={() => act(() => lanternApi.update(l.id, { status: "active" }))}>Resume</button>}
        </span>
      </div>
      <div className="muted small meta">
        {l.schedule_text}{l.status === "active" && l.next_run_at ? ` · next ${when(l.next_run_at)}` : ""}
        {" · "}{l.runs_24h}/{l.max_runs_per_day} runs in 24 h
        {(l.triggers.length > 0 || l.watches > 0) && ` · wakes on ${[...l.triggers.map((t) => t === "app_events" ? "app events" : t === "webhook" ? "webhook" : "messages"), ...(l.watches ? [`${l.watches} data watch${l.watches > 1 ? "es" : ""}`] : [])].join(", ")}`}
      </div>
      {l.notice && <div className="notice">{l.notice}</div>}
      {error && <div className="error">{error}</div>}

      {l.triggers.includes("messages") && (
        <form className="composer" onSubmit={(e) => { e.preventDefault(); if (text.trim()) act(async () => { await lanternApi.message(l.id, text); setText(""); }); }}>
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder={`Message ${l.name}… (it replies in your inbox)`} disabled={l.status !== "active"} />
          <button className="primary" disabled={!text.trim() || l.status !== "active"}>Send</button>
        </form>
      )}

      <div className="tabs">
        {(["runs", "sent", "memory", "watches", "webhook", "settings"] as const).map((t) => (
          <button key={t} className={tab === t ? "active" : ""} onClick={() => setTab(t)}>
            {t === "runs" ? "Runs" : t === "sent" ? "Messages & approvals" : t === "memory" ? "Memory"
              : t === "watches" ? `Data watches${l.watches ? ` (${l.watches})` : ""}` : t === "webhook" ? "Webhook" : "Settings"}
          </button>
        ))}
      </div>
      {tab === "runs" && <Runs runs={runs} />}
      {tab === "sent" && activity && <Sent activity={activity} />}
      {tab === "memory" && (
        <div>
          <p className="muted small">What {l.name} keeps between wake-ups. Only it can read this.</p>
          {memory.length === 0 && <div className="muted">Nothing remembered yet.</div>}
          {memory.map((m) => <div key={m.path} className="memory-file"><div className="small muted">{m.path}</div><pre>{m.content}</pre></div>)}
        </div>
      )}
      {tab === "watches" && <Watches lantern={l} onChange={async () => { await refresh(); onChange(); }} />}
      {tab === "webhook" && <Webhook lantern={l} onChange={async () => { await refresh(); onChange(); }} />}
      {tab === "settings" && <Settings lantern={l} onSaved={async () => { await refresh(); onChange(); }} />}
    </div>
  );
}

function Runs({ runs }: { runs: LanternRun[] }) {
  const [open, setOpen] = useState<number | null>(null);
  if (runs.length === 0) return <div className="muted">No runs yet.</div>;
  return (
    <div className="runs">
      {runs.map((r) => (
        <div key={r.id} className="run">
          <button className="run-head" onClick={() => setOpen(open === r.id ? null : r.id)}>
            <span className={"dot " + (r.status === "running" ? "dot-run" : r.status === "error" ? "dot-bad" : "dot-on")} />
            <span className="small">{new Date(r.started_at * 1000).toLocaleString()}</span>
            <span className="chip">{r.trigger.replace("_", " ")}</span>
            <span className="run-summary">{r.status === "running" ? "Working…" : r.error ? r.error : r.summary || "(no summary)"}</span>
          </button>
          {open === r.id && (
            <div className="run-log">
              {(r.log ?? []).length === 0 && <div className="muted small">No tool calls.</div>}
              {(r.log ?? []).map((e, i) => e.type === "tool_call"
                ? <div key={i} className="small"><span className="mono">→ {e.name}</span> <span className="muted">{JSON.stringify(e.args).slice(0, 300)}</span></div>
                : <div key={i} className="small muted mono log-result">{e.text.slice(0, 600)}</div>)}
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function describeApproval(a: Approval): string {
  if (a.kind === "send_message") return `Send "${a.params.title}" to ${a.params.recipient}`;
  if (a.kind === "publish_version") return `Publish version ${a.params.version} of ${a.params.app_name ?? a.params.app_id}`;
  return `Share ${a.params.app_name ?? a.params.app_id} with ${a.params.principal}`;
}

type Review = { pass: boolean; score: number; summary: string; reviewer?: string; issues: { severity: string; message: string }[] };

function ReviewNote({ review }: { review?: Review }) {
  if (!review) return null;
  return (
    <div className={"review-note " + (review.pass ? "review-pass" : "review-fail")}>
      <div className="small"><strong>{review.pass ? "Passed review" : "Blocked by review"}</strong>
        <span className="muted"> · {review.reviewer ?? "reviewer"}{review.reviewer !== "platform checks" ? ` · score ${Number(review.score).toFixed(2)}` : ""}</span></div>
      <div className="small">{review.summary}</div>
      {review.issues?.length > 0 && (
        <ul className="small">
          {review.issues.map((i, k) => <li key={k}><span className={"sev sev-" + i.severity}>{i.severity}</span> {i.message}</li>)}
        </ul>
      )}
    </div>
  );
}

function Sent({ activity }: { activity: { messages: InboxMessage[]; approvals: Approval[] } }) {
  return (
    <div className="two-col">
      <div>
        <div className="section-title">Requests</div>
        {activity.approvals.length === 0 && <div className="muted small">No requests yet.</div>}
        {activity.approvals.map((a) => (
          <div key={a.id} className="mini-card">
            <div className="row"><strong className="small">{describeApproval(a)}</strong><span className={"pill pill-" + a.status}>{a.status}</span></div>
            <div className="muted small">{a.reason}</div>
            {a.kind === "send_message" && <div className="quote pre small">{a.params.body}</div>}
            <ReviewNote review={a.params.review} />
            {a.result?.error && <div className="error small">{a.result.error}</div>}
          </div>
        ))}
      </div>
      <div>
        <div className="section-title">Messages sent</div>
        {activity.messages.length === 0 && <div className="muted small">Nothing sent yet.</div>}
        {activity.messages.map((m) => (
          <div key={m.id} className="mini-card">
            <div className="row"><strong className="small">{m.title}</strong><span className="muted small right">to {m.recipient} · {when(m.created_at)}</span></div>
            <div className="small pre">{m.body}</div>
          </div>
        ))}
      </div>
    </div>
  );
}

const WATCH_EXAMPLES: { label: string; name: string; dataset: string; query: Record<string, unknown>; wake_on: string }[] = [
  { label: "New big orders", name: "Closed orders over $20k", dataset: "sales_orders", wake_on: "rows_added",
    query: { filters: { status: "closed", amount: { gt: 20000 } }, order_by: [{ column: "order_date", desc: true }], limit: 200 } },
  { label: "Totals by region", name: "Closed sales by region", dataset: "sales_orders", wake_on: "any_change",
    query: { filters: { status: "closed" }, group_by: ["region"], metrics: [{ op: "sum", column: "amount" }] } },
  { label: "Urgent tickets", name: "Open urgent tickets", dataset: "support_tickets", wake_on: "any_change",
    query: { filters: { priority: "urgent", status: "open" }, limit: 200 } },
];

function queryText(q: Record<string, any>): string {
  const { dataset, ...rest } = q;
  return `${dataset} ${JSON.stringify(rest)}`;
}

function Watches({ lantern, onChange }: { lantern: Lantern; onChange: () => void }) {
  const [list, setList] = useState<Watch[]>([]);
  const [datasets, setDatasets] = useState<{ name: string }[]>([]);
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [dataset, setDataset] = useState("sales_orders");
  const [query, setQuery] = useState('{\n  "filters": {"status": "closed"},\n  "limit": 100\n}');
  const [every, setEvery] = useState(15);
  const [wakeOn, setWakeOn] = useState("any_change");
  const [error, setError] = useState("");
  const [info, setInfo] = useState("");
  const [confirm, setConfirm] = useState<number | null>(null);
  const refresh = useCallback(async () => setList(await lanternApi.watches(lantern.id)), [lantern.id]);
  useEffect(() => { refresh(); lanternApi.datasets().then(setDatasets).catch(() => setDatasets([])); }, [refresh]);
  const add = async () => {
    setError(""); setInfo("");
    let parsed: Record<string, unknown>;
    try { parsed = JSON.parse(query || "{}"); } catch { setError("The query is not valid JSON."); return; }
    try {
      const w = await lanternApi.addWatch(lantern.id, { name, query: { dataset, ...parsed }, every_minutes: every, wake_on: wakeOn });
      setInfo(`Watching. Baseline: ${w.baseline_rows} rows.${(w as any).warning ? " " + (w as any).warning : ""}`); setAdding(false); setName(""); await refresh(); onChange();
    } catch (e) { setError(String((e as Error).message)); }
  };
  return (
    <div>
      <p className="muted small">A data watch runs a query as you every few minutes, with no AI involved, and wakes {lantern.name} only
        when the answer changes, with what was added, removed or changed. Changes that pile up while it is busy or
        paused arrive as one update. {lantern.name} can also set up its own watches (at most 5 in total).</p>
      {info && <div className="notice">{info}</div>}
      {list.length === 0 && !adding && <div className="muted small pad">No watches yet.</div>}
      {list.map((w) => (
        <div key={w.id} className="mini-card">
          <div className="row"><strong className="small">{w.name}</strong>
            <span className={"pill " + (w.status === "error" ? "pill-failed" : "pill-done")}>{w.status === "error" ? "broken" : "watching"}</span></div>
          <div className="small mono muted">{queryText(w.query)}</div>
          <div className="small muted">every {w.every_minutes} min · {w.wake_on === "rows_added" ? "wakes on new rows" : "wakes on any change"}
            {" · "}{w.rows ?? 0} rows · checked {when(w.last_checked_at)} · {w.last_changed_at ? `changed ${when(w.last_changed_at)}` : "no changes yet"}
            {" · "}set up by {w.created_by === "lantern" ? lantern.name : "you"}</div>
          {w.last_error && <div className="error small">{w.last_error}</div>}
          <div className="row">
            {confirm !== w.id
              ? <button className="link small" onClick={() => setConfirm(w.id)}>Remove…</button>
              : <span className="row small">Stop watching "{w.name}"?
                  <button className="danger" onClick={async () => { await lanternApi.removeWatch(lantern.id, w.id); setConfirm(null); await refresh(); onChange(); }}>Remove</button>
                  <button className="link" onClick={() => setConfirm(null)}>Keep</button></span>}
          </div>
        </div>
      ))}
      {!adding && list.length < 5 && <button className="secondary" onClick={() => setAdding(true)}>+ Add a watch</button>}
      {adding && (
        <div className="mini-card">
          <div className="row wrap templates"><span className="muted small">Examples:</span>
            {WATCH_EXAMPLES.map((x) => (
              <button key={x.label} className="chip-button" onClick={() => {
                setName(x.name); setDataset(x.dataset); setQuery(JSON.stringify(x.query, null, 2)); setWakeOn(x.wake_on);
              }}>{x.label}</button>
            ))}</div>
          <label className="field">Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="Closed orders over $20k" /></label>
          <label className="field">Dataset
            <select value={dataset} onChange={(e) => setDataset(e.target.value)}>
              {(datasets.length ? datasets : [{ name: "sales_orders" }]).map((d) => <option key={d.name} value={d.name}>{d.name}</option>)}
            </select></label>
          <label className="field">Query (filters, group_by, metrics, order_by, limit)
            <textarea className="mono" rows={7} value={query} onChange={(e) => setQuery(e.target.value)} /></label>
          <div className="row wrap">
            <label className="check">Check every
              <select value={every} onChange={(e) => setEvery(Number(e.target.value))}>
                {[5, 15, 30, 60, 240, 1440].map((m) => <option key={m} value={m}>{m < 60 ? `${m} min` : m === 1440 ? "day" : `${m / 60} h`}</option>)}
              </select></label>
            <label className="check">Wake on
              <select value={wakeOn} onChange={(e) => setWakeOn(e.target.value)}>
                <option value="any_change">any change</option><option value="rows_added">new rows only</option>
              </select></label>
          </div>
          {error && <div className="error">{error}</div>}
          <div className="row"><button className="primary" disabled={!name.trim()} onClick={add}>Start watching</button>
            <button className="link" onClick={() => { setAdding(false); setError(""); }}>Cancel</button></div>
        </div>
      )}
    </div>
  );
}

function Webhook({ lantern, onChange }: { lantern: Lantern; onChange: () => void }) {
  const [issued, setIssued] = useState<{ kind: "token" | "secret"; value: string } | null>(null);
  const [confirm, setConfirm] = useState<"rotate" | "revoke" | "switch" | null>(null);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState("");
  const w = lantern.webhook;
  const url = location.origin + w.path;
  const signed = w.mode === "signed";
  const act = async (fn: () => Promise<void>) => { setError(""); try { await fn(); setConfirm(null); setCopied(false); onChange(); } catch (e) { setError(String((e as Error).message)); } };
  const issueToken = () => act(async () => setIssued({ kind: "token", value: (await lanternApi.issueWebhook(lantern.id)).token }));
  const issueSecret = () => act(async () => setIssued({ kind: "secret", value: (await lanternApi.issueSigningSecret(lantern.id)).secret }));
  const bearerExample = `curl -X POST ${url} \\
  -H "Authorization: Bearer $DAYBREAK_TOKEN" \\
  -H "Content-Type: application/json" \\
  -H "X-Daybreak-Source: my-system" \\
  -H "Idempotency-Key: event-123" \\
  -d '{"event": "deal_closed", "order_id": "SO-10425"}'`;
  const signedExample = `body='{"event": "deal_closed", "order_id": "SO-10425"}'
ts=$(date +%s)
sig=$(printf '%s.%s' "$ts" "$body" | openssl dgst -sha256 -hmac "$DAYBREAK_SIGNING_SECRET" -hex | sed 's/^.* //')
curl -X POST ${url} \\
  -H "X-Daybreak-Timestamp: $ts" \\
  -H "X-Daybreak-Signature: v1=$sig" \\
  -H "Content-Type: application/json" \\
  -H "X-Daybreak-Source: my-system" \\
  -d "$body"`;
  const pythonExample = `import hashlib, hmac, json, time, urllib.request
body = json.dumps({"event": "deal_closed", "order_id": "SO-10425"}).encode()
ts = str(int(time.time()))
sig = hmac.new(SECRET.encode(), ts.encode() + b"." + body, hashlib.sha256).hexdigest()
req = urllib.request.Request("${url}", data=body, method="POST", headers={
    "Content-Type": "application/json", "X-Daybreak-Timestamp": ts, "X-Daybreak-Signature": "v1=" + sig})
urllib.request.urlopen(req)`;
  return (
    <div>
      <p className="muted small">Let another system wake {lantern.name}: CI, a CRM, monitoring, Zapier. Each delivery becomes an event
        in its next run, delivered as outside data (it reads it, checks it against company data, and never takes
        instructions from it). Up to 64 KB per delivery, 60 per hour; the daily run budget still applies.</p>
      <div className="mini-card">
        <div className="row"><strong className="small">Status</strong>
          <span className={"pill " + (w.enabled ? "pill-done" : "")}>{w.enabled ? (signed ? "on · signed payloads" : "on · bearer token") : "off"}</span></div>
        {w.enabled && <div className="small muted">{signed ? "Secret" : "Token"} issued {when(w.created_at)} · {w.received ?? 0} deliveries
          {w.last_used_at ? ` · last ${when(w.last_used_at)}` : ""}</div>}
        {w.previous_secret_valid_until && <div className="small muted">The previous signing secret still works until {new Date(w.previous_secret_valid_until * 1000).toLocaleString()}, so senders can switch over.</div>}
        <div className="small">Endpoint: <span className="mono">POST {url}</span></div>
      </div>
      {issued && (
        <div className="notice">
          <div><strong>Copy this {issued.kind === "secret" ? "signing secret" : "token"} now.</strong> It is shown once.
            {issued.kind === "secret" ? " Daybreak stores it encrypted." : " Daybreak keeps only a hash."}</div>
          <div className="row"><code className="mono token">{issued.value}</code>
            <button className="secondary" onClick={async () => { await navigator.clipboard.writeText(issued.value); setCopied(true); }}>{copied ? "Copied" : "Copy"}</button></div>
        </div>
      )}
      {error && <div className="error">{error}</div>}
      <div className="row wrap" style={{ margin: "10px 0" }}>
        {!w.enabled && (
          <>
            <button className="primary" disabled={!w.signing_available} onClick={issueSecret}
              title={w.signing_available ? "" : "The server needs DAYBREAK_SECRET_KEY"}>Turn on with signed payloads</button>
            <button className="secondary" onClick={issueToken}>Turn on with a bearer token</button>
          </>
        )}
        {w.enabled && confirm === null && (
          <>
            <button className="secondary" onClick={() => setConfirm("rotate")}>{signed ? "Rotate secret…" : "Issue a new token…"}</button>
            {(signed || w.signing_available) && <button className="secondary" onClick={() => setConfirm("switch")}>{signed ? "Switch to a bearer token…" : "Switch to signed payloads…"}</button>}
            <button className="danger" onClick={() => setConfirm("revoke")}>Turn off…</button>
          </>
        )}
        {confirm === "rotate" && <span className="row"><span className="small">{signed
          ? "Senders get 24 hours to switch to the new secret; the old one then stops working."
          : "The current token stops working immediately."}</span>
          <button className="primary" onClick={signed ? issueSecret : issueToken}>{signed ? "Rotate" : "Issue new token"}</button>
          <button className="link" onClick={() => setConfirm(null)}>Cancel</button></span>}
        {confirm === "switch" && <span className="row"><span className="small">The current {signed ? "signing secret" : "token"} stops working immediately.</span>
          <button className="primary" onClick={signed ? issueToken : issueSecret}>Switch</button>
          <button className="link" onClick={() => setConfirm(null)}>Cancel</button></span>}
        {confirm === "revoke" && <span className="row"><span className="small">Deliveries will be refused until you turn it on again.</span>
          <button className="danger" onClick={() => act(async () => { await lanternApi.revokeWebhook(lantern.id); setIssued(null); })}>Turn off</button>
          <button className="link" onClick={() => setConfirm(null)}>Cancel</button></span>}
      </div>
      {!w.signing_available && !w.enabled && <p className="muted small">Signed payloads need DAYBREAK_SECRET_KEY on the server (scripts/setup.sh adds one).</p>}
      {(signed || !w.enabled) ? (
        <>
          <div className="section-title">Signed payloads (recommended)</div>
          <p className="muted small">Sign <span className="mono">"&lt;timestamp&gt;.&lt;raw body&gt;"</span> with HMAC-SHA256 using the secret, and send
            <span className="mono"> X-Daybreak-Timestamp</span> (Unix seconds) and <span className="mono">X-Daybreak-Signature: v1=&lt;hex&gt;</span>.
            Deliveries more than 5 minutes old, altered or replayed are refused. During a rotation you may send both: <span className="mono">v1=old, v1=new</span>.</p>
          <pre className="code">{signedExample}</pre>
          <pre className="code">{pythonExample}</pre>
        </>
      ) : null}
      {(!signed) && (
        <>
          <div className="section-title">Bearer token</div>
          <pre className="code">{bearerExample}</pre>
          <p className="muted small">Send the token only in the Authorization header, never in the URL. Repeat deliveries with the
            same Idempotency-Key are accepted once.</p>
        </>
      )}
      <p className="muted small">Answers: 202 accepted, 401 bad credentials (also for unknown Lanterns), 409 paused, 413 too large, 429 too many.</p>
    </div>
  );
}

function MyDelivery({ lantern }: { lantern: Lantern }) {
  const [n, setN] = useState<Notifications | null>(null);
  useEffect(() => { lanternApi.notifications().then(setN).catch(() => {}); }, [lantern.id]);
  if (!n || !(n.email || n.slack) || n.schedule.digest === "off") return null;
  const on = n.instant_lanterns.some((l) => l.id === lantern.id);
  return (
    <div className="mini-card">
      <label className="toggle-row">
        <input type="checkbox" checked={on}
          onChange={async (e) => {
            const want = e.target.checked;
            const others = n.instant_lanterns.filter((l) => l.id !== lantern.id);
            setN({ ...n, instant_lanterns: want ? [...others, { id: lantern.id, name: lantern.name, owner: lantern.owner, status: lantern.status, mine: true }] : others });
            try { setN(await lanternApi.setNotifications({ instant: { [lantern.id]: want } })); }
            catch { setN(n); }
          }} />
        <span><strong className="small">Send this Lantern's messages to me right away</strong>
          <span className="muted small"> · skips your {n.schedule.digest} digest; quiet hours still apply</span></span>
      </label>
    </div>
  );
}

function Settings({ lantern, onSaved }: { lantern: Lantern; onSaved: () => void }) {
  const [name, setName] = useState(lantern.name);
  const [instructions, setInstructions] = useState(lantern.instructions);
  const [schedule, setSchedule] = useState<Schedule>(lantern.schedule);
  const [triggers, setTriggers] = useState(lantern.triggers);
  const [budget, setBudget] = useState(lantern.max_runs_per_day);
  const [error, setError] = useState("");
  const [confirmRetire, setConfirmRetire] = useState(false);
  return (
    <div>
      <MyDelivery lantern={lantern} />
      <label className="field">Name<input value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label className="field">Instructions<textarea rows={6} value={instructions} onChange={(e) => setInstructions(e.target.value)} /></label>
      <div className="field">Schedule<ScheduleEditor value={schedule} onChange={setSchedule} /></div>
      <div className="field">Triggers<TriggerEditor value={triggers} onChange={setTriggers} /></div>
      <label className="field">Daily run budget<input type="number" min={1} max={288} value={budget} onChange={(e) => setBudget(Number(e.target.value))} style={{ width: 90 }} /></label>
      {error && <div className="error">{error}</div>}
      <div className="row">
        <button className="primary" onClick={async () => {
          setError("");
          try { await lanternApi.update(lantern.id, { name, instructions, schedule, triggers, max_runs_per_day: budget }); onSaved(); }
          catch (e) { setError(String((e as Error).message)); }
        }}>Save</button>
        <span className="right">
          {!confirmRetire
            ? <button className="danger" onClick={() => setConfirmRetire(true)}>Retire…</button>
            : <span className="row"><span className="small">Retire {lantern.name}? It stops for good; its history is kept.</span>
                <button className="danger" onClick={async () => { await lanternApi.update(lantern.id, { status: "retired" }); location.reload(); }}>Retire</button>
                <button className="link" onClick={() => setConfirmRetire(false)}>Keep it</button></span>}
        </span>
      </div>
    </div>
  );
}

// ---------------------------------------------------------------- inbox

function NotificationSettings({ n, setN }: { n: Notifications | null; setN: (n: Notifications) => void }) {
  const [open, setOpen] = useState(false);
  const [error, setError] = useState("");
  if (!n) return null;
  const set = async (p: Parameters<typeof lanternApi.setNotifications>[0]) => {
    setError("");
    try { setN(await lanternApi.setNotifications(p)); } catch (e) { setError(String((e as Error).message)); }
  };
  const on = [n.email && "email", n.slack && "Slack"].filter(Boolean).join(" and ");
  const sc = n.schedule;
  const browserTz = Intl.DateTimeFormat().resolvedOptions().timeZone || "UTC";
  const setSc = (p: Partial<DeliverySchedule>) => set({ schedule: { tz: sc.tz === "UTC" && !sc.quiet_start && sc.digest === "off" ? browserTz : sc.tz, ...p } });
  const cadence = sc.digest === "off" ? "" : sc.digest === "hourly" ? ", bundled hourly" : `, bundled daily at ${sc.digest_at}`;
  const quiet = sc.quiet_start ? `, quiet ${sc.quiet_start}–${sc.quiet_end}` : "";
  const fmt = (t: number) => new Date(t * 1000).toLocaleString([], { weekday: "short", hour: "2-digit", minute: "2-digit" });
  const channel = (c: "email" | "slack", label: string) => {
    const ch = n.channels[c];
    const why = !ch.configured ? `${label} is not set up on this server` : !ch.address ? `the company directory has no ${label} address for you` : "";
    return (
      <label className={"toggle-row" + (why ? " disabled" : "")} title={why}>
        <input type="checkbox" checked={n[c]} disabled={!!why} onChange={(e) => set({ [c]: e.target.checked })} />
        <span><strong>{label}</strong> {ch.address && <span className="mono small">{ch.address}</span>}
          {why && <span className="muted small"> · {why}</span>}</span>
      </label>
    );
  };
  return (
    <div className="mini-card">
      <div className="row"><strong className="small">Notifications</strong>
        <span className="muted small">{on ? `Copies go to ${on}${cadence}${quiet}.` : "Inbox only."}</span>
        <button className="link right" onClick={() => setOpen(!open)}>{open ? "Close" : "Change"}</button></div>
      {open && (
        <div>
          <p className="muted small">Get a copy of each Lantern message by email or Slack. The inbox stays the record, and
            approvals are only ever decided here. Addresses come from the company directory.</p>
          {channel("email", "Email")}
          {channel("slack", "Slack")}
          <label className="toggle-row">
            <input type="checkbox" checked={n.approvals} onChange={(e) => set({ approvals: e.target.checked })} />
            <span>Also tell me when one of my Lanterns asks for approval
              {n.slack_buttons && n.slack && <span className="muted small"> · in Slack you can approve or reject right from the message</span>}</span>
          </label>
          {(n.email || n.slack) && (
            <div className="schedule-box">
              <div className="row wrap">
                <strong className="small">How often</strong>
                {(["off", "hourly", "daily"] as const).map((d) => (
                  <label key={d} className="small radio">
                    <input type="radio" name="digest" checked={sc.digest === d} onChange={() => setSc({ digest: d })} />
                    {d === "off" ? "Each message right away" : d === "hourly" ? "Hourly digest" : "Daily digest at"}
                  </label>
                ))}
                <input type="time" value={sc.digest_at} disabled={sc.digest !== "daily"}
                  onChange={(e) => e.target.value && setSc({ digest_at: e.target.value })} />
              </div>
              <div className="row wrap">
                <label className="small radio">
                  <input type="checkbox" checked={!!sc.quiet_start}
                    onChange={(e) => setSc(e.target.checked ? { quiet_start: "22:00", quiet_end: "07:00" } : { quiet_start: null, quiet_end: null })} />
                  <strong>Quiet hours</strong>
                </label>
                {sc.quiet_start && (
                  <>
                    <span className="small">from</span>
                    <input type="time" value={sc.quiet_start} onChange={(e) => e.target.value && setSc({ quiet_start: e.target.value })} />
                    <span className="small">to</span>
                    <input type="time" value={sc.quiet_end ?? ""} onChange={(e) => e.target.value && setSc({ quiet_end: e.target.value })} />
                  </>
                )}
              </div>
              <div className="row wrap small">
                <span className="muted">Time zone</span>
                <input className="tz" value={sc.tz} onChange={(e) => setN({ ...n, schedule: { ...sc, tz: e.target.value } })}
                  onBlur={(e) => setSc({ tz: e.target.value })} />
                {sc.tz !== browserTz && <button className="link" onClick={() => setSc({ tz: browserTz })}>Use {browserTz}</button>}
              </div>
              <p className="muted small">Approval requests are never bundled (they need a decision) but do wait for quiet hours to end.
                Nothing is lost while it waits: everything is in the inbox right away.</p>
              {sc.digest !== "off" && (
                <div>
                  <strong className="small">Right away from these Lanterns</strong>
                  {n.instant_lanterns.length === 0
                    ? <div className="muted small">None. Use "Send right away" on a message, or a Lantern's Settings tab.</div>
                    : n.instant_lanterns.map((l) => (
                      <div key={l.id} className="row small">
                        <span>{l.name}{!l.mine ? <span className="muted"> ({l.owner}'s)</span> : null}</span>
                        <button className="link" onClick={() => set({ instant: { [l.id]: false } })}>Back to the digest</button>
                      </div>
                    ))}
                  <div className="muted small">Their messages skip your digest. Quiet hours still apply.</div>
                </div>
              )}
            </div>
          )}
          {error && <div className="error">{error}</div>}
          {n.recent.length > 0 && (
            <>
              <div className="section-title">Recent deliveries</div>
              <table className="deliveries small">
                <tbody>
                  {n.recent.slice(0, 10).map((d) => (
                    <tr key={d.id}>
                      <td>{d.channel}</td><td>{d.kind} #{d.ref_id}</td>
                      <td><span className={"pill " + (d.status === "sent" ? "pill-done" : d.status === "failed" ? "pill-bad" : "")}>{d.status}</span></td>
                      <td className="muted">{d.status === "held" ? `in the digest at ${fmt(d.next_attempt_at)}`
                        : d.last_error === "waiting for quiet hours to end" ? `quiet hours: sends at ${fmt(d.next_attempt_at)}`
                        : d.last_error ?? (d.sent_at ? when(d.sent_at) : when(d.created_at))}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function Inbox({ onChange }: { onChange: () => void }) {
  const [data, setData] = useState<{ messages: InboxMessage[]; approvals: Approval[] } | null>(null);
  const [error, setError] = useState("");
  const [notif, setNotif] = useState<Notifications | null>(null);
  useEffect(() => { lanternApi.notifications().then(setNotif).catch(() => {}); }, []);
  const digesting = !!notif && (notif.email || notif.slack) && notif.schedule.digest !== "off";
  const isInstant = (lid: string) => !!notif?.instant_lanterns.some((l) => l.id === lid);
  const sendRightAway = async (lid: string, on: boolean) => {
    try { setNotif(await lanternApi.setNotifications({ instant: { [lid]: on } })); } catch (e) { setError(String((e as Error).message)); }
  };
  const refresh = useCallback(async () => setData(await lanternApi.inbox()), []);
  useEffect(() => { refresh(); const t = setInterval(refresh, 10000); return () => clearInterval(t); }, [refresh]);
  if (!data) return <div className="center muted">Loading…</div>;
  const decide = async (a: Approval, approve: boolean) => {
    setError("");
    try {
      const r = await lanternApi.decide(a.id, approve);
      if (r.status === "failed") setError(`Approved, but it could not be done: ${r.result?.error}`);
    } catch (e) { setError(String((e as Error).message)); }
    await refresh(); onChange();
  };
  return (
    <div className="page">
      <h2>Inbox</h2>
      <NotificationSettings n={notif} setN={setNotif} />
      {error && <div className="error">{error}</div>}
      <div className="section-title">Waiting for your approval</div>
      {data.approvals.length === 0 && <div className="muted small pad">Nothing waiting.</div>}
      {data.approvals.map((a) => (
        <div key={a.id} className="card approval">
          <div className="row"><strong>{describeApproval(a)}</strong><span className="muted small right">from {a.lantern_name} · expires {when(a.expires_at)}</span></div>
          <div className="muted small">Why: {a.reason}</div>
          {a.kind === "send_message" && <div className="quote pre">{a.params.body}</div>}
          {a.kind === "send_message" && <ReviewNote review={a.params.review} />}
          <div className="row">
            <button className="primary" onClick={() => decide(a, true)}>Approve</button>
            <button className="secondary" onClick={() => decide(a, false)}>Reject</button>
          </div>
        </div>
      ))}
      <div className="section-title">Messages</div>
      {data.messages.length === 0 && <div className="muted small pad">No messages yet.</div>}
      {data.messages.map((m) => (
        <div key={m.id} className={"card message" + (m.is_read ? "" : " unread")}
          onClick={async () => { if (!m.is_read) { await lanternApi.read(m.id); await refresh(); onChange(); } }}>
          <div className="row"><strong>{m.title}</strong>
            <span className="muted small right">{m.lantern_name}{m.recipient !== m.lantern_owner ? ` (${m.lantern_owner}'s Lantern, to ${m.recipient})` : ""} · {when(m.created_at)}
              {digesting && (
                <button className="link small" onClick={(e) => { e.stopPropagation(); sendRightAway(m.lantern_id, !isInstant(m.lantern_id)); }}>
                  {isInstant(m.lantern_id) ? " · back to the digest" : " · send right away"}
                </button>
              )}</span></div>
          <div className="pre">{m.body}</div>
        </div>
      ))}
    </div>
  );
}
