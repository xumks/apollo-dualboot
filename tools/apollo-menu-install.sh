#!/bin/sh
# Install an Apollo boot-menu image into the boot partition (Linux side).
#
# Use this after rebuilding the menu image (new kernel or initramfs) while
# running Omarchy.  It writes /boot/menu-boot.img, then reads the same byte
# range back and compares it, so a truncated write is reported instead of
# leaving an unbootable partition.
#
# Usage: apollo-menu-install [--image /boot/menu-boot.img] [--expect SHA256]
set -u

IMAGE=/boot/menu-boot.img
BOOT=/dev/disk/by-partlabel/boot
EXPECT=
SIDECAR=

while [ $# -gt 0 ]; do
    case $1 in
        --image) shift; IMAGE=${1:-} ;;
        --image=*) IMAGE=${1#--image=} ;;
        --expect) shift; EXPECT=${1:-} ;;
        --expect=*) EXPECT=${1#--expect=} ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
    shift
done

die() { echo "error: $*" >&2; exit 1; }
sha_of() { sha256sum "$1" | cut -d' ' -f1; }

[ "$(id -u)" = 0 ] || die "run as root"
[ -f "$IMAGE" ] || die "image not found: $IMAGE"
[ -b "$BOOT" ] || die "boot partition not found: $BOOT"

ACTUAL=$(sha_of "$IMAGE")
SIDECAR=$IMAGE.sha256
if [ -z "$EXPECT" ] && [ -f "$SIDECAR" ]; then
    EXPECT=$(cut -d' ' -f1 "$SIDECAR")
fi
if [ -n "$EXPECT" ] && [ "$ACTUAL" != "$EXPECT" ]; then
    die "image hash $ACTUAL does not match expected $EXPECT"
fi

SIZE=$(stat -c %s "$IMAGE")
PART=$(blockdev --getsize64 "$BOOT")
[ "$SIZE" -le "$PART" ] || die "image ($SIZE) is larger than the partition ($PART)"

echo "image   $ACTUAL ($SIZE bytes)"
echo "writing $IMAGE -> $BOOT"
dd if="$IMAGE" of="$BOOT" bs=1M conv=fsync 2>/dev/null || die "write failed"

if cmp -n "$SIZE" "$IMAGE" "$BOOT"; then
    echo "$ACTUAL  $IMAGE" > "$SIDECAR"
    echo "verified: boot partition now carries the menu image"
else
    die "read-back mismatch; the boot partition is NOT verified"
fi

echo "reboot to reach the menu"
