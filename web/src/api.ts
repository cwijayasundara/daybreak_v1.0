export type User = { id: string; name: string; title: string; groups: string[]; regions: string[] };
export type Issue = { severity: string; message: string; file?: string | null };
export type BrowserRun = {
  visible_text: string; visible_chars: number; screenshot: string | null; load_error: string | null;
  page_errors: string[]; console_errors: string[]; external_requests: string[];
  data_calls: { path: string; status: number; detail?: string | null }[];
};
export type BrowserResult = {
  ran: boolean; issues: Issue[]; owner?: BrowserRun; restricted?: BrowserRun; denied?: BrowserRun;
  restricted_viewer?: { groups: string[]; regions: string[] };
};
export type Checks = { passed: boolean; issues: Issue[]; files: string[]; bytes: number; browser?: BrowserResult };
export type Verdict = { pass: boolean; score: number; summary: string; issues: Issue[]; judge_model?: string };
export type Version = {
  n: number; note: string; created_at: number; checks: Checks | null; verdict: Verdict | null; was_published: boolean;
};
export type App = {
  id: string; name: string; description: string; owner: string; owner_name: string; created_at: number;
  published_version: number | null; shares: string[]; is_owner: boolean;
  versions?: Version[]; slots?: Record<string, number>; building?: boolean;
  /** The catalogue template the app started from ("legacy" for apps made before recipes). */
  template?: string;
  /** Some part of the app's draft recipe is no longer in the catalogue, or its server is not connected. */
  stale?: boolean;
  /** Set on publish/rollback of a version with stale parts. */
  warning?: string;
};

// ---- catalogue and recipes (GET /api/catalogue, /api/apps/{id}/recipe) ----
type Availability = { available: boolean; reason: string | null };
export type ToolT = { name: string; description: string; readonly: boolean; runtime: boolean };
export type ServerT = Availability & {
  id: string; name: string; description: string; icon: string; requires: string[]; hash: string; locked: boolean;
  tokens: number; tools: ToolT[];
};
export type SkillT = Availability & {
  id: string; name: string; description: string; locked: boolean; requires_server: string | null; hash: string; tokens: number;
};
export type PromptT = Availability & { id: string; name: string; description: string; locked: boolean; hash: string; tokens: number };
export type TemplateT = Availability & {
  id: string; name: string; icon: string; description: string; servers: Record<string, string[]>; skills: string[];
  prompt: string; spec_hints: string;
};
export type CatalogueT = { templates: TemplateT[]; servers: ServerT[]; skills: SkillT[]; prompts: PromptT[] };
export type Recipe = {
  template: string; servers: Record<string, string[]>; skills: string[]; prompt: string; hashes?: Record<string, string>;
};
export type Suggestion = {
  id: number; app_id: string; kind: "server" | "skill" | "prompt"; part_id: string; tools: string[]; reason: string;
  status: string; created_at: number;
};
/** stale: "server:<id>", "tool:<server>.<tool>", "skill:<id>" or "prompt:<id>" keys. */
export type RecipeView = { recipe: Recipe; stale: string[]; suggestions: Suggestion[]; tokens: number };
export type AssistantItem = { role: "assistant"; text: string; tool_calls?: { name: string; args: unknown }[] };
export type ChatItem =
  | { role: "user"; text: string; tool_calls?: { name: string; args: unknown }[] }
  | AssistantItem
  | { role: "tool"; name: string; text: string };
export type AuditEntry = { id: number; ts: number; actor: string; action: string; detail: Record<string, unknown> };

