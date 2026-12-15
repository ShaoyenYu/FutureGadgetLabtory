#!/usr/bin/env bash
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

acquire_lock "g002_eastmoney_fund_nav"
set_date_window 3
echo "$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S') INFO start fund_nav sync range=${START_DATE}..${END_DATE}"
cd "${PROJECT_DIR}"
"${PYTHON_BIN}" "${PROJECT_DIR}/eastmoney/seed_fund_nav_daily.py" \
  --config "${CONFIG_PATH}" \
  --start-date "${START_DATE}" \
  --end-date "${END_DATE}"
echo "$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S') INFO finished fund_nav sync"
