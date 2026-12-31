#!/usr/bin/env bash
# Installs the Omamobile phone shell (the graphical interface with app icons) on
# an Apollo root filesystem that already boots into Hyprland.
#
# Runs ON the device as root, not on the host: it changes /etc/pacman.conf, calls
# pacman against the two extra repositories and rewrites the session unit. Every
# step checks the current state first, so running it again on a configured device
# changes nothing.
#
# The companion files live in desktop/omamobile; point --assets at them:
#
#   scp -r scripts/install-omamobile-shell.sh desktop/omamobile root@<device>:/root/
#   ssh root@<device> 'sh /root/install-omamobile-shell.sh --assets /root/omamobile'
#
# The device needs working outbound HTTPS (see docs/p5-systemd-tail.md: the host
# proxy plus an SSH reverse forward was used, because there is no radio driver).
set -euo pipefail

ASSETS=''
OMARCHY_BASE='https://pkgs.omarchy.org/stable/aarch64'
OMAMOBILE_BASE='https://pkgs.omamobile.org/stable/aarch64'
# Dependencies of omamobile-shell that this device cannot have: sddm and
# NetworkManager are replaced by the direct systemd session and networkd,
# xdg-desktop-portal-gnome by the Hyprland portal, and the theme/security helper
# packages are desktop-only. The shell only needs them at runtime for features
# this device does not use, so pacman is told they are already there.
ASSUME_INSTALLED='--assume-installed omarchy-themes-intros=2026.11.18
 --assume-installed omarchy-themes-backgrounds=2026.11.25
 --assume-installed omarchy-security-functions=1
 --assume-installed sddm=0.21.0
 --assume-installed networkmanager=1.52.0
 --assume-installed xdg-desktop-portal-gnome=51.0'
HYPR=/home/apollo/.config/hypr

fail() { printf 'install-omamobile-shell: %s\n' "$1" >&2; exit 2; }
say() { printf '%s\n' "$*"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --assets) ASSETS="$2"; shift 2 ;;
        *) fail "unknown argument: $1" ;;
    esac
done

[ "$(id -u)" -eq 0 ] || fail 'must run as root on the device'
[ -n "$ASSETS" ] || fail 'required: --assets <dir with the desktop/omamobile files>'
for f in uwsm-app 10-apollo.conf home.json monitors.lua brightnessctl; do
    [ -f "$ASSETS/$f" ] || fail "missing asset: $ASSETS/$f"
done
[ -f /home/apollo/.config/hypr/hyprland.lua ] || say 'note: no Hyprland config yet; the session unit is rewritten but nothing starts it'

say '== repositories'
add_repo() {
    grep -q "^\[$1\]" /etc/pacman.conf || \
        printf '\n[%s]\nServer = %s\n' "$1" "$2" >> /etc/pacman.conf
}
add_repo omamobile "$OMAMOBILE_BASE/\$arch"
add_repo omarchy "$OMARCHY_BASE/\$arch"
sed -n '/^\[omamobile\]/,+1p;/^\[omarchy\]/,+1p' /etc/pacman.conf

say '== keyrings'
# The repository databases list their own keyring package, so the name is read
# from the database instead of pinning a version that goes stale.
install_keyring() {
    local name=$1 base=$2 db file
    pacman -Q "$name-keyring" >/dev/null 2>&1 && { say "  $name-keyring present"; return 0; }
    db=$(mktemp)
    curl -fsSL "$base/$name.db" -o "$db"
    file=$(tar -xzOf "$db" 2>/dev/null | grep -A1 '^%FILENAME%$' | \
        grep -o "$name-keyring-[^[:space:]]*\.pkg\.tar\.zst" | head -n1)
    rm -f "$db"
    [ -n "$file" ] || { say "  $name: no keyring package in the database"; return 1; }
    curl -fsSL "$base/$file" -o "/tmp/$file"
    pacman -U --noconfirm --needed "/tmp/$file"
    rm -f "/tmp/$file"
}
install_keyring omarchy "$OMARCHY_BASE"
install_keyring omamobile "$OMAMOBILE_BASE"
pacman-key --populate omarchy omamobile >/dev/null
say '  keys populated'

