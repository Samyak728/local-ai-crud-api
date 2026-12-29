#!/usr/bin/env bash
set -euo pipefail

SERVICE_NAME="local-ai-crud-api"
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
RUN_USER="${SUDO_USER:-$(id -un)}"
RUN_GROUP="$(id -gn "${RUN_USER}")"
UNIT_DEST="/etc/systemd/system/${SERVICE_NAME}.service"
HOST_VAL="0.0.0.0"
PORT_VAL="8000"

if [[ -f "${APP_DIR}/.env" ]]; then
  # Read HOST and PORT safely if defined
  env_host="$(grep -E '^HOST=' "${APP_DIR}/.env" | tail -n1 | cut -d= -f2- | tr -d '\"' | tr -d "'" || true)"
  env_port="$(grep -E '^PORT=' "${APP_DIR}/.env" | tail -n1 | cut -d= -f2- | tr -d '\"' | tr -d "'" || true)"
  [[ -n "${env_host}" ]] && HOST_VAL="${env_host}"
  [[ -n "${env_port}" ]] && PORT_VAL="${env_port}"
fi

if [[ ! -x "${APP_DIR}/.venv/bin/uvicorn" ]]; then
  echo "Error: virtualenv uvicorn not found at ${APP_DIR}/.venv/bin/uvicorn" >&2
  echo "Create it first: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt" >&2
  exit 1
fi

if [[ ! -f "${APP_DIR}/.env" && -f "${APP_DIR}/.env.example" ]]; then
  cp "${APP_DIR}/.env.example" "${APP_DIR}/.env"
  echo "Created ${APP_DIR}/.env from .env.example"
fi

TMP_UNIT="$(mktemp)"
trap 'rm -f "${TMP_UNIT}"' EXIT

cat > "${TMP_UNIT}" <<EOF
[Unit]
Description=Local AI-Powered CRUD API (FastAPI + Ollama)
After=network-online.target ollama.service
Wants=network-online.target ollama.service
StartLimitIntervalSec=60
StartLimitBurst=5

[Service]
Type=simple
User=${RUN_USER}
Group=${RUN_GROUP}
WorkingDirectory=${APP_DIR}
Environment=PYTHONUNBUFFERED=1
EnvironmentFile=-${APP_DIR}/.env
ExecStart=${APP_DIR}/.venv/bin/uvicorn app.main:app --host ${HOST_VAL} --port ${PORT_VAL}
Restart=on-failure
RestartSec=5
TimeoutStopSec=15
KillSignal=SIGTERM
StandardOutput=journal
StandardError=journal
SyslogIdentifier=${SERVICE_NAME}

# Basic hardening
NoNewPrivileges=true
PrivateTmp=true

[Install]
WantedBy=multi-user.target
EOF

echo "Generated unit file for user='${RUN_USER}' dir='${APP_DIR}' (${HOST_VAL}:${PORT_VAL})"

if [[ "${1:-}" == "--dry-run" ]]; then
  cat "${TMP_UNIT}"
  exit 0
fi

sudo install -m 0644 "${TMP_UNIT}" "${UNIT_DEST}"
sudo systemctl daemon-reload
sudo systemctl enable --now "${SERVICE_NAME}"
sudo systemctl status "${SERVICE_NAME}" --no-pager

echo
echo "Logs:    sudo journalctl -u ${SERVICE_NAME} -f"
echo "Restart: sudo systemctl restart ${SERVICE_NAME}"
