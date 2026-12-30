"""Linux host-only linked-kernel inspection. Does not execute target code."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import zlib

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'kernel'))
from prepare_kernel import compare

WANTED = {
    'usb_ncm':r'^ncm_(?:alloc|bind|init|register)',
    'usb_dwc3':r'^dwc3_(?:probe|msm_probe)',
    'display_dsi_sde':r'^(?:dsi_display_dev_probe|sde_kms_init|sde_kms_hw_init)',
    'charger_smb5':r'^(?:smb5_probe|smblib_)',
    'fuel_gauge_gen4':r'^fg_gen4_(?:probe|read|init)',
}
FORBIDDEN = {
    'ufs':r'^(?:ufshcd_|ufs_qcom_)',
    'mmc':r'^mmc_(?:alloc_host|add_host|wait_for_req|start_host)',
    'mtd':r'^mtd_(?:read|write|erase|add_device)',
    'scsi_disk':r'^sd_probe(?:\.|$)',
    'device_mapper':r'^dm_(?:ioctl_init|init)(?:\.|$)',
    'loop':r'^loop_init(?:\.|$)',
    'zram':r'^zram_init(?:\.|$)',
}


def symbol_checks(symbols):
    positives={key:[name for name in symbols if re.search(pattern,name)][:12] for key,pattern in WANTED.items()}
    negatives={key:[name for name in symbols if re.search(pattern,name)][:12] for key,pattern in FORBIDDEN.items()}
    return dict(required_symbol_evidence=positives,forbidden_symbol_evidence=negatives,
                selected_symbol_checks_passed=all(positives.values()) and not any(negatives.values()),
                caveat='Selected symbol evidence only; no exhaustive proof of functionality or absence of writes')


def sha(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for data in iter(lambda:stream.read(1024*1024),b''): h.update(data)
    return h.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    work=Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532'
    output=work/'out'
    image=output/'arch/arm64/boot/Image'
    data=image.read_bytes()
    start=data.index(b'IKCFG_ST')+8
    end=data.index(b'IKCFG_ED',start)
    embedded=zlib.decompress(data[start:end],31)
    disk_config=(output/'.config').read_bytes()
    if embedded!=disk_config: raise ValueError('Embedded config differs from actual build config')
    config=compare((ROOT/'kernel/configs/apollo-lineage-baseline.config').read_text(),embedded.decode())
    nm=subprocess.check_output([str(work/'clang-r596125/bin/llvm-nm'),'--defined-only',str(output/'vmlinux')],text=True)
    symbols=[line.split()[-1] for line in nm.splitlines() if len(line.split())>=3]
    checks=symbol_checks(symbols)
    report=dict(raw_image_sha256=sha(image),raw_image_bytes=len(data),vmlinux_sha256=sha(output/'vmlinux'),
                config_sha256=hashlib.sha256(embedded).hexdigest(),embedded_config_matches=True,
                config_contract=config,**checks,hardware_validated=False,runtime_ready=False)
    args.report.parent.mkdir(parents=True,exist_ok=True)
    args.report.write_text(json.dumps(report,indent=2))
    print(json.dumps({key:report[key] for key in ('raw_image_bytes','embedded_config_matches','selected_symbol_checks_passed',
                    'required_symbol_evidence','forbidden_symbol_evidence')},indent=2))
    if not config['protected_config_preserved'] or not config['kernel_profile']['profile_eligible'] or not checks['selected_symbol_checks_passed']:
        raise SystemExit('Linked-kernel static audit has unresolved findings')


if __name__=='__main__': main()
