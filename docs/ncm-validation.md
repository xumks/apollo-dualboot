# Temporary NCM validation

Status: temporary Linux boot, NCM status, complete HTTP return acknowledgment,
and independent 180-second automatic return have been verified. Both exit tests
returned to fully booted LineageOS; eight startup-partition hashes matched before
and after each test. See `ncm-exit-live-validation.json`. The earlier experiment
is retained in `ncm-live-validation.json`.

The separate validation profile preserves the original review sources and image.
Its kernel disables internal block-storage drivers. It uses the original DTB bundle
and leaves the installed dtbo partition unchanged. No flash or partition operation
is part of this procedure.

The validation image is 55,730,176 bytes; SHA-256:
`c5911daa31a86a85e70850b186e7b003c4bdcb9332aef8d93a44b38370815415`.
The earlier image and build evidence remain locally in `artifacts/ncm-validation-v1`.
It is not an installation image and provides no dual-boot menu.

## Communication and exit

The NCM-only gadget binds the previously observed `a600000.dwc3` controller.
Lab IDs 0525:a4a1 follow the donated CDC Ethernet-only IDs in the pinned kernel's
`drivers/usb/gadget/legacy/ncm.c`; they are not a product-specific allocation.
The host-side MAC is `02:41:50:4f:4c:01`.

The RAM-only PID1 serves IPv6 link-local `fe80::a11:0:0:2`, TCP 8080:

- `GET /status` reports the kernel, boot ID, RAM root, empty block inventory and remaining time.
- `POST /return` acknowledges the request, finishes the HTTP stream, waits for peer
  closure with a bounded timeout, then unbinds USB and attempts a normal reboot.

No shell, SSH, executable upload or arbitrary file access is provided. The Windows
monitor uses the dedicated adapter's IPv6 scope; it changes no host IP, DNS, route
or firewall setting.

PID1 attempts a normal reboot after 180 seconds, including setup-denial paths.
The independent live test used only GET, sampled the countdown from 177 to 0,
and observed fully booted LineageOS approximately 212 seconds after the host
monitor started. This includes USB enumeration and Android boot time; the timer
itself starts in PID1. No POST return request was sent in this test.
This is best effort: a kernel hang or blocked kernel operation can prevent it.
Physical access to the power button and a connected USB cable are required.

## Offline evidence

The AArch64 init executable is statically linked with no interpreter or executable
stack. Native host protocol tests compile out actual reboot and check PID1 refusal,
status, fragmented requests, unknown paths, return acknowledgment and HTTP lengths.
All 51 Python tests pass, including rejection of wrong UDC values, permissive gate
files, shell-enabled policy, extra executables and block-device nodes. The timeout
observer has a regression test that verifies it only issues GET and never POST.
AOSP unpacking independently matches all packaged components. These checks do not
establish hardware behavior by themselves; live evidence is recorded separately.
Display output and GPU acceleration have not been validated.

## Live procedure

After physical availability is confirmed, capture the eight backed-up partition
hashes and require agreement. Use only `fastboot boot` for this candidate. Observe
NCM status, request return, confirm normal LineageOS boot, compare the eight hashes
again, and restore non-root adbd. Separately, `monitor_ncm.py --mode timeout`
observes status until Android returns without sending a return request. The default
`--mode request` checks the explicit return acknowledgment. If automatic return fails, recover with physical
keys; do not flash an image as a fallback. Record success or failure separately
from offline checks. Early firmware/PMIC state effects are not ruled out by block
driver disabling or partition hashes.
