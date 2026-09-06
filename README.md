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
- ➕➖ **Manage** — add a skill and fan it out to selected agents, update
  installed skills from their recorded sources, or remove skill links.
- 🖥️ **Unified TUI** — run `agentcfg` with no subcommand to browse, add,
  organize, fan out, update, relink, and delete from one transparent workspace.
- 🤖 **Agent Skill** — maps natural-language requests to safe, JSON-capable CLI
  commands in `skills/agentcfg-manage/`.

Detected agent dirs: `.trae .claude .codex .pi .omp .hermes .aiden .cursor
.osadk .openclaw .trae-cn`.

## Requirements

- Python 3.11+ (uses stdlib `tomllib`; no third-party Python dependencies)
- Node.js with `npx`, only for `agentcfg update`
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

### Interactive TUI

Run one command:

```bash
agentcfg
```

The bottom two rows always show the available keys. Main shortcuts: `↑/↓` move,
`Space` select, `/` search, `i` add, `o` organize, `f` fan out, `u` update,
`e` edit harness links, `a` archive, `A` find and restore an archived skill,
`d` delete, `?` help, and `q` quit. The interface uses
the terminal's default background rather than painting its own.

### Automation CLI

Every TUI capability also has a non-interactive command:

```bash
agentcfg detect
agentcfg detect --json
agentcfg organize --dry-run
agentcfg organize --apply
agentcfg add <skill-dir> --agents .claude,.codex --apply
agentcfg fanout <name> --agents all --apply
agentcfg update                         # same scope selection as npx skills update
agentcfg update <name> --global --yes
agentcfg delete <name> --agents .codex --apply         # delete links and store copy
agentcfg archive <name> --agents all --apply      # unlink and move to ~/.agents/skills-archived
agentcfg archive --list                            # find archived skills
agentcfg unarchive <name> --agents all --apply     # restore and reinstall links
```

You can also run the same entrypoint in-place:

```bash
python3 -m agentcfg          # TUI
python3 -m agentcfg detect   # CLI
./bin/agentcfg               # TUI
```

### Herdr Plugin

From Herdr's command palette, or directly:

```bash
herdr plugin action invoke com.herdr.agent-config-manager.detect
herdr plugin action invoke com.herdr.agent-config-manager.organize-plan   # dry-run
herdr plugin action invoke com.herdr.agent-config-manager.organize-apply  # applies
herdr plugin action invoke com.herdr.agent-config-manager.update-global
herdr plugin pane open --plugin com.herdr.agent-config-manager --entrypoint workspace
```

Deletion removes managed agent symlinks and the canonical store copy by default;
real skill directories are skipped. Use `--keep-store` only when the canonical
copy must remain. Archiving is the reversible alternative: it unlinks managed
symlinks, then moves the canonical copy to `~/.agents/skills-archived/`.
`unarchive` moves it back and recreates selected agent links.

`agentcfg update [skills...]` delegates to `npx skills update` and supports the
same `--global`, `--project`, and `--yes` options (plus the `upgrade` alias).
This preserves the upstream lock-file, source tracking, filtering, and update
behavior instead of maintaining a second implementation.

## Agent Skill

Install or link `skills/agentcfg-manage/` into your agent's skill directory. It
instructs agents to use JSON plans, preview filesystem mutations before
`--apply`, and reserve bare `agentcfg` for human TUI sessions.

## OpenTUI decision

The current release deliberately stays on Python `curses`; see
[`docs/RESEARCH-OPENTUI.md`](docs/RESEARCH-OPENTUI.md). OpenTUI is promising for
a future optional frontend, but its current Bun/native or exact Node.js 26.4.0
runtime requirements do not fit the lightweight Python installation model.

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
- Filesystem CLI mutations are gated behind `--apply`; the TUI shows the plan
  and asks for confirmation. Upstream `update` confirms its target separately.
- Overrides for testing: `HERDR_ACM_HOME` (scan root) and `HERDR_ACM_MOUNT`
  (canonical store) let you run against a throwaway fixture without touching real
  config.

## License

MIT
