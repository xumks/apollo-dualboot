#!/system/bin/sh
# Apollo dual-boot: put the Omarchy/LineageOS boot menu back after a LineageOS
# OTA or a Magisk boot patch has overwritten the boot partition.
#
# The menu image itself cannot boot LineageOS: it only knows how to write an
# image back into the boot partition.  So before the menu is restored, whatever
# is in the boot partition right now (fresh OTA boot, Magisk-patched boot, ...)
# is copied to two places:
#
#   /data/adb/apollo/lineage-boot.img      kept for this side / for rollback
#   <linux>/boot/android/boot.img          the copy the menu actually writes back
#
# <linux> is the ext4 partition of the persistent Omarchy system; Android can
# mount it read/write, which is why this tool can update both sides in one run.
#
# Usage (root):
#   sh /data/apollo/apollo-boot-menu.sh              # stash + restore + reboot
#   sh /data/apollo/apollo-boot-menu.sh --no-reboot  # stash + restore, stay
#   sh /data/apollo/apollo-boot-menu.sh --stash-only # only capture current boot
#   sh /data/apollo/apollo-boot-menu.sh --status     # report, change nothing
#
# Options:
#   --menu IMG        menu image (default /data/apollo/menu-boot.img)
#   --expect SHA      expected sha256 of the menu image (default: the value
#                     recorded below, i.e. the image validated on 2026-12-31)
#   --force           continue even if the menu image hash is unexpected
set -u

BOOT=/dev/block/by-name/boot
LINUX_DEV=/dev/block/by-name/linux
LINUX_MNT=/mnt/apollo
MENU_DEFAULT=/data/adb/apollo/menu-boot.img
MENU_FALLBACK="/data/apollo/menu-boot.img /data/apollo/omarchy-boot.img"
STASH=/data/adb/apollo/lineage-boot.img
LOG=/data/adb/apollo/boot-menu.log
# sha256 of the menu image verified on the device (four-entry menu, 8 s, Omarchy default)
EXPECT_DEFAULT=b30d784cd4ebb50bc251716994ecfb864032d69cb4034cbbd0348e23fa84acfa

MODE=restore
MENU=
EXPECT=$EXPECT_DEFAULT
FORCE=0

while [ $# -gt 0 ]; do
    case $1 in
        --no-reboot) MODE=noreboot ;;
        --stash-only) MODE=stash ;;
        --status) MODE=status ;;
        --force) FORCE=1 ;;
        --menu) shift; MENU=${1:-} ;;
        --menu=*) MENU=${1#--menu=} ;;
        --expect) shift; EXPECT=${1:-} ;;
        --expect=*) EXPECT=${1#--expect=} ;;
        *) echo "unknown argument: $1" >&2; exit 2 ;;
    esac
    shift
done

log() { echo "$*" | tee -a "$LOG" >/dev/null; echo "$*"; }
die() { log "error: $*"; [ -n "${MOUNTED:-}" ] && umount "$LINUX_MNT" 2>/dev/null; exit 1; }
sha_file() { sha256sum "$1" | cut -d' ' -f1; }
sha_boot() { dd if="$BOOT" bs=1048576 2>/dev/null | sha256sum | cut -d' ' -f1; }
size_of() { stat -c %s "$1"; }

[ "$(id -u)" = 0 ] || die "run as root (su -c 'sh $0')"
mkdir -p /data/adb/apollo

if [ -z "$MENU" ]; then
    if [ -f "$MENU_DEFAULT" ]; then MENU=$MENU_DEFAULT
    else
        for candidate in $MENU_FALLBACK; do
            [ -f "$candidate" ] && { MENU=$candidate; break; }
        done
    fi
fi

status() {
    echo "boot partition : $(sha_boot)"
    if [ -n "$MENU" ] && [ -f "$MENU" ]; then
        echo "menu image     : $(sha_file "$MENU")  ($MENU)"
    else
        echo "menu image     : missing"
    fi
    if [ -f "$STASH" ]; then
        echo "lineage stash  : $(sha_file "$STASH")  ($STASH)"
    else
        echo "lineage stash  : missing"
    fi
    mkdir -p "$LINUX_MNT"
    if mount -t ext4 -o ro "$LINUX_DEV" "$LINUX_MNT" 2>/dev/null; then
        if [ -f "$LINUX_MNT/boot/android/boot.img" ]; then
            echo "linux chainload: $(sha_file "$LINUX_MNT/boot/android/boot.img")"
        else
            echo "linux chainload: missing"
        fi
        umount "$LINUX_MNT"
    else
        echo "linux chainload: cannot mount $LINUX_DEV"
    fi
    echo "android build  : $(getprop ro.lineage.version) / $(getprop ro.build.version.incremental)"
    if [ -x /debug_ramdisk/magisk ] || [ -x /product/bin/magisk ]; then
        echo "magisk         : $(magisk -V 2>/dev/null || echo present)"
    else
        echo "magisk         : not installed"
    fi
}

if [ "$MODE" = status ]; then status; exit 0; fi

[ -f "$MENU" ] || die "menu image not found (use --menu)"
MENU_SHA=$(sha_file "$MENU")
if [ "$MENU_SHA" != "$EXPECT" ] && [ "$FORCE" != 1 ]; then
    die "menu image hash $MENU_SHA does not match the validated $EXPECT (use --force to override)"
fi
MENU_SIZE=$(size_of "$MENU")
log "menu image $MENU_SHA ($MENU_SIZE bytes)"

CUR=$(sha_boot)
log "current boot $CUR"

stash_current() {
    log "stashing current boot -> $STASH"
    dd if="$BOOT" of="$STASH" bs=1048576 2>/dev/null || die "cannot dump boot partition"
    sync
    [ "$(sha_file "$STASH")" = "$CUR" ] || die "stash read-back mismatch"
    mkdir -p "$LINUX_MNT"
    mount -t ext4 -o rw "$LINUX_DEV" "$LINUX_MNT" 2>/dev/null || die "cannot mount the linux partition"
    MOUNTED=1
    mkdir -p "$LINUX_MNT/boot/android"
    cp -f "$STASH" "$LINUX_MNT/boot/android/boot.img" || die "cannot copy the stash into the linux partition"
    sync
    [ "$(sha_file "$LINUX_MNT/boot/android/boot.img")" = "$CUR" ] || die "linux copy read-back mismatch"
    umount "$LINUX_MNT"; MOUNTED=
    log "lineage image updated in /boot/android/boot.img"
}

if [ "$CUR" = "$MENU_SHA" ] && [ "$(size_of "$BOOT")" -ge "$MENU_SIZE" ] && cmp -n "$MENU_SIZE" "$MENU" "$BOOT" 2>/dev/null; then
    log "menu already installed in the boot partition; nothing to restore"
    if [ ! -f "$STASH" ]; then
        log "note: no stash yet; run --stash-only while LineageOS is the active boot"
    fi
    exit 0
fi

stash_current
[ "$MODE" = stash ] && { log "stash only; boot partition untouched"; exit 0; }

log "writing menu image into the boot partition"
dd if="$MENU" of="$BOOT" bs=1048576 2>/dev/null || die "cannot write the boot partition"
sync
if ! cmp -n "$MENU_SIZE" "$MENU" "$BOOT" 2>/dev/null; then
    log "read-back mismatch, putting the previous image back"
    dd if="$STASH" of="$BOOT" bs=1048576 2>/dev/null
    sync
    die "menu write failed; boot partition rolled back to the previous image"
fi
log "menu installed and verified"

if [ "$MODE" = noreboot ]; then
    log "done; reboot to reach the menu"
    exit 0
fi
log "rebooting"
reboot
