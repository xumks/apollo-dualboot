"""Linux host-only linked inspection of the persistent kernel. No target execution."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'kernel'))
from prepare_persistent import BASELINE, audit_config

REQUIRED = {
    'ufs_controller': r'^ufshcd_(?:probe_hba|initialize_controller|complete_dev_init)',
    'ufs_platform': r'^ufs_qcom_',
    'scsi_disk': r'^sd_probe(?:\.|$)',
    'ext4': r'^ext4_fill_super',
    'device_mapper': r'^(?:dm_init|dm_ioctl_init)(?:\.|$)',
    'loop': r'^loop_init(?:\.|$)',
    'usb_ncm': r'^ncm_(?:alloc|bind|init|register)',
    'usb_dwc3': r'^dwc3_(?:probe|msm_probe)',
    'display_dsi_sde': r'^(?:dsi_display_dev_probe|sde_kms_init|sde_kms_hw_init)',
    'charger_smb5': r'^(?:smb5_probe|smblib_)',
    'fuel_gauge_gen4': r'^fg_gen4_(?:probe|read|init)',
}
FORBIDDEN = {'kexec': r'^(?:kernel_kexec|machine_kexec)$'}


def symbol_checks(symbols):
    required = {key: [name for name in symbols if re.search(pattern, name)][:12]
                for key, pattern in REQUIRED.items()}
    forbidden = {key: [name for name in symbols if re.search(pattern, name)][:12]
                 for key, pattern in FORBIDDEN.items()}
    return dict(required_symbol_evidence=required, forbidden_symbol_evidence=forbidden,
                selected_symbol_checks_passed=all(required.values()) and not any(forbidden.values()),
                caveat='Selected symbol evidence only; enabling UFS/SCSI also re-enables '
                       'persistent storage writes by design of this profile')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    work = Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532'
    output = work/'out-persistent'
    image = output/'arch/arm64/boot/Image'
    data = image.read_bytes()
    start = data.index(b'IKCFG_ST')+8
    end = data.index(b'IKCFG_ED', start)
    embedded = zlib.decompress(data[start:end], 31)
    disk = (output/'.config').read_bytes()
    if embedded != disk:
        raise ValueError('Embedded config differs from the actual build config')
    audit = audit_config(BASELINE.read_text(), embedded.decode())
    symbols = [line.split()[-1] for line in subprocess.check_output(
        [str(work/'clang-r596125/bin/llvm-nm'), '--defined-only', str(output/'vmlinux')],
        text=True).splitlines() if len(line.split()) >= 3]
    checks = symbol_checks(symbols)
    report = dict(raw_image_sha256=hashlib.sha256(data).hexdigest(), raw_image_bytes=len(data),
                  vmlinux_sha256=hashlib.sha256((output/'vmlinux').read_bytes()).hexdigest(),
                  config_sha256=hashlib.sha256(embedded).hexdigest(), embedded_config_matches=True,
                  config_contract=audit, **checks,
                  hardware_validated=False, runtime_ready=False)
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, indent=2))
    print(json.dumps({key: report[key] for key in ('raw_image_bytes', 'embedded_config_matches',
                                                  'selected_symbol_checks_passed',
                                                  'required_symbol_evidence')}, indent=2))
    if not audit['config_contract_passed'] or not checks['selected_symbol_checks_passed']:
        raise SystemExit('Linked persistent-kernel audit has unresolved findings')


if __name__ == '__main__':
    main()
