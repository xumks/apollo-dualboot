"""Linux host only: build the Phase A persistent (storage-enabled) kernel.

Reuses the pinned source commit and pinned Clang of the RAM review candidate,
but resolves the *baseline* storage-enabled configuration instead of the
storage-disabled fragment. Writes only to the host cache and artifacts/.

No device tools, no image packaging, no target execution.
"""
import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'kernel'))
from prepare_kernel import parse_config, sha, unpack_locked
from audit_sources import audit

WORK = Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532'
BASELINE = ROOT/'kernel/configs/apollo-lineage-baseline.config'
FRAGMENT = ROOT/'kernel/configs/persistent-fragment.config'
SAVED = ROOT/'artifacts/kernel-persistent'

# Boot-critical capabilities the persistent image cannot survive without.
REQUIRED_BUILTIN = (
    'CONFIG_BLK_DEV_INITRD', 'CONFIG_RD_GZIP', 'CONFIG_BINFMT_ELF',
    'CONFIG_PROC_FS', 'CONFIG_SYSFS', 'CONFIG_TMPFS',
    'CONFIG_EXT4_FS', 'CONFIG_JBD2', 'CONFIG_SCSI', 'CONFIG_BLK_DEV_SD',
    'CONFIG_SCSI_UFSHCD', 'CONFIG_SCSI_UFS_QCOM', 'CONFIG_PHY_QCOM_UFS',
    'CONFIG_BLK_DEV_LOOP', 'CONFIG_BLK_DEV_DM', 'CONFIG_DM_CRYPT',
    'CONFIG_NET', 'CONFIG_INET', 'CONFIG_CONFIGFS_FS',
    'CONFIG_USB_GADGET', 'CONFIG_USB_DWC3', 'CONFIG_USB_U_ETHER',
    'CONFIG_USB_F_NCM', 'CONFIG_USB_CONFIGFS_NCM',
    # systemd userspace prerequisites
    'CONFIG_DEVTMPFS', 'CONFIG_DEVTMPFS_MOUNT', 'CONFIG_FHANDLE',
    'CONFIG_CGROUP_PIDS', 'CONFIG_CGROUP_DEVICE',
    'CONFIG_PID_NS', 'CONFIG_IPC_NS', 'CONFIG_SYSVIPC',
    # on-screen kernel log (no serial, no pstore on this device)
    'CONFIG_VT', 'CONFIG_VT_CONSOLE', 'CONFIG_FB', 'CONFIG_FRAMEBUFFER_CONSOLE',
    'CONFIG_DRM_FBDEV_EMULATION',
)
# Deliberate, non-functional divergence from the baseline configuration.
# CONFIG_CC_VERSION_TEXT records the already locked toolchain build number
# difference (15071444 on the phone vs 15682573 for the fixed snapshot).
ALLOWED_CHANGES = {'CONFIG_LOCALVERSION', 'CONFIG_LOCALVERSION_AUTO', 'CONFIG_CC_VERSION_TEXT'} | {
    'CONFIG_DEVTMPFS', 'CONFIG_DEVTMPFS_MOUNT', 'CONFIG_FHANDLE',
    'CONFIG_CGROUP_PIDS', 'CONFIG_CGROUP_DEVICE',
    'CONFIG_PID_NS', 'CONFIG_IPC_NS', 'CONFIG_SYSVIPC',
    'CONFIG_VT', 'CONFIG_VT_CONSOLE', 'CONFIG_FB', 'CONFIG_FRAMEBUFFER_CONSOLE',
    'CONFIG_DRM_FBDEV_EMULATION',
    # The boot menu hands control back to the untouched LineageOS boot payload
    # with kexec, so the permanent kernel needs kexec_load().
    'CONFIG_KEXEC'}
