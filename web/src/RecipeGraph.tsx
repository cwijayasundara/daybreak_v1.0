import { useEffect, useMemo, useRef, useState } from "react";
import type { CatalogueT, Recipe, Suggestion } from "./api";

/** Enter/exit transition length; matches the CSS transition on .gnode and .gedge. */
const MS = 200;

type Kind = "server" | "tool" | "skill" | "prompt" | "suggestion";
type GNode = {
  key: string; kind: Kind; label: string; icon: string; title: string;
  theta: number;            // angle on the ring, degrees (tools: their server's angle)
  delta?: number;           // tools: angle around their server, relative to the outward direction
  parent?: string;          // tools: their server's key
  locked?: boolean; stale?: boolean; suggestion?: Suggestion;
};
type Shown = GNode & { phase: "enter" | "in" | "exit" };

/** Sum of the picked parts' token estimates (the same parts GET /api/apps/{id}/recipe counts). */
export function recipeTokens(cat: CatalogueT, r: Recipe): number {
  const cost = (list: { id: string; tokens: number }[], id: string) => list.find((x) => x.id === id)?.tokens ?? 0;
  return Object.keys(r.servers).reduce((n, s) => n + cost(cat.servers, s), 0)
    + r.skills.reduce((n, k) => n + cost(cat.skills, k), 0)
    + cost(cat.prompts, r.prompt);
}

/** The display name of a part, falling back to its id for parts the catalogue no longer has. */
export function partName(cat: CatalogueT, kind: "server" | "skill" | "prompt", id: string): string {
  const list = kind === "server" ? cat.servers : kind === "skill" ? cat.skills : cat.prompts;
  return list.find((x) => x.id === id)?.name ?? id;
}

/** Keeps removed items around for one transition so they can fade out; new items start in "enter". */
const sameNode = (a: GNode, b: GNode) => (Object.keys(a) as (keyof GNode)[]).every((k) => a[k] === b[k])
  && Object.keys(a).length === Object.keys(b).length;

function usePresence(items: GNode[]): Shown[] {
  const [shown, setShown] = useState<Shown[]>([]);
  useEffect(() => {
    setShown((prev) => {
      const old = new Map(prev.map((p) => [p.key, p]));
      const keep = new Set(items.map((i) => i.key));
      const next: Shown[] = items.map((i) => {
        const p = old.get(i.key);
        return { ...i, phase: p && p.phase !== "exit" ? p.phase : "enter" };
      });
      for (const p of prev) if (!keep.has(p.key)) next.push(p.phase === "exit" ? p : { ...p, phase: "exit" });
      const unchanged = next.length === prev.length && next.every((n, i) => n.phase === prev[i].phase && sameNode(n, prev[i]));
      return unchanged ? prev : next;
    });
    // Two frames so the "enter" state is painted before it transitions to "in".
    let raf = requestAnimationFrame(() => {
      raf = requestAnimationFrame(() => setShown((s) =>
        s.some((x) => x.phase === "enter") ? s.map((x) => (x.phase === "enter" ? { ...x, phase: "in" } : x)) : s));
    });
    const t = setTimeout(() => setShown((s) => (s.some((x) => x.phase === "exit") ? s.filter((x) => x.phase !== "exit") : s)), MS + 60);
    return () => { cancelAnimationFrame(raf); clearTimeout(t); };
  }, [items]);
  return shown;
}

