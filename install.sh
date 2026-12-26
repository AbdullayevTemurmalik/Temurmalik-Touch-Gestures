#!/usr/bin/env bash
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="${PROJECT_DIR}/src"
BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
SYSTEMD_DIR="${HOME}/.config/systemd/user"
AUTOSTART_DIR="${HOME}/.config/autostart"
SERVICE_NAME="temurmalik-touch-gestures.service"
UDEV_RULE_DST="/etc/udev/rules.d/70-temurmalik-touchpad.rules"

SETUP_UDEV=0
START_NOW=1
BROWSER_EXT_ID=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --setup-udev)
      SETUP_UDEV=1
      shift
      ;;
    --no-start)
      START_NOW=0
      shift
      ;;
    --setup-browser-host)
      BROWSER_EXT_ID="${2:-}"
      shift 2
      ;;
    -h|--help)
      echo "Usage: ./install.sh [--setup-udev] [--no-start] [--setup-browser-host <chromium-ext-id>]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

echo "==> Installing Temurmalik Touch Gestures (user-space)..."
mkdir -p "${BIN_DIR}" "${APP_DIR}" "${SYSTEMD_DIR}" "${AUTOSTART_DIR}"
chmod +x "${PROJECT_DIR}/browser_extension/native_host.py"

for entry in "ttg-service:run_service" "ttg-gui:run_gui" "ttg-cli:run_cli"; do
  cmd_name="${entry%%:*}"
  func_name="${entry##*:}"
  cat > "${BIN_DIR}/${cmd_name}" <<EOF
#!/usr/bin/env bash
export PYTHONPATH="${SRC_DIR}\${PYTHONPATH:+:\$PYTHONPATH}"
exec /usr/bin/python3 -c "from ttg.cli import ${func_name}; ${func_name}()" "\$@"
EOF
  chmod +x "${BIN_DIR}/${cmd_name}"
done

# systemd --user service
sed \
  -e "s|__SRC_DIR__|${SRC_DIR}|g" \
  -e "s|__BIN_DIR__|${BIN_DIR}|g" \
  "${PROJECT_DIR}/systemd/${SERVICE_NAME}" > "${SYSTEMD_DIR}/${SERVICE_NAME}"

# XDG autostart (starts GUI minimized to tray)
sed -e "s|__BIN_DIR__|${BIN_DIR}|g" \
  "${PROJECT_DIR}/autostart/temurmalik-touch-gestures.desktop" > "${AUTOSTART_DIR}/temurmalik-touch-gestures.desktop"

# Application launcher entry (opens full settings window)
cat > "${APP_DIR}/temurmalik-touch-gestures.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Temurmalik Touch Gestures
Comment=Configure macOS-style trackpad edge gestures
Exec=${BIN_DIR}/ttg-gui
Icon=input-touchpad
Terminal=false
Categories=Utility;Settings;HardwareSettings;
StartupNotify=false
EOF

systemctl --user daemon-reload
systemctl --user enable "${SERVICE_NAME}" >/dev/null 2>&1 || true

if [[ -n "${BROWSER_EXT_ID}" ]]; then
  echo "==> Installing Chromium/Chrome Native Messaging host manifest..."
  for dir in "${HOME}/.config/chromium/NativeMessagingHosts" "${HOME}/.config/google-chrome/NativeMessagingHosts"; do
    mkdir -p "${dir}"
    sed \
      -e "s|__NATIVE_HOST_PATH__|${PROJECT_DIR}/browser_extension/native_host.py|g" \
      -e "s|__EXTENSION_ID__|${BROWSER_EXT_ID}|g" \
      "${PROJECT_DIR}/browser_extension/com.temurmalik.touchgestures.json.in" \
      > "${dir}/com.temurmalik.touchgestures.json"
  done
  mkdir -p "${HOME}/.mozilla/native-messaging-hosts"
  sed -e "s|__NATIVE_HOST_PATH__|${PROJECT_DIR}/browser_extension/native_host.py|g" \
    "${PROJECT_DIR}/browser_extension/com.temurmalik.touchgestures.firefox.json.in" \
    > "${HOME}/.mozilla/native-messaging-hosts/com.temurmalik.touchgestures.json"
fi

if [[ "${SETUP_UDEV}" -eq 1 ]]; then
  TMP_RULE="$(mktemp)"
  sed -e "s|__USER__|${USER}|g" "${PROJECT_DIR}/udev/70-temurmalik-touchpad.rules.in" > "${TMP_RULE}"
  echo "==> Installing read-only touchpad udev rule to ${UDEV_RULE_DST}:"
  cat "${TMP_RULE}"
  sudo install -m 0644 "${TMP_RULE}" "${UDEV_RULE_DST}"
  rm -f "${TMP_RULE}"
  sudo udevadm control --reload-rules
  sudo udevadm trigger --subsystem-match=input --action=change
  sudo udevadm settle --timeout=5 || true
  echo "==> udev rule applied. Checking touchpad permissions..."
  "${BIN_DIR}/ttg-cli" devices || true
fi

if [[ "${START_NOW}" -eq 1 ]]; then
  systemctl --user restart "${SERVICE_NAME}" || true
fi

echo "==> Done! Launch Settings GUI with: ${BIN_DIR}/ttg-gui"
echo "    Check diagnostics with:        ${BIN_DIR}/ttg-cli diag"
if [[ "${SETUP_UDEV}" -eq 0 ]]; then
  echo "    Note: To grant read-only touchpad access on Wayland, run:"
  echo "          ${PROJECT_DIR}/install.sh --setup-udev"
fi
