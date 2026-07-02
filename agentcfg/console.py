#!/usr/bin/env python3
"""Interactive console for the herdr agent-config-manager plugin.

Runs inside a Herdr pane (a real PTY). Menu-driven, stdin-based — no curses,
no third-party deps. Every mutating action shows a dry-run plan first and asks
for confirmation before applying.
"""

from __future__ import annotations

import sys
from pathlib import Path

from . import inventory as acm
from . import manage as mng
from . import organize as org


def _hr(char: str = "-", n: int = 60) -> None:
    print(char * n)


def _pause() -> None:
    try:
        input("\n[enter] to return to menu ")
    except EOFError:
        pass


def _confirm(prompt: str) -> bool:
    try:
        return input(f"{prompt} [y/N] ").strip().lower() in ("y", "yes")
    except EOFError:
        return False


def show_detect() -> None:
    reports = acm.scan_all()
    _hr("=")
    print("Agent config inventory")
    _hr("=")
    header = f"{'agent':<12} {'skills':>7} {'mcp':>5} {'plugins':>8} {'hooks':>6}"
    print(header)
    _hr()
    for r in reports:
        if not r.present:
            print(f"{r.agent:<12} {'(absent)':>7}")
            continue
        print(
            f"{r.agent:<12} {len(r.skills):>7} {len(r.mcp):>5} "
            f"{len(r.plugins):>8} {len(r.hooks):>6}"
        )
    _pause()


def show_organize() -> None:
    plan = org.build_plan()
    counts = org.plan_to_dict(plan)["counts"]
    _hr("=")
    print(f"Organize skills — store: {acm.skills_store()}")
    _hr("=")
    for verb, n in counts.items():
        print(f"  {verb:<16} {n}")

    actionable = [i for i in plan if i.verb in ("move-link", "link")]
    conflicts = [i for i in plan if i.verb == "conflict"]
    if actionable:
        print(f"\nWould link {len(actionable)} scattered skill(s) into the store:")
        for i in actionable[:40]:
            print(f"  [{i.verb:<9}] {i.agent}/{i.name}")
        if len(actionable) > 40:
            print(f"  ... and {len(actionable) - 40} more")
    if conflicts:
        print(f"\n{len(conflicts)} conflict(s) will be SKIPPED (never overwritten):")
        for i in conflicts[:20]:
            print(f"  {i.agent}/{i.name}: {i.note}")

    if not actionable:
        print("\nNothing to organize.")
        _pause()
        return

    if _confirm("\nApply these changes?"):
        res = org.apply_plan(plan)
        print(
            f"Applied: {res['applied']['move-link']} moved+linked, "
            f"{res['applied']['link']} linked."
        )
        for e in res["errors"]:
            print(f"  error {e['agent']}/{e['name']}: {e['error']}")
    else:
        print("Cancelled.")
    _pause()


def _prompt_agents() -> list[str]:
    present = [a for a in acm.KNOWN_AGENT_DIRS if (acm.home() / a).is_dir()]
    print("\nAgents present: " + ", ".join(present))
    try:
        raw = input("Target agents (comma-separated, or 'all'): ").strip()
    except EOFError:
        return []
    if not raw or raw == "all":
        return present
    return [a if a.startswith(".") else f".{a}" for a in raw.split(",")]


def do_add() -> None:
    _hr("=")
    print("Add a skill to the store and link it into agents")
    _hr("=")
    try:
        src = input("Path to skill directory (has SKILL.md): ").strip()
    except EOFError:
        return
    if not src:
        return
    source = Path(src).expanduser().resolve()
    agents = _prompt_agents()
    plan = mng.plan_add(source, agents)
    for i in plan:
        loc = f"{i.agent}/" if i.agent else ""
        print(f"  [{i.verb:<12}] {loc}{i.name}  {i.note}")
    if any(i.verb == "error" for i in plan):
        _pause()
        return
    if _confirm("\nApply?"):
        res = mng.apply(plan, source=source)
        print(f"Done: {res['done']}")
        for e in res["errors"]:
            print(f"  error {e['name']}: {e['error']}")
    _pause()


def do_delete() -> None:
    _hr("=")
    print("Delete a skill's links from agents")
    _hr("=")
    try:
        name = input("Skill name: ").strip()
    except EOFError:
        return
    if not name:
        return
    agents = _prompt_agents()
    remove_store = _confirm("Also remove the canonical store copy?")
    plan = mng.plan_delete(name, agents, remove_store=remove_store)
    for i in plan:
        loc = f"{i.agent}/" if i.agent else ""
        print(f"  [{i.verb:<12}] {loc}{i.name}  {i.note}")
    if _confirm("\nApply?"):
        res = mng.apply(plan)
        print(f"Done: {res['done']}")
    _pause()


def do_fanout() -> None:
    _hr("=")
    print("Fan out a store skill to agents")
    _hr("=")
    try:
        name = input("Store skill name: ").strip()
    except EOFError:
        return
    if not name:
        return
    agents = _prompt_agents()
    plan = mng.plan_fanout(name, agents)
    for i in plan:
        loc = f"{i.agent}/" if i.agent else ""
        print(f"  [{i.verb:<12}] {loc}{i.name}  {i.note}")
    if any(i.verb == "error" for i in plan):
        _pause()
        return
    if _confirm("\nApply?"):
        res = mng.apply(plan)
        print(f"Done: {res['done']}")
    _pause()


MENU = """
============================================================
  Herdr Agent Config Manager
============================================================
  1) Detect      — inventory across all agent dirs
  2) Organize    — symlink scattered skills into the store
  3) Add         — add a skill and link it into agents
  4) Fan out     — link a store skill into more agents
  5) Delete      — remove a skill's links from agents
  q) Quit
"""


def main() -> int:
    print(f"store: {acm.skills_store()}   home: {acm.home()}")
    while True:
        print(MENU)
        try:
            choice = input("choose> ").strip().lower()
        except EOFError:
            print()
            return 0
        if choice in ("q", "quit", "exit"):
            return 0
        elif choice == "1":
            show_detect()
        elif choice == "2":
            show_organize()
        elif choice == "3":
            do_add()
        elif choice == "4":
            do_fanout()
        elif choice == "5":
            do_delete()
        else:
            print("Unknown choice.")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print()
        sys.exit(0)
