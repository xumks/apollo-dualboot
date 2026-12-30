#!/usr/bin/env bash
# Builds the ext4 root filesystem image for the linux partition (P4 root install).
#
# Runs inside the WSL2 Linux environment only: it needs mke2fs with -d, e2fsck,
# dumpe2fs and tar, and it must run as root so that the extracted Arch Linux ARM
# tree keeps its numeric ownership and permission bits when copied into the
# filesystem. It never touches a block device: everything goes into a regular
# file that is later encoded as an Android sparse image and flashed by hand.
set -euo pipefail

TARBALL='' OUTPUT='' UUID='' PARTUUID=''
LABEL='omarchy-root' HOSTNAME_VALUE='apollo' BLOCKS='29695995' INODES='1048576'
PARTITION_LBA='32505856'
STAGING='/var/tmp/apollo-rootfs-staging' REPORT='' PROBE='' AUTHKEY='' STATUS_MAP='' DIAGNOSTIC=0

fail() { printf 'build-rootfs-image: %s\n' "$1" >&2; exit 2; }

while [ $# -gt 0 ]; do
    case "$1" in
        --tarball) TARBALL="$2"; shift 2 ;;
        --output) OUTPUT="$2"; shift 2 ;;
        --uuid) UUID="$2"; shift 2 ;;
        --partuuid) PARTUUID="$2"; shift 2 ;;
        --label) LABEL="$2"; shift 2 ;;
        --hostname) HOSTNAME_VALUE="$2"; shift 2 ;;
        --blocks) BLOCKS="$2"; shift 2 ;;
        --inodes) INODES="$2"; shift 2 ;;
        --staging) STAGING="$2"; shift 2 ;;
        --report) REPORT="$2"; shift 2 ;;
        --probe-reboot) PROBE="$2"; shift 2 ;;
        --authorized-key) AUTHKEY="$2"; shift 2 ;;
        --status-map) STATUS_MAP="$2"; shift 2 ;;
        --diagnostic-init) DIAGNOSTIC=1; shift ;;
        *) fail "unknown argument: $1" ;;
    esac
done

[ -n "$TARBALL" ] && [ -n "$OUTPUT" ] && [ -n "$UUID" ] && [ -n "$PARTUUID" ] || \
    fail 'required: --tarball --output --uuid --partuuid'
[ "$(id -u)" -eq 0 ] || fail 'must run as root so ownership and setuid bits survive'
for tool in mke2fs e2fsck dumpe2fs debugfs tar sha256sum; do
    command -v "$tool" >/dev/null || fail "missing tool: $tool"
