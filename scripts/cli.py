#!/usr/bin/env python3
"""CLI entrypoint for the herdr agent-config-manager plugin.

Subcommands:
  detect            Scan all agent config dirs and print a human summary.
  detect --json     Emit the full machine-readable report.

Read-only. Organize/manage subcommands are added in later steps.
"""

from __future__ import annotations

import argparse
import json
import sys

import agentcfg as acm
import organize as org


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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentcfg-cli", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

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

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
