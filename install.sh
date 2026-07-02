#!/usr/bin/env bash
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
TARGET_DIR="${HOME}/.local/bin"
TARGET_BIN="${TARGET_DIR}/agentcfg"

mkdir -p "${TARGET_DIR}"
ln -sfn "${REPO_ROOT}/bin/agentcfg" "${TARGET_BIN}"
chmod +x "${REPO_ROOT}/bin/agentcfg"

cat <<EOF
Installed standalone launcher:
  ${TARGET_BIN}

Make sure ~/.local/bin is on PATH, then run:
  agentcfg detect
  agentcfg console
EOF