# Symbols Kconfig selects or derives on its own once the userspace prerequisites
# and the fbcon console are switched on. They are not independent decisions and
# disappear again only if DEVTMPFS/FHANDLE/VT/FB themselves are dropped.
DERIVED_CHANGES = {
    'CONFIG_CONSOLE_TRANSLATIONS', 'CONFIG_DRM_KMS_FB_HELPER', 'CONFIG_DRM_FBDEV_OVERALLOC',
    'CONFIG_DUMMY_CONSOLE', 'CONFIG_DUMMY_CONSOLE_COLUMNS', 'CONFIG_DUMMY_CONSOLE_ROWS',
    'CONFIG_FB_CFB_COPYAREA', 'CONFIG_FB_CFB_FILLRECT', 'CONFIG_FB_CFB_IMAGEBLIT',
    'CONFIG_FB_DEFERRED_IO', 'CONFIG_FB_NOTIFY', 'CONFIG_FB_SYS_COPYAREA',
    'CONFIG_FB_SYS_FILLRECT', 'CONFIG_FB_SYS_FOPS', 'CONFIG_FB_SYS_IMAGEBLIT',
    'CONFIG_FONT_8x16', 'CONFIG_FONT_8x8', 'CONFIG_FONT_SUPPORT',
    'CONFIG_FRAMEBUFFER_CONSOLE_DETECT_PRIMARY', 'CONFIG_HW_CONSOLE',
    'CONFIG_SYSVIPC_COMPAT', 'CONFIG_SYSVIPC_SYSCTL',
    'CONFIG_VT_CONSOLE_SLEEP', 'CONFIG_VT_HW_CONSOLE_BINDING',
    # Selected by CONFIG_KEXEC.
    'CONFIG_KEXEC_CORE', 'CONFIG_CRASH_CORE',
}
# Features the persistent kernel must keep disabled because no reviewed path exists.
# DEVTMPFS used to be listed here for the RAM-only candidate; it is now required
# (systemd cannot start without devtmpfs), so it is a REQUIRED_BUILTIN instead.
# KEXEC was listed here until the boot-menu stage: the selector has to hand over
# to the untouched LineageOS payload, and that is only possible with kexec.
FORBIDDEN_ENABLED = set()


def merge(base_text, fragment_text):
    values = parse_config(base_text)
    values.update(parse_config(fragment_text))
    return '\n'.join(f'# {key} is not set' if value == 'n' else f'{key}={value}'
                     for key, value in values.items())+'\n'


