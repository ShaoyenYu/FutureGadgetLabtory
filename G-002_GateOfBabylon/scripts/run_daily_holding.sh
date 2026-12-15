#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
bash "${SCRIPT_DIR}/run_fund_info.sh"
bash "${SCRIPT_DIR}/run_fund_holding.sh"
bash "${SCRIPT_DIR}/run_asset_info.sh"
