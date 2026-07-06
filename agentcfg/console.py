#!/usr/bin/env python3
"""Interactive console for the herdr agent-config-manager plugin.

Runs inside a Herdr pane (a real PTY). Every mutating action shows a dry-run
plan first and asks for confirmation before applying. The skill browser uses
stdlib curses for arrow-key navigation and falls back to line mode if needed.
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
    stdscr.attron(curses.A_REVERSE)
    stdscr.addnstr(h - 1, 0, prompt.ljust(w), w - 1)
    stdscr.attroff(curses.A_REVERSE)
    stdscr.refresh()
    ch = stdscr.getch()
    if 0 <= ch < 256:
        return chr(ch).lower()
    return ""


def _prompt_text(stdscr: "curses._CursesWindow", prompt: str, initial: str = "") -> str:
    curses.echo()
    curses.curs_set(1)
    h, w = stdscr.getmaxyx()
    stdscr.attron(curses.A_REVERSE)
    stdscr.addnstr(h - 1, 0, (prompt + initial).ljust(w), w - 1)
    stdscr.attroff(curses.A_REVERSE)
    stdscr.move(h - 1, min(w - 1, len(prompt + initial)))
    stdscr.refresh()
    try:
        raw = stdscr.getstr(h - 1, len(prompt), max(1, w - len(prompt) - 1))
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

    title = " Skills  ↑/↓ move  Space select  e edit  d/x delete  / search  r refresh  q back "
    stdscr.attron(curses.A_REVERSE)
    stdscr.addnstr(0, 0, title.ljust(w), w - 1)
    stdscr.attroff(curses.A_REVERSE)
    status = f" filter: {query or 'all'}   selected: {len(selected)}   total: {len(visible)} "
    stdscr.addnstr(1, 0, _clip(status, w - 1), w - 1)

    for y in range(2, h - 1):
        stdscr.addch(y, left_w, curses.ACS_VLINE)

    list_h = max(0, h - 4)
    for row in range(list_h):
        idx = top + row
        if idx >= len(visible):
            break
        skill = visible[idx]
        mark = "●" if skill.name in selected else " "
        line = f" {mark} {skill.name}"
        if idx == cursor:
            stdscr.attron(curses.A_REVERSE)
            stdscr.addnstr(2 + row, 0, _clip(line, left_w - 1).ljust(left_w), left_w)
            stdscr.attroff(curses.A_REVERSE)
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

    footer = message or "Space selects for deletion. e edits harness links. d/x removes selected/current."
    stdscr.attron(curses.A_REVERSE)
    stdscr.addnstr(h - 1, 0, _clip(footer, w - 1).ljust(w), w - 1)
    stdscr.attroff(curses.A_REVERSE)
    stdscr.refresh()


def _show_delete_plan_curses(
    stdscr: "curses._CursesWindow", plan: list[mng.ManageItem]
) -> bool:
    stdscr.erase()
    h, w = stdscr.getmaxyx()
    stdscr.attron(curses.A_REVERSE)
    stdscr.addnstr(0, 0, " Delete plan ".ljust(w), w - 1)
    stdscr.attroff(curses.A_REVERSE)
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
    title = " Edit skill harnesses  ↑/↓ move  Space toggle  s save  Esc back "
    stdscr.attron(curses.A_REVERSE)
    stdscr.addnstr(0, 0, title.ljust(w), w - 1)
    stdscr.attroff(curses.A_REVERSE)
    stdscr.addnstr(1, 0, _clip(skill.name, w - 1), w - 1)
    for y in range(2, h - 1):
        stdscr.addch(y, left_w, curses.ACS_VLINE)

    for idx, harness in enumerate(harnesses[: max(0, h - 4)]):
        mark = "☑" if harness in checked else "☐"
        line = f" {mark} {harness}"
        y = 3 + idx
        if idx == cursor:
            stdscr.attron(curses.A_REVERSE)
            stdscr.addnstr(y, 0, _clip(line, left_w - 1).ljust(left_w), left_w)
            stdscr.attroff(curses.A_REVERSE)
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

    stdscr.attron(curses.A_REVERSE)
    stdscr.addnstr((h - 1), 0, _clip(message, w - 1).ljust(w), w - 1)
    stdscr.attroff(curses.A_REVERSE)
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


def _browse_delete_skills_curses(stdscr: "curses._CursesWindow") -> None:
    curses.curs_set(0)
    stdscr.keypad(True)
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
        list_h = max(1, h - 4)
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
        elif ch == ord("e") and visible:
            message = _edit_skill_curses(stdscr, visible[cursor])
            skills = _skill_index()
        elif ch == ord("a"):
            selected.update(s.name for s in visible)
            message = f"Selected {len(visible)} visible skill(s)."
        elif ch == ord("u"):
            selected.clear()
            message = "Selection cleared."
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
  6) Skills      — browse descriptions and delete interactively
  q) Quit
"""


def main(start_skills: bool = False) -> int:
    if start_skills:
        browse_delete_skills()
        return 0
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
        elif choice == "6":
            browse_delete_skills()
        else:
            print("Unknown choice.")


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print()
        sys.exit(0)
