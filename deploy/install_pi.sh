#!/usr/bin/env bash
# PIXELFRAME installer for Raspberry Pi OS Lite (Bookworm or newer, 64-bit recommended).
#
# Run from a copy of the repository ON THE PI that already contains a built
# frontend (frontend/dist) – build it on your computer with `npm run build`;
# do not run Node on the Pi Zero 2 W.
#
#   sudo ./deploy/install_pi.sh            # install / upgrade
#   sudo ./deploy/install_pi.sh --no-boot-config   # skip config.txt changes
set -euo pipefail

APP_DIR=/opt/pixelframe
DATA_DIR=/var/lib/pixelframe
ENV_DIR=/etc/pixelframe
SERVICE_USER=pixelframe
MATRIX_REPO=https://github.com/hzeller/rpi-rgb-led-matrix.git
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TOUCH_BOOT=1
[[ "${1:-}" == "--no-boot-config" ]] && TOUCH_BOOT=0

if [[ $EUID -ne 0 ]]; then
  echo "Please run with sudo." >&2
  exit 1
fi
if [[ ! -f "$SRC_DIR/frontend/dist/index.html" ]]; then
  echo "frontend/dist is missing. Build it on your computer (cd frontend && npm ci && npm run build) and copy it over." >&2
  exit 1
fi

echo "==> Installing system packages"
apt-get update
apt-get install -y --no-install-recommends python3 python3-venv python3-dev git rsync build-essential \
  libjpeg-dev zlib1g-dev libopenjp2-7 cython3

echo "==> Creating service user and directories"
id -u "$SERVICE_USER" >/dev/null 2>&1 || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin "$SERVICE_USER"
mkdir -p "$APP_DIR" "$DATA_DIR" "$ENV_DIR"

echo "==> Copying application to $APP_DIR"
rsync -a --delete --exclude '.git' --exclude 'node_modules' --exclude 'backend/.venv' --exclude 'data' \
  "$SRC_DIR"/ "$APP_DIR"/

echo "==> Python environment"
python3 -m venv "$APP_DIR/backend/.venv"
"$APP_DIR/backend/.venv/bin/pip" install --upgrade pip wheel
"$APP_DIR/backend/.venv/bin/pip" install -r "$APP_DIR/backend/requirements-pi.txt"

echo "==> Building rpi-rgb-led-matrix Python bindings"
BUILD=/usr/local/src/rpi-rgb-led-matrix
if [[ ! -d "$BUILD" ]]; then
  git clone --depth 1 "$MATRIX_REPO" "$BUILD"
else
  git -C "$BUILD" pull --ff-only || true
fi
pushd "$BUILD" >/dev/null
make -C lib
# The bindings' build system has changed over time; try the modern pip build first.
if [[ -f bindings/python/pyproject.toml || -f bindings/python/setup.py ]]; then
  "$APP_DIR/backend/.venv/bin/pip" install ./bindings/python || {
    make build-python PYTHON="$APP_DIR/backend/.venv/bin/python"
    make install-python PYTHON="$APP_DIR/backend/.venv/bin/python"
  }
else
  make build-python PYTHON="$APP_DIR/backend/.venv/bin/python"
  make install-python PYTHON="$APP_DIR/backend/.venv/bin/python"
fi
popd >/dev/null
"$APP_DIR/backend/.venv/bin/python" -c "import rgbmatrix; print('rgbmatrix binding OK')"

echo "==> Configuration"
if [[ ! -f "$ENV_DIR/pixelframe.env" ]]; then
  cp "$APP_DIR/deploy/pixelframe.env.example" "$ENV_DIR/pixelframe.env"
  read -r -s -p "Choose a dashboard password (leave empty for none): " PW || true
  echo
  if [[ -n "${PW:-}" ]]; then
    sed -i "s|^PIXELFRAME_ACCESS_PASSWORD=.*|PIXELFRAME_ACCESS_PASSWORD=${PW//|/\\|}|" "$ENV_DIR/pixelframe.env"
  fi
fi
chmod 600 "$ENV_DIR/pixelframe.env"
chown -R "$SERVICE_USER:$SERVICE_USER" "$DATA_DIR"

if [[ $TOUCH_BOOT -eq 1 ]]; then
  CONFIG=/boot/firmware/config.txt
  [[ -f $CONFIG ]] || CONFIG=/boot/config.txt
  if grep -q '^dtparam=audio=on' "$CONFIG"; then
    echo "==> Disabling on-board audio in $CONFIG (conflicts with the matrix PWM)"
    cp "$CONFIG" "$CONFIG.pixelframe.bak"
    sed -i 's/^dtparam=audio=on/dtparam=audio=off/' "$CONFIG"
    NEED_REBOOT=1
  fi
  CMDLINE=/boot/firmware/cmdline.txt
  [[ -f $CMDLINE ]] || CMDLINE=/boot/cmdline.txt
  if ! grep -q 'isolcpus=3' "$CMDLINE"; then
    echo "==> Reserving CPU core 3 for the panel refresh thread (isolcpus=3)"
    cp "$CMDLINE" "$CMDLINE.pixelframe.bak"
    sed -i '1 s/$/ isolcpus=3/' "$CMDLINE"
    NEED_REBOOT=1
  fi
fi

echo "==> Installing systemd service"
install -m 644 "$APP_DIR/deploy/systemd/pixelframe.service" /etc/systemd/system/pixelframe.service
systemctl daemon-reload
systemctl enable pixelframe.service
systemctl restart pixelframe.service

IP=$(hostname -I | awk '{print $1}')
echo
echo "PIXELFRAME installed. Open http://${IP}:8000 (or http://$(hostname).local:8000)."
echo "Logs: journalctl -u pixelframe -f"
if [[ "${NEED_REBOOT:-0}" -eq 1 ]]; then
  echo "A reboot is required for boot configuration changes: sudo reboot"
fi