export type Schedule = { manual?: boolean; every_minutes?: number; daily_at?: string; tz?: string };
export type LanternRun = {
  id: number; trigger: string; status: "running" | "ok" | "error"; started_at: number; finished_at: number | null;
  summary: string; error: string | null;
  log?: ({ type: "tool_call"; name: string; args: unknown } | { type: "tool_result"; name: string; text: string })[];
};
export type Lantern = {
  id: string; owner: string; name: string; instructions: string; schedule: Schedule; schedule_text: string;
  triggers: string[]; status: "active" | "paused"; next_run_at: number | null; max_runs_per_day: number; notice: string;
  created_at: number; running: boolean; runs_24h: number; last_run: LanternRun | null; pending_approvals: number;
  pending_events: number;
  watches: number;
  webhook: {
    enabled: boolean; path: string; mode?: "bearer" | "signed"; signing_available: boolean; created_at?: number;
    last_used_at?: number | null; received?: number; previous_secret_valid_until?: number;
  };
};
export type Approval = {
  id: number; lantern_id: string; lantern_name?: string; run_id: number | null; kind: "send_message" | "publish_version" | "share_app";
  params: Record<string, any>; reason: string; status: string; created_at: number; expires_at: number;
  decided_by: string | null; decided_at: number | null; result: Record<string, any> | null;
};
export type Watch = {
  id: number; lantern_id: string; name: string; query: Record<string, any>; every_minutes: number;
  wake_on: "any_change" | "rows_added"; status: "active" | "error"; created_by: string; created_at: number;
  next_check_at: number; last_checked_at: number | null; last_changed_at: number | null; last_error: string | null;
  rows: number | null;
};
export type InboxMessage = {
  id: number; lantern_id: string; lantern_name: string; lantern_owner: string; recipient: string; title: string; body: string;
  created_at: number; approval_id: number | null; is_read: boolean;
};

