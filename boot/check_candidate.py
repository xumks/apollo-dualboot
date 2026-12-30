"""Offline-only candidate verification. Structural success never authorizes boot."""
import argparse
import json
from pathlib import Path
from bootv2 import parse,payload
from common import load_inputs,sha


def validate(data,inputs):
    header=parse(data,strict=True)
    original=inputs['original']
    if header['page']!=4096: raise ValueError('Page size differs from original profile')
    if header['cmdline']!=inputs['plan']['cmdline']: raise ValueError('Command line differs from fixed plan')
    for name in ('kernel_addr','ramdisk_addr','second_addr','tags_addr','dtb_addr','board','os_version'):
        if header[name]!=original[name]: raise ValueError('Original header field changed: '+name)
    for name in ('kernel','ramdisk','dtb'):
        if payload(data,header,name)!=inputs[name]: raise ValueError('Component mismatch: '+name)
        if header['sections'][name][1]>original['sections'][name][1]:
            raise ValueError('Candidate exceeds original payload size envelope: '+name)
    if len(data)>len(inputs['backup']): raise ValueError('Candidate exceeds original partition backup length')
    overlaps=[]
    ranges={name:(header[name+'_addr'],header[name+'_addr']+header['sections'][name][1]) for name in ('kernel','ramdisk','dtb')}
    for first,second in (('kernel','ramdisk'),('kernel','dtb'),('ramdisk','dtb')):
        if max(ranges[first][0],ranges[second][0])<min(ranges[first][1],ranges[second][1]): overlaps.append([first,second])
    return dict(candidate_sha256=sha(data),candidate_bytes=len(data),structural_checks_passed=True,
       header_version=2,pagesize=header['page'],load_fields={key:hex(header[key]) for key in
       ('kernel_addr','ramdisk_addr','second_addr','tags_addr','dtb_addr')},original_os_metadata_preserved=True,
       cmdline=header['cmdline'],components={name:dict(offset=header['sections'][name][0],bytes=header['sections'][name][1],
       sha256=sha(payload(data,header,name))) for name in ('kernel','ramdisk','dtb')},
       original_dtb_bundle_preserved=True,embedded_recovery_dtbo=False,existing_dtbo_sha256=sha(inputs['original_dtbo']),
       legacy_image_id_valid=True,payloads_within_original_size_envelope=True,naive_header_address_overlaps=overlaps,
       runtime_address_layout_verified=False,initramfs_static_checks=inputs['ram_report'],
       raw_arm64_header_geometry=inputs.get('arm64_geometry'),
       runtime_ready=False,deployment_allowed=False,hardware_validated=False,
       blockers=['Exact Xiaomi ABL temporary boot and relocation behavior not established',
         'Header addresses cannot be treated as a verified runtime allocation map',
         'Pre-PID1 PMIC/firmware writes are not excluded',
         'NCM enable files and reviewed USB identity deliberately absent',
         'No target execution or rescue-return test of this candidate'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image',type=Path)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    report=validate(args.image.read_bytes(),load_inputs())
    args.report.write_text(json.dumps(report,indent=2))
    print('Candidate structure/components: PASS; deployment/boot: BLOCKED')
    return 2


if __name__=='__main__': raise SystemExit(main())
