"""Offline graphics preparation; never invokes ADB, fastboot or target programs."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import stat
import struct
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
sys.path.insert(0,str(ROOT/'boot'))
from ramfs import elf_report,newc,unpack,kernel_report
from inspect_boot import parse_fdt
from ncm_profile import render_source


def sha(data): return hashlib.sha256(data).hexdigest()


def locked_files(lock_path,base):
    lock=json.loads(lock_path.read_text())
    for entry in lock['files']:
        data=(base/entry['path']).read_bytes()
        if len(data)!=entry['bytes'] or sha(data)!=entry['sha256']:
            raise ValueError('Locked file mismatch: '+entry['path'])
    return lock


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--clang',required=True,type=Path)
    args=parser.parse_args()
    kernel=locked_files(ROOT/'graphics/kernel-source-lock.json',ROOT/'local/upstream/graphics-kernel-review')
    mesa=locked_files(ROOT/'graphics/mesa-source-lock.json',ROOT/'local/upstream/mesa-graphics-review')
    ncm=ROOT/'artifacts/ncm-validation'
    tested=json.loads((ROOT/'docs/ncm-exit-live-validation.json').read_text())
    ncm_manifest=json.loads((ncm/'build-manifest.json').read_text())
    if sha((ncm/'candidate/apollo-ncm-validation-UNTESTED.img').read_bytes())!=tested['image_sha256']:
        raise ValueError('Known-good NCM image changed')
    if sha(render_source().encode())!=ncm_manifest['source_sha256']:
        raise ValueError('Known-good PID1 source changed')
    config=(ROOT/'kernel/configs/apollo-ram-review.config').read_text()
    contract=kernel_report(config)
    if not contract['profile_eligible']: raise ValueError('Storage/NCM kernel contract no longer eligible')
    out=ROOT/'artifacts/graphics-review';out.mkdir(parents=True,exist_ok=True)
    include=ROOT/'local/upstream/graphics-kernel-review/include/uapi'
    flags=['--target=aarch64-linux-android28','-O2','-Wall','-Wextra','-Werror',
           '-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-ffile-prefix-map='+str(ROOT)+'=/src']
    executable=out/'graphics-query-UNTESTED'
    subprocess.run([str(args.clang),*flags,'-static','-Wl,--build-id=none','-Wl,-z,noexecstack',
                    '-Wl,-z,max-page-size=4096','-I'+str(include),str(ROOT/'graphics/probe.c'),'-o',str(executable)],check=True,timeout=90)
    elf=elf_report(executable.read_bytes())
    host=json.loads((out/'host-tests.json').read_text())
    if not host['passed'] or not host['host_device_entry_points_compiled_out'] or not host['selected_kgsl_uapi_match'] or host['source_sha256']!=sha((ROOT/'graphics/probe.c').read_bytes()):
        raise ValueError('Host graphics ABI/CLI evidence missing or stale')
    obj=out/'vulkan-offscreen-UNLINKED.o'
    subprocess.run([str(args.clang),*flags,'-c',str(ROOT/'graphics/vk_smoke.c'),'-o',str(obj)],check=True,timeout=90)
    object_data=obj.read_bytes()
    if object_data[:4]!=b'\x7fELF' or struct.unpack_from('<HH',object_data,16)!=(1,183):
        raise ValueError('Expected AArch64 relocatable Vulkan object')
    baseline=json.loads((out/'android-baseline.json').read_text())
    expected={'a650_gmu.bin','a650_sqe.fw','a650_zap.b00','a650_zap.b01','a650_zap.b02','a650_zap.elf','a650_zap.mdt'}
    if {f['name'] for f in baseline['firmware']}!=expected: raise ValueError('Firmware allowlist mismatch')
    entries=[dict(name=n,mode=stat.S_IFDIR|0o755) for n in ('lib','lib/firmware')]
    for f in baseline['firmware']:
        data=(out/'firmware'/f['name']).read_bytes()
        if sha(data)!=f['sha256'] or len(data)!=f['bytes']: raise ValueError('Firmware hash mismatch')
        entries.append(dict(name='lib/firmware/'+f['name'],mode=stat.S_IFREG|0o644,data=data))
    fragment=gzip.compress(newc(entries),mtime=0,compresslevel=9)
    unpack(fragment) # Independently check newc bounds and safe paths.
    (out/'firmware-fragment-NOT-A-BOOT-IMAGE.cpio.gz').write_bytes(fragment)
    nodes,_=parse_fdt((ROOT/'artifacts/live-validation/stock-temp-recovery-runtime.dtb').read_bytes())
    panel='qcom,mdss_dsi_j3s_37_02_0a_dsc_video'
    panel_nodes=[p for p in nodes if p.rsplit('/',1)[-1]==panel]
    if len(panel_nodes)!=1: raise ValueError('Selected panel not uniquely present in original applied DTB/DTBO')
    gpus=[p for p,v in nodes.items() if b'qcom,kgsl-3d0' in v.get('compatible',b'').split(b'\0')]
    zaps=[p for p,v in nodes.items() if v.get('qcom,firmware-name',b'').rstrip(b'\0')==b'a650_zap']
    if len(gpus)!=1 or not zaps: raise ValueError('GPU/ZAP nodes missing in original applied DTB/DTBO')
    report=dict(stage='offline-graphics-preparation',hardware_executed=False,boot_image_built=False,
        kernel_source_commit=kernel['commit'],mesa_review_commit=mesa['commit'],
        known_good_ncm_image_sha256=tested['image_sha256'],known_good_pid1_source_preserved=True,
        kernel_contract=contract,original_dtbo_preserved=True,flash_performed=False,partition_edit_performed=False,
        android_observations=dict(gpu=baseline['queries']['gpu_model']['stdout'],
            modes=baseline['queries']['display_modes']['stdout'].splitlines(),
            display_driver='msm_drm / qcom,sde-kms',gpu_driver='kgsl-3d',
            display_boot_arguments=baseline['display_boot_arguments'],fb0_present=False,
            note='Android evidence; not proof that the RAM Linux graphics path works'),
        original_applied_tree=dict(selected_panel=panel_nodes,gpu=gpus,zap=zaps),
        firmware=dict(files=baseline['firmware'],total_bytes=sum(f['bytes'] for f in baseline['firmware']),
            fragment_sha256=sha(fragment),fragment_bytes=len(fragment),embedded_in_boot_image=False,public_redistribution_authorized=False),
        host_checks=host,
        probe=dict(source_sha256=sha((ROOT/'graphics/probe.c').read_bytes()),elf=elf,
            modes=['--selftest','--drm-query','--kgsl-query'],modeset=False,gpu_submission=False,target_executed=False),
        vulkan_smoke=dict(source_sha256=sha((ROOT/'graphics/vk_smoke.c').read_bytes()),object_sha256=sha(object_data),
            object_machine='AArch64',linked=False,target_executed=False,offscreen_pixels=64,shader_pipeline_tested=False),
        compiler=dict(sha256=sha(args.clang.read_bytes()),flags=flags),
        unresolved=['Graphics worker supervision and fixed NCM result endpoint are designed but not integrated into PID1.',
                    'AArch64 Linux Vulkan loader, full pinned Mesa source and runtime dependency bundle are not built.',
                    'KGSL property/ioctl compatibility, firmware loading and memory allocation require RAM-Linux validation.',
                    'KMS scanout allocation, framebuffer import and SDE atomic properties are not implemented or validated.',
                    'The existing 180-second parent timer cannot recover a global kernel hang.'])
    (out/'build-review.json').write_text(json.dumps(report,indent=2)+'\n')
    (ROOT/'docs/graphics-review.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(probe_static_check=True,vulkan_object_compiled=True,firmware_fragment_bytes=len(fragment),
                         known_good_ncm_preserved=True,hardware_executed=False,boot_image_built=False),indent=2))


if __name__=='__main__': main()
