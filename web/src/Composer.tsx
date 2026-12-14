import { useId, useMemo, useState } from "react";
import { api, type App as AppT, type CatalogueT, type Recipe, type ServerT, type Suggestion, type TemplateT } from "./api";
import { RecipeGraph } from "./RecipeGraph";

// Locked parts, as the backend's recipe.normalize applies them.
const DATA_SERVER = "enterprise-data";
const DATA_SKILL = "data-access";
const ALWAYS_SKILL = "daybreak-app";

/** Add the locked parts: daybreak-app (and any locked skill) always, data-access exactly when enterprise-data is in. */
export function withLocked(cat: CatalogueT, r: Recipe): Recipe {
  const locked = [ALWAYS_SKILL, ...cat.skills.filter((k) => k.locked).map((k) => k.id)];
  const skills = r.skills.filter((k) => k !== DATA_SKILL);
  skills.push(...locked);
  if (DATA_SERVER in r.servers) skills.push(DATA_SKILL);
  return { ...r, skills: [...new Set(skills)].sort() };
}

export function fromTemplate(cat: CatalogueT, t: TemplateT): Recipe {
  const servers = Object.fromEntries(Object.entries(t.servers).map(([k, v]) => [k, [...v]]));
  return withLocked(cat, { template: t.id, servers, skills: [...t.skills], prompt: t.prompt });
}

/** The draft with an accepted suggestion applied (mirrors POST /api/apps/{id}/suggestions/{sid}). */
export function applySuggestion(cat: CatalogueT, r: Recipe, s: Suggestion): Recipe {
  if (s.kind === "server") {
    const all = cat.servers.find((x) => x.id === s.part_id)?.tools.map((t) => t.name) ?? [];
    const tools = [...new Set([...(r.servers[s.part_id] ?? []), ...(s.tools.length ? s.tools : all)])];
    return withLocked(cat, { ...r, servers: { ...r.servers, [s.part_id]: tools } });
  }
  if (s.kind === "skill") return withLocked(cat, { ...r, skills: [...r.skills, s.part_id] });
  return { ...r, prompt: s.part_id };
}

const STALE_NOTE = "stale part: replace before the next build";
const isAuto = (cat: CatalogueT, id: string) => id === ALWAYS_SKILL || id === DATA_SKILL || !!cat.skills.find((k) => k.id === id)?.locked;