done
[ -f "$TARBALL" ] || fail "missing tarball: $TARBALL"
[[ "$UUID" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || fail 'bad --uuid'
[[ "$PARTUUID" =~ ^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$ ]] || fail 'bad --partuuid'
[[ "$BLOCKS" =~ ^[0-9]+$ ]] || fail 'bad --blocks'

printf '== staging %s\n' "$STAGING"
rm -rf "$STAGING"
mkdir -p "$STAGING"
tar -xzf "$TARBALL" -C "$STAGING" --numeric-owner --same-owner

[ -f "$STAGING/etc/os-release" ] || fail 'rootfs has no etc/os-release'
[ -x "$STAGING/sbin/init" ] || fail 'rootfs has no executable sbin/init'
[ -x "$STAGING/usr/lib/systemd/systemd" ] || fail 'rootfs has no systemd PID 1'

# The persistent initramfs hands over an already mounted /dev, /proc and /sys, so
# fstab only names the root device by PARTUUID; nothing is resolved by sdX order.
printf 'PARTUUID=%s / ext4 rw,relatime 0 1\n' "$PARTUUID" > "$STAGING/etc/fstab"
printf 'apollo\n' > "$STAGING/etc/hostname"
mkdir -p "$STAGING/etc/apollo"
printf 'installed-by=apollo-dualboot-p4\nroot=%s\nfilesystem=ext4\n' "$PARTUUID" \
    > "$STAGING/etc/apollo/INSTALL-ORIGIN"
chmod 644 "$STAGING/etc/apollo/INSTALL-ORIGIN"
printf '  fstab: %s\n' "$(cat "$STAGING/etc/fstab")"

# Optional one-shot probe: proves from the outside that the verified root was
# reached and that the root's own init manager started, because the phone then
# reboots well before the 180 s rescue window instead of staying silent.
if [ -n "$PROBE" ]; then
    [[ "$PROBE" =~ ^[0-9]+$ ]] || fail 'bad --probe-reboot'
    cat > "$STAGING/etc/systemd/system/apollo-probe.service" <<UNIT
[Unit]
Description=Apollo dualboot probe: reboot once the verified root is running
DefaultDependencies=no
After=local-fs.target
[Service]
Type=oneshot
ExecStart=/usr/bin/sleep $PROBE
ExecStart=/usr/bin/systemctl --no-block reboot
[Install]
WantedBy=sysinit.target
UNIT
    mkdir -p "$STAGING/etc/systemd/system/sysinit.target.wants"
    ln -sf /etc/systemd/system/apollo-probe.service \
        "$STAGING/etc/systemd/system/sysinit.target.wants/apollo-probe.service"
    printf '  probe: reboot after %ss\n' "$PROBE"
fi

# --- P5 observability over USB -------------------------------------------------
# This kernel has no serial console, no framebuffer console, no pstore and no
# radio driver, so USB NCM is the only channel that can carry anything out of the
# running system. The gadget values below are the ones already validated on this
# device with the temporary NCM profile: VID 0x0525, PID 0xa4a1, UDC a600000.dwc3,
# interface apncm0. No serial, storage, RNDIS or side channel is offered.
printf '== observability layer\n'
mkdir -p "$STAGING/usr/local/lib/apollo" "$STAGING/etc/systemd/network" \
         "$STAGING/etc/systemd/journald.conf.d" "$STAGING/etc/ssh/sshd_config.d" \
         "$STAGING/etc/systemd/system/multi-user.target.wants" \
         "$STAGING/etc/systemd/system/sysinit.target.wants" \
         "$STAGING/var/log/journal" "$STAGING/apollo" "$STAGING/root/.ssh"
chmod 700 "$STAGING/root/.ssh"

# Every step of the bind is traced into /apollo/gadget.bin, a preallocated file
# with a fixed block map, so a failed bind can still be read back from Android.
cat > "$STAGING/usr/local/lib/apollo/usb-gadget" <<'SH'
#!/bin/sh
# Binds the single reviewed NCM gadget so the phone shows up as a USB network
# adapter. Every value here was already exercised on this hardware.
set -u
G=/sys/kernel/config/usb_gadget/apollo
UDC=a600000.dwc3
TRACE=/apollo/gadget.txt
: > "$TRACE"
say() { printf '%s\n' "$*" >> "$TRACE"; }
finish() {
    dd if=/dev/zero of=/apollo/gadget.bin bs=1024 count=16 conv=notrunc status=none
    dd if="$TRACE" of=/apollo/gadget.bin conv=notrunc status=none
    exit "$1"
}
step() { say "failed: $1"; finish 1; }
say "start=$(date -u +%Y-%m-%dT%H:%M:%SZ) system=$(systemctl is-system-running 2>/dev/null)"
say "udc_list=$(ls /sys/class/udc 2>/dev/null | tr '\n' ' ')"
waited=0
while [ ! -e "/sys/class/udc/$UDC" ] && [ "$waited" -lt 120 ]; do
    sleep 1
    waited=$((waited + 1))
done
say "waited=${waited}s present=$([ -e "/sys/class/udc/$UDC" ] && echo yes || echo no)"
[ -e "/sys/class/udc/$UDC" ] || finish 0
if grep -q ' /sys/kernel/config configfs ' /proc/mounts; then
    say 'configfs already mounted'
else
    mount -t configfs configfs /sys/kernel/config || step 'mount configfs'
    say 'configfs mounted here'
fi
if [ -d "$G" ]; then
    printf '%s' '' > "$G/UDC" 2>/dev/null || true
    rm -f "$G/configs/c.1/ncm.usb0"
    rmdir "$G/configs/c.1/strings/0x409" "$G/configs/c.1" "$G/functions/ncm.usb0" \
          "$G/strings/0x409" "$G" 2>/dev/null || true
    say 'stale gadget removed'
fi
mkdir "$G" || step 'mkdir gadget'
printf '%s' '0x0525' > "$G/idVendor" || step idVendor
printf '%s' '0xa4a1' > "$G/idProduct" || step idProduct
printf '%s' '0x0200' > "$G/bcdUSB" || step bcdUSB
printf '%s' '0x0002' > "$G/bcdDevice" || step bcdDevice
printf '%s' '0x02' > "$G/bDeviceClass" || step bDeviceClass
printf '%s' '0x00' > "$G/bDeviceSubClass" || step bDeviceSubClass
printf '%s' '0x00' > "$G/bDeviceProtocol" || step bDeviceProtocol
# Configfs creates the parent groups when their owning object is created.
mkdir "$G/strings/0x409" || step 'mkdir strings'
printf '%s' 'apollo-dualboot' > "$G/strings/0x409/serialnumber" || step serialnumber
printf '%s' 'Apollo DualBoot' > "$G/strings/0x409/manufacturer" || step manufacturer
printf '%s' 'Apollo NCM console' > "$G/strings/0x409/product" || step product
mkdir "$G/configs/c.1" "$G/configs/c.1/strings/0x409" || \
    step 'mkdir config'
printf '%s' '100' > "$G/configs/c.1/MaxPower" || step MaxPower
printf '%s' 'NCM only' > "$G/configs/c.1/strings/0x409/configuration" || step configuration
mkdir "$G/functions/ncm.usb0" || step 'mkdir function'
printf '%s' '02:41:50:4f:4c:02' > "$G/functions/ncm.usb0/dev_addr" || step dev_addr
printf '%s' '02:41:50:4f:4c:01' > "$G/functions/ncm.usb0/host_addr" || step host_addr
printf '%s' 'apncm%d' > "$G/functions/ncm.usb0/ifname" || step ifname
ln -s "$G/functions/ncm.usb0" "$G/configs/c.1/ncm.usb0" || step 'link function'
say 'attributes written'
printf '%s' "$UDC" > "$G/UDC" || step 'bind UDC'
say "bound=$UDC state=$(cat "/sys/class/udc/$UDC/state" 2>/dev/null)"
waited=0
while [ ! -e /sys/class/net/apncm0 ] && [ "$waited" -lt 20 ]; do
    sleep 1
    waited=$((waited + 1))
done
if [ -e /sys/class/net/apncm0 ]; then
    ip link set apncm0 up || say 'link up failed'
    ip addr add 172.16.42.1/24 dev apncm0 || say 'address add failed'
    say "addr4=$(ip -o -4 addr show apncm0 2>/dev/null | awk '{print $4}')"
else
    say 'apncm0 never appeared'
fi
say "links=$(ls /sys/class/net 2>/dev/null | tr '\n' ' ')"
finish 0
SH
chmod 755 "$STAGING/usr/local/lib/apollo/usb-gadget"

# The status snapshot is the fallback channel: its blocks are allocated once at
# build time, so the same text can be read back from Android with dd even when
# the USB link or sshd never comes up.
cat > "$STAGING/usr/local/lib/apollo/status" <<'SH'
#!/bin/sh
# Records a compact snapshot twice: readable text for ssh, and the same bytes
# inside the preallocated file named by argument 1, whose block map was fixed
# when the image was built.
set -u
TARGET=${1:-/apollo/status-boot.bin}
snapshot() {
    printf 'boot=%s\n' "$(date -u +%Y-%m-%dT%H:%M:%SZ)"
    printf 'system=%s\n' "$(systemctl is-system-running 2>/dev/null)"
    printf 'kernel=%s\n' "$(uname -r)"
    printf 'root=%s\n' "$(findmnt -no SOURCE / 2>/dev/null)"
    printf 'udc=%s\n' "$(ls /sys/class/udc 2>/dev/null | tr '\n' ' ')"
    printf 'gadget=%s\n' "$(cat /sys/kernel/config/usb_gadget/apollo/UDC 2>/dev/null)"
    printf 'carrier=%s\n' "$(cat /sys/class/net/apncm0/carrier 2>/dev/null)"
    printf 'links=%s\n' "$(ls /sys/class/net 2>/dev/null | tr '\n' ' ')"
    printf 'addr4=%s\n' "$(ip -o -4 addr show 2>/dev/null | awk '{printf "%s=%s ", $2, $4}')"
    printf 'failed=%s\n' "$(systemctl --failed --plain --no-legend 2>/dev/null | tr '\n' ';')"
}
snapshot > /apollo/status.txt
dd if=/dev/zero of="$TARGET" bs=1024 count=16 conv=notrunc status=none
dd if=/apollo/status.txt of="$TARGET" conv=notrunc status=none
SH
chmod 755 "$STAGING/usr/local/lib/apollo/status"
# Each probe file needs real, committed blocks: an all-zero file becomes a hole in
# mke2fs -d and would have no fixed block map to read back from Android.
for probe in gadget status-early status-boot; do
    { printf 'apollo %s probe placeholder, overwritten in place\n' "$probe"
      head -c 16384 /dev/zero | tr '\0' '.'; } | head -c 16384 > "$STAGING/apollo/$probe.bin"
    [ "$(stat -c %s "$STAGING/apollo/$probe.bin")" = 16384 ] || fail "$probe placeholder size"
    chmod 644 "$STAGING/apollo/$probe.bin"
done
head -c 16384 /dev/zero > "$STAGING/apollo/status.txt"
chmod 644 "$STAGING/apollo/status.txt"

cat > "$STAGING/etc/systemd/system/apollo-usb-gadget.service" <<'UNIT'
[Unit]
Description=Apollo dualboot USB NCM console gadget
DefaultDependencies=no
After=local-fs.target sys-kernel-config.mount
Wants=sys-kernel-config.mount
Before=systemd-networkd.service network.target
[Service]
Type=oneshot
RemainAfterExit=yes
ExecStart=/usr/local/lib/apollo/usb-gadget
[Install]
WantedBy=sysinit.target
UNIT

cat > "$STAGING/etc/systemd/system/apollo-status.service" <<'UNIT'
[Unit]
Description=Apollo dualboot boot status snapshot
After=apollo-usb-gadget.service
Wants=apollo-usb-gadget.service
[Service]
Type=oneshot
ExecStart=/usr/local/lib/apollo/status /apollo/status-boot.bin
[Install]
WantedBy=multi-user.target
UNIT

cat > "$STAGING/etc/systemd/system/apollo-status-early.service" <<'UNIT'
[Unit]
Description=Apollo dualboot early status snapshot
DefaultDependencies=no
After=local-fs.target apollo-usb-gadget.service
Wants=apollo-usb-gadget.service
[Service]
Type=oneshot
ExecStart=/usr/local/lib/apollo/status /apollo/status-early.bin
[Install]
WantedBy=sysinit.target
UNIT

cat > "$STAGING/etc/systemd/network/10-apollo-usb.network" <<'NET'
[Match]
Name=apncm*
[Network]
Address=172.16.42.1/24
LinkLocalAddressing=ipv6
IPv6AcceptRA=no
[Link]
RequiredForOnline=no
NET

cat > "$STAGING/etc/systemd/journald.conf.d/10-persistent.conf" <<'CONF'
[Journal]
Storage=persistent
CONF

ln -sf /etc/systemd/system/apollo-usb-gadget.service \
    "$STAGING/etc/systemd/system/sysinit.target.wants/apollo-usb-gadget.service"
ln -sf /etc/systemd/system/apollo-status-early.service \
    "$STAGING/etc/systemd/system/sysinit.target.wants/apollo-status-early.service"
ln -sf /etc/systemd/system/apollo-status.service \
    "$STAGING/etc/systemd/system/multi-user.target.wants/apollo-status.service"
ln -sf /usr/lib/systemd/system/systemd-networkd.service \
    "$STAGING/etc/systemd/system/multi-user.target.wants/systemd-networkd.service"
# The Arch Linux ARM tarball ships no default.target; adding one aimed the boot at
# multi-user.target and the machine then never reached sysinit, so the whole
# observability layer stayed dormant. The layer is therefore built to live entirely
# in sysinit and no default.target is installed.
[ -e "$STAGING/usr/lib/systemd/system/multi-user.target" ] || fail 'multi-user.target missing'
printf '  gadget: NCM 0x0525/0xa4a1 on a600000.dwc3, 172.16.42.1/24 (sysinit)\n'
printf '  default.target: deliberately not installed\n'

if [ -n "$AUTHKEY" ]; then
    [ -f "$AUTHKEY" ] || fail "missing --authorized-key file: $AUTHKEY"
    [ -x "$STAGING/usr/bin/sshd" ] || fail 'rootfs has no openssh server'
    grep -q '^Include /etc/ssh/sshd_config.d/\*\.conf' "$STAGING/etc/ssh/sshd_config" || \
        fail 'sshd_config does not include sshd_config.d'
    install -m 600 -o 0 -g 0 "$AUTHKEY" "$STAGING/root/.ssh/authorized_keys"
    cat > "$STAGING/etc/ssh/sshd_config.d/10-apollo.conf" <<'CONF'
PermitRootLogin prohibit-password
PasswordAuthentication no
KbdInteractiveAuthentication no
CONF
    chmod 644 "$STAGING/etc/ssh/sshd_config.d/10-apollo.conf"
    ln -sf /usr/lib/systemd/system/sshd.service \
        "$STAGING/etc/systemd/system/multi-user.target.wants/sshd.service"
    # sshd is also started directly from sysinit, because multi-user.target is not
    # reached on this device and the USB link is useless without a listener.
    cat > "$STAGING/etc/systemd/system/apollo-sshd.service" <<'UNIT'
[Unit]
Description=Apollo dualboot sshd on the USB NCM link
DefaultDependencies=no
After=local-fs.target apollo-usb-gadget.service
Wants=apollo-usb-gadget.service
[Service]
Type=simple
RuntimeDirectory=sshd
RuntimeDirectoryMode=0755
ExecStartPre=/usr/bin/ssh-keygen -A
ExecStart=/usr/bin/sshd -D -e
[Install]
WantedBy=sysinit.target
UNIT
    ln -sf /etc/systemd/system/apollo-sshd.service \
        "$STAGING/etc/systemd/system/sysinit.target.wants/apollo-sshd.service"
    printf '  sshd: root login with the supplied public key only (sysinit)\n'
else
    printf '  sshd: skipped (no --authorized-key); only the block status probe works\n'
fi

FILES=$(find "$STAGING" -xdev | wc -l)
printf '== %s entries staged\n' "$FILES"

# Diagnostic mode replaces /sbin/init once with a script that collects the facts
# we cannot otherwise see (USB controller list, whether systemd can even build its
# multi-user transaction, kernel messages), stores them in the preallocated probe
# block and reboots. It is a one-shot instrument, not a boot path.
if [ "$DIAGNOSTIC" -eq 1 ]; then
    rm -f "$STAGING/sbin/init"
    cat > "$STAGING/sbin/init" <<'SH'
#!/bin/bash
# One-shot diagnostic PID 1: gathers evidence, writes it into the fixed probe file
# and returns to Android. Nothing is repaired or installed here.
exec > /apollo/diag.txt 2>&1
echo "== uname"
uname -a
echo "== machine-id present: $([ -s /etc/machine-id ] && echo yes || echo no)"
echo "== udc"; ls /sys/class/udc 2>&1
echo "== net"; ls /sys/class/net 2>&1
echo "== mounts"; sed -n '1,12p' /proc/mounts
echo "== systemd --test multi-user"
timeout 60 /usr/lib/systemd/systemd --test --system --unit=multi-user.target 2>&1 | sed -n '1,45p'
echo "== systemd --test sysinit"
timeout 60 /usr/lib/systemd/systemd --test --system --unit=sysinit.target 2>&1 | sed -n '1,25p'
echo "== dmesg tail"
dmesg 2>&1 | tail -50
sync
dd if=/dev/zero of=/apollo/status-early.bin bs=1024 count=16 conv=notrunc status=none
dd if=/apollo/diag.txt of=/apollo/status-early.bin conv=notrunc status=none
sync
/bin/reboot -f
sleep 30
SH
    chmod 755 "$STAGING/sbin/init"
    printf '  DIAGNOSTIC init installed at /sbin/init (one shot; replaces systemd)\n'
fi

printf '== mke2fs (%s blocks of 4096)\n' "$BLOCKS"
rm -f "$OUTPUT"
mkdir -p "$(dirname "$OUTPUT")"
mke2fs -q -t ext4 -b 4096 -L "$LABEL" -U "$UUID" -N "$INODES" -O ^orphan_file \
       -E root_owner=0:0,lazy_itable_init=0,lazy_journal_init=0 \
       -d "$STAGING" "$OUTPUT" "$BLOCKS"

printf '== e2fsck\n'
e2fsck -fn "$OUTPUT" | tail -4
FEATURES=$(dumpe2fs -h "$OUTPUT" 2>/dev/null | sed -n 's/^Filesystem features: *//p')
REPORTED_UUID=$(dumpe2fs -h "$OUTPUT" 2>/dev/null | sed -n 's/^Filesystem UUID: *//p')
REPORTED_LABEL=$(dumpe2fs -h "$OUTPUT" 2>/dev/null | sed -n 's/^Filesystem volume name: *//p')
REPORTED_BLOCKS=$(dumpe2fs -h "$OUTPUT" 2>/dev/null | sed -n 's/^Block count: *//p')
[ "$REPORTED_UUID" = "$UUID" ] || fail "image UUID $REPORTED_UUID differs from --uuid"
[ "$REPORTED_LABEL" = "$LABEL" ] || fail "image label $REPORTED_LABEL differs from --label"
[ "$REPORTED_BLOCKS" = "$BLOCKS" ] || fail "image block count $REPORTED_BLOCKS differs from --blocks"
case " $FEATURES " in *' orphan_file '*) fail 'orphan_file is still enabled' ;; esac
case " $FEATURES " in *' extent '*) ;; *) fail 'extent feature missing' ;; esac
case " $FEATURES " in *' 64bit '*) ;; *) fail '64bit feature missing' ;; esac
case " $FEATURES " in *' metadata_csum '*) ;; *) fail 'metadata_csum feature missing' ;; esac
INODES_USED=$(dumpe2fs -h "$OUTPUT" 2>/dev/null | sed -n 's/^Inode count: *//p')
BYTES=$(stat -c %s "$OUTPUT")
[ "$BYTES" = "$((BLOCKS * 4096))" ] || fail "image size $BYTES differs from blocks*4096"
SHA=$(sha256sum "$OUTPUT" | cut -d' ' -f1)

