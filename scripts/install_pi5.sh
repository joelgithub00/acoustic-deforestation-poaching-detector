#!/usr/bin/env bash
# Install Acoustic Sentinel on a Raspberry Pi 5 (Debian/Ubuntu aarch64) and run it as a systemd service.
# Usage: bash scripts/install_pi5.sh [--skip-systemd]
# Optional env: PORT=8000 ACOUSTIC_INFERENCE_THREADS=4
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PORT="${PORT:-8000}"
THREADS="${ACOUSTIC_INFERENCE_THREADS:-4}"
SERVICE_NAME="acoustic-sentinel"
SKIP_SYSTEMD=0

if [[ "${1:-}" == "--skip-systemd" ]]; then
  SKIP_SYSTEMD=1
fi

if [[ "$(id -u)" -eq 0 ]]; then
  echo "Run this script as your normal user (not root); it only uses sudo for the systemd install." >&2
  exit 1
fi

RUN_USER="$(id -un)"
RUN_GROUP="$(id -gn)"

# The AI Camera stack is distributed as Raspberry Pi OS apt packages. OpenCV is
# needed by Picamera2's IMX500 post-processing modules; the app venv loads the
# system packages for Picamera2/libcamera while keeping its own Python deps.
if command -v apt-get >/dev/null 2>&1 && command -v dpkg-query >/dev/null 2>&1; then
  MISSING_AI_PACKAGES=()
  for pkg in imx500-all python3-opencv; do
    if ! dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed"; then
      MISSING_AI_PACKAGES+=("$pkg")
    fi
  done
  if (( ${#MISSING_AI_PACKAGES[@]} > 0 )); then
    echo "Installing Raspberry Pi AI Camera packages: ${MISSING_AI_PACKAGES[*]} ..."
    sudo apt-get update
    sudo DEBIAN_FRONTEND=noninteractive apt-get install -y "${MISSING_AI_PACKAGES[@]}"
  fi
fi

cd "$PROJECT_DIR"
if [[ ! -x .venv/bin/python ]]; then
  echo "Creating virtual environment in .venv ..."
  python3 -m venv .venv
fi

echo "Installing Python dependencies ..."
.venv/bin/python -m pip install --upgrade pip wheel
.venv/bin/python -m pip install -r requirements.txt

echo "Downloading and verifying the YAMNet model ..."
.venv/bin/python scripts/download_model.py

if [[ "$SKIP_SYSTEMD" -eq 1 ]]; then
  echo "Dependencies and model are ready. Skipped systemd setup (--skip-systemd)."
  exit 0
fi

UNIT_FILE="$(mktemp)"
trap 'rm -f "$UNIT_FILE"' EXIT

cat > "$UNIT_FILE" <<EOF
[Unit]
Description=Acoustic Sentinel - local-first forest acoustic monitor
Documentation=https://github.com/joelgithub00/acoustic-deforestation-poaching-detector
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
User=${RUN_USER}
Group=${RUN_GROUP}
SupplementaryGroups=video
WorkingDirectory=${PROJECT_DIR}
Environment=ACOUSTIC_INFERENCE_THREADS=${THREADS}
Environment=PYTHONUNBUFFERED=1
ExecStart=${PROJECT_DIR}/.venv/bin/python -m uvicorn app.main:app --host 0.0.0.0 --port ${PORT}
Restart=on-failure
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

echo "Installing systemd service ${SERVICE_NAME}.service ..."
sudo install -m 644 "$UNIT_FILE" "/etc/systemd/system/${SERVICE_NAME}.service"
sudo systemctl daemon-reload
sudo systemctl enable "${SERVICE_NAME}.service"
sudo systemctl restart "${SERVICE_NAME}.service"
sleep 2
sudo systemctl --no-pager --full status "${SERVICE_NAME}.service" | head -12 || true

echo
echo "Acoustic Sentinel is running on port ${PORT}."
URLS=""
for ip in $(hostname -I 2>/dev/null || true); do
  URLS="${URLS} http://${ip}:${PORT}"
done
if [[ -n "$URLS" ]]; then
  echo "Open from another device on the same LAN / Tailscale:${URLS}"
else
  echo "Open: http://<pi-ip>:${PORT}"
fi
echo "Logs: journalctl -u ${SERVICE_NAME}.service -f"
echo "Data stays on this Pi in ${PROJECT_DIR}/data/"
echo "AI Camera: connect the Sony IMX500 camera before booting; check with 'rpicam-hello --list-cameras'."
