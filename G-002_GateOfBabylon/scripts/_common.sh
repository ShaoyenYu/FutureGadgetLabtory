#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${PROJECT_DIR}/.." && pwd)"

if [[ -z "${PYTHON_BIN:-}" ]]; then
  if [[ -x "${REPO_ROOT}/.venv/bin/python" ]]; then
    PYTHON_BIN="${REPO_ROOT}/.venv/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    PYTHON_BIN="$(command -v python3)"
  else
    PYTHON_BIN="$(command -v python)"
  fi
fi

CONFIG_PATH="${CONFIG_PATH:-${PROJECT_DIR}/eastmoney/config.yaml}"
LOG_DIR="${LOG_DIR:-${PROJECT_DIR}/logs}"

acquire_lock() {
  local lock_name="$1"
  local lock_file="/tmp/${lock_name}.lock"
  exec 9>"${lock_file}"
  if ! flock -n 9; then
    echo "$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S') WARN previous ${lock_name} still in progress, skipping"
    exit 0
  fi
}

set_date_window() {
  local days_ago="${1:-3}"
  START_DATE="${START_DATE:-$(TZ=Asia/Shanghai date -d "${days_ago} days ago" '+%Y-%m-%d')}"
  END_DATE="${END_DATE:-$(TZ=Asia/Shanghai date '+%Y-%m-%d')}"
}
