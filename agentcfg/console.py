#!/usr/bin/env python3
"""Unified transparent-background TUI for Agent Config Manager.

Runs in a terminal or Herdr pane. Filesystem mutations show a plan and ask for
confirmation before applying. The workspace uses stdlib curses and falls back
to line mode when curses is unavailable.
"""

from __future__ import annotations

import curses
import os
import shutil
import sys
import unicodedata
from dataclasses import dataclass, field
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


def _short_path(path: str) -> str:
    home = str(Path.home())
    if path.startswith(home + os.sep):
        return "~" + path[len(home):]
    return path


def _read_skill_description(skill_dir: Path) -> str:
    manifest = skill_dir / "SKILL.md"
    try:
        text = manifest.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""
    if text.startswith("---"):
        end = text.find("\n---", 3)
        block = text[:end] if end != -1 else text[:2000]
    else:
        block = text[:2000]
    return acm._extract_description_from_block(block)


@dataclass
class SkillLocation:
    agent: str
    path: str
    description: str = ""
    is_symlink: bool = False
    link_target: str = ""
    builtin: bool = False


@dataclass
class SkillEntry:
    name: str
    description: str = ""
    store_path: str = ""
    locations: list[SkillLocation] = field(default_factory=list)


def _skill_index() -> list[SkillEntry]:
    by_name: dict[str, SkillEntry] = {}
    for report in acm.scan_all():
        for s in report.skills:
            entry = by_name.setdefault(s.name, SkillEntry(name=s.name))
            if not entry.description and s.description:
                entry.description = s.description
            entry.locations.append(
                SkillLocation(
                    agent=s.agent,
                    path=s.path,
                    description=s.description,
                    is_symlink=s.is_symlink,
                    link_target=s.link_target,
                    builtin=s.builtin,
                )
            )

    store = acm.skills_store()
    if store.is_dir():
        try:
            store_entries = sorted(store.iterdir())
        except OSError:
            store_entries = []
        for child in store_entries:
            if child.name.startswith(".") or not (child / "SKILL.md").is_file():
                continue
            entry = by_name.setdefault(child.name, SkillEntry(name=child.name))
            entry.store_path = str(child)
            if not entry.description:
                entry.description = _read_skill_description(child)
    return sorted(by_name.values(), key=lambda e: e.name.lower())


def _print_skill_list(skills: list[SkillEntry], selected: set[str], query: str) -> None:
    _hr("=")
    title = "Skills browser — preview descriptions, mark, delete"
    print(title + (f"  filter: {query!r}" if query else ""))
    _hr("=")
    if not skills:
        print("No skills found.")
        return
    for idx, skill in enumerate(skills, 1):
        mark = "*" if skill.name in selected else " "
        agents = ",".join(dict.fromkeys(loc.agent for loc in skill.locations)) or "store-only"
        desc = (skill.description or "(no description)").replace("\n", " ")
        if len(desc) > 88:
            desc = desc[:85] + "..."
        print(f"{idx:>3}) [{mark}] {skill.name:<28} {agents:<24} {desc}")
    print(
        "\nCommands: number=preview  d N=toggle  /text=filter  a=select filtered  "
        "u=clear  x=delete selected  r=refresh  q=back"
    )


def _show_skill_preview(skill: SkillEntry) -> None:
    _hr("=")
    print(skill.name)
    _hr("=")
    print(skill.description or "(no description)")
    print(f"\nPresent in agents: {_agents_label(skill)}")
    if skill.store_path:
        print(f"\nStore: {_short_path(skill.store_path)}")
    else:
        print("\nStore: (not in canonical store)")
    print("\nLocations:")
    if not skill.locations:
        print("  (store-only)")
    for loc in skill.locations:
        flags: list[str] = []
        if loc.builtin:
            flags.append("builtin")
        if loc.is_symlink:
            flags.append("symlink")
        flag_text = f" [{' / '.join(flags)}]" if flags else ""
        target = f" -> {_short_path(loc.link_target)}" if loc.link_target else ""
        print(f"  {loc.agent:<10} {_short_path(loc.path)}{target}{flag_text}")
    print(
        "\nDelete safety: agent real dirs and builtin copies are skipped; "
        "only store symlinks are unlinked unless you explicitly remove store copies."
    )


