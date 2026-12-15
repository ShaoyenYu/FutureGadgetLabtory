#!/usr/bin/env bash
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

acquire_lock "g002_eastmoney_asset_info"
set_date_window 3
echo "$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S') INFO start asset_info sync range=${START_DATE}..${END_DATE}"
cd "${PROJECT_DIR}"
"${PYTHON_BIN}" "${PROJECT_DIR}/eastmoney/seed_asset_info.py" \
  --config "${CONFIG_PATH}" \
  --start-date "${START_DATE}" \
  --end-date "${END_DATE}"
echo "$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S') INFO finished asset_info sync"
