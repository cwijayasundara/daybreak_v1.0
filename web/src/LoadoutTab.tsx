import { useCallback, useEffect, useRef, useState } from "react";
import { api, type App as AppT, type CatalogueT, type Recipe, type RecipeView } from "./api";
import { applySuggestion, LoadoutEditor } from "./Composer";
import { RecipeGraph } from "./RecipeGraph";

/** The loadout editor and recipe graph for an existing app, with the builder's pending suggestions. */
/** active: whether the tab is showing. It loads (and refreshes) only while active; edits persist while hidden. */
export function LoadoutTab({ app, active = true, refreshKey, onChange }: {
  app: AppT; active?: boolean; refreshKey?: unknown; onChange?: () => void;
}) {
  const [cat, setCat] = useState<CatalogueT | null>(null);
  const [view, setView] = useState<RecipeView | null>(null);
  const [draft, setDraft] = useState<Recipe | null>(null);
  const [dirty, setDirtyState] = useState(false);
  const dirtyRef = useRef(false);
  const setDirty = (d: boolean) => { dirtyRef.current = d; setDirtyState(d); };
  const [hover, setHover] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  const load = useCallback(async () => {
    const [c, v] = await Promise.all([api.catalogue(), api.recipe(app.id)]);
    setCat(c); setView(v);
    if (!dirtyRef.current) setDraft(v.recipe);  // keep unsaved edits
  }, [app.id]);
  useEffect(() => { if (active) load().catch((e) => setError((e as Error).message)); }, [active, refreshKey, load]);

  async function run(f: () => Promise<RecipeView>, after?: (v: RecipeView) => void) {
    setBusy(true); setError(""); setSaved(false);
    try {
      const v = await f();
      setView(v);
      if (after) after(v); else { setDraft(v.recipe); setDirty(false); }
      onChange?.();
      return true;
    } catch (e) {
      setError((e as Error).message);
      return false;
    } finally {
      setBusy(false);
    }
  }

  if (!cat || !view || !draft) return <div className="center muted">{error || "Loading loadout…"}</div>;
  const stale = view.stale;
  return (
    <div className="loadout-tab">
      <div className="loadout-left">
        <div className="row">
          <h3 className="loadout-title">Loadout</h3>
          <span className="muted small">What the builder works with for {app.name}. Changes apply to the next build.</span>
        </div>
        {stale.length > 0 && (
          <div className="error" role="alert">
            This loadout has stale parts ({stale.join(", ")}). Remove or replace them and save before the next build.
          </div>
        )}
        <LoadoutEditor catalogue={cat} recipe={draft} stale={stale} hover={hover} onHover={setHover}
          onChange={(r) => { setDraft(r); setDirty(true); setSaved(false); }} />
        {error && <div className="error" role="alert">{error}</div>}
        <div className="row savebar">
          {dirty ? <span className="muted small">Unsaved changes</span> : saved ? <span className="small ok-text">Saved</span> : null}
          {dirty && <button className="secondary" onClick={() => { setDraft(view.recipe); setDirty(false); setError(""); }}>Discard</button>}
          <button className="primary right" disabled={!dirty || busy}
            onClick={async () => { if (await run(() => api.setRecipe(app.id, draft))) setSaved(true); }}>
            {busy ? "Saving…" : "Save loadout"}
          </button>
        </div>
      </div>
      <div className="loadout-right">
        <RecipeGraph recipe={draft} catalogue={cat} suggestions={view.suggestions} stale={stale} name={app.name}
          icon={cat.templates.find((t) => t.id === app.template)?.icon} hover={hover} onHover={setHover}
          onAccept={(sid) => {
            const s = view.suggestions.find((x) => x.id === sid);
            // The server applies the suggestion to the saved draft; unsaved edits here get it applied on top.
            run(() => api.decideSuggestion(app.id, sid, true),
              dirty && s ? () => setDraft((d) => (d ? applySuggestion(cat, d, s) : d)) : undefined);
          }}
          onDismiss={(sid) => run(() => api.decideSuggestion(app.id, sid, false), () => undefined)} />
      </div>
    </div>
  );
}
