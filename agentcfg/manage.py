"""Manage skills in the canonical store: add, update, delete, and fan-out.

- add:    take a source skill directory, copy it into the store, then create
          symlinks in each selected agent's skills/ dir.
- fanout: link an existing store skill into agents that don't have it yet.
- update: delegate to `npx skills update` so upstream source/lock semantics are
          preserved.
- delete: remove a skill's symlinks from selected agents, and optionally the
          store copy itself.
- archive: unlink managed agent copies and move the canonical copy aside.
- unarchive: restore an archived copy and link it into selected agents.

Filesystem operations support a dry-run plan; nothing changes unless apply=True.
Only Herdr-owned symlinks are ever removed — a real (non-symlink) skill dir in
an agent is never deleted by this tool.
"""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Literal

from . import inventory as acm

ManageVerb = Literal[
    "store-copy", "link", "unlink", "store-remove", "archive-move",
    "unarchive-move", "skip", "error"
]


def run_update(
    skills: list[str] | None = None,
    *,
    global_only: bool = False,
    project_only: bool = False,
    yes: bool = False,
) -> int:
    """Delegate skill updates to the upstream `npx skills update` command."""
    npx = shutil.which("npx")
    if npx is None:
        raise FileNotFoundError("npx is required for skill updates")

    command = [npx, "skills", "update", *(skills or [])]
    if global_only:
        command.append("--global")
    if project_only:
        command.append("--project")
    if yes:
        command.append("--yes")
    return subprocess.run(command, check=False).returncode


@dataclass
class ManageItem:
    verb: ManageVerb
    name: str
    agent: str = ""
    path: str = ""
    note: str = ""


def _agent_skill_link(base: Path, agent: str, name: str) -> Path:
    return base / agent / "skills" / name


def _is_link_into_store(link: Path, store: Path) -> bool:
    if not link.is_symlink():
        return False
    try:
        return str(link.resolve()).startswith(str(store.resolve()))
    except OSError:
        return False


# --------------------------------------------------------------------------- #
# add
# --------------------------------------------------------------------------- #


def plan_add(
    source: Path,
    agents: list[str],
    base: Path | None = None,
    name: str | None = None,
) -> list[ManageItem]:
    base = base or acm.home()
    store = acm.skills_store(base)
    name = name or source.name
    dest = store / name
    plan: list[ManageItem] = []

    if not (source / "SKILL.md").is_file():
        return [ManageItem("error", name, note=f"{source} has no SKILL.md")]

    if dest.exists():
        plan.append(
            ManageItem("skip", name, path=str(dest), note="already in store")
        )
    else:
        plan.append(
            ManageItem("store-copy", name, path=str(dest), note=f"copy from {source}")
        )

    for agent in agents:
        link = _agent_skill_link(base, agent, name)
        if _is_link_into_store(link, store):
            plan.append(ManageItem("skip", name, agent, str(link), "already linked"))
        elif link.exists() or link.is_symlink():
            plan.append(
                ManageItem("skip", name, agent, str(link), "exists (not our link)")
            )
        else:
            plan.append(ManageItem("link", name, agent, str(link), "create symlink"))
    return plan


# --------------------------------------------------------------------------- #
# fanout
# --------------------------------------------------------------------------- #


def plan_fanout(
    name: str, agents: list[str], base: Path | None = None
) -> list[ManageItem]:
    base = base or acm.home()
    store = acm.skills_store(base)
    dest = store / name
    if not dest.exists():
        return [ManageItem("error", name, note=f"{name} not in store")]

    plan: list[ManageItem] = []
    for agent in agents:
        link = _agent_skill_link(base, agent, name)
        if _is_link_into_store(link, store):
            plan.append(ManageItem("skip", name, agent, str(link), "already linked"))
        elif link.exists() or link.is_symlink():
            plan.append(
                ManageItem("skip", name, agent, str(link), "exists (not our link)")
            )
        else:
            plan.append(ManageItem("link", name, agent, str(link), "create symlink"))
    return plan


# --------------------------------------------------------------------------- #
# delete
# --------------------------------------------------------------------------- #


