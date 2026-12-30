"""Package and independently check graphics boot-v2 candidates, offline only."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import zlib
from render_init import ROOT,render
from profile import validate as validate_ramfs,sha
sys.path.insert(0,str(ROOT/'boot'))
from common import load_inputs,verify_aosp_tools
from bootv2 import parse,payload
from check_pairs import verified_backup


def validate(image,inputs,manifest):
    header=parse(image,strict=True);original=inputs['original']
    if header['page']!=4096 or header['cmdline']!=inputs['plan']['cmdline']: raise ValueError('Graphics header/cmdline mismatch')
    for key in ('kernel_addr','ramdisk_addr','second_addr','tags_addr','dtb_addr','board','os_version'):
        if header[key]!=original[key]: raise ValueError('Original geometry/metadata changed: '+key)
    for name in ('kernel','ramdisk','dtb'):
        if payload(image,header,name)!=inputs[name]: raise ValueError('Graphics image component mismatch')
    if len(image)>len(inputs['backup']): raise ValueError('Candidate exceeds original 128 MiB envelope')
    for name in ('kernel','dtb'):
        if len(inputs[name])>original['sections'][name][1]: raise ValueError('Kernel/DTB envelope exceeded')
    _,recovery=verified_backup('recovery');recovery_header=parse(recovery)
    recovery_ram=payload(recovery,recovery_header,'ramdisk')
    if len(inputs['ramdisk'])>len(recovery_ram): raise ValueError('Graphics ramdisk exceeds tested original Recovery compressed envelope')
    inflater=zlib.decompressobj(31)
    recovery_expanded=inflater.decompress(recovery_ram,128*1024*1024+1)
    if not inflater.eof or inflater.unused_data or len(recovery_expanded)>128*1024*1024: raise ValueError('Recovery gzip bounds')
    ram=validate_ramfs(inputs['ramdisk'],inputs['config'].decode(),manifest['stage_limit'],manifest['init_sha256'])
    # Bound both compressed and expanded RAM payloads; neither is a runtime map proof.
    if ram['expanded_file_bytes']>len(recovery_expanded): raise ValueError('Graphics expanded files exceed original Recovery expanded archive')
    return dict(structural_checks_passed=True,image_sha256=sha(image),image_bytes=len(image),header_version=2,
        stage_limit=manifest['stage_limit'],parent_return_timeout_seconds=180,original_dtbo_sha256=sha(inputs['original_dtbo']),
        original_dtb_bundle_preserved=True,original_kernel_preserved=True,original_metadata_and_load_fields_preserved=True,
        ramdisk_compressed_bytes=len(inputs['ramdisk']),original_boot_ramdisk_compressed_bytes=original['sections']['ramdisk'][1],
        tested_recovery_ramdisk_compressed_bytes=len(recovery_ram),tested_recovery_expanded_archive_bytes=len(recovery_expanded),
        ramdisk_exceeds_original_boot_size=len(inputs['ramdisk'])>original['sections']['ramdisk'][1],
        within_tested_recovery_size_envelope=True,ramfs_checks=ram,cmdline=header['cmdline'],
        components={name:dict(bytes=len(inputs[name]),sha256=sha(inputs[name])) for name in ('kernel','ramdisk','dtb')},
        runtime_address_layout_verified=False,hardware_validated=False,target_executed=False,flash_allowed=False,
        deployment_allowed=False,blockers=['Static size envelopes do not verify ABL runtime relocation for the larger initramfs.',
        'Graphics, firmware activation and the modified PID1 still require a separately authorized temporary boot.',
        'No display modesetting, shader pipeline, persistent installation or dual-boot menu is provided.'])


def build(limit):
    inputs=load_inputs();tools,tool_lock=verify_aosp_tools()
    root=ROOT/'artifacts/graphics-candidate';folder=root/('query' if limit==2 else 'offscreen')
    manifest=json.loads((folder/'build-manifest.json').read_text())
    if manifest['stage_limit']!=limit or manifest['source_sha256']!=sha(render().encode()): raise ValueError('Graphics PID1 evidence stale')
    if manifest['runtime_manifest_sha256']!=sha((root/'runtime-manifest.json').read_bytes()) or manifest['integration_tests_sha256']!=sha((root/'integration-tests.json').read_bytes()):
        raise ValueError('Graphics runtime/test evidence stale')
    ram=(folder/'initramfs.cpio.gz').read_bytes()
    if sha(ram)!=manifest['archive_sha256']: raise ValueError('Graphics ramdisk changed')
    inputs['ramdisk']=ram
    panel='msm_drm.dsi_display0=qcom,mdss_dsi_j3s_37_02_0a_dsc_video:'
    inputs['plan']=dict(inputs['plan'],cmdline=inputs['plan']['cmdline']+' firmware_class.path=/lib/firmware '+panel)
    for name in ('kernel','ramdisk','dtb'): (folder/name).write_bytes(inputs[name])
    original=inputs['original'];encoded=original['os_version']
    version='.'.join(str((encoded>>shift)&127) for shift in (25,18,11))
    patch=f'{2000+((encoded>>4)&127):04d}-{encoded&15:02d}'
    image=folder/('apollo-graphics-'+('query' if limit==2 else 'offscreen')+'-UNTESTED.img')
    command=[sys.executable,str(tools/'mkbootimg.py'),'--header_version','2','--pagesize','4096','--base','0',
        '--kernel',str(folder/'kernel'),'--ramdisk',str(folder/'ramdisk'),'--dtb',str(folder/'dtb'),
        '--kernel_offset',hex(original['kernel_addr']),'--ramdisk_offset',hex(original['ramdisk_addr']),
        '--second_offset',hex(original['second_addr']),'--tags_offset',hex(original['tags_addr']),
        '--dtb_offset',hex(original['dtb_addr']),'--board',original['board'].split(b'\0')[0].decode(),
        '--os_version',version,'--os_patch_level',patch,'--cmdline',inputs['plan']['cmdline'],'--output',str(image)]
    subprocess.run(command,check=True,timeout=30)
    report=validate(image.read_bytes(),inputs,manifest)
    unpacked=folder/'aosp-unpacked'
    with (folder/'unpack.log').open('w') as log:
        subprocess.run([sys.executable,str(tools/'unpack_bootimg.py'),'--boot_img',str(image),'--out',str(unpacked)],
                       stdout=log,stderr=subprocess.STDOUT,check=True,timeout=30)
    for name in ('kernel','ramdisk','dtb'):
        if (unpacked/name).read_bytes()!=inputs[name]: raise ValueError('AOSP unpack mismatch')
    report.update(aosp_unpack_matches=True,mkbootimg_commit=tool_lock['commit'])
    (folder/'candidate-report.json').write_text(json.dumps(report,indent=2)+'\n')
    (ROOT/'docs'/('graphics-'+('query' if limit==2 else 'offscreen')+'-candidate.json')).write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(image=image.name,bytes=len(image.read_bytes()),sha256=sha(image.read_bytes()),static_checks=True,target_executed=False),indent=2))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--limit',type=int,choices=(2,3),required=True)
    build(parser.parse_args().limit)