/** The loadout groups: MCP servers (with their tools), skills, and the system prompt. Shared by the composer and the Loadout tab. */
export function LoadoutEditor({ catalogue: cat, recipe, onChange, stale = [], hover, onHover }: {
  catalogue: CatalogueT; recipe: Recipe; onChange: (r: Recipe) => void; stale?: string[];
  hover: string | null; onHover: (key: string | null) => void;
}) {
  const uid = useId();
  const staleSet = new Set(stale);
  const set = (patch: Partial<Recipe>) => onChange(withLocked(cat, { ...recipe, ...patch }));
  const row = (key: string, ...extra: (string | false | undefined)[]) => ({
    "data-row": key,
    className: ["part", ...extra, staleSet.has(key) && "stale", hover === key && "hot"].filter(Boolean).join(" "),
  });
  const point = (key: string, back: string | null = null) => ({ onMouseEnter: () => onHover(key), onMouseLeave: () => onHover(back) });
  const focus = (key: string) => ({ onFocus: () => onHover(key), onBlur: () => onHover(null) });

  function toggleServer(s: ServerT) {
    const servers = { ...recipe.servers };
    if (s.id in servers) delete servers[s.id];
    else servers[s.id] = s.tools.map((t) => t.name);
    set({ servers });
  }
  function toggleTool(sid: string, tool: string) {
    const have = recipe.servers[sid] ?? [];
    const order = cat.servers.find((s) => s.id === sid)?.tools.map((t) => t.name) ?? have;
    const next = have.includes(tool) ? have.filter((t) => t !== tool) : order.filter((t) => t === tool || have.includes(t));
    set({ servers: { ...recipe.servers, [sid]: next } });
  }
  const toggleSkill = (id: string) =>
    set({ skills: recipe.skills.includes(id) ? recipe.skills.filter((k) => k !== id) : [...recipe.skills, id] });
  const removeServer = (sid: string) => { const servers = { ...recipe.servers }; delete servers[sid]; set({ servers }); };

  // Parts the recipe still names but the catalogue no longer has: listed so they can be removed.
  const goneServers = Object.keys(recipe.servers).filter((id) => !cat.servers.some((s) => s.id === id));
  const goneSkills = recipe.skills.filter((id) => !cat.skills.some((k) => k.id === id));
  const gonePrompt = recipe.prompt && !cat.prompts.some((p) => p.id === recipe.prompt) ? recipe.prompt : null;

  return (
    <div className="loadout">
      <fieldset className="lgroup">
        <legend>MCP servers <span className="muted">· where data comes from</span></legend>
        {cat.servers.map((s) => {
          const key = `server:${s.id}`;
          const on = s.id in recipe.servers;
          const disabled = !s.available && !on;  // an unavailable server already in the recipe can still be removed
          const tools = recipe.servers[s.id] ?? [];
          const goneTools = tools.filter((t) => !s.tools.some((x) => x.name === t));
          return (
            <div key={s.id} {...row(key, on && "on", disabled && "disabled")} {...point(key)}
              title={s.available ? undefined : s.reason ?? undefined}>
              <label className="part-head">
                <input type="checkbox" role="switch" className="switch" checked={on} disabled={disabled}
                  aria-label={`${s.name} server`} onChange={() => toggleServer(s)} {...focus(key)} />
                <span className="part-icon" aria-hidden="true">{s.icon}</span>
                <span className="part-name">{s.name}</span>
                <span className="part-desc">{s.available ? s.description : s.reason}</span>
                <span className="part-cost">{s.tokens} tok</span>
              </label>
              {staleSet.has(key) && <div className="stale-note">{STALE_NOTE}</div>}
              {on && (
                <div className="toolchips" role="group" aria-label={`${s.name} tools`}>
                  {s.tools.map((t) => {
                    const tk = `tool:${s.id}.${t.name}`;
                    const picked = tools.includes(t.name);
                    return (
                      <label key={t.name} data-row={tk} title={t.description + (t.runtime ? "" : " (builder only, not at runtime)")}
                        className={"toolchip" + (picked ? " on" : "") + (hover === tk ? " hot" : "")} {...point(tk, key)}>
                        <input type="checkbox" checked={picked} onChange={() => toggleTool(s.id, t.name)}
                          aria-label={`${t.name} tool`} {...focus(tk)} />
                        {t.name}
                      </label>
                    );
                  })}
                  {goneTools.map((t) => (
                    <label key={t} data-row={`tool:${s.id}.${t}`} className="toolchip on stale" title={STALE_NOTE}>
                      <input type="checkbox" checked onChange={() => toggleTool(s.id, t)} aria-label={`${t} tool (stale)`} />
                      {t} · {STALE_NOTE}
                    </label>
                  ))}
                </div>
              )}
            </div>
          );
        })}
        {goneServers.map((id) => (
          <div key={id} {...row(`server:${id}`, "on")} {...point(`server:${id}`)}>
            <label className="part-head">
              <input type="checkbox" role="switch" className="switch" checked aria-label={`${id} server`} onChange={() => removeServer(id)} />
              <span className="part-name">{id}</span>
            </label>
            <div className="stale-note">{STALE_NOTE}</div>
          </div>
        ))}
      </fieldset>

      <fieldset className="lgroup">
        <legend>Skills <span className="muted">· how the builder works</span></legend>
        <div className="skillgrid">
          {cat.skills.map((k) => {
            const key = `skill:${k.id}`;
            const on = recipe.skills.includes(k.id);
            const auto = isAuto(cat, k.id);
            if (k.id === DATA_SKILL && !on) return null;  // data-access exists exactly when enterprise-data is in
            const why = k.id === DATA_SKILL ? "Included whenever Enterprise data is on" : auto ? "Always included" : k.description;
            return (
              <label key={k.id} {...row(key, on && "on", auto && "locked")} {...point(key)} title={why}>
                <input type="checkbox" className="switch" role="switch" checked={on} disabled={auto}
                  aria-label={`${k.name} skill${auto ? " (locked)" : ""}`} onChange={() => toggleSkill(k.id)} {...focus(key)} />
                <span className="part-name">{k.name}</span>
                {auto && <span className="lock" role="img" aria-label="locked">🔒</span>}
                <span className="part-desc">{k.description}</span>
              </label>
            );
          })}
          {goneSkills.map((id) => (
            <label key={id} {...row(`skill:${id}`, "on")} {...point(`skill:${id}`)}>
              <input type="checkbox" className="switch" role="switch" checked aria-label={`${id} skill (stale)`} onChange={() => toggleSkill(id)} />
              <span className="part-name">{id}</span>
              <span className="stale-note">{STALE_NOTE}</span>
            </label>
          ))}
        </div>
      </fieldset>

      <fieldset className="lgroup">
        <legend>System prompt <span className="muted">· added on top of the platform rules</span></legend>
        <div className="promptgrid" role="radiogroup" aria-label="System prompt">
          {cat.prompts.map((p) => {
            const key = `prompt:${p.id}`;
            return (
              <label key={p.id} {...row(key, recipe.prompt === p.id && "on")} {...point(key)} title={p.description}>
                <input type="radio" name={uid + "-prompt"} checked={recipe.prompt === p.id}
                  onChange={() => set({ prompt: p.id })} {...focus(key)} />
                <span className="part-name">{p.name}</span>
                <span className="part-desc">{p.description}</span>
              </label>
            );
          })}
          {gonePrompt && (
            <div {...row(`prompt:${gonePrompt}`, "on")}>
              <span className="part-name">{gonePrompt}</span>
              <span className="stale-note">{STALE_NOTE}</span>
            </div>
          )}
        </div>
      </fieldset>
    </div>
  );
}

