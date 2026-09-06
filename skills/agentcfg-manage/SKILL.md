---
name: agentcfg-manage
description: Manage agent skills and configuration through the agentcfg CLI. Use when the user asks in natural language to inspect skills/MCP/plugins/hooks, centralize or organize scattered skills, install a local skill, link a shared skill into agent harnesses, update installed skills, or safely remove skill links/store copies.
---

# Agentcfg Manage

Translate the request into `agentcfg` commands. Prefer machine-readable output
for inspection and plans; never open the interactive TUI from an agent workflow.

## Workflow

1. Confirm `agentcfg` exists with `command -v agentcfg`.
2. Inspect current state when the requested mutation depends on it:
   ```bash
   agentcfg detect --json
   ```
3. For add, organize, fanout, and delete, run the command without `--apply`
   first and inspect its plan. Show conflicts or skipped real directories.
4. Add `--apply` only when the user explicitly requested the mutation or
   confirms the plan.
5. Report the command result and any skipped/error items.

## Commands

```bash
# Interactive human workspace (do not use in agent automation)
agentcfg

# Inventory
agentcfg detect --json
agentcfg detect --skills

# Centralize scattered skills; default is dry-run
agentcfg organize --json
agentcfg organize --apply --json
agentcfg organize --on-conflict rename --apply --json

# Install a local skill into the canonical store and selected harnesses
agentcfg add <skill-directory> --agents all --json
agentcfg add <skill-directory> --agents .claude,.codex --apply --json

# Link an existing canonical skill into harnesses
agentcfg fanout <name> --agents all --json
agentcfg fanout <name> --agents all --apply --json

# Update using upstream npx skills lock/source behavior
agentcfg update --global --yes
agentcfg update <name> --global --yes
agentcfg update --project --yes

# Delete managed links and the canonical store copy; retain the copy only when needed
agentcfg delete <name> --agents all --json
agentcfg delete <name> --agents all --apply --json
agentcfg delete <name> --agents all --keep-store --apply --json

# Disable a canonical skill without deleting it; list or restore it later
agentcfg archive <name> --agents all --json
agentcfg archive <name> --agents all --apply --json
agentcfg archive --list --json
agentcfg unarchive <name> --agents all --apply --json
```

## Safety rules

- Treat absent `--apply` as preview, not failure.
- `delete` removes the canonical copy; use `--keep-store` only when the user
  explicitly asks to retain it.
- Archive keeps the skill under `~/.agents/skills-archived`; preview archive and
  unarchive plans before applying them.
- Do not silently choose `keep-store` or `rename` for organize conflicts.
- `update` mutates through `npx skills update`; it has no dry-run mode. Name the
  scope and skills before running it.
- Respect `HERDR_ACM_HOME` and `HERDR_ACM_MOUNT` when present.