function useSize(ref: React.RefObject<HTMLDivElement | null>) {
  const [size, setSize] = useState({ w: 560, h: 480 });
  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    const ro = new ResizeObserver(([e]) => {
      const { width, height } = e.contentRect;
      if (width > 0 && height > 0) setSize({ w: Math.round(width), h: Math.round(height) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, [ref]);
  return size;
}

const clip = (s: string, n: number) => (s.length > n ? s.slice(0, n - 1) + "…" : s);
const pillWidth = (text: string) => Math.max(56, text.length * 6.6 + 26);

// Stable defaults: a fresh [] per render would rebuild the node list and re-run the presence effect forever.
const NO_SUGGESTIONS: Suggestion[] = [];
const NO_STALE: string[] = [];

export function RecipeGraph({ recipe, catalogue, suggestions = NO_SUGGESTIONS, stale = NO_STALE, name, icon, hover = null, onHover, onAccept, onDismiss }: {
  recipe: Recipe; catalogue: CatalogueT; suggestions?: Suggestion[]; stale?: string[];
  name?: string; icon?: string;
  hover?: string | null; onHover?: (key: string | null) => void;
  onAccept?: (sid: number) => void; onDismiss?: (sid: number) => void;
}) {
  const box = useRef<HTMLDivElement>(null);
  const { w, h } = useSize(box);

  const nodes = useMemo<GNode[]>(() => {
    const staleSet = new Set(stale);
    const lockedSkills = new Set(catalogue.skills.filter((k) => k.locked).map((k) => k.id));
    const ring: GNode[] = [
      ...Object.keys(recipe.servers).map((id) => {
        const s = catalogue.servers.find((x) => x.id === id);
        return { key: `server:${id}`, kind: "server" as const, label: s?.name ?? id, icon: s?.icon ?? "🔌",
          title: s ? `${s.name}: ${s.description}` : id, theta: 0, stale: staleSet.has(`server:${id}`) };
      }),
      ...recipe.skills.map((id) => {
        const k = catalogue.skills.find((x) => x.id === id);
        const locked = lockedSkills.has(id) || id === "data-access";
        return { key: `skill:${id}`, kind: "skill" as const, label: id, icon: "🧩", locked,
          title: k ? `${k.name}: ${k.description}` : id, theta: 0, stale: staleSet.has(`skill:${id}`) };
      }),
      { key: `prompt:${recipe.prompt}`, kind: "prompt" as const, label: partName(catalogue, "prompt", recipe.prompt), icon: "🗣",
        title: "System prompt, added on top of the platform rules", theta: 0, stale: staleSet.has(`prompt:${recipe.prompt}`) },
      ...suggestions.map((sg) => ({
        key: `suggestion:${sg.kind}:${sg.part_id}`, kind: "suggestion" as const, suggestion: sg,
        label: "+ " + partName(catalogue, sg.kind, sg.part_id), icon: "", title: `Builder suggests: ${sg.reason}`, theta: 0,
      })),
    ];
    ring.forEach((n, i) => { n.theta = -90 + (360 * i) / ring.length; });
    const tools: GNode[] = [];
    for (const n of ring) {
      if (n.kind !== "server") continue;
      const sid = n.key.slice("server:".length);
      const names = recipe.servers[sid] ?? [];
      const step = Math.min(24, 100 / Math.max(1, names.length - 1));
      names.forEach((t, j) => tools.push({
        key: `tool:${sid}.${t}`, kind: "tool", label: t, icon: "", parent: n.key, theta: n.theta,
        delta: (j - (names.length - 1) / 2) * step,
        title: catalogue.servers.find((x) => x.id === sid)?.tools.find((x) => x.name === t)?.description ?? t,
        stale: staleSet.has(`tool:${sid}.${t}`) || n.stale,
      }));
    }
    return [...ring, ...tools];
  }, [recipe, catalogue, suggestions, stale]);

  const shown = usePresence(nodes);
  const cx = w / 2, cy = h / 2;
  const R = 0.36 * Math.min(w, h);
  const R2 = Math.max(26, R * 0.2);
  const tokens = recipeTokens(catalogue, recipe);

  const hot = hover ? new Set([hover, ...shown.filter((n) => n.parent === hover).map((n) => n.key),
    ...shown.filter((n) => n.key === hover && n.parent).map((n) => n.parent!)]) : null;
  const scaleOf = (n: Shown) => (n.phase === "in" ? 1 : 0.4);
  const nodeTransform = (n: Shown) => n.kind === "tool"
    ? `translate(${cx}px, ${cy}px) rotate(${n.theta}deg) translate(${R}px, 0px) rotate(${n.delta}deg) translate(${R2}px, 0px) scale(${scaleOf(n)})`
    : `translate(${cx}px, ${cy}px) rotate(${n.theta}deg) translate(${R}px, 0px) rotate(${-n.theta}deg) scale(${scaleOf(n)})`;
  const edgeTransform = (n: Shown) => {
    const grow = n.phase === "in" ? 1 : 0.001;
    return n.kind === "tool"
      ? `translate(${cx}px, ${cy}px) rotate(${n.theta}deg) translate(${R}px, 0px) rotate(${n.delta}deg) scale(${R2 * grow}, 1)`
      : `translate(${cx}px, ${cy}px) rotate(${n.theta}deg) scale(${R * grow}, 1)`;
  };
  const cls = (n: Shown) => ["gnode", n.kind, n.phase, n.locked && "locked", n.stale && "stale",
    hot && (n.key === hover ? "hot" : hot.has(n.key) ? "near" : "dim")].filter(Boolean).join(" ");
  const enter = (key: string) => ({ onMouseEnter: () => onHover?.(key), onMouseLeave: () => onHover?.(null) });
  const key = (f: () => void) => (e: React.KeyboardEvent) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); f(); }
  };
  const summary = `${Object.keys(recipe.servers).length} servers, ${recipe.skills.length} skills, prompt ${partName(catalogue, "prompt", recipe.prompt)}`
    + (suggestions.length ? `, ${suggestions.length} suggestion${suggestions.length === 1 ? "" : "s"} from the builder` : "");

  return (
    <section className="rgraph" aria-label="Recipe graph">
      <div className="section-title">Recipe graph</div>
      <div className="rgraph-canvas" ref={box}>
        <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} role="group" aria-label={`Recipe graph: ${summary}`}>
          <defs>
            <radialGradient id="rg-core" cx="50%" cy="50%" r="50%">
              <stop offset="0%" stopColor="#6f86f2" /><stop offset="100%" stopColor="#4f6bed" />
            </radialGradient>
          </defs>
          <g aria-hidden="true">
            <circle className="orbit" cx={cx} cy={cy} r={R} style={{ transformOrigin: `${cx}px ${cy}px` }} />
            {shown.map((n) => (
              <g key={"e:" + n.key} className={"gedge " + cls(n).replace("gnode ", "")} style={{ transform: edgeTransform(n) }}>
                <line x1={0} y1={0} x2={1} y2={0} vectorEffect="non-scaling-stroke" />
              </g>
            ))}
            <circle className="halo" cx={cx} cy={cy} r={58} style={{ transformOrigin: `${cx}px ${cy}px` }} />
          </g>
          <g className="gcore" aria-label={`App: ${name || "New app"}`}>
            <circle cx={cx} cy={cy} r={50} fill="url(#rg-core)" />
            <text x={cx} y={cy - 9} textAnchor="middle" dominantBaseline="central" className="gcore-icon">{icon || "✦"}</text>
            <text x={cx} y={cy + 12} textAnchor="middle" dominantBaseline="central" className="gcore-name">{clip(name || "New app", 13)}</text>
          </g>
          {shown.map((n) => {
            if (n.kind === "tool") {
              const left = Math.cos(((n.theta + (n.delta ?? 0)) * Math.PI) / 180) < 0;
              return (
                <g key={n.key} data-key={n.key} className={cls(n)} style={{ transform: nodeTransform(n) }} {...enter(n.key)}>
                  <title>{n.label}: {n.title}{n.stale ? " (stale part: replace before the next build)" : ""}</title>
                  <circle r={4.5} />
                  <text x={left ? -9 : 9} textAnchor={left ? "end" : "start"} dominantBaseline="central"
                    transform={left ? "rotate(180)" : undefined}>{clip(n.label, 18)}</text>
                </g>
              );
            }
            const text = (n.icon ? n.icon + " " : "") + clip(n.label, 22) + (n.locked ? " 🔒" : "");
            const pw = pillWidth(text), ph = 26;
            const sg = n.suggestion;
            const what = sg ? partName(catalogue, sg.kind, sg.part_id) : "";
            return (
              <g key={n.key} data-key={n.key} className={cls(n)} style={{ transform: nodeTransform(n) }} {...enter(n.key)}>
                <title>{n.title}{n.stale ? " (stale part: replace before the next build)" : ""}</title>
                <rect x={-pw / 2} y={-ph / 2} width={pw} height={ph} rx={ph / 2} />
                <text textAnchor="middle" dominantBaseline="central">{text}</text>
                {sg && (
                  <g className="gactions" transform={`translate(0, ${ph / 2 + 13})`}>
                    <g role="button" tabIndex={0} className="gbtn ok" aria-label={`Accept suggestion: add ${what}`}
                      transform="translate(-13, 0)" onClick={() => onAccept?.(sg.id)} onKeyDown={key(() => onAccept?.(sg.id))}
                      onFocus={() => onHover?.(n.key)} onBlur={() => onHover?.(null)}>
                      <circle r={10} /><text textAnchor="middle" dominantBaseline="central">✓</text>
                    </g>
                    <g role="button" tabIndex={0} className="gbtn no" aria-label={`Dismiss suggestion: ${what}`}
                      transform="translate(13, 0)" onClick={() => onDismiss?.(sg.id)} onKeyDown={key(() => onDismiss?.(sg.id))}
                      onFocus={() => onHover?.(n.key)} onBlur={() => onHover?.(null)}>
                      <circle r={10} /><text textAnchor="middle" dominantBaseline="central">×</text>
                    </g>
                  </g>
                )}
              </g>
            );
          })}
        </svg>
      </div>
      {suggestions.length > 0 && (
        <ul className="gsuggest">
          {suggestions.map((s) => (
            <li key={s.id} className={hover === `suggestion:${s.kind}:${s.part_id}` ? "hot" : ""}
              {...enter(`suggestion:${s.kind}:${s.part_id}`)}>
              <b>+ {partName(catalogue, s.kind, s.part_id)}</b>
              {s.tools.length > 0 && <span className="muted"> ({s.tools.join(", ")})</span>}
              <span className="muted"> · {s.reason}</span>
            </li>
          ))}
        </ul>
      )}
      <div className="gfoot">
        <span className="glegend" aria-hidden="true"><i className="lg-solid" /> in the loadout <i className="lg-dash" /> builder suggests</span>
        <span>~{(tokens / 1000).toFixed(1)}k context tokens · reviewer on</span>
      </div>
    </section>
  );
}
