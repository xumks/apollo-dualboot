# Apollo shared boot

The shared image starts /dispatch as PID 1. The APOLLO_EARLY build of
apollo-menu returns 41 through 44 to the parent. Only 41 runs the existing
Lineage ramdisk /init. The default is the verified Omarchy init. Fastboot
and Recovery request a kernel restart with the target name. No boot or
misc writer is compiled into the early menu.

Install menu/early.conf under /etc/systemd/system/apollo-menu.service.d/
before testing. This suppresses the old late menu only on apollo.early=1.
The old image still runs its original menu and selecting Lineage there
can replace boot.

Build from the repository root on Linux with the pinned local backups.
Compile menu/apollo-menu.c on the phone with -DAPOLLO_EARLY -O2
-I/usr/include/libdrm -ldrm. Copy the executable as menu together with
libc.so.6, ld-linux-aarch64.so.1 and libdrm.so.2 (follow symlinks) into
artifacts/shared/early. Keep the generated images private.

    aarch64-linux-gnu-gcc -static -Os -s initramfs/dispatch.c -o artifacts/shared/dispatch
    python boot/build_shared.py

Run python boot/check_shared.py to verify the pinned release.
Require both temporary paths to work before installation. Verify that
Android reaches boot completion, unlocks user storage and retains SELinux
enforcement. Check the boot hash after each OS transition. Never accept
a format-data prompt. Keep the full verified preboot.img offline for rescue.

## Installed release

The release waits 20 seconds before defaulting to Omarchy. Use volume
up/down and power, or tap the same card twice. PID 1 limits the menu
process to 40 seconds. To switch, perform a normal reboot. Do not run
the legacy /usr/local/bin/apollo-menu manually. Android OTA, Magisk boot
patching or replacing boot may remove this selector.

- Image length 58363904 bytes
- Image SHA-256 1ed1fdf12767d9ae7c147738c47a5a4776e2725cce75f8e82700d405c8f34922
- Installed full boot SHA-256 c426c4af984af118ecbb6b1227d3cf011efd571b3a3455188147e5ca8ffdc9dc
- Original full boot SHA-256 d21c6100d8c61ab2ad2e90faade80a80489efc297ab8b2ea27973923d0efe18d
- Recovery SHA-256 4c764efb5e03ae758cb72e7cad55580cd48f34a296e11027c92f35f03dcb9359
- DTBO SHA-256 d9e1db27e039e73102cdc7e72546a88f3b72c2e86bf241f16999d3a7914843a1

## On-device checks after installation

- Fastboot reboot to the installed image, two taps on row 0, LineageOS 24.
- Normal Android reboot, two taps on row 1, Omarchy Hyprland and NCM active.
- Normal Omarchy reboot, no selection, Omarchy after the 20 second timeout.
- Normal Omarchy reboot, taps on row 0 at 5.900 and 6.196 seconds, Android
  boot completed, user 0 RUNNING_UNLOCKED, encrypted and SELinux Enforcing.
- Full boot, recovery and dtbo digests matched across transitions. No cold
  power cycle or menu-triggered rescue action was included in this run.

## Follow-up rescue and cold-start checks

- Normal LineageOS reboot, menu FASTBOOT. The bootloader answered product
  (apollo) and boot size (0x8000000) queries. A normal fastboot reboot
  returned to the selector.
- The operator selected RECOVERY and confirmed Lineage Recovery visually.
  Recovery ADB was unauthorized. Reboot system now returned to the selector.
  The kernel logged two taps on row 0 at 7.140 and 7.307 seconds. Android
  completed startup and unlocked user 0.
- With USB unplugged the operator shut down, waited, powered on and selected
  LineageOS. Android reported shutdown,userrequested during startup and a new
  boot ID. The selector started at 2.549 seconds and logged taps on row 0 at
  4.105 and 4.362 seconds. Android completed startup with user 0 unlocked and
  SELinux enforcing.
- Full SHA-256 values for boot, recovery and dtbo matched the installed
  release above before testing, after rescue and after the cold start.
  No flash, format or repartition commands were used.
