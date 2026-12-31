#!/usr/bin/env bash
# Teaches the Apollo kernel/NetworkManager pair to bring Wi-Fi up by itself.
#
# Two things on this device break a plain Wi-Fi setup:
#
#  * The QCA6390 probes late in boot, after systemd's predictable naming has
#    already run, so the interface ends up as wlp1s0 on some boots and wlan0 on
#    others.  Every saved profile and script here says wlan0, so the name is
#    pinned with a .link file.
#  * NetworkManager 1.58 puts RTA_GATEWAY=0.0.0.0 on every IPv4 route it adds.
#    The 4.19 tree rejects that with ENETUNREACH ("Nexthop has invalid
#    gateway"), so the device associated and got a lease but installed no
#    routes.  That half is fixed in the kernel (kernel/wifi-routes.patch and
#    artifacts/kernel-wifi-routes), not here.
#
# Runs ON the device as root; re-running it changes nothing:
#
#   ssh root@<device> 'sh install-apollo-network.sh --ssid Owrt_5G --password ...'
set -euo pipefail

SSID=''
PASSWORD=''
IFACE=wlan0

fail() { printf 'install-apollo-network: %s\n' "$1" >&2; exit 2; }
say() { printf '%s\n' "$*"; }

while [ $# -gt 0 ]; do
    case "$1" in
        --ssid) SSID="$2"; shift 2 ;;
        --password) PASSWORD="$2"; shift 2 ;;
        *) fail "unknown argument: $1" ;;
    esac
done
[ "$(id -u)" -eq 0 ] || fail 'must run as root on the device'

say '== interface name'
install -Dm644 /dev/stdin /etc/systemd/network/70-apollo-wifi.link <<'LINK'
# The QCA6390 comes up as wlan0 from the driver, but predictable naming renames
# it to wlp1s0 when it probes late.  Keep the name the profiles use.
[Match]
OriginalName=wlan0

[Link]
Name=wlan0
LINK
udevadm control --reload-rules
say "  /etc/systemd/network/70-apollo-wifi.link"

if [ -n "$SSID" ]; then
    say '== NetworkManager profile'
    [ -n "$PASSWORD" ] || fail '--password is required with --ssid'
    # No interface-name binding: the .link file already guarantees wlan0, and a
    # bound name would leave the profile unusable if the pin ever goes away.
    if nmcli -t -f NAME connection show | grep -Fxq "$SSID"; then
        nmcli connection modify "$SSID" \
            wifi.ssid "$SSID" wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PASSWORD" \
            ipv4.method auto ipv4.route-metric 600 ipv6.method auto \
            connection.autoconnect yes connection.interface-name ''
    else
        nmcli connection add type wifi con-name "$SSID" ssid "$SSID" \
            -- wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$PASSWORD" \
            ipv4.method auto ipv4.route-metric 600 ipv6.method auto \
            connection.autoconnect yes
    fi
    say "  $SSID: autoconnect on, DHCP"
    nmcli connection up "$SSID" ifname "$IFACE" 2>/dev/null || \
        say '  note: not in range yet; it will join on the next boot'
fi

say '== state'
nmcli -f DEVICE,STATE,CONNECTION device status | sed -n '1p;/wlan/p'
ip -4 route