# Each probe file keeps the same blocks for the life of this image, so the maps
# are recorded here and used to read the snapshots straight off the partition from
# Android when the USB channel never comes up.
STATUS_JSON='null'
if [ -n "$STATUS_MAP" ]; then
    STATUS_JSON='['
    MAP_FILE='{"probes": {'
    first=1
    for probe in gadget status-early status-boot; do
        FILE="/apollo/$probe.bin"
        MAP=$(debugfs -R "blocks $FILE" "$OUTPUT" 2>/dev/null | tr '\n' ' ' | tr -s ' ')
        case "$MAP" in *[!0-9\ ]*|'') fail "cannot read the block map of $FILE: $MAP" ;; esac
        COUNT=$(printf '%s\n' $MAP | wc -l)
        [ "$COUNT" -eq 4 ] || fail "$FILE uses $COUNT blocks instead of 4"
        BLOCK_LIST=$(printf '%s\n' $MAP | awk '{printf "%s%s", sep, $1; sep=", "}')
        LBA_LIST=$(printf '%s\n' $MAP | awk -v base="$PARTITION_LBA" '{printf "%s%d", sep, base + $1*8; sep=", "}')
        case "$STATUS_JSON" in '[') ;; *) STATUS_JSON="$STATUS_JSON, " ;; esac
        STATUS_JSON="$STATUS_JSON{\"file\": \"$FILE\", \"bytes\": 16384, \"ext4_blocks\": [$BLOCK_LIST], \"partition_lba\": [$LBA_LIST]}"
        if [ "$first" -eq 0 ]; then MAP_FILE="$MAP_FILE, "; fi
        first=0
        MAP_FILE="$MAP_FILE\"$probe\": {\"ext4_blocks\": [$BLOCK_LIST], \"partition_lba\": [$LBA_LIST]}"
        printf '== %s blocks %s -> LBA %s\n' "$FILE" "$BLOCK_LIST" "$LBA_LIST"
    done
    STATUS_JSON="$STATUS_JSON]"
    MAP_FILE="$MAP_FILE}, \"partition_start_lba\": $PARTITION_LBA}"
    mkdir -p "$(dirname "$STATUS_MAP")"
    printf '%s\n' "$MAP_FILE" > "$STATUS_MAP"
