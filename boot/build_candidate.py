"""Offline boot-v2 candidate construction. Never invokes a device tool."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import sys
from common import ROOT,load_inputs,sha,verify_aosp_tools
from check_candidate import validate


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-name',default='candidate-a')
    args=parser.parse_args()
    if not args.output_name or any(ch not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for ch in args.output_name):
        raise ValueError('Invalid artifact folder name')
    if sys.byteorder!='little': raise ValueError('Pinned AOSP tool uses native little-endian packing on this host')
    inputs=load_inputs()
    tools,lock=verify_aosp_tools()
    folder=ROOT/'artifacts/boot-review'/args.output_name
    folder.mkdir(parents=True,exist_ok=True)
    paths={}
    for name in ('kernel','ramdisk','dtb'):
        paths[name]=folder/(name+'.input')
        paths[name].write_bytes(inputs[name])
    original=inputs['original']
    encoded=original['os_version']
    version='.'.join(str((encoded>>shift)&127) for shift in (25,18,11))
    patch=f'{2000+((encoded>>4)&127):04d}-{encoded&15:02d}'
    image=folder/'apollo-ram-review-UNTESTED.img'
    command=[sys.executable,str(tools/'mkbootimg.py'),'--header_version','2','--pagesize','4096','--base','0',
       '--kernel',str(paths['kernel']),'--ramdisk',str(paths['ramdisk']),'--dtb',str(paths['dtb']),
       '--kernel_offset',hex(original['kernel_addr']),'--ramdisk_offset',hex(original['ramdisk_addr']),
       '--second_offset',hex(original['second_addr']),'--tags_offset',hex(original['tags_addr']),
       '--dtb_offset',hex(original['dtb_addr']),'--board',original['board'].split(b'\0')[0].decode('ascii'),
       '--os_version',version,'--os_patch_level',patch,'--cmdline',inputs['plan']['cmdline'],'--output',str(image)]
    with (folder/'mkbootimg.log').open('w') as log:
        subprocess.run(command,check=True,stdout=log,stderr=subprocess.STDOUT,timeout=60)
    report=validate(image.read_bytes(),inputs)
    unpacked=folder/'aosp-unpacked'
    with (folder/'aosp-unpack.log').open('w') as log:
        subprocess.run([sys.executable,str(tools/'unpack_bootimg.py'),'--boot_img',str(image),'--out',str(unpacked)],
                       check=True,stdout=log,stderr=subprocess.STDOUT,timeout=60)
    for name in ('kernel','ramdisk','dtb'):
        if (unpacked/name).read_bytes()!=inputs[name]: raise ValueError('Independent AOSP extraction differs: '+name)
    report['aosp_unpack_components_match']=True
    report['aosp_tool_commit']=lock['commit']
    (folder/'candidate-report.json').write_text(json.dumps(report,indent=2))
    manifest=dict(candidate_sha256=sha(image.read_bytes()),bytes=image.stat().st_size,
        component_hashes={name:sha(inputs[name]) for name in ('kernel','ramdisk','dtb')},
        original_boot_sha256=sha(inputs['backup']),original_dtbo_sha256=sha(inputs['original_dtbo']),
        candidate_plan_sha256=sha((ROOT/'boot/candidate-plan.json').read_bytes()),
        mkbootimg_commit=lock['commit'],mkbootimg_archive_sha256=lock['sha256'],
        builder_sha256=sha(Path(__file__).read_bytes()),validator_sha256=sha((ROOT/'boot/check_candidate.py').read_bytes()),
        local_tooling_sha256={name:sha((ROOT/'boot'/name).read_bytes()) for name in
            ('build_candidate.py','check_candidate.py','common.py','bootv2.py','candidate-plan.json')},
        pair_audit_sha256=sha((ROOT/'artifacts/boot-review/original-pair-report.json').read_bytes()),
        early_write_audit_sha256=sha((ROOT/'artifacts/boot-review/early-write-audit.json').read_bytes()),
        original_load_fields_preserved=True,original_os_metadata_preserved=True,recovery_dtbo_embedded=False,
        ncm_runtime_enabled=False,runtime_ready=False,deployment_allowed=False,device_commands_run=False)
    (folder/'manifest.json').write_text(json.dumps(manifest,indent=2))
    for name in ('NOTICE','NOTICE.toolchain'):
        source=ROOT/'artifacts/initramfs-review'/name
        if source.is_file(): shutil.copyfile(source,folder/name)
    print(json.dumps(dict(image=str(image),bytes=manifest['bytes'],sha256=manifest['candidate_sha256'],
                         static_checks_passed=True,aosp_unpack_matches=True,runtime_ready=False),indent=2))


if __name__=='__main__': main()
