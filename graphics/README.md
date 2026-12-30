# Graphics validation

The [G3 live report](../docs/kms-g3-live.md) covers the standalone Vulkan compute
and KMS animation. Build it under WSL with `python3 graphics/build_kms.py --g3`
using glslangValidator, spirv-val and host Lavapipe alongside the cross-toolchain.
The G3 image runs a real display test automatically if booted. It uses the existing
KMS worker protocol and the independent 180-second timer. The observer profile is
`monitor_kms.py --kms-mode g3 --observe-auto-return` with the device serial.

## Earlier query and offscreen builds

This directory builds an incremental RAM-only graphics experiment. It produces
query-only and offscreen boot candidates, but never launches them or installs a
graphics stack on the phone. Current results are in
[graphics-build-validation.json](../docs/graphics-build-validation.json).

Read [the review](../docs/graphics-temporary-validation.md) and
[the staged plan](validation-plan.json) before implementing a new initramfs profile.
The tested NCM/180-second-return image is preserved separately and is not modified
by these build tools.

## Inputs and offline build

The original kernel archive must match `../kernel/source-lock.json`. Run:

```powershell
python graphics/prepare_sources.py
```

This verifies the archive and stages only the 17 locked graphics source/header
files under the ignored `local/upstream/graphics-kernel-review` directory. Mesa's
five reviewed source/header files must independently match `mesa-source-lock.json`.
The complete locked Mesa archive is now described by `mesa-archive-lock.json`.
The target sysroot is extracted from the exact arm64 packages recorded in
`runtime-dependencies-lock.json`, under the separate WSL build cache.

`collect_baseline.py --serial SERIAL` is a separate, explicitly read-only ADB
collector. It requires an already authorized root adbd and captures fixed graphics
metadata and seven existing GPU firmware files. It never changes root state, boots
an image, writes phone files or changes partitions. Restore ordinary adbd in the
calling workflow. Current captured inputs are retained locally in
`artifacts/graphics-review`; firmware bytes are not committed.

Run native host tests under Linux/WSL. Device-access entry points are compiled out:

```bash
python3 graphics/run_host_tests.py
```

Then on Windows, use the existing pinned NDK Clang 28.2.13676358 executable:

```powershell
python graphics/build_review.py --clang C:\development\Android\sdk\ndk\28.2.13676358\toolchains\llvm\prebuilt\windows-x86_64\bin\clang.exe
```

Outputs under `artifacts/graphics-review`:

- `graphics-query-UNTESTED`: static AArch64 query helper, not executed on the phone.
- `vulkan-offscreen-UNLINKED.o`: compiled source only, requires a future reviewed runtime.
- `firmware-fragment-NOT-A-BOOT-IMAGE.cpio.gz`: an exact firmware-only RAM archive.
- `host-tests.json` and `build-review.json`: ABI, source hashes and offline evidence.

The build also updates `docs/graphics-review.json`. The helper's NDK/bionic static
executable does not establish that a future glibc-based Mesa runtime is compatible;
its loader and complete dependency closure need their own build and inspection.

The tested NCM-only image remains unchanged. Its strict archive validator continues
to reject added graphics files. The separate `profile.py` validates an exact
graphics allowlist; the common unpacker retains its 16 MiB default limit, with an
explicit 32 MiB expanded limit used only for the larger graphics profile.

## Runtime and integrated candidates

The WSL host requires the AArch64 GCC/G++ cross compiler and binutils, Ninja,
pkg-config, Mako, PLY, Python packaging/YAML, glslangValidator and QEMU user-mode.
Exact cross-tool versions and hashes are in `native-toolchain-record.json`.
`prepare_tools.py` verifies and installs only the pinned Meson wheel into the cache;
it does not change the phone or install a system-wide Python package.

From the repository root under WSL:

```bash
python3 graphics/prepare_tools.py
python3 graphics/build_runtime.py --stage deps
python3 graphics/build_runtime.py --stage source
python3 graphics/build_runtime.py --stage configure
python3 graphics/build_runtime.py --stage compile
python3 graphics/bundle_runtime.py
python3 graphics/test_integration.py
```

The complete Mesa archive must already be present under `local/upstream` and match
its lock. The source stage verifies its SHA-256 and the previously reviewed files.
The dependency stage uses isolated signed Ubuntu arm64 repository indexes and exact
versions once locked; it extracts .deb packages into a sysroot, without installing
them into the host or phone. Keep the local archives for later reproduction.

Turnip is built from the fixed Mesa source without source patches. The Vulkan loader
and supporting libraries are the locked Ubuntu arm64 binary packages, not claimed
as locally source-built. `bundle_runtime.py` checks every ELF's architecture, NX
stack, absence of host RPATH and complete interpreter/DT_NEEDED closure. Its host-only
QEMU userspace check confirms actual Turnip loading and the expected missing-KGSL
device error; it does not execute a boot image or validate a GPU.

On Windows, after integration tests:

```powershell
python graphics/profile.py --clang C:\development\Android\sdk\ndk\28.2.13676358\toolchains\llvm\prebuilt\windows-x86_64\bin\clang.exe --limit 2
python graphics/profile.py --clang C:\development\Android\sdk\ndk\28.2.13676358\toolchains\llvm\prebuilt\windows-x86_64\bin\clang.exe --limit 3
python graphics/build_candidate.py --limit 2
python graphics/build_candidate.py --limit 3
```

Run `python3 graphics/test_arm64_guard.py` under WSL, then
`python graphics/verify_offline.py --clang <same-clang-path>` on Windows. The latter
rebuilds PID1/initramfs/images using the same locked libraries and requires identical
image hashes. It does not claim a second independent full Mesa compiler reproduction.

`--limit 2` creates the query-only candidate; `--limit 3` adds the GPU offscreen test.
Both keep NCM, the 180-second parent deadline and the original DTB/DTBO. The larger
ramdisk is checked against the compressed and expanded original Recovery envelope;
this is not proof of ABL runtime relocation. Neither candidate changes a display mode.

For a later separately authorized live experiment, `monitor_results.py` reads
`/status` and cached `/graphics` results. It never boots or flashes anything and
defaults to issuing no return request. The optional `--return-after-results`
requests the existing fixed return endpoint. Complete Android return and eight
partition hashes must still be checked independently.