fi

if [ -n "$REPORT" ]; then
    mkdir -p "$(dirname "$REPORT")"
    cat > "$REPORT" <<JSON
{
  "schema": 1,
  "role": "p4-rootfs-ext4-image",
  "source_tarball": "$(basename "$TARBALL")",
  "source_tarball_sha256": "$(sha256sum "$TARBALL" | cut -d' ' -f1)",
  "output": "$(basename "$OUTPUT")",
  "output_sha256": "$SHA",
  "output_bytes": $BYTES,
  "blocks": $BLOCKS,
  "block_size": 4096,
  "label": "$REPORTED_LABEL",
  "uuid": "$REPORTED_UUID",
  "root_partuuid": "$PARTUUID",
  "inode_capacity": $INODES_USED,
  "staged_entries": $FILES,
  "probe_reboot_seconds": ${PROBE:-null},
  "observability": {"usb_ncm": true, "usb_vid": "0x0525", "usb_pid": "0xa4a1",
    "udc": "a600000.dwc3", "ipv4": "172.16.42.1/24",
    "sshd_public_key_login": $(if [ -n "$AUTHKEY" ]; then echo true; else echo false; fi),
    "journald_persistent": true, "probes": $STATUS_JSON},
  "features": "$FEATURES",
  "e2fsck_clean": true,
  "device_commands_run": false,
  "runtime_validated": false
}
JSON
    printf '== report %s\n' "$REPORT"
fi
printf '== %s bytes, sha256 %s\n' "$BYTES" "$SHA"
printf 'Image built offline. Nothing was written to the phone.\n'
