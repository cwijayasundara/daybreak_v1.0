"""A recipe: the parts an app is built from (servers and tools, skills, a prompt), checked against the catalogue.

Pure logic: no storage, no HTTP.
"""
from dataclasses import dataclass

from daybreak.catalogue import Catalogue

LEGACY_TEMPLATE = "legacy"
_ALWAYS = "daybreak-app"
_DATA_SERVER = "enterprise-data"
_DATA_SKILL = "data-access"


class RecipeError(ValueError):
    pass


@dataclass(frozen=True)
class Recipe:
    template: str
    servers: dict[str, tuple[str, ...]]
    skills: tuple[str, ...]
    prompt: str
    hashes: dict[str, str]

    def to_json(self) -> dict:
        return {"template": self.template, "servers": {k: list(v) for k, v in self.servers.items()},
                "skills": list(self.skills), "prompt": self.prompt, "hashes": dict(self.hashes)}

    @classmethod
    def from_json(cls, d: dict) -> "Recipe":
        return cls(template=d.get("template", ""),
                   servers={k: tuple(v or ()) for k, v in (d.get("servers") or {}).items()},
                   skills=tuple(d.get("skills") or ()), prompt=d.get("prompt") or "",
                   hashes=dict(d.get("hashes") or {}))


def _hashes(c: Catalogue, servers, skills, prompt) -> dict[str, str]:
    out = {f"server:{s}": c.servers[s].hash for s in servers if s in c.servers}
    out.update({f"skill:{k}": c.skills[k].hash for k in skills if k in c.skills})
    if prompt in c.prompts:
        out[f"prompt:{prompt}"] = c.prompts[prompt].hash
    return out


def legacy_recipe(c: Catalogue) -> Recipe:
    servers = {_DATA_SERVER: tuple(t.name for t in c.servers[_DATA_SERVER].tools)}
    skills = (_ALWAYS, _DATA_SKILL)
    return Recipe(LEGACY_TEMPLATE, servers, skills, "plain", _hashes(c, servers, skills, "plain"))


def from_template(c: Catalogue, template_id: str) -> Recipe:
    t = c.templates.get(template_id)
    if t is None:
        raise RecipeError(f"unknown template {template_id!r}")
    return Recipe(t.id, dict(t.servers), tuple(t.skills), t.prompt, _hashes(c, t.servers, t.skills, t.prompt))


def _dedupe(items) -> list:
    return list(dict.fromkeys(items))


def normalize(c: Catalogue, raw: dict, settings, allow_stale: frozenset[str] = frozenset()) -> Recipe:
    avail = c.availability(settings)
    servers: dict[str, tuple[str, ...]] = {}
    for sid, tools in (raw.get("servers") or {}).items():
        tools = tuple(_dedupe(tools or ()))
        servers[sid] = tools
        if f"server:{sid}" in allow_stale:
            continue
        server = c.servers.get(sid)
        if server is None:
            raise RecipeError(f"unknown server {sid!r}")
        if avail[f"server:{sid}"]:
            raise RecipeError(f"{sid} is {avail[f'server:{sid}']}")
        have = {t.name for t in server.tools}
        for tool in tools:
            if tool not in have and f"tool:{sid}.{tool}" not in allow_stale:
                raise RecipeError(f"{sid} has no tool {tool!r}")

    skills = _dedupe(raw.get("skills") or ())
    for k in skills:
        if k not in c.skills and f"skill:{k}" not in allow_stale:
            raise RecipeError(f"unknown skill {k!r}")
    skills = [k for k in skills if k != _DATA_SKILL]
    skills += [_ALWAYS] + [k.id for k in c.skills.values() if k.locked]
    if _DATA_SERVER in servers:
        skills.append(_DATA_SKILL)
    skills = tuple(sorted(set(skills)))

    prompt = raw.get("prompt") or ""
    if not prompt:
        raise RecipeError("a prompt is required")
    if prompt not in c.prompts and f"prompt:{prompt}" not in allow_stale:
        raise RecipeError(f"unknown prompt {prompt!r}")

    hashes = _hashes(c, servers, skills, prompt)
    old = raw.get("hashes") or {}
    for key in (f"server:{s}" for s in servers):
        if key not in hashes and key in old:
            hashes[key] = old[key]
    for key in [f"skill:{k}" for k in skills] + [f"prompt:{prompt}"]:
        if key not in hashes and key in old:
            hashes[key] = old[key]
    return Recipe(raw.get("template") or "", servers, skills, prompt, hashes)


def stale_parts(c: Catalogue, r: Recipe, settings) -> list[str]:
    avail = c.availability(settings)
    out = []
    for sid, tools in r.servers.items():
        server = c.servers.get(sid)
        if server is None or avail[f"server:{sid}"]:
            out.append(f"server:{sid}")
            continue
        have = {t.name for t in server.tools}
        out += [f"tool:{sid}.{t}" for t in tools if t not in have]
    out += [f"skill:{k}" for k in r.skills if k not in c.skills]
    if r.prompt not in c.prompts:
        out.append(f"prompt:{r.prompt}")
    return out


def runtime_allows(c: Catalogue, r: Recipe, server: str, tool: str) -> str | None:
    if tool not in r.servers.get(server, ()):
        return f"{server}.{tool} is not in this app's recipe"
    server_def = c.servers.get(server)
    found = next((t for t in server_def.tools if t.name == tool), None) if server_def else None
    if found is None or not (found.readonly and found.runtime):
        return f"{server}.{tool} is not available to running apps"
    return None