say '== omamobile-shell'
pacman -Sy --noconfirm
# shellcheck disable=SC2086 # the list is one option per line on purpose
pacman -S --noconfirm --needed $ASSUME_INSTALLED omamobile-shell
say "  $(pacman -Q omamobile-shell omarchy omamobile-omarchy 2>/dev/null | tr '\n' ' ')"
# The distribution patches to Omarchy are applied by the package; a reinstall of
# omarchy without them would silently bring back the desktop behaviour.
if command -v omamobile-omarchy-patches >/dev/null; then
    omamobile-omarchy-patches --status 2>/dev/null | tail -n 3 || true
fi

say '== phone apps'
# The shell boots with no apps of its own beyond the eight it ships (phone,
# messages, contacts, camera, maps, image viewer, settings, updates). These are
# the ordinary phone apps the home screen expects, plus the Yaru icon theme the
# Omarchy themes name: without it every themed icon draws as an empty tile.
pacman -S --noconfirm --needed chromium gnome-calculator gnome-clocks \
    gnome-calendar amberol gnome-text-editor yaru-icon-theme \
    noto-fonts-cjk bluez-utils
say "  $(pacman -Q chromium gnome-calculator gnome-clocks gnome-calendar amberol gnome-text-editor yaru-icon-theme noto-fonts-cjk bluez-utils | cut -d' ' -f1 | tr '\n' ' ')"

say '== launcher bridge'
# omamobile starts apps through uwsm-app, which belongs to a uwsm-started session.
# This device boots Hyprland from a system unit with no login manager, so the
# app.slice tree never exists and uwsm-app fails with "Unit app.slice failed to
# load properly". The shim keeps the command line and execs the app directly,
# which is the same fallback the shell takes when uwsm-app is absent.
install -Dm755 "$ASSETS/uwsm-app" /usr/local/bin/uwsm-app
install -Dm644 "$ASSETS/10-apollo.conf" /usr/lib/omamobile/shell-env.d/10-apollo.conf
# The quick-settings torch tile talks to the flash LED as "white:torch", the name
# it has on the phones the shell was written for.  On Apollo the flash is
# wled_torch, so the tile reported "No torch" and stayed grey; this shim rewrites
# that one device name and leaves every other brightnessctl call alone.
install -Dm755 "$ASSETS/brightnessctl" /usr/local/bin/brightnessctl
say '  /usr/local/bin/uwsm-app, /usr/local/bin/brightnessctl, /usr/lib/omamobile/shell-env.d/10-apollo.conf'

