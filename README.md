# Herdr Agent Config Manager

A standalone [Herdr](https://herdr.dev) plugin that **detects** and **centrally
manages** the skills, MCP servers, plugins, and hooks scattered across your
per-agent config directories.

Most coding agents keep their own config dir (`~/.claude`, `~/.codex`,
`~/.cursor`, `~/.trae`, …), each with its own `skills/`, `plugins/`, and hooks.
This plugin scans all of them, shows you one unified inventory, and can
**organize** scattered skills by symlinking them into a single canonical store
(`~/.agents/skills/`) so every agent shares the same set.

## Features

- 🔍 **Detect** — one scan across all known agent dirs: skills, MCP servers,
  plugins, and hooks, with counts and a full JSON report.
- 🧹 **Organize** — symlink scattered (duplicated) skills into `~/.agents`,
  turning per-agent copies into shared links. Always dry-run first.
- ➕➖ **Manage** — add a skill and fan it out to selected agents, or remove
  skill links.
- 🖥️ **Console pane** — an interactive, menu-driven pane for all of the above.

Detected agent dirs: `.trae .claude .codex .pi .omp .hermes .aiden .cursor
.osadk .openclaw .trae-cn`.

## Requirements

- Herdr >= 0.7.0
- Python 3.11+ (uses stdlib `tomllib`; no third-party dependencies)

## Install

```bash
# from GitHub once published
herdr plugin install <owner>/herdr-agent-config-manager

# local development
herdr plugin link /path/to/herdr-agent-config-manager
```

## Usage

From Herdr's command palette, or directly:

```bash
herdr plugin action invoke com.herdr.agent-config-manager.detect
herdr plugin action invoke com.herdr.agent-config-manager.organize-plan   # dry-run
herdr plugin action invoke com.herdr.agent-config-manager.organize-apply  # applies
herdr plugin pane open --plugin com.herdr.agent-config-manager --entrypoint console
```

Or run the CLI directly for scripting:

```bash
python3 scripts/cli.py detect               # human summary
python3 scripts/cli.py detect --json        # full machine-readable report
python3 scripts/cli.py detect --skills      # list every skill by agent

python3 scripts/cli.py organize --dry-run   # preview the organize plan
python3 scripts/cli.py organize --apply     # symlink scattered skills into store
python3 scripts/cli.py organize --apply --on-conflict rename   # keep both copies

python3 scripts/cli.py add <skill-dir> --agents .claude,.codex --apply
python3 scripts/cli.py fanout <name> --agents all --apply
python3 scripts/cli.py delete <name> --agents .codex --apply
python3 scripts/cli.py delete <name> --agents all --remove-store --apply
```

The interactive **console** (`console.py`) wraps all of the above in a
menu-driven pane and confirms before every mutation.

## How "organize" works

A *skill* is any directory containing a `SKILL.md`. Many agents already symlink
their skills into `~/.agents/skills/`; the ones that don't keep real, duplicated
copies. Organizing:

1. Moves each scattered real skill into `~/.agents/skills/<name>` (if not
   already there),
2. Replaces the original with a symlink to the canonical copy.

If a same-name skill already exists in the store with **different** content, it
is reported as a conflict and left untouched (never overwritten).

## Safety

- Detection is read-only.
- All mutations are gated behind `--apply`; the default is a dry-run that prints
  the exact plan.
- Overrides for testing: `HERDR_ACM_HOME` (scan root) and `HERDR_ACM_MOUNT`
  (canonical store) let you run against a throwaway fixture without touching real
  config.

## License

MIT
