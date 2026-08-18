# OpenTUI fit assessment

Date: 2026-08-18

## Decision

Keep the current Python `curses` UI for this release. Treat OpenTUI as a future,
optional frontend adapter rather than replacing the CLI/TUI runtime now.

## Findings

- OpenTUI is a Zig-native terminal renderer with TypeScript bindings. It offers
  Flexbox layout, incremental cell updates, Core/React/Solid interfaces, and an
  in-memory testing renderer. This is materially stronger than raw `curses` for
  a larger, component-heavy terminal product.
  Source: [OpenTUI Getting started](https://opentui.com/docs/)
- The supported runtime is Bun 1.3.0+, or **exactly** Node.js 26.4.0 using ESM
  and `--experimental-ffi`. The official docs explicitly say not to interpret
  this as “Node 26 or later.” React has no dedicated Node.js CI lane.
  Source: [Runtime and platform support](https://opentui.com/docs/getting-started/runtime-support/)
- Native artifacts are published per OS, CPU, and Linux libc. Applications must
  retain optional native packages and test the actual target platform.
  Source: [Runtime and platform support](https://opentui.com/docs/getting-started/runtime-support/)
- `@opentui/core` 0.5.3 has an npm unpacked size of about 13.3 MB and depends on
  native/FFI-related packages. The current project is Python 3.11 stdlib-only;
  update is the only optional feature that needs Node/npm.
  Source: [`@opentui/core` npm metadata](https://www.npmjs.com/package/@opentui/core)

## Trade-off

OpenTUI would improve layout composition, event handling, and snapshot testing,
but would turn Node/Bun and native artifacts into requirements for the primary
`agentcfg` entrypoint. That conflicts with the existing lightweight install
model (`pipx`, editable Python install, or a symlinked launcher).

The current UI needs only a compact two-pane workspace, keyboard dispatch, and
transparent terminal colors. `curses` already provides those. The deeper seam
should remain the Python CLI/management modules; a future OpenTUI process can
call the JSON CLI interface without moving filesystem behavior into TypeScript.

## Revisit when

Reconsider OpenTUI if the interface gains asynchronous jobs, nested navigation,
rich forms, mouse-first interaction, or enough reusable widgets that raw
`curses` becomes the dominant maintenance cost. At that point, keep Python as
the management module and build OpenTUI as an optional adapter over JSON output.
