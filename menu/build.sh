#!/bin/sh
# Builds and installs the Apollo boot selector on the device itself.
#
# The selector links against the device's libdrm and includes the shared
# initramfs/chooser.h renderer, so it is compiled where those exist:
#
#   scp -r menu root@<device>:/root/
#   ssh root@<device> mkdir -p /root/initramfs
#   scp initramfs/chooser.h root@<device>:/root/initramfs/
#   ssh root@<device> 'sh /root/menu/build.sh'
#
# No partition is written; the caller enables apollo-menu.service separately.
set -eu
cd "$(dirname "$0")"
gcc -O2 -Wall -Wextra -I/usr/include/libdrm -o /usr/local/bin/apollo-menu apollo-menu.c -ldrm
ls -l /usr/local/bin/apollo-menu
