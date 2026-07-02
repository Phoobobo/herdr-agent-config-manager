"""Organize scattered skills into the canonical store.

"Organize" turns per-agent duplicate skill copies into shared symlinks:

  1. For each scattered (real, non-symlink, non-builtin) skill in an agent dir:
     - If the store has no same-name skill -> MOVE it into the store, then
       replace the original with a symlink to the store copy.
     - If the store already has the skill:
         * identical content  -> replace original with a symlink (LINK).
         * different content   -> CONFLICT (skipped by default; never overwrite).
  2. Skills that are already symlinks into the store are left alone (LINKED).

Everything is planned first; nothing on disk changes unless apply=True.
"""

from __future__ import annotations

import filecmp
import os
import shutil
from dataclasses import dataclass, asdict
from pathlib import Path
from typing import Any, Literal

from . import inventory as acm

Verb = Literal["move-link", "link", "already-linked", "conflict", "skip-builtin"]
ConflictPolicy = Literal["skip", "keep-store", "rename"]


@dataclass
class PlanItem:
    verb: Verb
    name: str
    agent: str
    src: str                 # the skill dir inside the agent config
    dest: str = ""           # store path (target of the resulting symlink)
    note: str = ""


def _dirs_equal(a: Path, b: Path) -> bool:
    """Recursively compare two skill directories by content."""
    try:
        cmp = filecmp.dircmp(a, b)
    except OSError:
        return False
    if cmp.left_only or cmp.right_only or cmp.diff_files or cmp.funny_files:
        return False
    # Shallow=False comparison for common files.
    _, mismatch, errors = filecmp.cmpfiles(
        a, b, cmp.common_files, shallow=False
    )
    if mismatch or errors:
        return False
    for sub in cmp.common_dirs:
        if not _dirs_equal(a / sub, b / sub):
            return False
    return True


def _points_into_store(skill: acm.Skill, store: Path) -> bool:
    if not skill.is_symlink or not skill.link_target:
        return False
    try:
        return Path(skill.link_target).resolve() == (
            store / skill.name
        ).resolve() or str(skill.link_target).startswith(str(store))
    except OSError:
        return str(skill.link_target).startswith(str(store))


def build_plan(
    reports: list[acm.AgentReport] | None = None,
    base: Path | None = None,
    conflict: ConflictPolicy = "skip",
) -> list[PlanItem]:
    base = base or acm.home()
    store = acm.skills_store(base)
    if reports is None:
        reports = acm.scan_all(base=base)

    # Virtual view of the store as the plan progresses, so multiple agents that
    # share a scattered skill name resolve consistently: the first becomes
    # move-link, later identical ones become link, and divergent ones conflict.
    # Maps store skill name -> path whose content is (or will be) in the store.
    virtual: dict[str, Path] = {}
    if store.is_dir():
        for entry in store.iterdir():
            if entry.is_dir():
                virtual[entry.name] = entry

    plan: list[PlanItem] = []
    for report in reports:
        if not report.present:
            continue
        for skill in report.skills:
            src = Path(skill.path)
            dest = store / skill.name

            # Already a symlink into the canonical store: nothing to do.
            if _points_into_store(skill, store):
                plan.append(
                    PlanItem(
                        "already-linked", skill.name, skill.agent,
                        str(src), str(dest), "symlink already points into store",
                    )
                )
                continue

            # Builtin skills are managed by their owning tool; never move them.
            if skill.builtin:
                plan.append(
                    PlanItem(
                        "skip-builtin", skill.name, skill.agent, str(src),
                        note="builtin skill root, left untouched",
                    )
                )
                continue

            # Symlink that points elsewhere (not into the store) -> leave it,
            # but surface it as a conflict so the user can decide.
            if skill.is_symlink:
                plan.append(
                    PlanItem(
                        "conflict",
                        skill.name, skill.agent, str(src),
                        note=f"symlink to external target {skill.link_target}",
                    )
                )
                continue

            existing = virtual.get(skill.name)
            if existing is None:
                # Nothing in the store (yet) for this name: move it in.
                plan.append(
                    PlanItem(
                        "move-link", skill.name, skill.agent,
                        str(src), str(dest), "move into store, then symlink",
                    )
                )
                virtual[skill.name] = src
            elif _dirs_equal(src, existing):
                plan.append(
                    PlanItem(
                        "link", skill.name, skill.agent,
                        str(src), str(dest), "identical to store copy",
                    )
                )
            else:
                # Same name, different content.
                if conflict == "rename":
                    alias = store / f"{skill.name}@{skill.agent.lstrip('.')}"
                    plan.append(
                        PlanItem(
                            "move-link", skill.name, skill.agent, str(src),
                            str(alias), f"conflict -> store as {alias.name}",
                        )
                    )
                    virtual[alias.name] = src
                elif conflict == "keep-store":
                    plan.append(
                        PlanItem(
                            "link", skill.name, skill.agent, str(src),
                            str(dest), "conflict -> link to existing store copy",
                        )
                    )
                else:  # skip
                    plan.append(
                        PlanItem(
                            "conflict", skill.name, skill.agent, str(src),
                            str(dest), "differs from store copy; skipped",
                        )
                    )
    return plan


def _replace_with_symlink(src: Path, dest: Path) -> None:
    """Replace the directory/file at `src` with a symlink pointing to `dest`."""
    # Remove the original (it has already been copied/moved to dest).
    if src.is_symlink() or src.is_file():
        src.unlink()
    elif src.is_dir():
        shutil.rmtree(src)
    src.parent.mkdir(parents=True, exist_ok=True)
    os.symlink(dest, src)


def apply_plan(plan: list[PlanItem]) -> dict[str, Any]:
    """Execute a plan. Returns a summary with per-verb counts and errors."""
    applied = {"move-link": 0, "link": 0}
    skipped = {"already-linked": 0, "conflict": 0, "skip-builtin": 0}
    errors: list[dict[str, str]] = []

    for item in plan:
        src = Path(item.src)
        dest = Path(item.dest) if item.dest else None
        try:
            if item.verb == "move-link" and dest is not None:
                dest.parent.mkdir(parents=True, exist_ok=True)
                if dest.exists():
                    # Alias/rename case may still be free; guard anyway.
                    raise FileExistsError(f"destination already exists: {dest}")
                shutil.move(str(src), str(dest))
                _replace_with_symlink(src, dest)
                applied["move-link"] += 1
            elif item.verb == "link" and dest is not None:
                _replace_with_symlink(src, dest)
                applied["link"] += 1
            else:
                skipped[item.verb] = skipped.get(item.verb, 0) + 1
        except OSError as exc:
            errors.append(
                {"name": item.name, "agent": item.agent, "error": str(exc)}
            )
    return {"applied": applied, "skipped": skipped, "errors": errors}


def plan_to_dict(plan: list[PlanItem]) -> dict[str, Any]:
    counts: dict[str, int] = {}
    for item in plan:
        counts[item.verb] = counts.get(item.verb, 0) + 1
    return {"counts": counts, "items": [asdict(i) for i in plan]}
