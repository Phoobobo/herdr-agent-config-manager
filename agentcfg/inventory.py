"""Shared detection library for the herdr agent-config-manager plugin.

Scans the well-known per-agent config directories under $HOME and reports the
skills, MCP servers, plugins, and hooks scattered across them. Pure read-only:
nothing in this module mutates the filesystem.

No third-party dependencies. Uses the stdlib `tomllib` for TOML configs.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Any, Iterable

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:  # pragma: no cover - very old interpreters
    tomllib = None  # type: ignore[assignment]


# Agent config directories we know how to probe, in a stable display order.
# The task asked for these; ".omp" is included even though it may be absent.
KNOWN_AGENT_DIRS: tuple[str, ...] = (
    ".trae",
    ".claude",
    ".codex",
    ".pi",
    ".omp",
    ".hermes",
    ".aiden",
    ".cursor",
    ".osadk",
    ".openclaw",
    ".trae-cn",
)

# Where the organized (symlinked) skills live.
DEFAULT_MOUNT_DIR = ".agents"


def home() -> Path:
    return Path(os.environ.get("HERDR_ACM_HOME", os.path.expanduser("~")))


def mount_dir(base: Path | None = None) -> Path:
    """Canonical central store for organized skills (default ~/.agents)."""
    override = os.environ.get("HERDR_ACM_MOUNT")
    if override:
        return Path(override)
    return (base or home()) / DEFAULT_MOUNT_DIR


def skills_store(base: Path | None = None) -> Path:
    return mount_dir(base) / "skills"


def archived_skills_store(base: Path | None = None) -> Path:
    """Store for disabled canonical skills (default ~/.agents/skills-archived)."""
    return mount_dir(base) / "skills-archived"


# --------------------------------------------------------------------------- #
# Data model
# --------------------------------------------------------------------------- #


@dataclass
class Skill:
    name: str
    agent: str            # e.g. ".claude"
    path: str             # absolute path to the skill directory
    manifest: str         # absolute path to SKILL.md
    description: str = ""
    is_symlink: bool = False
    link_target: str = ""  # resolved target when is_symlink
    builtin: bool = False  # lives in an agent-managed builtin root; do not move


@dataclass
class McpServer:
    name: str
    agent: str
    source: str           # file the definition came from
    transport: str = ""   # "stdio" | "http" | "sse" | ""
    detail: str = ""      # command or url summary


@dataclass
class Plugin:
    name: str
    agent: str
    path: str
    enabled: bool | None = None
    source: str = ""


@dataclass
class Hook:
    agent: str
    event: str
    command: str
    source: str           # file the hook came from


@dataclass
class AgentReport:
    agent: str
    present: bool
    root: str
    skills: list[Skill] = field(default_factory=list)
    mcp: list[McpServer] = field(default_factory=list)
    plugins: list[Plugin] = field(default_factory=list)
    hooks: list[Hook] = field(default_factory=list)


# --------------------------------------------------------------------------- #
# Helpers
# --------------------------------------------------------------------------- #


def _read_json(path: Path) -> Any:
    try:
        with path.open("r", encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _read_toml(path: Path) -> dict[str, Any] | None:
    if tomllib is None:
        return None
    try:
        with path.open("rb") as fh:
            return tomllib.load(fh)
    except (OSError, ValueError):
        return None


_FRONTMATTER_DESC = re.compile(
    r"^description:\s*(?P<v>.*?)\s*$", re.IGNORECASE | re.MULTILINE
)


def _extract_description_from_block(block: str) -> str:
    """Pull `description:` from YAML-ish frontmatter, including folded blocks."""
    lines = block.splitlines()
    for idx, line in enumerate(lines):
        if not re.match(r"^description\s*:", line, re.IGNORECASE):
            continue
        _, raw = line.split(":", 1)
        val = raw.strip()
        if val in (">", ">-", ">+", "|", "|-", "|+"):
            parts: list[str] = []
            for nxt in lines[idx + 1:]:
                if (
                    nxt
                    and not nxt[0].isspace()
                    and re.match(r"^[A-Za-z0-9_-]+\s*:", nxt)
                ):
                    break
                if nxt.strip():
                    parts.append(nxt.strip())
            sep = "\n" if val.startswith("|") else " "
            return sep.join(parts).strip().strip("\"'")
        return val.strip().strip("\"'")
    m = _FRONTMATTER_DESC.search(block)
    return m.group("v").strip().strip("\"'") if m else ""


def _skill_description(manifest: Path) -> str:
    """Pull `description:` out of a SKILL.md YAML frontmatter block, best effort."""
    try:
        text = manifest.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    # Only look inside a leading frontmatter fence to avoid matching body text.
    if text.startswith("---"):
        end = text.find("\n---", 3)
        block = text[:end] if end != -1 else text[:2000]
    else:
        block = text[:2000]
    return _extract_description_from_block(block)[:2000]


# --------------------------------------------------------------------------- #
# Skills
# --------------------------------------------------------------------------- #


# Per-agent extra skill roots beyond the default "skills/", each tagged with
# whether it is an agent-managed *builtin* root. Builtin skills are detected but
# never moved/organized, since the owning tool manages their lifecycle.
_EXTRA_SKILL_ROOTS: dict[str, tuple[tuple[str, bool], ...]] = {
    ".trae": (("builtin", True),),
    ".trae-cn": (("builtin_skills", True),),
    ".cursor": (("skills-cursor", False),),
}


def _skill_roots(agent_root: Path, agent: str) -> list[tuple[Path, bool]]:
    """Return (root_dir, is_builtin) pairs that exist for this agent."""
    roots: list[tuple[Path, bool]] = [(agent_root / "skills", False)]
    for name, builtin in _EXTRA_SKILL_ROOTS.get(agent, ()):
        roots.append((agent_root / name, builtin))
    return [(r, b) for r, b in roots if r.is_dir()]


# How deep below a skills root we look for namespaced skills such as
# ".system/plugin-creator/SKILL.md". Skills are shallow in practice.
_MAX_SKILL_DEPTH = 4


def _walk_skills(
    directory: Path, agent: str, seen: set[str], depth: int, builtin: bool
) -> list[Skill]:
    """Find skills under `directory`.

    A skill is any directory that directly contains a SKILL.md file. We follow
    symlinks (many agents symlink skill dirs into ~/.agents/skills) but bound
    the depth and de-dup by resolved path to avoid cycles.
    """
    out: list[Skill] = []
    try:
        entries = sorted(directory.iterdir())
    except OSError:
        return out
    for entry in entries:
        if not entry.is_dir():
            continue
        # Skip dotfile dirs except known namespace containers like ".system".
        if entry.name.startswith(".") and entry.name not in (".system",):
            continue
        manifest = entry / "SKILL.md"
        if manifest.is_file():
            try:
                key = str(entry.resolve())
            except OSError:
                key = str(entry)
            if key in seen:
                continue
            seen.add(key)
            is_link = entry.is_symlink()
            target = ""
            if is_link:
                try:
                    target = str(entry.resolve())
                except OSError:
                    target = os.readlink(entry)
            out.append(
                Skill(
                    name=entry.name,
                    agent=agent,
                    path=str(entry),
                    manifest=str(manifest),
                    description=_skill_description(manifest),
                    is_symlink=is_link,
                    link_target=target,
                    builtin=builtin,
                )
            )
        elif depth < _MAX_SKILL_DEPTH:
            # Namespaced container (e.g. ".system/") — recurse one level deeper.
            out.extend(_walk_skills(entry, agent, seen, depth + 1, builtin))
    return out


def detect_skills(agent_root: Path, agent: str) -> list[Skill]:
    skills: list[Skill] = []
    seen: set[str] = set()
    for root, builtin in _skill_roots(agent_root, agent):
        skills.extend(_walk_skills(root, agent, seen, depth=0, builtin=builtin))
    return skills


# --------------------------------------------------------------------------- #
# MCP servers
# --------------------------------------------------------------------------- #


def _mcp_from_map(
    servers: dict[str, Any], agent: str, source: Path
) -> list[McpServer]:
    out: list[McpServer] = []
    for name, cfg in servers.items():
        transport, detail = "", ""
        if isinstance(cfg, dict):
            if cfg.get("command"):
                transport = "stdio"
                args = cfg.get("args") or []
                detail = " ".join([str(cfg["command"]), *map(str, args)])[:200]
            elif cfg.get("url"):
                transport = str(cfg.get("type") or "http")
                detail = str(cfg["url"])[:200]
        out.append(
            McpServer(
                name=str(name),
                agent=agent,
                source=str(source),
                transport=transport,
                detail=detail,
            )
        )
    return out


def detect_mcp(agent_root: Path, agent: str) -> list[McpServer]:
    out: list[McpServer] = []

    # 1. JSON configs with a top-level or nested "mcpServers" object.
    json_candidates = [
        agent_root / "mcp.json",
        agent_root / "settings.json",
        agent_root.parent / f"{agent}.json",  # e.g. ~/.claude.json
    ]
    for path in json_candidates:
        if not path.is_file():
            continue
        data = _read_json(path)
        if isinstance(data, dict) and isinstance(data.get("mcpServers"), dict):
            out.extend(_mcp_from_map(data["mcpServers"], agent, path))

    # 2. TOML configs (codex): [mcp_servers.<name>] tables.
    for toml_name in ("config.toml",):
        path = agent_root / toml_name
        if not path.is_file():
            continue
        data = _read_toml(path)
        if isinstance(data, dict):
            servers = data.get("mcp_servers") or data.get("mcpServers")
            if isinstance(servers, dict):
                out.extend(_mcp_from_map(servers, agent, path))

    # 3. A directory of per-server config files (trae-cn/mcps).
    mcp_dir = agent_root / "mcps"
    if mcp_dir.is_dir():
        for entry in sorted(mcp_dir.iterdir()):
            if entry.name.startswith("."):
                continue
            out.append(
                McpServer(
                    name=entry.name,
                    agent=agent,
                    source=str(mcp_dir),
                    transport="",
                    detail="",
                )
            )
    return out


# --------------------------------------------------------------------------- #
# Plugins
# --------------------------------------------------------------------------- #


def detect_plugins(agent_root: Path, agent: str) -> list[Plugin]:
    out: list[Plugin] = []
    plugins_dir = agent_root / "plugins"
    if not plugins_dir.is_dir():
        return out

    installed = _read_json(plugins_dir / "installed_plugins.json")
    enabled_map: dict[str, bool] = {}
    if isinstance(installed, dict):
        # Claude shape: {"repos": {...}, "plugins": {...}} or similar; be lenient.
        for key in ("plugins", "installed", "repos"):
            block = installed.get(key)
            if isinstance(block, dict):
                for pname, pcfg in block.items():
                    if isinstance(pcfg, dict) and "enabled" in pcfg:
                        enabled_map[pname] = bool(pcfg["enabled"])
                    else:
                        enabled_map[pname] = True

    # Enumerate concrete plugin directories under known subfolders.
    for sub in ("repos", "cache", "data", "marketplaces", ""):
        base = plugins_dir / sub if sub else plugins_dir
        if not base.is_dir():
            continue
        for entry in sorted(base.iterdir()):
            if entry.name.startswith(".") or not entry.is_dir():
                continue
            if entry.name in ("cache", "data", "repos", "marketplaces"):
                continue
            out.append(
                Plugin(
                    name=entry.name,
                    agent=agent,
                    path=str(entry),
                    enabled=enabled_map.get(entry.name),
                    source=str(base),
                )
            )
    # De-dup by (name, path).
    uniq: dict[tuple[str, str], Plugin] = {}
    for p in out:
        uniq[(p.name, p.path)] = p
    return list(uniq.values())


# --------------------------------------------------------------------------- #
# Hooks
# --------------------------------------------------------------------------- #


def _hooks_from_json_obj(
    obj: Any, agent: str, source: Path
) -> list[Hook]:
    out: list[Hook] = []
    if not isinstance(obj, dict):
        return out
    hooks_map = obj.get("hooks") if isinstance(obj.get("hooks"), dict) else obj
    if not isinstance(hooks_map, dict):
        return out
    for event, groups in hooks_map.items():
        if event == "state" or not isinstance(groups, list):
            continue
        for group in groups:
            if not isinstance(group, dict):
                continue
            for hook in group.get("hooks", []) or []:
                if isinstance(hook, dict) and hook.get("command"):
                    out.append(
                        Hook(
                            agent=agent,
                            event=str(event),
                            command=str(hook["command"])[:300],
                            source=str(source),
                        )
                    )
    return out


def detect_hooks(agent_root: Path, agent: str) -> list[Hook]:
    out: list[Hook] = []

    # 1. A dedicated hooks.json file.
    hooks_json = agent_root / "hooks.json"
    if hooks_json.is_file():
        out.extend(_hooks_from_json_obj(_read_json(hooks_json), agent, hooks_json))

    # 2. Hooks embedded in settings.json (claude/cursor).
    settings = agent_root / "settings.json"
    if settings.is_file():
        data = _read_json(settings)
        if isinstance(data, dict) and isinstance(data.get("hooks"), dict):
            out.extend(_hooks_from_json_obj(data, agent, settings))

    # 3. Hooks embedded in a TOML config (trae: [[hooks.<Event>.hooks]]).
    for toml_name in ("traecli.toml", "config.toml"):
        path = agent_root / toml_name
        if not path.is_file():
            continue
        data = _read_toml(path)
        if isinstance(data, dict) and isinstance(data.get("hooks"), dict):
            for event, groups in data["hooks"].items():
                if not isinstance(groups, list):
                    continue
                for group in groups:
                    if not isinstance(group, dict):
                        continue
                    for hook in group.get("hooks", []) or []:
                        if isinstance(hook, dict) and hook.get("command"):
                            out.append(
                                Hook(
                                    agent=agent,
                                    event=str(event),
                                    command=str(hook["command"])[:300],
                                    source=str(path),
                                )
                            )
    return out


# --------------------------------------------------------------------------- #
# Top-level scan
# --------------------------------------------------------------------------- #


def scan_agent(agent: str, base: Path | None = None) -> AgentReport:
    base = base or home()
    root = base / agent
    if not root.is_dir():
        return AgentReport(agent=agent, present=False, root=str(root))
    return AgentReport(
        agent=agent,
        present=True,
        root=str(root),
        skills=detect_skills(root, agent),
        mcp=detect_mcp(root, agent),
        plugins=detect_plugins(root, agent),
        hooks=detect_hooks(root, agent),
    )


def scan_all(
    agents: Iterable[str] | None = None, base: Path | None = None
) -> list[AgentReport]:
    agents = list(agents) if agents is not None else list(KNOWN_AGENT_DIRS)
    return [scan_agent(a, base) for a in agents]


def report_to_dict(reports: list[AgentReport]) -> dict[str, Any]:
    return {
        "home": str(home()),
        "agents": [
            {
                "agent": r.agent,
                "present": r.present,
                "root": r.root,
                "counts": {
                    "skills": len(r.skills),
                    "mcp": len(r.mcp),
                    "plugins": len(r.plugins),
                    "hooks": len(r.hooks),
                },
                "skills": [asdict(s) for s in r.skills],
                "mcp": [asdict(m) for m in r.mcp],
                "plugins": [asdict(p) for p in r.plugins],
                "hooks": [asdict(h) for h in r.hooks],
            }
            for r in reports
        ],
    }
