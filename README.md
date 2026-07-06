# Agent Config Manager

A hybrid tool:

1. a standalone CLI, `agentcfg`
2. a thin [Herdr](https://herdr.dev) plugin wrapper over that same CLI

It **detects** and **centrally manages** the skills, MCP servers, plugins, and
hooks scattered across your per-agent config directories.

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
- 👀 **Skill browser** — preview skill descriptions and locations, search/filter,
  mark multiple skills, and delete safely from one interactive flow.
- 🖥️ **Console pane** — an interactive, menu-driven pane for all of the above.

Detected agent dirs: `.trae .claude .codex .pi .omp .hermes .aiden .cursor
.osadk .openclaw .trae-cn`.

## Requirements

- Python 3.11+ (uses stdlib `tomllib`; no third-party dependencies)
- Herdr >= 0.7.0, only if you want the plugin install path

## Install

### Option 1: Standalone CLI

Install as a Python application:

```bash
pipx install /path/to/herdr-agent-config-manager
```

Or in a virtualenv / editable dev install:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -e /path/to/herdr-agent-config-manager
```

Or without `pip`, link the bundled launcher:

```bash
cd /path/to/herdr-agent-config-manager
./install.sh
```

### Option 2: Herdr Plugin

From GitHub once published:

```bash
herdr plugin install <owner>/herdr-agent-config-manager
```

Local development:

```bash
herdr plugin link /path/to/herdr-agent-config-manager
```

## Usage

### Standalone CLI

```bash
agentcfg detect
agentcfg detect --json
agentcfg organize --dry-run
agentcfg organize --apply
agentcfg add <skill-dir> --agents .claude,.codex --apply
agentcfg fanout <name> --agents all --apply
agentcfg delete <name> --agents .codex --apply
agentcfg console
```

You can also run the same entrypoint in-place:

```bash
python3 -m agentcfg detect
python3 -m agentcfg console
./bin/agentcfg detect
```

### Herdr Plugin

From Herdr's command palette, or directly:

```bash
herdr plugin action invoke com.herdr.agent-config-manager.detect
herdr plugin action invoke com.herdr.agent-config-manager.organize-plan   # dry-run
herdr plugin action invoke com.herdr.agent-config-manager.organize-apply  # applies
herdr plugin pane open --plugin com.herdr.agent-config-manager --entrypoint console
```

The interactive `agentcfg console` uses the same menu-driven UI in both modes.
Its **Skills** browser opens a two-pane TUI: use ↑/↓ to move through skills,
read the selected skill description on the right, press Space to select/unselect,
and press `d` or `x` to remove the selected skills (or the current skill if none
are selected). `/` filters, `a` selects filtered results, `u` clears selection,
and `r` refreshes. By default, deletion unlinks agent symlinks only; real skill
directories are skipped, and canonical store removal requires explicit
confirmation. To open the browser directly, run `agentcfg console --skills`.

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