async function req<T>(path: string, body?: unknown, method = "POST"): Promise<T> {
  const res = await fetch(path, body === undefined ? {} : {
    method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || `Request failed (${res.status})`);
  return data as T;
}

export type Delivery = {
  id: number; kind: "message" | "approval"; ref_id: number; channel: "email" | "slack";
  status: "pending" | "sending" | "held" | "digesting" | "sent" | "skipped" | "failed"; attempts: number;
  last_error: string | null; created_at: number; sent_at: number | null; next_attempt_at: number;
};
export type Notifications = {
  email: boolean; slack: boolean; approvals: boolean;
  channels: Record<"email" | "slack", { configured: boolean; address: string | null }>;
  recent: Delivery[];
  slack_buttons: boolean;
  schedule: DeliverySchedule;
  instant_lanterns: { id: string; name: string; owner: string; status: string; mine: boolean }[];
};
export type DeliverySchedule = {
  digest: "off" | "hourly" | "daily"; digest_at: string; tz: string; quiet_start: string | null; quiet_end: string | null;
};

export const lanternApi = {
  notifications: () => req<Notifications>("/api/me/notifications"),
  setNotifications: (p: Partial<Pick<Notifications, "email" | "slack" | "approvals">> & { schedule?: Partial<DeliverySchedule>; instant?: Record<string, boolean> }) =>
    req<Notifications>("/api/me/notifications", p),
  list: () => req<Lantern[]>("/api/lanterns"),
  create: (body: { name: string; instructions: string; schedule: Schedule; triggers: string[]; max_runs_per_day: number }) =>
    req<Lantern>("/api/lanterns", body),
  get: (id: string) => req<Lantern>(`/api/lanterns/${id}`),
  update: (id: string, body: Partial<{ name: string; instructions: string; schedule: Schedule; triggers: string[]; max_runs_per_day: number; status: string }>) =>
    req<Lantern | { retired: true }>(`/api/lanterns/${id}/update`, body),
  run: (id: string) => req<Lantern>(`/api/lanterns/${id}/run`, {}),
  message: (id: string, text: string) => req<Lantern>(`/api/lanterns/${id}/message`, { text }),
  runs: (id: string) => req<LanternRun[]>(`/api/lanterns/${id}/runs`),
  activity: (id: string) => req<{ messages: InboxMessage[]; approvals: Approval[]; pending_events: { kind: string; payload: any }[] }>(`/api/lanterns/${id}/activity`),
  memory: (id: string) => req<{ path: string; content: string }[]>(`/api/lanterns/${id}/memory`),
  watches: (id: string) => req<Watch[]>(`/api/lanterns/${id}/watches`),
  addWatch: (id: string, body: { name: string; query: Record<string, unknown>; every_minutes: number; wake_on: string }) =>
    req<Watch & { baseline_rows: number }>(`/api/lanterns/${id}/watches`, body),
  removeWatch: (id: string, watchId: number) => req<Watch[]>(`/api/lanterns/${id}/watches/${watchId}/delete`, {}),
  datasets: () => req<{ name: string; description: string }[]>("/api/data/datasets"),
  issueWebhook: (id: string) => req<{ token: string; path: string; lantern: Lantern }>(`/api/lanterns/${id}/webhook/token`, {}),
  issueSigningSecret: (id: string) => req<{ secret: string; path: string; lantern: Lantern }>(`/api/lanterns/${id}/webhook/secret`, {}),
  revokeWebhook: (id: string) => req<Lantern>(`/api/lanterns/${id}/webhook/revoke`, {}),
  inbox: () => req<{ messages: InboxMessage[]; approvals: Approval[]; unread: number }>("/api/inbox"),
  read: (id: number) => req(`/api/inbox/${id}/read`, {}),
  decide: (id: number, approve: boolean) => req<Approval>(`/api/approvals/${id}/decide`, { approve }),
};

export const api = {
  users: () => req<{ id: string; name: string; title: string }[]>("/api/users"),
  login: (user: string) => req<User>("/api/login", { user }),
  logout: () => req("/api/logout", {}),
  me: () => req<User>("/api/me"),
  config: () => req<{ main_model: string; judge_model: string; slots: number; persistence: string }>("/api/config"),
  memory: () => req<{ path: string; content: string; updated_at: string | null }[]>("/api/me/memory"),
  clearMemory: () => req<{ cleared: number }>("/api/me/memory/clear", {}),
  apps: () => req<App[]>("/api/apps"),
  app: (id: string) => req<App>(`/api/apps/${id}`),
  create: (name: string, description: string) => req<App>("/api/apps", { name, description }),
  createWithRecipe: (name: string, description: string, recipe: Recipe) => req<App>("/api/apps", { name, description, recipe }),
  catalogue: () => req<CatalogueT>("/api/catalogue"),
  recipe: (id: string) => req<RecipeView>(`/api/apps/${id}/recipe`),
  setRecipe: (id: string, recipe: Recipe) => req<RecipeView>(`/api/apps/${id}/recipe`, recipe, "PUT"),
  decideSuggestion: (id: string, sid: number, accept: boolean) =>
    req<RecipeView>(`/api/apps/${id}/suggestions/${sid}`, { accept }),
  messages: (id: string) => req<ChatItem[]>(`/api/apps/${id}/messages`),
  audit: (id: string) => req<AuditEntry[]>(`/api/apps/${id}/audit`),
  publish: (id: string, version: number, force = false) => req<App>(`/api/apps/${id}/publish`, { version, force }),
  rollback: (id: string, version: number) => req<App>(`/api/apps/${id}/rollback`, { version }),
  share: (id: string, principal: string) => req<App>(`/api/apps/${id}/share`, { principal }),
  unshare: (id: string, principal: string) => req<App>(`/api/apps/${id}/unshare`, { principal }),
};

export type StreamEvent =
  | { type: "token"; text: string }
  | { type: "tool_call"; name: string; args: unknown }
  | { type: "tool_result"; name: string; text: string }
  | { type: "staged" }
  | { type: "suggestion"; suggestion: Suggestion }
  | { type: "done" }
  | { type: "error"; message: string };

export async function streamChat(id: string, message: string, onEvent: (e: StreamEvent) => void) {
  const res = await fetch(`/api/apps/${id}/chat`, {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ message }),
  });
  if (!res.ok || !res.body) {
    const data = await res.json().catch(() => ({}));
    throw new Error(data.detail || `Request failed (${res.status})`);
  }
  const reader = res.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let idx;
    while ((idx = buffer.indexOf("\n\n")) >= 0) {
      const frame = buffer.slice(0, idx);
      buffer = buffer.slice(idx + 2);
      const line = frame.split("\n").find((l) => l.startsWith("data: "));
      if (line) onEvent(JSON.parse(line.slice(6)));
    }
  }
}
