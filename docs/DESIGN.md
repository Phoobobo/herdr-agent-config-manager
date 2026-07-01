# Design: Herdr Agent Config Manager plugin

## Goal

A standalone Herdr plugin that **detects** and **centrally manages** the
skills / MCP servers / plugins / hooks that are scattered across per-agent
config directories under `$HOME`. "Organize" primarily means: symlink
scattered skill directories into one canonical store so every agent shares the
same skill set.

Target agent dirs (first release):
`.trae .claude .codex .pi .omp .hermes .aiden .cursor .osadk .openclaw .trae-cn`

## What Herdr gives us (plugin surface)

Confirmed from https://herdr.dev/docs/plugins/ and the sibling
`herdr-traex-integration` plugin:

- A plugin is a **standalone directory/repo** with a `herdr-plugin.toml`
  manifest plus commands in any language. It is NOT a change to Herdr core.
- Install: `herdr plugin install owner/repo[/subdir]` or, for local dev,
  `herdr plugin link /path/to/plugin`.
- Manifest declares `[[actions]]` (contexts: `global` / `workspace` / `pane`),
  `[[panes]]` (real interactive panes; placement `overlay`/`split`/`tab`/`zoomed`),
  `[[events]]`, `[[link_handlers]]`, `[[build]]`.
- Runtime env injected: `HERDR_BIN_PATH`, `HERDR_PLUGIN_ROOT`,
  `HERDR_PLUGIN_CONFIG_DIR`, `HERDR_PLUGIN_STATE_DIR`, `HERDR_PLUGIN_CONTEXT_JSON`,
  `HERDR_ENV=1`, etc. Plugins call back into Herdr via `HERDR_BIN_PATH`.
- Interactive UI = open a **pane** that runs our own TUI process.

Toolchain: Python 3 + stdlib `tomllib` (no third-party deps), matching the
"any argv command" model. Chosen over bash+jq because we parse TOML + JSON +
directory layouts across many differing formats.

## Grounded findings (live scan of this machine)

`11/12` target dirs present (only `.omp` absent). Detected today:

| agent     | skills | symlinked | scattered(real) | mcp | plugins | hooks |
|-----------|-------:|----------:|----------------:|----:|--------:|------:|
| .trae     |     98 |        40 |              58 |   - |       2 |    28 |
| .claude   |     43 |        41 |               2 |   - |      10 |    27 |
| .codex    |     16 |         0 |              16 |   - |       - |    17 |
| .hermes   |     27 |        27 |               0 |   - |       - |     - |
| .aiden    |     27 |        27 |               0 |   - |       - |    11 |
| .cursor   |     16 |         0 |              16 |   - |       1 |     - |
| .osadk    |      2 |         0 |               2 |   - |       - |     - |
| .openclaw |     28 |        28 |               0 |   - |       - |     - |
| .trae-cn  |     48 |        36 |              12 |  11 |       1 |     6 |

**Key insight:** `~/.agents/skills/` is *already* the de-facto central store.
`.hermes / .aiden / .openclaw / .claude` already symlink almost everything into
`~/.agents/skills/<name>`. So the canonical mount dir is **`~/.agents`** (the
task said `.agent`; the real, already-populated dir is `.agents`).

The real "organize" work is the **scattered (non-symlinked) skills**:
`.codex` (16), `.cursor` (16), `.trae` (58 real), `.trae-cn` (12), `.osadk` (2).

Skill unit: a directory that directly contains `SKILL.md`. Skill dirs are often
symlinks; detection must follow symlinks (Python `rglob` does not).

### Per-type detection sources
- **skills**: `<dir>/skills/<name>/SKILL.md` (+ `.trae/builtin`,
  `.trae-cn/builtin_skills`, `.cursor/skills-cursor`). Follow symlinks, dedup by
  resolved path, allow one namespace level (`.system/<name>/SKILL.md`).
- **mcp**: `mcp.json` / `settings.json` / `~/.<agent>.json` `mcpServers` maps;
  codex `config.toml [mcp_servers.*]`; `.trae-cn/mcps/*` dir. (Only trae-cn
  populated on this box.)
- **plugins**: `<dir>/plugins/` dirs + `installed_plugins.json` enabled flags.
- **hooks**: `<dir>/hooks.json`, `settings.json.hooks`, and TOML
  `[[hooks.<Event>.hooks]]` (trae).

## Canonical store & organize semantics

- Canonical store: `~/.agents/skills/` (override via `HERDR_ACM_MOUNT`).
- **Organize (skills):** for each scattered (real, non-symlink) skill in an
  agent dir:
  1. If no same-name skill in the store → **move** the real dir into the store,
     then replace the original with a symlink to it.
  2. If a same-name skill already exists in the store:
     - identical content → just replace original with a symlink.
     - differs → **conflict**: report, skip by default (`--on-conflict skip`);
       opt-in `keep-store` (symlink to store copy) or `rename` (store as
       `<name>@<agent>`).
- Always **dry-run first** (`organize --dry-run`), print the exact plan, and
  only mutate on `--apply`. Never touch symlinks that already point into the
  store. Back up nothing destructive: moves are reversible; conflicts are never
  overwritten.
- **Add / delete** (management): add = create a skill in the store + fan-out
  symlinks to selected agents; delete = remove symlink(s) (and optionally the
  store copy). Both dry-runnable.

## Phases / commits

1. `feat: scaffold plugin (manifest, detection core, detect CLI)` — DONE (this commit).
2. `feat: add organize (dry-run + apply) for scattered skills`.
3. `feat: add skill add/delete fan-out management`.
4. `feat: interactive management console pane`.
5. `docs: README + usage`, plus unit tests over a synthetic HOME fixture.

## Safety

- Read-only detection by default; all mutations gated behind `--apply`.
- `HERDR_ACM_HOME` / `HERDR_ACM_MOUNT` env overrides make everything testable
  against a throwaway fixture dir (no real config touched in tests).
- Never overwrite differing content; conflicts are surfaced, not resolved.
