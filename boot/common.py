"""Pinned component loading for offline candidate construction and validation."""
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from ramfs import inspect_archive
from bootv2 import arm64_header,parse,payload
from check_pairs import verified_backup


def sha(data): return hashlib.sha256(data).hexdigest()


def load_inputs():
    _,backup=verified_backup('boot')
    _,dtbo=verified_backup('dtbo')
    original=parse(backup)
    plan=json.loads((ROOT/'boot/candidate-plan.json').read_text())
    summary=json.loads((ROOT/'docs/kernel-build-summary.json').read_text())
    kernel=(ROOT/'artifacts/kernel-review/Image-UNTESTED').read_bytes()
    config=(ROOT/'artifacts/kernel-review/final.config').read_bytes()
    if sha(kernel)!=summary['raw_image_sha256'] or sha(config)!=summary['config_sha256']:
        raise ValueError('Kernel/config differs from linked audit')
    old_geometry=arm64_header(payload(backup,original,'kernel'))
    geometry=arm64_header(kernel)
    if geometry['text_offset']!=old_geometry['text_offset'] or geometry['flags']!=old_geometry['flags'] or geometry['image_size']>old_geometry['image_size']:
        raise ValueError('Raw ARM64 header exceeds the original geometry envelope')
    kernel_audit=json.loads((ROOT/'artifacts/kernel-review/linked-audit.json').read_text())
    if not kernel_audit['embedded_config_matches'] or not kernel_audit['selected_symbol_checks_passed']:
        raise ValueError('Kernel static gate not satisfied')
    ramdisk=(ROOT/'artifacts/initramfs-review/initramfs-review.cpio.gz').read_bytes()
    ram_manifest=json.loads((ROOT/'artifacts/initramfs-review/build-manifest.json').read_text())
    if sha(ramdisk)!=ram_manifest['gzip_sha256']: raise ValueError('Initramfs differs from prepared artifact')
    if sha((ROOT/'initramfs/init.c').read_bytes())!=ram_manifest['source_sha256']:
        raise ValueError('PID1 source changed since initramfs was built')
    ram_report=inspect_archive(ramdisk,config.decode())
    if not ram_report['kernel']['profile_eligible']: raise ValueError('Kernel profile no longer eligible')
    pair_report=json.loads((ROOT/'artifacts/boot-review/original-pair-report.json').read_text())
    if not pair_report['all_pairs_applied'] or len(pair_report['pairs'])!=3 or pair_report['original_boot_sha256']!=sha(backup) or pair_report['original_dtbo_partition_sha256']!=sha(dtbo):
        raise ValueError('Original DTB/DTBO pair evidence missing or stale')
    early=json.loads((ROOT/'artifacts/boot-review/early-write-audit.json').read_text())
    if early['config_sha256']!=sha(config) or early['runtime_ready'] or early['no_persistent_write_guarantee']:
        raise ValueError('Early-write review state inconsistent')
    if plan['deployment_allowed'] or plan['hardware_validated'] or plan['embed_recovery_dtbo'] or plan['use_regenerated_overlay']:
        raise ValueError('Review plan exceeds offline candidate scope')
    return dict(backup=backup,original=original,original_dtbo=dtbo,plan=plan,kernel=kernel,ramdisk=ramdisk,
                dtb=payload(backup,original,'dtb'),config=config,ram_report=ram_report,
                pair_report=pair_report,early=early,arm64_geometry=dict(original=old_geometry,candidate=geometry))


def verify_aosp_tools():
    lock=json.loads((ROOT/'boot/mkbootimg-lock.json').read_text())
    tool=ROOT/'local/upstream/aosp-mkbootimg'
    for name,expected in lock['files'].items():
        if sha((tool/name).read_bytes())!=expected: raise ValueError('AOSP source hash mismatch: '+name)
    return tool,lock