def _filtered_skills(skills: list[SkillEntry], query: str) -> list[SkillEntry]:
    if not query:
        return skills
    q = query.lower()
    return [
        s for s in skills
        if q in s.name.lower()
        or q in (s.description or "").lower()
        or any(q in loc.agent.lower() for loc in s.locations)
    ]


def _delete_selected(skills: list[SkillEntry], selected: set[str]) -> None:
    chosen = [s for s in skills if s.name in selected]
    if not chosen:
        print("Nothing selected.")
        return
    remove_store = _confirm(
        f"Also remove canonical store copies for {len(chosen)} selected skill(s)?"
    )
    all_plan: list[mng.ManageItem] = []
    for skill in chosen:
        agents = sorted({loc.agent for loc in skill.locations})
        all_plan.extend(mng.plan_delete(skill.name, agents, remove_store=remove_store))

    _hr("=")
    print("Delete plan")
    _hr("=")
    for item in all_plan:
        loc = f"{item.agent}/" if item.agent else ""
        print(f"  [{item.verb:<12}] {loc}{item.name}  {item.note}")
    actionable = [i for i in all_plan if i.verb in ("unlink", "store-remove")]
    if not actionable:
        print("\nNothing actionable.")
        return
    if not _confirm(f"Apply {len(actionable)} delete action(s)?"):
        print("Cancelled.")
        return
    res = mng.apply(all_plan)
    print(f"Done: {res['done']}")
    for e in res["errors"]:
        print(f"  error {e.get('agent', '')}/{e['name']}: {e['error']}")


def _browse_delete_skills_line() -> None:
    query = ""
    selected: set[str] = set()
    skills = _skill_index()
    while True:
        visible = _filtered_skills(skills, query)
        _print_skill_list(visible, selected, query)
        try:
            raw = input("skills> ").strip()
        except EOFError:
            return
        if raw in ("q", "quit", "back"):
            return
        if raw == "r":
            skills = _skill_index()
            continue
        if raw.startswith("/"):
            query = raw[1:].strip()
            continue
        if raw == "a":
            selected.update(s.name for s in visible)
            continue
        if raw == "u":
            selected.clear()
            continue
        if raw == "x":
            _delete_selected(skills, selected)
            selected.clear()
            skills = _skill_index()
            _pause()
            continue
        if raw.startswith("d "):
            raw = raw[2:].strip()
            if raw.isdigit() and 1 <= int(raw) <= len(visible):
                name = visible[int(raw) - 1].name
                if name in selected:
                    selected.remove(name)
                else:
                    selected.add(name)
            else:
                print("Use: d <number>")
            continue
        if raw.isdigit() and 1 <= int(raw) <= len(visible):
            skill = visible[int(raw) - 1]
            _show_skill_preview(skill)
            try:
                action = input(
                    "\n[p]review done, [d] toggle delete, "
                    "[x] delete now, [enter] back> "
                ).strip().lower()
            except EOFError:
                action = ""
            if action == "d":
                if skill.name in selected:
                    selected.remove(skill.name)
                else:
                    selected.add(skill.name)
            elif action == "x":
                selected.add(skill.name)
                _delete_selected(skills, {skill.name})
                selected.discard(skill.name)
                skills = _skill_index()
                _pause()
            continue
        print("Unknown command.")


def _char_width(ch: str) -> int:
    if unicodedata.combining(ch):
        return 0
    return 2 if unicodedata.east_asian_width(ch) in ("F", "W") else 1


def _display_width(text: str) -> int:
    return sum(_char_width(ch) for ch in text)


def _clip(text: str, width: int) -> str:
    """Clip by terminal display cells, not Python character count.

    CJK descriptions contain wide glyphs. If we clip by len(), curses can wrap
    the tail into the left pane even though addnstr() was given a right-pane
    width. Keeping display width under the pane width avoids that bleed.
    """
    if width <= 0:
        return ""
    if _display_width(text) <= width:
        return text
    ell = "…" if width >= 1 else ""
    budget = max(0, width - _display_width(ell))
    out = ""
    used = 0
    for ch in text:
        cw = _char_width(ch)
        if used + cw > budget:
            break
        out += ch
        used += cw
    return out + ell


def _agents_label(skill: SkillEntry) -> str:
    return ",".join(dict.fromkeys(loc.agent for loc in skill.locations)) or "store-only"


