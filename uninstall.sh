#!/usr/bin/env bash
set -euo pipefail

BIN_DIR="${HOME}/.local/bin"
APP_DIR="${HOME}/.local/share/applications"
SYSTEMD_DIR="${HOME}/.config/systemd/user"
AUTOSTART_DIR="${HOME}/.config/autostart"
CONFIG_DIR="${HOME}/.config/temurmalik-touch-gestures"
STATE_DIR="${HOME}/.local/state/temurmalik-touch-gestures"
SERVICE_NAME="temurmalik-touch-gestures.service"
UDEV_RULE_DST="/etc/udev/rules.d/70-temurmalik-touchpad.rules"

REMOVE_CONFIG=0
REMOVE_UDEV=0

while [[ $# -gt 0 ]]; do
  case "$1" in
    --remove-config)
      REMOVE_CONFIG=1
      shift
      ;;
    --remove-udev)
      REMOVE_UDEV=1
      shift
      ;;
    -h|--help)
      echo "Usage: ./uninstall.sh [--remove-config] [--remove-udev]"
      exit 0
      ;;
    *)
      echo "Unknown option: $1" >&2
      exit 1
      ;;
  esac
done

echo "==> Stopping and removing Temurmalik Touch Gestures..."
systemctl --user disable --now "${SERVICE_NAME}" >/dev/null 2>&1 || true
rm -f "${SYSTEMD_DIR}/${SERVICE_NAME}"
systemctl --user daemon-reload >/dev/null 2>&1 || true

rm -f "${BIN_DIR}/ttg-service" "${BIN_DIR}/ttg-gui" "${BIN_DIR}/ttg-cli"
rm -f "${AUTOSTART_DIR}/temurmalik-touch-gestures.desktop"
rm -f "${APP_DIR}/temurmalik-touch-gestures.desktop"
rm -f "${HOME}/.config/chromium/NativeMessagingHosts/com.temurmalik.touchgestures.json"
rm -f "${HOME}/.config/google-chrome/NativeMessagingHosts/com.temurmalik.touchgestures.json"
rm -f "${HOME}/.mozilla/native-messaging-hosts/com.temurmalik.touchgestures.json"

if [[ "${REMOVE_CONFIG}" -eq 1 ]]; then
  rm -rf "${CONFIG_DIR}" "${STATE_DIR}"
  echo "==> Removed user config and logs."
else
  echo "==> Kept user config in ${CONFIG_DIR} (pass --remove-config to delete)."
fi

if [[ "${REMOVE_UDEV}" -eq 1 && -f "${UDEV_RULE_DST}" ]]; then
  sudo rm -f "${UDEV_RULE_DST}"
  sudo udevadm control --reload-rules
  echo "==> Removed ${UDEV_RULE_DST}."
fi

echo "==> Uninstall complete."