/** The full-width "New app" screen: template, loadout, describe, with the live recipe graph. */
export function Composer({ catalogue, onCreated, onCancel }: {
  catalogue: CatalogueT; onCreated: (app: AppT, firstMessage: string) => void; onCancel?: () => void;
}) {
  const start = catalogue.templates.find((t) => t.id === "dashboard") ?? catalogue.templates[0];
  const [recipe, setRecipe] = useState<Recipe>(() =>
    start ? fromTemplate(catalogue, start) : withLocked(catalogue, { template: "", servers: {}, skills: [], prompt: "plain" }));
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [hover, setHover] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const template = useMemo(() => catalogue.templates.find((t) => t.id === recipe.template), [catalogue, recipe.template]);
  const ready = name.trim() && description.trim() && !busy;

  async function build(e: React.FormEvent) {
    e.preventDefault();
    if (!ready) return;
    setBusy(true); setError("");
    try {
      const app = await api.createWithRecipe(name.trim(), description.trim(), recipe);
      onCreated(app, description.trim());
    } catch (err) {
      setError((err as Error).message);
      setBusy(false);
    }
  }

  return (
    <div className="compose">
      <form className="compose-left" onSubmit={build}>
        <div className="compose-head">
          <h2>New app</h2>
          {onCancel && <button type="button" className="link right" onClick={onCancel}>Cancel</button>}
        </div>
        <div className="step"><span className="stepnum">1</span> Template</div>
        <div className="templates-row">
          {catalogue.templates.map((t) => (
            <button key={t.id} type="button" aria-pressed={recipe.template === t.id} title={t.description}
              className={"tcard" + (recipe.template === t.id ? " on" : "")} onClick={() => setRecipe(fromTemplate(catalogue, t))}>
              <span className="tcard-icon" aria-hidden="true">{t.icon}</span>
              <span className="tcard-name">{t.name}</span>
              <span className="tcard-desc">{t.description}</span>
            </button>
          ))}
        </div>
        <div className="step"><span className="stepnum">2</span> Loadout</div>
        <LoadoutEditor catalogue={catalogue} recipe={recipe} onChange={setRecipe} hover={hover} onHover={setHover} />
        <div className="step"><span className="stepnum">3</span> Describe it</div>
        <label className="field">App name
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Sales pulse" />
        </label>
        <label className="field">Describe it
          <textarea rows={4} value={description} onChange={(e) => setDescription(e.target.value)}
            placeholder={template?.spec_hints || "What should it show, who is it for, and what questions should it answer?"} />
        </label>
        {error && <div className="error" role="alert">{error}</div>}
        <div className="row">
          <span className="muted small">The description becomes your first message to the builder.</span>
          <button className="primary right build-btn" disabled={!ready}>{busy ? "Creating…" : "Build with this loadout →"}</button>
        </div>
      </form>
      <div className="compose-right">
        <RecipeGraph recipe={recipe} catalogue={catalogue} name={name.trim()} icon={template?.icon}
          hover={hover} onHover={setHover} />
      </div>
    </div>
  );
}