def _wrap_lines(text: str, width: int) -> list[str]:
    width = max(8, width)
    out: list[str] = []
    for para in (text or "").splitlines() or [""]:
        if not para.strip():
            out.append("")
            continue
        line = ""
        used = 0
        for ch in para:
            cw = _char_width(ch)
            if used and used + cw > width:
                out.append(line.rstrip())
                line = ""
                used = 0
                if ch.isspace():
                    continue
            line += ch
            used += cw
        if line:
            out.append(line.rstrip())
    return out


def _prompt_key(stdscr: "curses._CursesWindow", prompt: str) -> str:
    h, w = stdscr.getmaxyx()
    stdscr.move(h - 1, 0)
    stdscr.clrtoeol()
    stdscr.attron(curses.A_BOLD | curses.color_pair(2))
    stdscr.addnstr(h - 1, 1, prompt, w - 2)
    stdscr.attroff(curses.A_BOLD | curses.color_pair(2))
    stdscr.refresh()
    ch = stdscr.getch()
    if 0 <= ch < 256:
        return chr(ch).lower()
    return ""


def _prompt_text(stdscr: "curses._CursesWindow", prompt: str, initial: str = "") -> str:
    curses.echo()
    curses.curs_set(1)
    h, w = stdscr.getmaxyx()
    stdscr.move(h - 1, 0)
    stdscr.clrtoeol()
    stdscr.attron(curses.A_BOLD | curses.color_pair(2))
    stdscr.addnstr(h - 1, 1, prompt + initial, w - 2)
    stdscr.attroff(curses.A_BOLD | curses.color_pair(2))
    input_x = min(w - 1, 1 + len(prompt + initial))
    stdscr.move(h - 1, input_x)
    stdscr.refresh()
    try:
        raw = stdscr.getstr(h - 1, input_x, max(1, w - input_x - 1))
        return raw.decode(errors="replace").strip()
    finally:
        curses.noecho()
        curses.curs_set(0)