say '== Hyprland configuration'
install -d -o apollo -g apollo /home/apollo/.config/hypr /home/apollo/.config/omamobile
# Omarchy keeps the reusable defaults in /usr/share and loads them from the user's
# files, so the skeleton is copied once and then owned by the user.
for src in /usr/share/omarchy/config/hypr/*.lua; do
    dest=$HYPR/$(basename "$src")
    [ -e "$dest" ] || install -o apollo -g apollo -m 644 "$src" "$dest"
done
# A config written before the shell existed does not load Omarchy's modules and
# would hide the phone layer entirely; it is kept as an explicit fallback.
if ! grep -q 'require("hypr.monitors")' "$HYPR/hyprland.lua"; then
    cp -p "$HYPR/hyprland.lua" "$HYPR/hyprland.apollo.lua"
    install -o apollo -g apollo -m 644 /usr/share/omarchy/config/hypr/hyprland.lua "$HYPR/hyprland.lua"
    say '  previous config kept as hyprland.apollo.lua'
fi
install -o apollo -g apollo -m 644 "$ASSETS/monitors.lua" "$HYPR/monitors.lua"
if ! grep -q '/usr/share/omamobile/shell/hypr/phone.lua' "$HYPR/looknfeel.lua"; then
    cat >> "$HYPR/looknfeel.lua" <<'LUA'

-- Omamobile phone rules (window rules, bar, touch gestures).
dofile("/usr/share/omamobile/shell/hypr/phone.lua")
LUA
    chown apollo:apollo "$HYPR/looknfeel.lua"
fi
say '  monitors.lua and looknfeel.lua adapted to the panel'

say '== on-screen keyboard'
# The shell's keyboard tile drives squeekboard over sm.puri.OSK0, so the session
# has to start it.  Squeekboard speaks input-method-v2, which Hyprland implements,
# so a plain exec at session start is enough and the system IME path then shows it
# when a text field takes focus.
AUTOSTART=/home/apollo/.config/hypr/autostart.lua
if ! grep -q 'squeekboard' "$AUTOSTART" 2>/dev/null; then
    install -o apollo -g apollo -m 644 /dev/null "$AUTOSTART" 2>/dev/null || true
    cat >> "$AUTOSTART" <<'LUA'

-- Apollo: the keyboard tile toggles squeekboard over sm.puri.OSK0.
o.launch_on_start("squeekboard")
LUA
    chown apollo:apollo "$AUTOSTART"
fi
say "  $AUTOSTART launches squeekboard"

say '== session unit'
UNIT=/etc/systemd/system/apollo-hypr.service
[ -f "$UNIT" ] || fail "missing $UNIT"
# /run/user/1001 is recreated by systemd, which would take the Wayland socket
# with it: the session therefore depends on that unit and starts under its own
# D-Bus session, which is what Omarchy's helpers (omarchy-theme-set, the
# launcher's app tracking) expect. OMARCHY_PATH is how the user config finds the
# distribution defaults.
grep -q '^Environment=OMARCHY_PATH=' "$UNIT" || \
    sed -i 's|^Environment=LANG=C.UTF-8$|&\nEnvironment=OMARCHY_PATH=/usr/share/omarchy|' "$UNIT"
grep -q '^Requires=user@1001.service' "$UNIT" || \
    sed -i 's|^Wants=seatd.service$|&\nWants=user@1001.service\nRequires=user@1001.service\nAfter=user@1001.service|' "$UNIT"
sed -i 's|^ExecStart=/usr/bin/Hyprland$|ExecStart=/usr/bin/dbus-run-session -- /usr/bin/Hyprland|' "$UNIT"
sed -i '/apollo-home/d' "$UNIT"
systemctl daemon-reload
systemctl cat apollo-hypr.service | grep -E '^(Requires|After|Environment=OMARCHY|ExecStart)' || true

say '== sandbox exceptions'
# Two units this stack pulls in cannot build their sandbox on 4.19: upower asks
# for PrivateUsers=yes and dies at 217/USER, shadow.service brings up /proc with
# the private-namespace options and dies at 226/NAMESPACE. The battery
# percentage in the status bar is upower's, so a failed upower also means a shell
# without a battery reading.
mkdir -p /etc/systemd/system/upower.service.d /etc/systemd/system/shadow.service.d
printf '[Service]\nPrivateUsers=no\n' > /etc/systemd/system/upower.service.d/apollo.conf
cat > /etc/systemd/system/shadow.service.d/apollo.conf <<'CONF'
[Service]
PrivateTmp=no
PrivateDevices=no
PrivateNetwork=no
ProtectSystem=full
ProtectHome=read-only
ProtectProc=default
ProcSubset=all
CONF
systemctl daemon-reload
systemctl reset-failed upower.service shadow.service
systemctl enable --now upower.service >/dev/null 2>&1 || true
systemctl start shadow.service >/dev/null 2>&1 || true
say "  upower $(systemctl is-active upower.service), shadow $(systemctl is-active shadow.service), $(systemctl --failed --no-legend | wc -l) failed"

say '== user setup'
# The helpers are user tools: they need the session's HOME, runtime directory and
# OMARCHY_PATH, and a working directory the user can reach (runuser keeps root's).
as_user() {
    ( cd /home/apollo && runuser -u apollo -- env HOME=/home/apollo \
        XDG_RUNTIME_DIR=/run/user/1001 OMARCHY_PATH=/usr/share/omarchy "$@" )
}
# --adopt: this user was set up by hand, so the once-only steps that would
# overwrite existing files are marked done instead of run.
as_user omamobile-setup-user --adopt
if [ ! -e /home/apollo/.config/omamobile/home.json ]; then
    install -o apollo -g apollo -m 644 "$ASSETS/home.json" /home/apollo/.config/omamobile/home.json
    say '  home screen seeded: clock, 17 apps, media and battery page'
fi
theme=/home/apollo/.local/state/omarchy/current/theme.name
if command -v omarchy-theme-set >/dev/null && [ "$(cat "$theme" 2>/dev/null)" != tokyo-night ]; then
    as_user omarchy-theme-set tokyo-night
    say "  theme: $(cat "$theme" 2>/dev/null)"
fi
# The shell reads its settings from the user's runtime dir; the folders must
# belong to the session user or the bar comes up empty.
chown -R apollo:apollo /home/apollo/.config/omamobile /home/apollo/.local/state/omarchy 2>/dev/null || true

say ''
say 'done. Restart the session to see it: systemctl restart apollo-hypr.service'
