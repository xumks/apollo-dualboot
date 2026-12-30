#!/usr/bin/env bash
# Emergency restore of the Apollo boot menu over fastboot.
#
#   tools/restore-menu-fastboot.sh [IMAGE]
#
# Defaults to the newest backups/*/boot-menu.img.  Verifies the image hash
# against the matching .sha256 sidecar when one exists, then flashes boot and
# reboots.  Recovery and dtbo are never touched.
set -euo pipefail

here=$(cd "$(dirname "$0")/.." && pwd)
image=${1:-}
if [ -z "$image" ]; then
    image=$(ls -1t "$here"/backups/*/boot-menu.img 2>/dev/null | head -1 || true)
fi
[ -n "$image" ] && [ -f "$image" ] || { echo "no menu image found; pass one explicitly" >&2; exit 1; }

sha_of() { if command -v sha256sum >/dev/null 2>&1; then sha256sum "$1" | cut -d' ' -f1; else shasum -a 256 "$1" | cut -d' ' -f1; fi; }
actual=$(sha_of "$image")
if [ -f "$image.sha256" ]; then
    expect=$(cut -d' ' -f1 "$image.sha256")
    [ "$actual" = "$expect" ] || { echo "hash mismatch: $actual != $expect" >&2; exit 1; }
fi
printf 'image  %s\nsha256 %s\n\n' "$image" "$actual"

command -v fastboot >/dev/null 2>&1 && FB=fastboot
[ -n "${FB:-}" ] || { command -v fastboot.exe >/dev/null 2>&1 && FB=fastboot.exe; }
[ -n "${FB:-}" ] || { echo "fastboot not in PATH" >&2; exit 1; }
[ -n "$("$FB" devices)" ] || { echo "no device in fastboot mode" >&2; exit 1; }

"$FB" flash boot "$image"
"$FB" reboot
echo "menu restored; the device should show the four-entry menu in ~20 s"