def audit_config(baseline_text, final_text):
    base, final = parse_config(baseline_text), parse_config(final_text)
    # A symbol that only becomes visible in the final config and stays disabled
    # there is not a configuration change, so it must not look like one.
    changed = {key: dict(before=base.get(key, 'absent'), after=final.get(key, 'absent'))
               for key in sorted(set(base) | set(final))
               if base.get(key) != final.get(key) and not (key not in base and final[key] == 'n')}
    missing = {key: final.get(key, 'absent') for key in REQUIRED_BUILTIN if final.get(key) != 'y'}
    forbidden = {key: final[key] for key in FORBIDDEN_ENABLED if final.get(key) not in (None, 'n')}
    unexpected = {key: value for key, value in changed.items()
                  if key not in ALLOWED_CHANGES | DERIVED_CHANGES}
    return dict(
        required_builtin={key: final.get(key, 'absent') for key in REQUIRED_BUILTIN},
        required_missing=missing,
        forbidden_enabled=forbidden,
        all_changes=changed,
        derived_changes={key: value for key, value in changed.items() if key in DERIVED_CHANGES},
        unexpected_changes=unexpected,
        only_declared_changes=not unexpected,
        config_contract_passed=not missing and not forbidden and not unexpected,
        storage_enabled={key: final.get(key, 'absent') for key in
                         ('CONFIG_SCSI_UFSHCD', 'CONFIG_SCSI_UFS_QCOM', 'CONFIG_PHY_QCOM_UFS',
                          'CONFIG_BLK_DEV_SD', 'CONFIG_EXT4_FS', 'CONFIG_BLK_DEV_LOOP',
                          'CONFIG_BLK_DEV_DM', 'CONFIG_DM_CRYPT')},
        hardware_validated=False,
        runtime_ready=False,
        caveat='Configuration evidence only; enabling UFS/SCSI re-introduces persistent '
               'storage writes that the RAM candidate deliberately removed.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage', choices=('extract', 'configure', 'compile'), required=True)
    parser.add_argument('--jobs', type=int, default=8)
    args = parser.parse_args()
    if sys.platform != 'linux':
        raise SystemExit('Run this host preparation tool in Linux / WSL')
    source = WORK/'source'
    toolchain = WORK/'clang-r596125'
    output = WORK/'out-persistent'
    source_lock = unpack_locked(ROOT/'kernel/source-lock.json', source, True)
    tool_lock = unpack_locked(ROOT/'kernel/toolchain-lock.json', toolchain, False)
    if args.stage == 'extract':
        print('Locked source ' + source_lock['commit'] + ' / toolchain ' + tool_lock['commit'], flush=True)
        return
    env = os.environ.copy()
    env.update(PATH=str(toolchain/'bin')+os.pathsep+env['PATH'],
               KBUILD_BUILD_USER='apollo', KBUILD_BUILD_HOST='offline', KBUILD_BUILD_VERSION='2',
               KBUILD_BUILD_TIMESTAMP='Mon Dec 29 00:00:00 UTC 2026', LC_ALL='C', TZ='UTC')
    clang_version = subprocess.check_output([str(toolchain/'bin/clang'), '--version'], env=env, text=True)
    plan = json.loads((ROOT/'kernel/build-plan.json').read_text())
    if clang_version.splitlines()[0] != plan['candidate_compiler_first_line']:
        raise ValueError('Unexpected target compiler: '+clang_version)
    SAVED.mkdir(parents=True, exist_ok=True)
    make = ['make', '-C', str(source), 'O='+str(output), 'ARCH=arm64', 'LLVM=1', 'LLVM_IAS=1',
            'CROSS_COMPILE=aarch64-linux-gnu-', 'CLANG_TRIPLE=aarch64-linux-gnu-',
            'HOSTCC=gcc', 'HOSTCXX=g++']
    if args.stage == 'configure':
        output.mkdir(exist_ok=True)
        baseline = BASELINE.read_text()
        (output/'.config').write_text(merge(baseline, FRAGMENT.read_text()))
        with (SAVED/'olddefconfig.log').open('w') as log:
            subprocess.run(make+['olddefconfig'], env=env, stdout=log, stderr=subprocess.STDOUT, check=True)
        final = (output/'.config').read_text()
        report = audit_config(baseline, final)
        sources = audit(source)
        report.update(source_commit=source_lock['commit'], toolchain_commit=tool_lock['commit'],
                      compiler=clang_version,
                      config_sha256=sha(output/'.config'),
                      baseline_sha256=sha(BASELINE),
                      fragment_sha256=sha(FRAGMENT),
                      source_audit=sources,
                      build_user='apollo', build_host='offline', build_version='2')
        (SAVED/'config-audit.json').write_text(json.dumps(report, indent=2))
        shutil.copyfile(output/'.config', SAVED/'final.config')
        shutil.copyfile(output/'.config', ROOT/'kernel/configs/apollo-persistent.config')
        print(json.dumps(dict(required_missing=report['required_missing'],
                              unexpected_changes=report['unexpected_changes'],
                              storage_enabled=report['storage_enabled'],
                              config_contract_passed=report['config_contract_passed']), indent=2), flush=True)
        if not report['config_contract_passed']:
            raise SystemExit('Persistent configuration audit has unresolved blockers')
    if args.stage == 'compile':
        saved = json.loads((SAVED/'config-audit.json').read_text())
        if sha(output/'.config') != saved['config_sha256'] or not saved['config_contract_passed']:
            raise ValueError('Configuration not approved by the offline audit')
        with (SAVED/'compile.log').open('w') as log:
            subprocess.run(make+['-j'+str(max(1, min(args.jobs, 16))), 'Image', 'dtbs'], env=env,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        image = output/'arch/arm64/boot/Image'
        shutil.copyfile(image, SAVED/'Image-UNTESTED')
        (SAVED/'kernel-build.json').write_text(json.dumps(dict(
            image_sha256=sha(image), bytes=image.stat().st_size,
            source_commit=source_lock['commit'], config_sha256=sha(output/'.config'),
            compiler=clang_version, device_tested=False, runtime_ready=False), indent=2))
        print('Compiled raw persistent kernel only; not packaged or booted', flush=True)


if __name__ == '__main__':
    main()
