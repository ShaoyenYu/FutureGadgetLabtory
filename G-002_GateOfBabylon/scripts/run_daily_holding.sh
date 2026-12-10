#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
REPO_ROOT="$(cd "${PROJECT_DIR}/.." && pwd)"

PYTHON_BIN="${PYTHON_BIN:-${REPO_ROOT}/.venv/bin/python}"
CONFIG_PATH="${CONFIG_PATH:-${PROJECT_DIR}/eastmoney/config.yaml}"
LOG_DIR="${LOG_DIR:-${PROJECT_DIR}/logs}"
LOCK_FILE="${LOCK_FILE:-/tmp/g002_eastmoney_daily_holding.lock}"

mkdir -p "${LOG_DIR}"

exec 9>"${LOCK_FILE}"
if ! flock -n 9; then
  echo "$(date '+%Y-%m-%d %H:%M:%S') WARN previous run still in progress, skipping"
  exit 0
fi

START_DATE="$(date -d '3 days ago' '+%Y-%m-%d')"
END_DATE="$(date '+%Y-%m-%d')"

echo "$(date '+%Y-%m-%d %H:%M:%S') INFO start daily holding & asset sync range=${START_DATE}..${END_DATE}"
cd "${PROJECT_DIR}"

"${PYTHON_BIN}" "${PROJECT_DIR}/eastmoney/seed_fund_info.py" --config "${CONFIG_PATH}"
"${PYTHON_BIN}" "${PROJECT_DIR}/eastmoney/seed_fund_holding.py" \
  --config "${CONFIG_PATH}" \
  --start-date "${START_DATE}" \
  --end-date "${END_DATE}"
"${PYTHON_BIN}" "${PROJECT_DIR}/eastmoney/seed_asset_info.py" \
  --config "${CONFIG_PATH}" \
  --start-date "${START_DATE}" \
  --end-date "${END_DATE}"

echo "$(date '+%Y-%m-%d %H:%M:%S') INFO finished daily holding & asset sync"