def _draw_skill_browser(
    stdscr: "curses._CursesWindow",
    visible: list[SkillEntry],
    cursor: int,
    top: int,
    selected: set[str],
    query: str,
    message: str = "",
) -> None:
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    left_w = max(34, min(58, w // 2))
    right_x = left_w + 1
    right_w = max(10, w - right_x)

    title = " AGENTCFG  /  SKILL WORKSPACE "
    stdscr.attron(curses.A_BOLD | curses.color_pair(1))
    stdscr.addnstr(0, 1, title, w - 2)
    stdscr.attroff(curses.A_BOLD | curses.color_pair(1))
    agent_count = max(0, len(_present_harnesses()) - 1)
    status = (
        f" {len(visible)} skills  ·  {agent_count} agents  ·  "
        f"filter {query or 'all'}  ·  selected {len(selected)}"
    )
    stdscr.attron(curses.A_DIM)
    stdscr.addnstr(1, 1, _clip(status, w - 2), w - 2)
    stdscr.attroff(curses.A_DIM)

    for y in range(2, h - 2):
        stdscr.addch(y, left_w, curses.ACS_VLINE)

    list_h = max(0, h - 5)
    for row in range(list_h):
        idx = top + row
        if idx >= len(visible):
            break
        skill = visible[idx]
        mark = "●" if skill.name in selected else " "
        line = f" {mark} {skill.name}"
        if idx == cursor:
            stdscr.attron(curses.A_BOLD | curses.color_pair(1))
            stdscr.addnstr(2 + row, 0, _clip(" ›" + line[1:], left_w - 1), left_w - 1)
            stdscr.attroff(curses.A_BOLD | curses.color_pair(1))
        else:
            stdscr.addnstr(2 + row, 0, _clip(line, left_w - 1), left_w - 1)

    if visible:
        skill = visible[cursor]
        y = 2
        stdscr.attron(curses.A_BOLD)
        stdscr.addnstr(y, right_x, _clip(skill.name, right_w - 1), right_w - 1)
        stdscr.attroff(curses.A_BOLD)
        y += 1
        agent_line = f"Present in agents: {_agents_label(skill)}"
        stdscr.addnstr(y, right_x, _clip(agent_line, right_w - 1), right_w - 1)
        y += 2
        for line in _wrap_lines(skill.description or "(no description)", right_w - 2):
            if y >= h - 8:
                break
            stdscr.addnstr(y, right_x, line, right_w - 1)
            y += 1
        y = max(y + 1, h - 7)
        if y < h - 1:
            store = _short_path(skill.store_path) if skill.store_path else "(not in store)"
            stdscr.addnstr(y, right_x, _clip(f"Store: {store}", right_w - 1), right_w - 1)
            y += 1
        if y < h - 1:
            stdscr.addnstr(y, right_x, "Locations:", right_w - 1)
            y += 1
        for loc in skill.locations[: max(0, h - y - 1)]:
            flags = []
            if loc.builtin:
                flags.append("builtin")
            if loc.is_symlink:
                flags.append("symlink")
            flag_text = f" [{' / '.join(flags)}]" if flags else ""
            target = f" -> {_short_path(loc.link_target)}" if loc.link_target else ""
            line = f"{loc.agent}: {_short_path(loc.path)}{target}{flag_text}"
            stdscr.addnstr(y, right_x, _clip(line, right_w - 1), right_w - 1)
            y += 1
    else:
        stdscr.addnstr(3, right_x, "No skills match the current filter.", right_w - 1)

    keys = "↑↓ move  space select  / search  i add  a archive  A restore  f fanout  u update  e links  d delete  q quit"
    stdscr.attron(curses.A_DIM)
    stdscr.addnstr(h - 2, 1, _clip(keys, w - 2), w - 2)
    stdscr.attroff(curses.A_DIM)
    if message:
        stdscr.attron(curses.color_pair(3))
        stdscr.addnstr(h - 1, 1, _clip(message, w - 2), w - 2)
        stdscr.attroff(curses.color_pair(3))
    else:
        stdscr.addnstr(h - 1, 1, "? help  ·  r refresh  ·  * select all  ·  c clear", w - 2)
    stdscr.refresh()


def _show_delete_plan_curses(
    stdscr: "curses._CursesWindow", plan: list[mng.ManageItem]
) -> bool:
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    stdscr.attron(curses.A_BOLD | curses.color_pair(4))
    stdscr.addnstr(0, 1, "DELETE PLAN", w - 2)
    stdscr.attroff(curses.A_BOLD | curses.color_pair(4))
    actionable = [i for i in plan if i.verb in ("unlink", "store-remove")]
    y = 2
    for item in plan[: max(0, h - 5)]:
        loc = f"{item.agent}/" if item.agent else ""
        line = f"[{item.verb:<12}] {loc}{item.name}  {item.note}"
        stdscr.addnstr(y, 1, _clip(line, w - 3), w - 3)
        y += 1
    if len(plan) > h - 5:
        stdscr.addnstr(y, 1, f"... and {len(plan) - (h - 5)} more", w - 3)
    if not actionable:
        _prompt_key(stdscr, "Nothing actionable. Press any key to return.")
        return False
    return _prompt_key(stdscr, f"Apply {len(actionable)} delete action(s)? [y/N] ") == "y"


def _agent_skill_path(agent: str, name: str) -> Path:
    return acm.home() / agent / "skills" / name


def _present_harnesses() -> list[str]:
    agents = [a for a in acm.KNOWN_AGENT_DIRS if (acm.home() / a).is_dir()]
    return [".agent", *agents]


def _remove_skill_path(path: Path) -> None:
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def _replace_with_symlink(path: Path, target: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        if path.is_symlink() and path.resolve() == target.resolve():
            return
        _remove_skill_path(path)
    os.symlink(target, path)


def _copy_skill(src: Path, dst: Path) -> None:
    real_src = src.resolve() if src.exists() else src
    if not (real_src / "SKILL.md").is_file():
        raise OSError(f"{real_src} has no SKILL.md")
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(real_src, dst)


def _fresh_skill_entry(name: str) -> SkillEntry:
    for skill in _skill_index():
        if skill.name == name:
            return skill
    return SkillEntry(name=name)


def _save_skill_harness_selection(name: str, desired: set[str]) -> str:
    skill = _fresh_skill_entry(name)
    store = acm.skills_store() / name
    desired_agents = {h for h in desired if h != ".agent"}
    all_agents = [h for h in _present_harnesses() if h != ".agent"]

    sources: list[Path] = []
    if store.exists():
        sources.append(store)
    for loc in skill.locations:
        p = Path(loc.path)
        if p.exists() or p.is_symlink():
            sources.append(p.resolve() if p.is_symlink() else p)
    if not sources and desired:
        return "No existing copy found to link from."

    if ".agent" in desired:
        if not store.exists():
            _copy_skill(sources[0], store)
        for agent in all_agents:
            path = _agent_skill_path(agent, name)
            if agent in desired_agents:
                _replace_with_symlink(path, store)
            elif path.exists() or path.is_symlink():
                _remove_skill_path(path)
        return f"Saved: installed {name} to .agent and linked selected harnesses."

    # No canonical .agent copy desired: keep one selected harness as the real
    # owner, then symlink newly selected harnesses to that existing copy.
    if not desired_agents:
        for agent in all_agents:
            path = _agent_skill_path(agent, name)
            if path.exists() or path.is_symlink():
                _remove_skill_path(path)
        if store.exists():
            _remove_skill_path(store)
        return f"Saved: removed {name} from all harnesses."

    anchor: Path | None = None
    for agent in all_agents:
        path = _agent_skill_path(agent, name)
        if agent in desired_agents and path.exists() and not path.is_symlink():
            anchor = path
            break
    if anchor is None:
        first = sorted(desired_agents)[0]
        anchor = _agent_skill_path(first, name)
        if anchor.exists() or anchor.is_symlink():
            _remove_skill_path(anchor)
        _copy_skill(sources[0], anchor)

    for agent in all_agents:
        path = _agent_skill_path(agent, name)
        if agent in desired_agents:
            if path == anchor:
                continue
            _replace_with_symlink(path, anchor)
        elif path.exists() or path.is_symlink():
            _remove_skill_path(path)
    if store.exists():
        _remove_skill_path(store)
    return f"Saved: linked selected harnesses to {anchor.parent.parent.name}/{name}."


def _draw_skill_edit(
    stdscr: "curses._CursesWindow",
    skill: SkillEntry,
    harnesses: list[str],
    checked: set[str],
    cursor: int,
    message: str = "",
) -> None:
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    left_w = max(30, min(46, w // 3))
    right_x = left_w + 1
    right_w = max(10, w - right_x)
    title = "EDIT SKILL LINKS  /  ↑↓ move · space toggle · s save · esc back"
    stdscr.attron(curses.A_BOLD | curses.color_pair(1))
    stdscr.addnstr(0, 1, _clip(title, w - 2), w - 2)
    stdscr.attroff(curses.A_BOLD | curses.color_pair(1))
    stdscr.addnstr(1, 0, _clip(skill.name, w - 1), w - 1)
    for y in range(2, h - 1):
        stdscr.addch(y, left_w, curses.ACS_VLINE)

    for idx, harness in enumerate(harnesses[: max(0, h - 4)]):
        mark = "☑" if harness in checked else "☐"
        line = f" {mark} {harness}"
        y = 3 + idx
        if idx == cursor:
            stdscr.attron(curses.A_BOLD | curses.color_pair(1))
            stdscr.addnstr(y, 0, _clip(" ›" + line[1:], left_w - 1), left_w - 1)
            stdscr.attroff(curses.A_BOLD | curses.color_pair(1))
        else:
            stdscr.addnstr(y, 0, _clip(line, left_w - 1), left_w - 1)

    y = 3
    stdscr.attron(curses.A_BOLD)
    stdscr.addnstr(y, right_x, "Description", right_w - 1)
    stdscr.attroff(curses.A_BOLD)
    y += 1
    for line in _wrap_lines(skill.description or "(no description)", right_w - 2):
        if y >= h - 9:
            break
        stdscr.addnstr(y, right_x, line, right_w - 1)
        y += 1
    y = max(y + 1, h - 8)
    stdscr.addnstr(y, right_x, _clip(f"Currently in: {_agents_label(skill)}", right_w - 1), right_w - 1)
    y += 1
    stdscr.addnstr(y, right_x, "Save rules:", right_w - 1)
    y += 1
    rules = [
        "If .agent is checked, install/copy to ~/.agents/skills and make checked harnesses symlinks.",
        "If .agent is unchecked, checked harnesses link to an existing selected harness copy.",
        "Unchecked harness entries are removed for this skill on save.",
    ]
    for rule in rules:
        for line in _wrap_lines(rule, right_w - 2):
            if y >= h - 1:
                break
            stdscr.addnstr(y, right_x, line, right_w - 1)
            y += 1

    stdscr.attron(curses.color_pair(3))
    stdscr.addnstr(h - 1, 1, _clip(message, w - 2), w - 2)
    stdscr.attroff(curses.color_pair(3))
    stdscr.refresh()


def _edit_skill_curses(stdscr: "curses._CursesWindow", skill: SkillEntry) -> str:
    harnesses = _present_harnesses()
    checked = {loc.agent for loc in skill.locations}
    if skill.store_path:
        checked.add(".agent")
    cursor = 0
    message = "Toggle harnesses, then press s to save."
    while True:
        _draw_skill_edit(stdscr, skill, harnesses, checked, cursor, message)
        message = ""
        ch = stdscr.getch()
        if ch in (27, ord("q")):
            return "Edit cancelled."
        if ch in (curses.KEY_DOWN, ord("j")):
            cursor = min(len(harnesses) - 1, cursor + 1)
        elif ch in (curses.KEY_UP, ord("k")):
            cursor = max(0, cursor - 1)
        elif ch == ord(" "):
            hname = harnesses[cursor]
            if hname in checked:
                checked.remove(hname)
            else:
                checked.add(hname)
        elif ch == ord("s"):
            if _prompt_key(stdscr, "Save this skill harness selection? [y/N] ") != "y":
                message = "Save cancelled."
                continue
            try:
                return _save_skill_harness_selection(skill.name, checked)
            except OSError as exc:
                return f"Save failed: {exc}"


def _delete_selected_curses(
    stdscr: "curses._CursesWindow", skills: list[SkillEntry], names: set[str]
) -> str:
    chosen = [s for s in skills if s.name in names]
    if not chosen:
        return "Nothing selected."
    remove_store = _prompt_key(
        stdscr,
        f"Also remove canonical store copies for {len(chosen)} skill(s)? [y/N] ",
    ) == "y"
    plan: list[mng.ManageItem] = []
    for skill in chosen:
        agents = sorted({loc.agent for loc in skill.locations})
        plan.extend(mng.plan_delete(skill.name, agents, remove_store=remove_store))
    if not _show_delete_plan_curses(stdscr, plan):
        return "Cancelled."
    res = mng.apply(plan)
    if res["errors"]:
        return f"Done with {len(res['errors'])} error(s): {res['errors'][0]['error']}"
    return f"Done: {res['done']}"


def _show_manage_plan_curses(
    stdscr: "curses._CursesWindow",
    title: str,
    plan: list[mng.ManageItem],
    actionable_verbs: tuple[str, ...],
) -> bool:
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    stdscr.attron(curses.A_BOLD | curses.color_pair(1))
    stdscr.addnstr(0, 1, title.upper(), w - 2)
    stdscr.attroff(curses.A_BOLD | curses.color_pair(1))
    actionable = [item for item in plan if item.verb in actionable_verbs]
    for y, item in enumerate(plan[: max(0, h - 4)], 2):
        loc = f"{item.agent}/" if item.agent else ""
        line = f"{item.verb:<12} {loc}{item.name}  {item.note}"
        stdscr.addnstr(y, 2, _clip(line, w - 4), w - 4)
    if len(plan) > h - 4:
        stdscr.addnstr(h - 2, 2, f"… {len(plan) - (h - 4)} more", w - 4)
    if not actionable:
        _prompt_key(stdscr, "Nothing to apply. Press any key.")
        return False
    return _prompt_key(stdscr, f"Apply {len(actionable)} action(s)? [y/N] ") == "y"


def _organize_curses(stdscr: "curses._CursesWindow") -> str:
    plan = org.build_plan()
    if not _show_manage_plan_curses(
        stdscr, "Organize skills", plan, ("move-link", "link")
    ):
        return "Organize cancelled."
    result = org.apply_plan(plan)
    if result["errors"]:
        return f"Organize finished with {len(result['errors'])} error(s)."
    applied = result["applied"]
    return f"Organized: {applied['move-link']} moved, {applied['link']} linked."


def _add_curses(stdscr: "curses._CursesWindow") -> str:
    raw = _prompt_text(stdscr, "Skill directory: ")
    if not raw:
        return "Add cancelled."
    source = Path(raw).expanduser().resolve()
    agents = [a for a in acm.KNOWN_AGENT_DIRS if (acm.home() / a).is_dir()]
    plan = mng.plan_add(source, agents)
    if any(item.verb == "error" for item in plan):
        return plan[0].note
    if not _show_manage_plan_curses(
        stdscr, f"Add {source.name}", plan, ("store-copy", "link")
    ):
        return "Add cancelled."
    result = mng.apply(plan, source=source)
    return _manage_result_message("Added", result)


def _archive_curses(
    stdscr: "curses._CursesWindow", names: set[str]
) -> str:
    if not names:
        return "Select a skill to archive."
    agents = [a for a in acm.KNOWN_AGENT_DIRS if (acm.home() / a).is_dir()]
    plan: list[mng.ManageItem] = []
    for name in sorted(names):
        plan.extend(mng.plan_archive(name, agents))
    if any(item.verb == "error" for item in plan):
        return next(item.note for item in plan if item.verb == "error")
    if not _show_manage_plan_curses(stdscr, "Archive", plan, ("unlink", "archive-move")):
        return "Archive cancelled."
    return _manage_result_message("Archived", mng.apply(plan))


def _unarchive_curses(stdscr: "curses._CursesWindow") -> str:
    archived = mng.list_archived()
    if not archived:
        return "No archived skills."
    names = ", ".join(path.name for path in archived)
    name = _prompt_text(stdscr, f"Restore ({names}): ")
    if not name:
        return "Restore cancelled."
    agents = [a for a in acm.KNOWN_AGENT_DIRS if (acm.home() / a).is_dir()]
    plan = mng.plan_unarchive(name, agents)
    if any(item.verb == "error" for item in plan):
        return next(item.note for item in plan if item.verb == "error")
    if not _show_manage_plan_curses(stdscr, f"Restore {name}", plan, ("unarchive-move", "link")):
        return "Restore cancelled."
    return _manage_result_message("Restored", mng.apply(plan))


def _fanout_curses(
    stdscr: "curses._CursesWindow", names: set[str]
) -> str:
    if not names:
        return "Select a skill to fan out."
    agents = [a for a in acm.KNOWN_AGENT_DIRS if (acm.home() / a).is_dir()]
    plan: list[mng.ManageItem] = []
    for name in sorted(names):
        plan.extend(mng.plan_fanout(name, agents))
    if not _show_manage_plan_curses(stdscr, "Fan out", plan, ("link",)):
        return "Fan out cancelled."
    return _manage_result_message("Fan out complete", mng.apply(plan))


def _manage_result_message(label: str, result: dict) -> str:
    if result["errors"]:
        return f"{label} with {len(result['errors'])} error(s)."
    return f"{label}: {result['done']}"


def _update_curses(stdscr: "curses._CursesWindow", names: set[str]) -> str:
    label = ", ".join(sorted(names)) if names else "all global skills"
    if _prompt_key(stdscr, f"Update {label}? [y/N] ") != "y":
        return "Update cancelled."
    curses.def_prog_mode()
    curses.endwin()
    try:
        code = mng.run_update(sorted(names), global_only=True, yes=True)
        input("\nPress enter to return to agentcfg…")
    except FileNotFoundError as exc:
        return str(exc)
    finally:
        curses.reset_prog_mode()
        stdscr.refresh()
    return "Skills updated." if code == 0 else f"Update exited with status {code}."


def _show_help_curses(stdscr: "curses._CursesWindow") -> None:
    lines = [
        ("NAVIGATE", "↑/↓ or j/k move · / search · r refresh · q quit"),
        ("SELECT", "space toggle · * select all visible · c clear"),
        ("MANAGE", "i add directory · o organize store · f fan out"),
        ("ARCHIVE", "a archive selected/current · A find and restore archived skill"),
        ("CHANGE", "u update selected/current · e edit harness links · d delete"),
        ("SAFETY", "Plans are shown before filesystem changes are applied."),
    ]
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    stdscr.attron(curses.A_BOLD | curses.color_pair(1))
    stdscr.addnstr(0, 1, "AGENTCFG  /  KEYS", w - 2)
    stdscr.attroff(curses.A_BOLD | curses.color_pair(1))
    for idx, (label, detail) in enumerate(lines, 2):
        if idx >= h - 1:
            break
        stdscr.attron(curses.A_BOLD)
        stdscr.addnstr(idx, 2, label.ljust(10), 10)
        stdscr.attroff(curses.A_BOLD)
        stdscr.addnstr(idx, 14, _clip(detail, w - 16), w - 16)
    _prompt_key(stdscr, "Press any key to return.")


def _browse_delete_skills_curses(stdscr: "curses._CursesWindow") -> None:
    curses.curs_set(0)
    stdscr.keypad(True)
    if curses.has_colors():
        curses.start_color()
        curses.use_default_colors()
        curses.init_pair(1, curses.COLOR_CYAN, -1)
        curses.init_pair(2, curses.COLOR_YELLOW, -1)
        curses.init_pair(3, curses.COLOR_GREEN, -1)
        curses.init_pair(4, curses.COLOR_RED, -1)
    skills = _skill_index()
    query = ""
    selected: set[str] = set()
    cursor = 0
    top = 0
    message = ""

    while True:
        visible = _filtered_skills(skills, query)
        if visible:
            cursor = max(0, min(cursor, len(visible) - 1))
        else:
            cursor = 0
        h, _ = stdscr.getmaxyx()
        list_h = max(1, h - 5)
        if cursor < top:
            top = cursor
        elif cursor >= top + list_h:
            top = cursor - list_h + 1
        top = max(0, min(top, max(0, len(visible) - list_h)))

        _draw_skill_browser(stdscr, visible, cursor, top, selected, query, message)
        message = ""
        ch = stdscr.getch()
        if ch in (ord("q"), 27):
            return
        if ch in (curses.KEY_DOWN, ord("j")) and visible:
            cursor = min(len(visible) - 1, cursor + 1)
        elif ch in (curses.KEY_UP, ord("k")) and visible:
            cursor = max(0, cursor - 1)
        elif ch in (curses.KEY_NPAGE,):
            cursor = min(len(visible) - 1, cursor + list_h)
        elif ch in (curses.KEY_PPAGE,):
            cursor = max(0, cursor - list_h)
        elif ch in (ord(" "),) and visible:
            name = visible[cursor].name
            if name in selected:
                selected.remove(name)
            else:
                selected.add(name)
        elif ch == ord("/"):
            query = _prompt_text(stdscr, "Filter: ")
            cursor = 0
            top = 0
        elif ch == ord("r"):
            skills = _skill_index()
            message = "Refreshed."
        elif ch == ord("?"):
            _show_help_curses(stdscr)
        elif ch == ord("i"):
            message = _add_curses(stdscr)
            skills = _skill_index()
        elif ch == ord("o"):
            message = _organize_curses(stdscr)
            skills = _skill_index()
        elif ch == ord("a"):
            targets = set(selected)
            if not targets and visible:
                targets.add(visible[cursor].name)
            message = _archive_curses(stdscr, targets)
            selected.difference_update(targets)
            skills = _skill_index()
        elif ch == ord("A"):
            message = _unarchive_curses(stdscr)
            skills = _skill_index()
        elif ch == ord("e") and visible:
            message = _edit_skill_curses(stdscr, visible[cursor])
            skills = _skill_index()
        elif ch == ord("*"):
            selected.update(s.name for s in visible)
            message = f"Selected {len(visible)} visible skill(s)."
        elif ch == ord("c"):
            selected.clear()
            message = "Selection cleared."
        elif ch == ord("f"):
            targets = set(selected)
            if not targets and visible:
                targets.add(visible[cursor].name)
            message = _fanout_curses(stdscr, targets)
            skills = _skill_index()
        elif ch == ord("u"):
            targets = set(selected)
            if not targets and visible:
                targets.add(visible[cursor].name)
            message = _update_curses(stdscr, targets)
            skills = _skill_index()
        elif ch in (ord("d"), ord("x")):
            targets = set(selected)
            if not targets and visible:
                targets.add(visible[cursor].name)
            message = _delete_selected_curses(stdscr, skills, targets)
            selected.difference_update(targets)
            skills = _skill_index()


def browse_delete_skills() -> None:
    try:
        curses.wrapper(_browse_delete_skills_curses)
    except curses.error as exc:
        print(f"Curses UI unavailable ({exc}); falling back to line mode.")
        _browse_delete_skills_line()


def main() -> int:
    browse_delete_skills()
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print()
        sys.exit(0)
