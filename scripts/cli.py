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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="agentcfg-cli", description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_detect = sub.add_parser("detect", help="Scan agent config dirs")
    p_detect.add_argument("--json", action="store_true", help="Emit JSON report")
    p_detect.add_argument(
        "--skills", action="store_true", help="Also list every skill by agent"
    )
    p_detect.set_defaults(func=cmd_detect)

    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
