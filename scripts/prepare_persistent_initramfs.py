"""Compile and pack the Phase A persistent initramfs locally. Never runs payloads.

Builds two archives from one audited source: a root-mounting initramfs for
omarchy-boot.img and a rescue-only initramfs for omarchy-rescue.img.
"""
import argparse
import gzip
import json
from pathlib import Path
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from persistent_ramfs import build_entries, digest, inspect_archive, load_provision
from ramfs import newc

VARIANTS = (('root', 'persistent-root-offline-reviewed'),
            ('rescue', 'persistent-rescue-offline-reviewed'))


def compile_init(clang, output, mode, provision, flags, seconds):
    command = [str(clang), *flags,
               '-DAPOLLO_DEFAULT_MODE="' + mode + '"',
               '-DAPOLLO_RESCUE_SECONDS=' + str(seconds),
               '-DAPOLLO_ROOT_PARTUUID="' + (provision['partuuid'] or '') + '"',
               '-DAPOLLO_ROOT_UUID="' + (provision['uuid'] or '') + '"',
               str(ROOT/'initramfs/persistent.c'), '-o', str(output)]
    subprocess.run(command, check=True, timeout=180)
    return command


def policy_document(mode, provision, seconds=180):
    return json.dumps(dict(
        schema=2,
        purpose='persistent-root-offline-reviewed' if mode == 'root' else 'persistent-rescue-offline-reviewed',
        mode=mode,
        root_filesystem='ext4',
        gpt_partition_name='linux',
        root_partuuid=provision['partuuid'],
        root_ext4_uuid=provision['uuid'],
        provisioned=provision['provisioned'],
        shell=False,
        remote_access=False,
        automatic_repair=False,
        journal_replay=True,
        android_partitions_mounted=False,
        rescue_seconds=seconds,
        runtime_validated=False,
    ), indent=2).encode()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clang', type=Path, required=True)
    parser.add_argument('--provision', type=Path, default=ROOT/'initramfs/root-provision.json')
    parser.add_argument('--kernel-config', type=Path, required=True)
    parser.add_argument('--output-name', default='persistent-initramfs')
    parser.add_argument('--rescue-seconds', type=int, default=180)
    parser.add_argument('--define', action='append', default=[],
                        help='extra -D flag for the diagnostic build, e.g. APOLLO_STAGE_LOG')
    args = parser.parse_args()
    name = args.output_name
    if not name or any(ch not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for ch in name):
        raise ValueError('Invalid artifact directory name')
    if not 5 <= args.rescue_seconds <= 3600:
        raise ValueError('Rescue window outside the reviewed bounds')
    if not args.provision.is_file():
        raise ValueError('Missing provisioning record')
    provision = load_provision(args.provision)
    config_text = args.kernel_config.read_text(encoding='utf-8')
    source = ROOT/'initramfs/persistent.c'
    out = ROOT/'artifacts'/name
    out.mkdir(parents=True, exist_ok=True)
    if 'APOLLO_P5_ACCESS' in args.define:
        script=(ROOT/'scripts/build-rootfs-image.sh').read_text().split('cat > "$STAGING/usr/local/lib/apollo/usb-gadget" <<',1)[1].split('\n',1)[1].split('\nSH\n',1)[0]+'\n'
        if 'APOLLO_P5_LINK' in args.define and 'fe80::a11:0:0:2' not in script:
            prefix='    ip link set apncm0 up'
            if script.count(prefix)!=1: raise ValueError('Missing link step')
            script=script.replace('    ip addr add 172.16.42.1/24', "    ip -6 addr add fe80::a11:0:0:2/64 dev apncm0 || say 'link-local failed'\n    ip addr add 172.16.42.1/24")
        if not script.startswith('#!') or len(script)>8192: raise ValueError('Invalid gadget script')
        (out/'p5_gadget.h').write_text('static const char gadget_script[]='+json.dumps(script)+';\n')
    version = subprocess.run([str(args.clang), '--version'], capture_output=True, text=True, check=True).stdout
    flags = ['--target=aarch64-linux-android28', '-static', '-O2', '-Wall', '-Wextra', '-Werror',
             '-fstack-protector-strong', '-D_FORTIFY_SOURCE=2', '-Wl,--build-id=none',
             '-Wl,-z,noexecstack', '-Wl,-z,max-page-size=4096',
             '-ffile-prefix-map=' + str(ROOT) + '=/src']
    flags.extend('-D' + item for item in args.define)
    if 'APOLLO_P5_ACCESS' in args.define: flags.extend(['-I',str(out)])
    manifest = dict(schema=1, compiler=version, compiler_sha256=digest(args.clang.read_bytes()),
                    target='aarch64-linux-android28', flags=flags,
                    rescue_seconds=args.rescue_seconds,
                    source_sha256=digest(source.read_bytes()),
                    provision_sha256=digest(args.provision.read_bytes()),
                    provisioned=provision['provisioned'],
                    kernel_config_sha256=digest(config_text.encode()),
                    variants={}, runtime_ready=False)
    if 'APOLLO_P5_ACCESS' in args.define: manifest['gadget_sha256']=digest(script.encode())
    for mode, purpose in VARIANTS:
        folder = out/mode
        folder.mkdir(exist_ok=True)
        init = folder/'init'
        command = compile_init(args.clang, init, mode, provision, flags, args.rescue_seconds)
        archive = newc(build_entries(init.read_bytes(),
                                     policy_document(mode, provision, args.rescue_seconds),
                                     ('OFFLINE BUILD. NOT DEVICE VALIDATED. MODE=' + mode.upper() +
                                      '. SHELL ABSENT. ANDROID PARTITIONS NEVER MOUNTED.\n').encode()))
        packed = gzip.compress(archive, compresslevel=9, mtime=0)
        target = folder/'initramfs.cpio.gz'
        target.write_bytes(packed)
        report = inspect_archive(packed, config_text, provision, mode)
        report_path = folder/'static-report.json'
        report_path.write_text(json.dumps(report, indent=2), encoding='utf-8')
        manifest['variants'][mode] = dict(
            purpose=purpose, init_sha256=digest(init.read_bytes()), init_bytes=init.stat().st_size,
            cpio_sha256=digest(archive), gzip_sha256=digest(packed), gzip_bytes=len(packed),
            policy_sha256=digest(policy_document(mode, provision, args.rescue_seconds)),
            compile_command=command, static_report_sha256=digest(report_path.read_bytes()))
        print(f'{mode}: {len(packed)} bytes, archive checks PASS')
    toolroot = args.clang.resolve().parent.parent
    inputs = [toolroot/'bin/ld.lld.exe',
              toolroot/'sysroot/usr/lib/aarch64-linux-android/libc.a',
              toolroot/'sysroot/usr/lib/aarch64-linux-android/28/crtbegin_static.o',
              toolroot/'sysroot/usr/lib/aarch64-linux-android/28/crtend_android.o',
              ROOT/'scripts/prepare_persistent_initramfs.py', ROOT/'scripts/persistent_ramfs.py',
              ROOT/'scripts/ramfs.py']
    manifest['additional_input_hashes'] = {
        str(path.relative_to(toolroot) if path.is_relative_to(toolroot) else path.relative_to(ROOT)):
        digest(path.read_bytes()) for path in inputs}
    manifest['python'] = sys.version
    manifest['zlib'] = zlib.ZLIB_RUNTIME_VERSION
    ndkroot = toolroot.parents[3]
    for notice in ('NOTICE', 'NOTICE.toolchain'):
        source_path = ndkroot/notice
        if source_path.is_file():
            (out/notice).write_bytes(source_path.read_bytes())
    (out/'build-manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print('Persistent initramfs prepared. Device readiness BLOCKED.')


if __name__ == '__main__':
    main()
