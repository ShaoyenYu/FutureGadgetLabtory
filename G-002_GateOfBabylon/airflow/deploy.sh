#!/usr/bin/env bash
set -euo pipefail

AIRFLOW_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
G002_DIR="$(cd "${AIRFLOW_DIR}/.." && pwd)"

cd "${AIRFLOW_DIR}"

if [[ ! -f .env ]]; then
  echo "Generating .env from .env.example ..."
  cp .env.example .env
  python3 - <<'PY'
import base64, os, secrets

with open(".env", "r", encoding="utf-8") as f:
    text = f.read()

fernet = base64.urlsafe_b64encode(os.urandom(32)).decode()
secret = secrets.token_hex(32)
pg_pass = secrets.token_urlsafe(16)
admin_pass = secrets.token_urlsafe(12)

text = (
    text.replace("change_me_fernet_key", fernet)
        .replace("change_me_webserver_secret", secret)
        .replace("change_me_postgres_password", pg_pass)
        .replace("change_me_admin_password", admin_pass)
)
with open(".env", "w", encoding="utf-8") as f:
    f.write(text)
os.chmod(".env", 0o600)
print(f"Created .env (admin password: {admin_pass})")
PY
fi

set -a
# shellcheck disable=SC1091
source .env
set +a

DATA_DIR="${AIRFLOW_DATA_DIR:-/opt/airflow}"
mkdir -p "${DATA_DIR}/logs" "${DATA_DIR}/plugins"
chown -R "${AIRFLOW_UID:-50000}:0" "${DATA_DIR}/logs" "${DATA_DIR}/plugins"

if [[ -f "${G002_DIR}/eastmoney/config.yaml" ]]; then
  chmod 640 "${G002_DIR}/eastmoney/config.yaml"
fi

docker compose up -d
docker compose ps
