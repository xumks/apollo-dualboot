"""Offline packaging of omarchy-boot.img and omarchy-rescue.img. No device tools.

Both images reuse the original Apollo DTB bundle and header fields from the
verified boot backup, the persistent kernel from artifacts/kernel-persistent and
one of the two audited initramfs archives. Nothing is written to the phone.
"""
import argparse
import json
from pathlib import Path
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'boot'))
sys.path.insert(0, str(ROOT/'scripts'))
from bootv2 import arm64_header, parse, payload
from check_pairs import verified_backup
from common import sha, verify_aosp_tools
from persistent_ramfs import inspect_archive, load_provision

IMAGES = (('root', 'omarchy-boot.img', 'apollo.mode=root'),
          ('rescue', 'omarchy-rescue.img', 'apollo.mode=rescue'))


def load_variant(mode, name, suffix, ramfs):
    folder = ramfs/mode
    archive = (folder/'initramfs.cpio.gz').read_bytes()
    manifest = json.loads((ramfs/'build-manifest.json').read_text())
    record = manifest['variants'][mode]
    if sha(archive) != record['gzip_sha256']:
        raise ValueError('Initramfs archive differs from its build manifest: ' + mode)
    return dict(folder=folder, bytes=archive, record=record, name=name, suffix=suffix,
                rescue_seconds=manifest['rescue_seconds'])


