#!/system/bin/sh
# Compatibility wrapper: the old name now delegates to the managed tool, which
# also stashes the current boot image before overwriting the partition.
exec sh /data/adb/apollo/apollo-boot-menu.sh "$@"
