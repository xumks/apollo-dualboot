"""Build the diagnostic boot image used to explain a failed persistent start.

Offline only. The image reuses the verified persistent kernel and the original
DTB bundle; its initramfs contains initramfs/diagnose.c, which repeats the GPT and
ext4 checks and writes a 4 KiB text log into the last block of the Linux
partition before returning to Android. It is never flashed and never used for a
normal boot.
"""
import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'boot'))
sys.path.insert(0, str(ROOT/'scripts'))
from bootv2 import parse, payload
from build_persistent import package
from check_pairs import verified_backup
from common import sha, verify_aosp_tools
from persistent_ramfs import build_entries, load_provision
from ramfs import newc

FLAGS = ['--target=aarch64-linux-android28', '-static', '-O2', '-Wall', '-Wextra', '-Werror',
         '-fstack-protector-strong', '-D_FORTIFY_SOURCE=2', '-Wl,--build-id=none',
         '-Wl,-z,noexecstack', '-Wl,-z,max-page-size=4096']


def policy(provision, seconds):
    return json.dumps(dict(
        schema=2, purpose='persistent-diagnose-offline-reviewed', mode='diagnose',
        root_filesystem='ext4', gpt_partition_name='linux',
        root_partuuid=provision['partuuid'], root_ext4_uuid=provision['uuid'],
        provisioned=provision['provisioned'], shell=False, remote_access=False,
        automatic_repair=False, android_partitions_mounted=False,
        writes=['last 4 KiB block of the linux partition'],
        diagnose_seconds=seconds, runtime_validated=False), indent=2).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clang', type=Path, required=True)
    parser.add_argument('--provision', type=Path, default=ROOT/'initramfs/root-provision.json')
    parser.add_argument('--seconds', type=int, default=20)
    parser.add_argument('--output-name', default='persistent-diagnose')
    parser.add_argument('--source', default='initramfs/diagnose.c',
                        help='initramfs/diagnose.c, or initramfs/persistent.c with --define APOLLO_TRACE')
    parser.add_argument('--define', action='append', default=[],
                        help='extra -D flags, e.g. APOLLO_TRACE or APOLLO_DEFAULT_MODE="root"' )
    args = parser.parse_args()
    if not 5 <= args.seconds <= 120:
        raise ValueError('Diagnostic window outside the reviewed bounds')
    provision = load_provision(args.provision)
    if not provision['provisioned']:
        raise ValueError('The diagnostic image needs a provisioned root')
    out = ROOT/'artifacts'/args.output_name
    out.mkdir(parents=True, exist_ok=True)
    init = out/'init'
    source = ROOT/args.source
    command = [str(args.clang), *FLAGS,
               '-DAPOLLO_DIAGNOSE_SECONDS=' + str(args.seconds),
               '-DAPOLLO_ROOT_PARTUUID="' + provision['partuuid'] + '"',
               '-DAPOLLO_ROOT_UUID="' + provision['uuid'] + '"',
               *['-D' + item for item in args.define],
               '-ffile-prefix-map=' + str(ROOT) + '=/src',
               str(source), '-o', str(init)]
    subprocess.run(command, check=True, timeout=180)
    status = ('OFFLINE DIAGNOSTIC BUILD. NOT DEVICE VALIDATED. SHELL ABSENT. '
              'WRITES ONLY THE LAST BLOCK OF THE LINUX PARTITION.\n').encode()
    archive = newc(build_entries(init.read_bytes(), policy(provision, args.seconds), status))
    packed = gzip.compress(archive, compresslevel=9, mtime=0)
    (out/'initramfs.cpio.gz').write_bytes(packed)

    tools, lock = verify_aosp_tools()
    backup_path, backup = verified_backup('boot')
    _, dtbo = verified_backup('dtbo')
    original = parse(backup)
    kernel = (ROOT/'artifacts/kernel-persistent/Image-UNTESTED').read_bytes()
    build = json.loads((ROOT/'artifacts/kernel-persistent/kernel-build.json').read_text())
    if sha(kernel) != build['image_sha256']:
        raise ValueError('Kernel differs from its build record')
    base_cmdline = json.loads((ROOT/'boot/candidate-plan.json').read_text())['cmdline']
    variant = dict(folder=out, bytes=packed, record=dict(gzip_sha256=sha(packed)),
                   name='omarchy-diagnose.img', suffix='apollo.mode=root', rescue_seconds=args.seconds)
    workdir = out/'package'
    workdir.mkdir(exist_ok=True)
    report = package(dict(tools=tools, original=original, backup=backup,
                          dtb=payload(backup, original, 'dtb'), kernel=kernel,
                          base_cmdline=base_cmdline, original_boot_sha256=sha(backup),
                          original_dtbo_sha256=sha(dtbo)),
                     variant, workdir/'omarchy-diagnose.img', workdir)
    manifest = dict(schema=1, role='p4-root-diagnose-offline-image',
                    image=report['image'], image_sha256=report['image_sha256'],
                    image_bytes=report['image_bytes'], cmdline=report['cmdline'],
                    kernel_sha256=build['image_sha256'],
                    init_sha256=sha(init.read_bytes()), init_bytes=init.stat().st_size,
                    cpio_sha256=sha(archive), gzip_sha256=sha(packed), gzip_bytes=len(packed),
                    provision_partuuid=provision['partuuid'], provision_uuid=provision['uuid'],
                    diagnose_seconds=args.seconds, compile_command=command,
                    log_target='last 4 KiB block of the linux partition',
                    runtime_ready=False, deployment_allowed=False, hardware_validated=False,
                    device_commands_run=False,
                    blockers=['The last block of the linux partition is destroyed by this image',
                              'Diagnostic only: never flashed, never used for a normal boot'])
    (out/'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps({key: manifest[key] for key in ('image', 'image_bytes', 'image_sha256',
                                                     'gzip_bytes', 'diagnose_seconds')}, indent=2))


if __name__ == '__main__':
    main()