def package(inputs, variant, image, workdir):
    cmdline = inputs['base_cmdline'] + ' ' + variant['suffix']
    if len(cmdline.encode('ascii')) >= 512:
        raise ValueError('Command line does not fit the boot header')
    kernel = workdir/'kernel.input'
    ramdisk = workdir/'ramdisk.input'
    dtb = workdir/'dtb.input'
    kernel.write_bytes(inputs['kernel'])
    ramdisk.write_bytes(variant['bytes'])
    dtb.write_bytes(inputs['dtb'])
    original = inputs['original']
    encoded = original['os_version']
    version = '.'.join(str((encoded >> shift) & 127) for shift in (25, 18, 11))
    patch = f'{2000+((encoded >> 4) & 127):04d}-{encoded & 15:02d}'
    command = [sys.executable, str(inputs['tools']/'mkbootimg.py'), '--header_version', '2',
               '--pagesize', '4096', '--base', '0', '--kernel', str(kernel), '--ramdisk', str(ramdisk),
               '--dtb', str(dtb), '--kernel_offset', hex(original['kernel_addr']),
               '--ramdisk_offset', hex(original['ramdisk_addr']),
               '--second_offset', hex(original['second_addr']),
               '--tags_offset', hex(original['tags_addr']), '--dtb_offset', hex(original['dtb_addr']),
               '--board', original['board'].split(b'\0')[0].decode('ascii'),
               '--os_version', version, '--os_patch_level', patch, '--cmdline', cmdline,
               '--output', str(image)]
    with (workdir/'mkbootimg.log').open('w') as log:
        subprocess.run(command, check=True, stdout=log, stderr=subprocess.STDOUT, timeout=60)
    data = image.read_bytes()
    header = parse(data, strict=True)
    if header['page'] != 4096:
        raise ValueError('Page size differs from the original profile')
    if header['cmdline'] != cmdline:
        raise ValueError('Packaged command line differs from the fixed plan')
    for field in ('kernel_addr', 'ramdisk_addr', 'second_addr', 'tags_addr', 'dtb_addr', 'board', 'os_version'):
        if header[field] != original[field]:
            raise ValueError('Original header field changed: ' + field)
    if payload(data, header, 'dtb') != inputs['dtb']:
        raise ValueError('DTB bundle is not the verified original bundle')
    if payload(data, header, 'kernel') != inputs['kernel']:
        raise ValueError('Kernel payload mismatch')
    if payload(data, header, 'ramdisk') != variant['bytes']:
        raise ValueError('Initramfs payload mismatch')
    if len(data) > len(inputs['backup']):
        raise ValueError('Image exceeds the boot partition backup length')
    unpacked = workdir/'aosp-unpacked'
    with (workdir/'aosp-unpack.log').open('w') as log:
        subprocess.run([sys.executable, str(inputs['tools']/'unpack_bootimg.py'), '--boot_img', str(image),
                        '--out', str(unpacked)], check=True, stdout=log, stderr=subprocess.STDOUT, timeout=60)
    for component, expected in (('kernel', inputs['kernel']), ('ramdisk', variant['bytes']),
                                ('dtb', inputs['dtb'])):
        if (unpacked/component).read_bytes() != expected:
            raise ValueError('Independent AOSP extraction differs: ' + component)
    sections = {name: dict(bytes=len(payload(data, header, name)),
                           original_bytes=original['sections'][name][1],
                           within_original_section=len(payload(data, header, name)) <= original['sections'][name][1])
                for name in ('kernel', 'ramdisk', 'dtb')}
    return dict(image=image.name, image_sha256=sha(data), image_bytes=len(data),
                partition_bytes=len(inputs['backup']), cmdline=cmdline,
                sections=sections, aosp_unpack_components_match=True,
                structural_checks_passed=True, header_version=2, pagesize=4096,
                load_fields={field: hex(header[field]) for field in
                             ('kernel_addr', 'ramdisk_addr', 'second_addr', 'tags_addr', 'dtb_addr')},
                original_dtb_bundle_preserved=True, embedded_recovery_dtbo=False,
                legacy_image_id_valid=True, runtime_ready=False, deployment_allowed=False,
                hardware_validated=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--p5-spawn',action='store_true')
    parser.add_argument('--p5-access',action='store_true')
    parser.add_argument('--p5-statx',action='store_true')
    parser.add_argument('--p5-tail',action='store_true')
    parser.add_argument('--p5-mountapi',action='store_true')
    parser.add_argument('--initramfs-name',default='')
    parser.add_argument('--kernel-name', default='',
                        help='artifacts/<name> holding a diagnostic Image-UNTESTED')
    parser.add_argument('--output-name', default='persistent-boot')
    parser.add_argument('--extra-cmdline', default='',
                        help='validation-only suffix; the flashed images use none')
    args = parser.parse_args()
    if not args.output_name or any(ch not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for ch in args.output_name):
        raise ValueError('Invalid artifact folder name')
    if sys.byteorder != 'little':
        raise ValueError('Pinned AOSP tool uses native little-endian packing on this host')
    tools, lock = verify_aosp_tools()
    backup_path, backup = verified_backup('boot')
    _, dtbo = verified_backup('dtbo')
    original = parse(backup)
    if args.p5_spawn: args.p5_access=True
    if args.p5_access: args.p5_statx=True
    kernel_dir=ROOT/'artifacts'/('kernel-p5-mountapi' if args.p5_mountapi else 'kernel-p5-spawn' if args.p5_spawn else 'kernel-p5-access' if args.p5_access else 'kernel-p5-statx' if args.p5_statx else 'kernel-persistent')
    if args.kernel_name:
        if any(ch not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for ch in args.kernel_name):
            raise ValueError('Invalid kernel folder name')
        kernel_dir=ROOT/'artifacts'/args.kernel_name
    kernel = (kernel_dir/'Image-UNTESTED').read_bytes()
    build = json.loads((kernel_dir/'kernel-build.json').read_text())
    audit = json.loads((kernel_dir/'config-audit.json').read_text())
    if args.p5_mountapi and build['patch_sha256']!=sha((ROOT/'kernel/p5-mountapi.patch').read_bytes()):
        raise ValueError('P5 mount-API patch mismatch')
    if args.p5_statx and (not args.p5_tail or build['patch_sha256']!=sha((ROOT/('kernel/p5-spawn.patch' if args.p5_spawn else 'kernel/p5-access.patch' if args.p5_access else 'kernel/p5-statx.patch')).read_bytes())):
        raise ValueError('P5 diagnostic or statx patch mismatch')
    if sha(kernel) != build['image_sha256'] or len(kernel) != build['bytes']:
        raise ValueError('Kernel differs from its build record')
    if not audit['config_contract_passed']:
        raise ValueError('Persistent configuration audit did not pass')
    final_config = (kernel_dir/'final.config').read_text()
    if sha(final_config.encode()) != audit['config_sha256']:
        raise ValueError('Persistent configuration changed after the audit')
    provision = load_provision(ROOT/'initramfs/root-provision.json')
    base_cmdline = json.loads((ROOT/'boot/candidate-plan.json').read_text())['cmdline']
    if args.initramfs_name:
        if any(ch not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for ch in args.initramfs_name):
            raise ValueError('Invalid initramfs folder name')
        ramfs=ROOT/'artifacts'/args.initramfs_name
    else:
        ramfs=ROOT/'artifacts'/('persistent-p5-mountapi' if args.p5_mountapi else 'persistent-p5-spawn' if args.p5_spawn else 'persistent-p5-access' if args.p5_access else 'persistent-p5-tail' if args.p5_tail else 'persistent-initramfs')
    if args.p5_tail:
        base_cmdline=base_cmdline.replace('panic=0','panic=10')+' systemd.log_target=kmsg systemd.show_status=1'
    if args.extra_cmdline:
        if any(ch not in 'abcdefghijklmnopqrstuvwxyz0123456789.-_= ' for ch in args.extra_cmdline):
            raise ValueError('Invalid --extra-cmdline')
        base_cmdline = (base_cmdline + ' ' + args.extra_cmdline).strip()
    geometry = arm64_header(kernel)
    if geometry['flags'] != arm64_header(payload(backup, original, 'kernel'))['flags']:
        raise ValueError('Raw ARM64 header flags differ from the original kernel')
    folder = ROOT/'artifacts'/args.output_name
    folder.mkdir(parents=True, exist_ok=True)
    results = {}
    for mode, name, suffix in IMAGES:
        variant = load_variant(mode, name, suffix, ramfs)
        report = inspect_archive(variant['bytes'], final_config, provision, mode)
        if not report['archive_check_ok'] or not report['kernel']['profile_eligible']:
            raise ValueError('Initramfs archive is not eligible: ' + mode)
        workdir = folder/mode
        workdir.mkdir(exist_ok=True)
        image = workdir/name
        results[mode] = package(dict(tools=tools, original=original, backup=backup, dtb=payload(backup, original, 'dtb'),
                                     kernel=kernel, base_cmdline=base_cmdline,
                                     original_boot_sha256=sha(backup), original_dtbo_sha256=sha(dtbo)),
                                variant, image, workdir)
        results[mode]['archive_sha256'] = variant['record']['gzip_sha256']
        results[mode]['init_sha256'] = variant['record']['init_sha256']
        results[mode]['rescue_seconds'] = variant['rescue_seconds']
    manifest = dict(schema=1, role='phase-a-persistent-offline-images',
                    kernel=dict(sha256=build['image_sha256'], bytes=build['bytes'],
                                config_sha256=audit['config_sha256'],
                                source_commit=audit['source_commit'],
                                toolchain_commit=audit['toolchain_commit']),
                    provisioned=provision['provisioned'],
                    root_partuuid=provision['partuuid'], root_ext4_uuid=provision['uuid'],
                    original_boot_sha256=sha(backup), original_dtbo_partition_sha256=sha(dtbo),
                    original_boot_path=str(backup_path.relative_to(ROOT)),
                    initramfs_manifest_sha256=sha((ramfs/'build-manifest.json').read_bytes()),
                    mkbootimg_commit=lock['commit'], mkbootimg_archive_sha256=lock['sha256'],
                    images=results, runtime_ready=False, deployment_allowed=False,
                    hardware_validated=False, device_commands_run=False, flashed=False,
                    blockers=['Desktop and boot selection unverified',
                              'No target execution of either image',
                              'Persistent kernel re-enables UFS/SCSI writes',
                              'Must preserve Android, recovery and dtbo'])
    if args.p5_statx: manifest['kernel']['patch_sha256']=build['patch_sha256']
    if args.extra_cmdline: manifest['extra_cmdline']=args.extra_cmdline
    (folder/'manifest.json').write_text(json.dumps(manifest, indent=2))
    for name in ('NOTICE', 'NOTICE.toolchain'):
        source = ramfs/name
        if source.is_file():
            shutil.copyfile(source, folder/name)
    print(json.dumps({mode: dict(bytes=item['image_bytes'], sha256=item['image_sha256'],
                                 within_original_kernel=item['sections']['kernel']['within_original_section'])
                      for mode, item in results.items()}, indent=2))
    print('Images packaged offline. Deployment: BLOCKED.')


if __name__ == '__main__':
    main()