def plan_delete(
    name: str,
    agents: list[str],
    base: Path | None = None,
    remove_store: bool = False,
) -> list[ManageItem]:
    base = base or acm.home()
    store = acm.skills_store(base)
    dest = store / name
    plan: list[ManageItem] = []

    for agent in agents:
        link = _agent_skill_link(base, agent, name)
        if _is_link_into_store(link, store):
            plan.append(ManageItem("unlink", name, agent, str(link), "remove symlink"))
        elif link.is_symlink():
            plan.append(
                ManageItem("skip", name, agent, str(link), "symlink to external target")
            )
        elif link.exists():
            plan.append(
                ManageItem(
                    "skip", name, agent, str(link),
                    "real dir, not a Herdr link; left untouched",
                )
            )
        else:
            plan.append(ManageItem("skip", name, agent, str(link), "not present"))

    if remove_store and dest.exists():
        plan.append(
            ManageItem("store-remove", name, path=str(dest), note="remove store copy")
        )
    return plan


# --------------------------------------------------------------------------- #
# archive / unarchive
# --------------------------------------------------------------------------- #


def list_archived(base: Path | None = None) -> list[Path]:
    """Return archived skill directories that still have a manifest."""
    archive = acm.archived_skills_store(base)
    if not archive.is_dir():
        return []
    try:
        return sorted(
            (path for path in archive.iterdir() if (path / "SKILL.md").is_file()),
            key=lambda path: path.name.lower(),
        )
    except OSError:
        return []


def plan_archive(
    name: str, agents: list[str], base: Path | None = None
) -> list[ManageItem]:
    base = base or acm.home()
    store = acm.skills_store(base)
    archive = acm.archived_skills_store(base)
    source = store / name
    destination = archive / name
    if not source.is_dir() or source.is_symlink():
        return [ManageItem("error", name, path=str(source), note="not in canonical store")]
    if destination.exists() or destination.is_symlink():
        return [ManageItem("error", name, path=str(destination), note="already archived")]

    plan = plan_delete(name, agents, base=base)
    plan.append(
        ManageItem("archive-move", name, path=str(destination), note=f"move from {source}")
    )
    return plan


def plan_unarchive(
    name: str, agents: list[str], base: Path | None = None
) -> list[ManageItem]:
    base = base or acm.home()
    archive = acm.archived_skills_store(base)
    source = archive / name
    destination = acm.skills_store(base) / name
    if not source.is_dir() or source.is_symlink():
        return [ManageItem("error", name, path=str(source), note="not archived")]
    if destination.exists() or destination.is_symlink():
        return [ManageItem("error", name, path=str(destination), note="already in canonical store")]

    plan = [
        ManageItem("unarchive-move", name, path=str(destination), note=f"restore from {source}")
    ]
    for agent in agents:
        link = _agent_skill_link(base, agent, name)
        if _is_link_into_store(link, acm.skills_store(base)):
            plan.append(ManageItem("skip", name, agent, str(link), "already linked"))
        elif link.exists() or link.is_symlink():
            plan.append(
                ManageItem("skip", name, agent, str(link), "exists (not our link)")
            )
        else:
            plan.append(ManageItem("link", name, agent, str(link), "create symlink"))
    return plan


# --------------------------------------------------------------------------- #
# apply
# --------------------------------------------------------------------------- #


def apply(plan: list[ManageItem], source: Path | None = None) -> dict[str, Any]:
    done: dict[str, int] = {}
    errors: list[dict[str, str]] = []

    for item in plan:
        try:
            if item.verb == "store-copy" and source is not None:
                dst = Path(item.path)
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copytree(source, dst)
            elif item.verb == "link":
                link = Path(item.path)
                store_target = acm.skills_store() / item.name
                link.parent.mkdir(parents=True, exist_ok=True)
                os.symlink(store_target, link)
            elif item.verb == "unlink":
                link = Path(item.path)
                if link.is_symlink():
                    link.unlink()
            elif item.verb == "store-remove":
                dst = Path(item.path)
                if dst.is_dir() and not dst.is_symlink():
                    shutil.rmtree(dst)
            elif item.verb == "archive-move":
                dst = Path(item.path)
                src = dst.parent.parent / "skills" / item.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
            elif item.verb == "unarchive-move":
                dst = Path(item.path)
                src = dst.parent.parent / "skills-archived" / item.name
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.move(str(src), str(dst))
            else:  # skip / error / unknown
                done[item.verb] = done.get(item.verb, 0) + 1
                continue
            done[item.verb] = done.get(item.verb, 0) + 1
        except OSError as exc:
            errors.append({"name": item.name, "agent": item.agent, "error": str(exc)})
    return {"done": done, "errors": errors}


def plan_to_dict(plan: list[ManageItem]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for item in plan:
        counts[item.verb] = counts.get(item.verb, 0) + 1
    return {"counts": counts, "items": [asdict(i) for i in plan]}
