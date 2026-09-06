#!/usr/bin/env python3
"""CLI entrypoint for Agent Config Manager.

The same CLI powers both installation modes:
1. standalone command line usage (`agentcfg ...` / `python -m agentcfg ...`)
2. the thin Herdr plugin wrapper (`herdr plugin action invoke ...`)
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import inventory as acm
from . import manage as mng
from . import organize as org


def _fmt_count(n: int) -> str:
    return f"{n}" if n else "-"


def cmd_detect(args: argparse.Namespace) -> int:
    reports = acm.scan_all()
    if args.json:
        json.dump(acm.report_to_dict(reports), sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0

    print(f"Agent config scan  (home: {acm.home()})\n")
    header = f"{'agent':<12} {'skills':>7} {'mcp':>5} {'plugins':>8} {'hooks':>6}"
    print(header)
    print("-" * len(header))
    totals = {"skills": 0, "mcp": 0, "plugins": 0, "hooks": 0}
    for r in reports:
        if not r.present:
            print(f"{r.agent:<12} {'(absent)':>7}")
            continue
        print(
            f"{r.agent:<12} "
            f"{_fmt_count(len(r.skills)):>7} "
            f"{_fmt_count(len(r.mcp)):>5} "
            f"{_fmt_count(len(r.plugins)):>8} "
            f"{_fmt_count(len(r.hooks)):>6}"
        )
        totals["skills"] += len(r.skills)
        totals["mcp"] += len(r.mcp)
        totals["plugins"] += len(r.plugins)
        totals["hooks"] += len(r.hooks)
    print("-" * len(header))
    print(
        f"{'TOTAL':<12} "
        f"{totals['skills']:>7} "
        f"{totals['mcp']:>5} "
        f"{totals['plugins']:>8} "
        f"{totals['hooks']:>6}"
    )

    if args.skills:
        print("\nSkills by agent:")
        for r in reports:
            if not r.skills:
                continue
            print(f"\n  {r.agent}:")
            for s in r.skills:
                flag = "  ↳ symlink" if s.is_symlink else ""
                print(f"    - {s.name}{flag}")
    return 0


_VERB_LABEL = {
    "move-link": "move + link",
    "link": "link",
    "already-linked": "already linked",
    "conflict": "conflict (skip)",
    "skip-builtin": "builtin (skip)",
}


def cmd_organize(args: argparse.Namespace) -> int:
    plan = org.build_plan(conflict=args.on_conflict)

    if args.json:
        result: dict = {"plan": org.plan_to_dict(plan)}
        if args.apply:
            result["result"] = org.apply_plan(plan)
        json.dump(result, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0

    mode = "APPLY" if args.apply else "DRY-RUN"
    print(f"Organize skills  [{mode}]  store: {acm.skills_store()}\n")

    counts = org.plan_to_dict(plan)["counts"]
    order = ["move-link", "link", "already-linked", "conflict", "skip-builtin"]
    for verb in order:
        if counts.get(verb):
            print(f"  {_VERB_LABEL[verb]:<18} {counts[verb]}")
    print()

    # Show the actionable items (moves/links) and conflicts explicitly.
    actionable = [i for i in plan if i.verb in ("move-link", "link")]
    conflicts = [i for i in plan if i.verb == "conflict"]

    if actionable:
        print("Will link into store:" if args.apply else "Would link into store:")
        for i in actionable:
            print(f"  [{i.verb:<9}] {i.agent}/{i.name}  ->  {i.dest}")
    if conflicts:
        print("\nConflicts (skipped, not overwritten):")
        for i in conflicts:
            print(f"  [{i.agent}] {i.name}: {i.note}")

    if args.apply:
        res = org.apply_plan(plan)
        print(
            f"\nApplied: {res['applied']['move-link']} moved+linked, "
            f"{res['applied']['link']} linked."
        )
        if res["errors"]:
            print(f"Errors ({len(res['errors'])}):")
            for e in res["errors"]:
                print(f"  {e['agent']}/{e['name']}: {e['error']}")
            return 1
    else:
        print("\nDry-run only. Re-run with --apply to make changes.")
    return 0


def _resolve_agents(arg: str | None) -> list[str]:
    if not arg or arg == "all":
        return [a for a in acm.KNOWN_AGENT_DIRS if (acm.home() / a).is_dir()]
    return [a if a.startswith(".") else f".{a}" for a in arg.split(",")]


def _print_manage_plan(plan: list, title: str, apply_mode: bool) -> None:
    mode = "APPLY" if apply_mode else "DRY-RUN"
    print(f"{title}  [{mode}]  store: {acm.skills_store()}\n")
    for i in plan:
        loc = f"{i.agent}/" if i.agent else ""
        print(f"  [{i.verb:<12}] {loc}{i.name}  {i.note}")


def cmd_add(args: argparse.Namespace) -> int:
    source = Path(args.source).expanduser().resolve()
    agents = _resolve_agents(args.agents)
    plan = mng.plan_add(source, agents, name=args.name)
    if args.json:
        out = {"plan": mng.plan_to_dict(plan)}
        if args.apply:
            out["result"] = mng.apply(plan, source=source)
        json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0
    _print_manage_plan(plan, f"Add skill from {source}", args.apply)
    if args.apply:
        res = mng.apply(plan, source=source)
        print(f"\nDone: {res['done']}")
        if res["errors"]:
            for e in res["errors"]:
                print(f"  error {e['name']}: {e['error']}")
            return 1
    else:
        print("\nDry-run only. Re-run with --apply to make changes.")
    return 0


def cmd_fanout(args: argparse.Namespace) -> int:
    agents = _resolve_agents(args.agents)
    plan = mng.plan_fanout(args.name, agents)
    if args.json:
        out = {"plan": mng.plan_to_dict(plan)}
        if args.apply:
            out["result"] = mng.apply(plan)
        json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0
    _print_manage_plan(plan, f"Fan out '{args.name}'", args.apply)
    if args.apply:
        res = mng.apply(plan)
        print(f"\nDone: {res['done']}")
        if res["errors"]:
            return 1
    else:
        print("\nDry-run only. Re-run with --apply to make changes.")
    return 0


def cmd_update(args: argparse.Namespace) -> int:
    try:
        return mng.run_update(
            args.skills,
            global_only=args.global_only,
            project_only=args.project_only,
            yes=args.yes,
        )
    except FileNotFoundError as exc:
        print(f"agentcfg: {exc}", file=sys.stderr)
        return 1


def cmd_delete(args: argparse.Namespace) -> int:
    agents = _resolve_agents(args.agents)
    plan = mng.plan_delete(args.name, agents, remove_store=args.remove_store)
    if args.json:
        out = {"plan": mng.plan_to_dict(plan)}
        if args.apply:
            out["result"] = mng.apply(plan)
        json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0
    _print_manage_plan(plan, f"Delete '{args.name}'", args.apply)
    if args.apply:
        res = mng.apply(plan)
        print(f"\nDone: {res['done']}")
        if res["errors"]:
            return 1
    else:
        print("\nDry-run only. Re-run with --apply to make changes.")
    return 0


def cmd_archive(args: argparse.Namespace) -> int:
    if args.list:
        archived = mng.list_archived()
        if args.json:
            json.dump({"skills": [path.name for path in archived]}, sys.stdout, indent=2)
            sys.stdout.write("\n")
        else:
            if not archived:
                print("No archived skills.")
            for path in archived:
                print(path.name)
        return 0
    if not args.name:
        print("agentcfg archive: NAME is required unless --list is used", file=sys.stderr)
        return 2

    agents = _resolve_agents(args.agents)
    plan = mng.plan_archive(args.name, agents)
    if any(item.verb == "error" for item in plan):
        if args.json:
            json.dump({"plan": mng.plan_to_dict(plan)}, sys.stdout, indent=2, ensure_ascii=False)
            sys.stdout.write("\n")
        else:
            _print_manage_plan(plan, f"Archive '{args.name}'", args.apply)
        return 1
    if args.json:
        out = {"plan": mng.plan_to_dict(plan)}
        if args.apply:
            out["result"] = mng.apply(plan)
        json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0
    _print_manage_plan(plan, f"Archive '{args.name}'", args.apply)
    if args.apply:
        res = mng.apply(plan)
        print(f"\nDone: {res['done']}")
        return 1 if res["errors"] else 0
    print("\nDry-run only. Re-run with --apply to make changes.")
    return 0


def cmd_unarchive(args: argparse.Namespace) -> int:
    agents = _resolve_agents(args.agents)
    plan = mng.plan_unarchive(args.name, agents)
    if any(item.verb == "error" for item in plan):
        if args.json:
            json.dump({"plan": mng.plan_to_dict(plan)}, sys.stdout, indent=2, ensure_ascii=False)
            sys.stdout.write("\n")
        else:
            _print_manage_plan(plan, f"Unarchive '{args.name}'", args.apply)
        return 1
    if args.json:
        out = {"plan": mng.plan_to_dict(plan)}
        if args.apply:
            out["result"] = mng.apply(plan)
        json.dump(out, sys.stdout, indent=2, ensure_ascii=False)
        sys.stdout.write("\n")
        return 0
    _print_manage_plan(plan, f"Unarchive '{args.name}'", args.apply)
    if args.apply:
        res = mng.apply(plan)
        print(f"\nDone: {res['done']}")
        return 1 if res["errors"] else 0
    print("\nDry-run only. Re-run with --apply to make changes.")
    return 0


def cmd_tui() -> int:
    from .console import main as tui_main

    return tui_main()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="agentcfg",
        description=__doc__,
        epilog="Run agentcfg without a subcommand to open the interactive workspace.",
    )
    sub = parser.add_subparsers(dest="cmd")

    p_detect = sub.add_parser("detect", help="Scan agent config dirs")
    p_detect.add_argument("--json", action="store_true", help="Emit JSON report")
    p_detect.add_argument(
        "--skills", action="store_true", help="Also list every skill by agent"
    )
    p_detect.set_defaults(func=cmd_detect)

    p_org = sub.add_parser(
        "organize", help="Symlink scattered skills into the canonical store"
    )
    p_org.add_argument(
        "--apply", action="store_true",
        help="Make changes (default is a dry-run)",
    )
    p_org.add_argument("--dry-run", action="store_true", help="Preview only (default)")
    p_org.add_argument(
        "--on-conflict", choices=["skip", "keep-store", "rename"], default="skip",
        help="How to handle same-name skills that differ from the store copy",
    )
    p_org.add_argument("--json", action="store_true", help="Emit JSON plan/result")
    p_org.set_defaults(func=cmd_organize)

    p_add = sub.add_parser("add", help="Add a skill to the store and link agents")
    p_add.add_argument("source", help="Path to a skill directory (contains SKILL.md)")
    p_add.add_argument("--name", help="Store name (default: source dir name)")
    p_add.add_argument(
        "--agents", help="Comma-separated agents or 'all' (default: all present)"
    )
    p_add.add_argument("--apply", action="store_true", help="Make changes")
    p_add.add_argument("--json", action="store_true", help="Emit JSON")
    p_add.set_defaults(func=cmd_add)

    p_fan = sub.add_parser("fanout", help="Link an existing store skill to agents")
    p_fan.add_argument("name", help="Skill name already in the store")
    p_fan.add_argument("--agents", help="Comma-separated agents or 'all'")
    p_fan.add_argument("--apply", action="store_true", help="Make changes")
    p_fan.add_argument("--json", action="store_true", help="Emit JSON")
    p_fan.set_defaults(func=cmd_fanout)

    p_update = sub.add_parser(
        "update", aliases=["upgrade"], help="Update installed skills via npx skills"
    )
    p_update.add_argument("skills", nargs="*", help="Skill names (default: all)")
    scope = p_update.add_mutually_exclusive_group()
    scope.add_argument(
        "-g", "--global", dest="global_only", action="store_true",
        help="Update global skills only",
    )
    scope.add_argument(
        "-p", "--project", dest="project_only", action="store_true",
        help="Update project skills only",
    )
    p_update.add_argument(
        "-y", "--yes", action="store_true",
        help="Skip the upstream scope prompt",
    )
    p_update.set_defaults(func=cmd_update)

    p_del = sub.add_parser("delete", help="Delete a skill's managed links and store copy")
    p_del.add_argument("name", help="Skill name")
    p_del.add_argument("--agents", help="Comma-separated agents or 'all'")
    p_del.add_argument(
        "--keep-store", dest="remove_store", action="store_false", default=True,
        help="Keep the canonical store copy (default: delete it)",
    )
    p_del.add_argument("--apply", action="store_true", help="Make changes")
    p_del.add_argument("--json", action="store_true", help="Emit JSON")
    p_del.set_defaults(func=cmd_delete)

    p_archive = sub.add_parser("archive", help="Archive a store skill and unlink agents")
    p_archive.add_argument("name", nargs="?", help="Skill name")
    p_archive.add_argument("--list", action="store_true", help="List archived skills")
    p_archive.add_argument("--agents", help="Comma-separated agents or 'all'")
    p_archive.add_argument("--apply", action="store_true", help="Make changes")
    p_archive.add_argument("--json", action="store_true", help="Emit JSON")
    p_archive.set_defaults(func=cmd_archive)

    p_unarchive = sub.add_parser("unarchive", help="Restore an archived skill and link agents")
    p_unarchive.add_argument("name", help="Archived skill name")
    p_unarchive.add_argument("--agents", help="Comma-separated agents or 'all'")
    p_unarchive.add_argument("--apply", action="store_true", help="Make changes")
    p_unarchive.add_argument("--json", action="store_true", help="Emit JSON")
    p_unarchive.set_defaults(func=cmd_unarchive)

    args = parser.parse_args(argv)
    if args.cmd is None:
        return cmd_tui()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
