"""The curated catalogue of parts an app can be built from: servers, skills, prompts and templates.

Files are read and validated once at startup; any problem is a CatalogueError naming the file.
"""
import hashlib
from dataclasses import dataclass, field
from pathlib import Path

import yaml


class CatalogueError(Exception):
    pass


@dataclass(frozen=True)
class ToolDef:
    name: str
    readonly: bool
    runtime: bool
    description: str


@dataclass(frozen=True)
class ServerDef:
    id: str
    name: str
    description: str
    icon: str
    module: str
    requires: tuple[str, ...]
    tools: tuple[ToolDef, ...]
    hash: str


@dataclass(frozen=True)
class SkillDef:
    id: str
    name: str
    description: str
    locked: bool
    requires_server: str | None
    path: Path
    tokens: int
    hash: str


@dataclass(frozen=True)
class PromptDef:
    id: str
    name: str
    description: str
    body: str
    tokens: int
    hash: str


@dataclass(frozen=True)
class TemplateDef:
    id: str
    name: str
    icon: str
    description: str
    servers: dict[str, tuple[str, ...]]
    skills: tuple[str, ...]
    prompt: str
    spec_hints: str


def _hash(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()[:12]


def _split_frontmatter(text: str, where: str) -> tuple[dict, str]:
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---":
        raise CatalogueError(f"{where}: missing frontmatter (--- block at the top)")
    try:
        end = next(i for i in range(1, len(lines)) if lines[i].strip() == "---")
    except StopIteration:
        raise CatalogueError(f"{where}: frontmatter is not closed with ---") from None
    try:
        meta = yaml.safe_load("\n".join(lines[1:end])) or {}
    except yaml.YAMLError as e:
        raise CatalogueError(f"{where}: bad frontmatter: {e}") from None
    if not isinstance(meta, dict):
        raise CatalogueError(f"{where}: frontmatter must be a mapping")
    return meta, "\n".join(lines[end + 1:]).strip("\n")


def _load_yaml(path: Path, where: str) -> dict:
    try:
        data = yaml.safe_load(path.read_text())
    except yaml.YAMLError as e:
        raise CatalogueError(f"{where}: bad YAML: {e}") from None
    if not isinstance(data, dict):
        raise CatalogueError(f"{where}: must be a mapping")
    return data


def _need(data: dict, where: str, *keys: str) -> None:
    missing = [k for k in keys if k not in data]
    if missing:
        raise CatalogueError(f"{where}: missing {', '.join(missing)}")


def _check_unique(ids: list[str], where: str) -> None:
    seen: dict[str, str] = {}
    for i in ids:
        if i.lower() in seen:
            raise CatalogueError(f"{where}: duplicate id {i!r} (same as {seen[i.lower()]!r} ignoring case)")
        seen[i.lower()] = i


def _files(folder: Path, suffix: str) -> list[Path]:
    return sorted(folder.glob(f"*{suffix}")) if folder.is_dir() else []


def _flag(t: dict, key: str, where: str) -> bool:
    """A tool flag must be a real YAML bool: "false" or "no" as strings would otherwise load as True."""
    value = t.get(key, False)
    if not isinstance(value, bool):
        raise CatalogueError(f"{where}: tool {t['name']!r}: {key} must be true or false, not {value!r}")
    return value


def _load_server(path: Path, where: str) -> ServerDef:
    data = _load_yaml(path, where)
    _need(data, where, "name", "description", "module", "tools")
    tools = []
    for t in data["tools"] or []:
        if not isinstance(t, dict) or "name" not in t:
            raise CatalogueError(f"{where}: every tool needs a name")
        tools.append(ToolDef(name=t["name"], readonly=_flag(t, "readonly", where),
                             runtime=_flag(t, "runtime", where), description=str(t.get("description", ""))))
    _check_unique([t.name for t in tools], where)
    return ServerDef(id=path.stem, name=data["name"], description=data["description"], icon=str(data.get("icon", "")),
                     module=data["module"], requires=tuple(data.get("requires") or ()), tools=tuple(tools),
                     hash=_hash(path.read_bytes()))


def _load_prompt(path: Path, where: str) -> PromptDef:
    raw = path.read_bytes()
    meta, body = _split_frontmatter(raw.decode(), where)
    _need(meta, where, "name", "description")
    return PromptDef(id=path.stem, name=meta["name"], description=meta["description"], body=body,
                     tokens=len(body) // 4, hash=_hash(raw))


def _load_skill(path: Path, where: str) -> SkillDef:
    raw = path.read_bytes()
    meta, body = _split_frontmatter(raw.decode(), where)
    _need(meta, where, "name", "description")
    return SkillDef(id=path.parent.name, name=meta["name"], description=meta["description"],
                    locked=bool(meta.get("locked", False)), requires_server=meta.get("requires_server"),
                    path=path, tokens=(len(meta["description"]) + len(body)) // 4, hash=_hash(raw))


def _load_template(path: Path, where: str) -> TemplateDef:
    data = _load_yaml(path, where)
    _need(data, where, "name", "description", "servers", "skills", "prompt")
    servers = {sid: tuple(tools or ()) for sid, tools in (data["servers"] or {}).items()}
    return TemplateDef(id=path.stem, name=data["name"], icon=str(data.get("icon", "")),
                       description=data["description"], servers=servers, skills=tuple(data["skills"] or ()),
                       prompt=data["prompt"], spec_hints=str(data.get("spec_hints") or ""))


@dataclass(frozen=True)
class Catalogue:
    servers: dict[str, ServerDef] = field(default_factory=dict)
    skills: dict[str, SkillDef] = field(default_factory=dict)
    prompts: dict[str, PromptDef] = field(default_factory=dict)
    templates: dict[str, TemplateDef] = field(default_factory=dict)

    def availability(self, settings) -> dict[str, str | None]:
        """"server:<id>" -> None if usable, else why not."""
        out: dict[str, str | None] = {}
        for sid, s in self.servers.items():
            missing = [r for r in s.requires if not getattr(settings, r, None)]
            out[f"server:{sid}"] = (
                "not connected: no " + missing[0].replace("_", " ").capitalize() if missing else None)
        return out

    def public(self, settings) -> dict:
        """The JSON for GET /api/catalogue."""
        avail = self.availability(settings)

        def entry(reason: str | None) -> dict:
            return {"available": reason is None, "reason": reason}

        return {
            "templates": [{"id": t.id, "name": t.name, "icon": t.icon, "description": t.description,
                           "servers": {k: list(v) for k, v in t.servers.items()}, "skills": list(t.skills),
                           "prompt": t.prompt, "spec_hints": t.spec_hints, **entry(None)}
                          for t in self.templates.values()],
            "servers": [{"id": s.id, "name": s.name, "description": s.description, "icon": s.icon,
                         "requires": list(s.requires), "hash": s.hash, "locked": False,
                         "tokens": (sum(len(t.description) for t in s.tools) + 60 * len(s.tools)) // 4
                                   or 1,
                         "tools": [{"name": t.name, "readonly": t.readonly, "runtime": t.runtime,
                                    "description": t.description} for t in s.tools],
                         **entry(avail[f"server:{s.id}"])}
                        for s in self.servers.values()],
            "skills": [{"id": k.id, "name": k.name, "description": k.description, "locked": k.locked,
                        "requires_server": k.requires_server, "hash": k.hash, "tokens": k.tokens, **entry(None)}
                       for k in self.skills.values()],
            "prompts": [{"id": p.id, "name": p.name, "description": p.description, "locked": False,
                         "hash": p.hash, "tokens": p.tokens, **entry(None)}
                        for p in self.prompts.values()],
        }


def _check_modules(servers: dict[str, ServerDef]) -> None:
    """Every server's module is in daybreak.servers.REGISTRY and implements every tool its YAML lists.
    Imported here, not at the top: daybreak.servers imports settings and data modules that must not load first."""
    from daybreak.config import Settings
    from daybreak.servers import REGISTRY, ToolContext

    # tools(ctx) only builds closures, so a placeholder context is enough to read the implemented names.
    probe = ToolContext(viewer={}, data=None, fixtures=True, settings=Settings(
        data_dir=Path("."), main_model="", judge_model="", ollama_num_ctx=0, ollama_think=False,
        skills_dir=Path("."), catalogue_dir=Path("."), web_dist=Path(".")))
    for s in servers.values():
        where = f"servers/{s.id}.yaml"
        if s.module not in REGISTRY:
            raise CatalogueError(f"{where}: module {s.module!r} is not a server module "
                                 f"(known: {', '.join(sorted(REGISTRY))})")
        implemented = set(REGISTRY[s.module].tools(probe))
        missing = [t.name for t in s.tools if t.name not in implemented]
        if missing:
            raise CatalogueError(f"{where}: module {s.module!r} does not implement {', '.join(missing)}")


def load_catalogue(catalogue_dir: Path, skills_dir: Path) -> Catalogue:
    catalogue_dir, skills_dir = Path(catalogue_dir), Path(skills_dir)
    servers, prompts, templates, skills = {}, {}, {}, {}
    for kind, suffix, loader, out in (("servers", ".yaml", _load_server, servers),
                                       ("prompts", ".md", _load_prompt, prompts),
                                       ("templates", ".yaml", _load_template, templates)):
        paths = _files(catalogue_dir / kind, suffix)
        _check_unique([p.stem for p in paths], kind)
        for p in paths:
            out[p.stem] = loader(p, f"{kind}/{p.name}")
    skill_paths = sorted(skills_dir.glob("*/SKILL.md")) if skills_dir.is_dir() else []
    _check_unique([p.parent.name for p in skill_paths], "skills")
    for p in skill_paths:
        skills[p.parent.name] = _load_skill(p, f"{p.parent.name}/SKILL.md")

    _check_modules(servers)
    for k in skills.values():
        if k.requires_server and k.requires_server not in servers:
            raise CatalogueError(f"{k.id}/SKILL.md: requires_server {k.requires_server!r} is not a catalogue server")
    for t in templates.values():
        where = f"templates/{t.id}.yaml"
        for sid, tools in t.servers.items():
            if sid not in servers:
                raise CatalogueError(f"{where}: unknown server {sid!r}")
            have = {x.name for x in servers[sid].tools}
            for tool in tools:
                if tool not in have:
                    raise CatalogueError(f"{where}: server {sid!r} has no tool {tool!r}")
        for sk in t.skills:
            if sk not in skills:
                raise CatalogueError(f"{where}: unknown skill {sk!r}")
        if t.prompt not in prompts:
            raise CatalogueError(f"{where}: unknown prompt {t.prompt!r}")
    return Catalogue(servers=servers, skills=skills, prompts=prompts, templates=templates)
