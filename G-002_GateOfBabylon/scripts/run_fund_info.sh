#!/usr/bin/env bash
set -euo pipefail
source "$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/_common.sh"

acquire_lock "g002_eastmoney_fund_info"
echo "$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S') INFO start fund_info sync"
cd "${PROJECT_DIR}"
"${PYTHON_BIN}" "${PROJECT_DIR}/eastmoney/seed_fund_info.py" --config "${CONFIG_PATH}"
echo "$(TZ=Asia/Shanghai date '+%Y-%m-%d %H:%M:%S') INFO finished fund_info sync"
