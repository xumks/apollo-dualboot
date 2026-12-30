"""Package the separately reviewed temporary NCM test. No device commands."""
import json
from pathlib import Path
import subprocess
import sys
from common import ROOT,load_inputs,sha,verify_aosp_tools
from check_candidate import validate
from ncm_profile import check_archive,POLICY,render_source


def main():
    inputs=load_inputs()
    root=ROOT/'artifacts/ncm-validation'
    host=json.loads((root/'host-tests.json').read_text())
    if not host['passed'] or not host['host_reboot_compiled_out']: raise ValueError('Host protocol test required')
    baseline=json.loads((ROOT/'docs/original-recovery-live-validation.json').read_text())
    if not baseline['returned_to_original_lineage'] or not baseline['all_eight_partitions_unchanged']:
        raise ValueError('Original Recovery roundtrip required')
    manifest=json.loads((root/'build-manifest.json').read_text())
    if host.get('source_sha256')!=manifest['source_sha256'] or host.get('host_test_sha256')!=sha((ROOT/'initramfs/validation/host_test.c').read_bytes()):
        raise ValueError('Host protocol evidence stale')
    if sha(render_source().encode())!=manifest['source_sha256']:
        raise ValueError('Current source does not match generated validation init')
    archive=(root/'initramfs-ncm.cpio.gz').read_bytes()
    if sha(archive)!=manifest['archive_sha256'] or sha((root/'validation-init.c').read_bytes())!=manifest['source_sha256']:
        raise ValueError('NCM build evidence stale')
    inputs['ramdisk']=archive
    inputs['ram_report']=check_archive(archive,inputs['config'].decode())
    inputs['plan']=dict(inputs['plan'],role='temporary-ncm-validation',ncm_runtime_enable=True)
    tools,lock=verify_aosp_tools()
    out=root/'candidate'
    out.mkdir(exist_ok=True)
    for name in ('kernel','ramdisk','dtb'): (out/name).write_bytes(inputs[name])
    original=inputs['original'];encoded=original['os_version']
    version='.'.join(str((encoded>>shift)&127) for shift in (25,18,11))
    patch=f'{2000+((encoded>>4)&127):04d}-{encoded&15:02d}'
    image=out/'apollo-ncm-validation-UNTESTED.img'
    command=[sys.executable,str(tools/'mkbootimg.py'),'--header_version','2','--pagesize','4096','--base','0',
      '--kernel',str(out/'kernel'),'--ramdisk',str(out/'ramdisk'),'--dtb',str(out/'dtb'),
      '--kernel_offset',hex(original['kernel_addr']),'--ramdisk_offset',hex(original['ramdisk_addr']),
      '--second_offset',hex(original['second_addr']),'--tags_offset',hex(original['tags_addr']),
      '--dtb_offset',hex(original['dtb_addr']),'--board',original['board'].split(b'\0')[0].decode(),
      '--os_version',version,'--os_patch_level',patch,'--cmdline',inputs['plan']['cmdline'],'--output',str(image)]
    subprocess.run(command,check=True,timeout=30)
    report=validate(image.read_bytes(),inputs)
    unpacked=out/'aosp-unpacked'
    with (out/'unpack.log').open('w') as log:
        subprocess.run([sys.executable,str(tools/'unpack_bootimg.py'),'--boot_img',str(image),'--out',str(unpacked)],
                       stdout=log,stderr=subprocess.STDOUT,check=True,timeout=30)
    for name in ('kernel','ramdisk','dtb'):
        if (unpacked/name).read_bytes()!=inputs[name]: raise ValueError('AOSP extraction mismatch')
    report.update(profile='temporary-ncm-validation',policy=POLICY,temporary_test_prepared=True,ncm_runtime_enabled=True,
                  aosp_unpack_matches=True,flash_allowed=False,runtime_ready=False,deployment_allowed=False,
                  blockers=['Experimental runtime not yet observed','No dual-boot menu; never flash this image',
                            'Early PMIC/firmware state effects and kernel-hang fallback remain bounded test risks'])
    (out/'candidate-report.json').write_text(json.dumps(report,indent=2))
    (out/'manifest.json').write_text(json.dumps(dict(image_sha256=sha(image.read_bytes()),bytes=len(image.read_bytes()),
       kernel_sha256=sha(inputs['kernel']),dtb_sha256=sha(inputs['dtb']),ramdisk_sha256=sha(archive),
       source_sha256=manifest['source_sha256'],mkbootimg_commit=lock['commit'],policy=POLICY,
       temporary_only=True,flash_allowed=False),indent=2))
    print(json.dumps(dict(bytes=len(image.read_bytes()),sha256=sha(image.read_bytes()),temporary_only=True,flash_allowed=False),indent=2))


if __name__=='__main__': main()
