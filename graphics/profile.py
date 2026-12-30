"""Exact graphics initramfs allowlist; does not relax the NCM-only validator."""
import gzip
import hashlib
import json
from pathlib import Path
import re
import stat
import subprocess
import sys
from render_init import ROOT,render
from elf_runtime import inspect as inspect_elf,closure
sys.path.insert(0,str(ROOT/'scripts'))
sys.path.insert(0,str(ROOT/'boot'))
from ramfs import newc,unpack,elf_report
from ncm_profile import check_archive as check_ncm,POLICY as NCM_POLICY
from bootv2 import parse,payload


def sha(data): return hashlib.sha256(data).hexdigest()
def policy(limit):
    if limit not in (2,3): raise ValueError('Fixed stage limit required')
    return dict(NCM_POLICY,purpose='temporary-graphics-validation',endpoints=['GET /status','POST /return','GET /graphics'],
        graphics_stage_limit=limit,worker_timeout_seconds=8,worker_result_bytes=1024,modeset=False,
        gpu_submission=limit==3,parent_deadline_reset=False)


def base_entries():
    image=(ROOT/'artifacts/ncm-validation/candidate/apollo-ncm-validation-UNTESTED.img').read_bytes()
    tested=json.loads((ROOT/'docs/ncm-exit-live-validation.json').read_text())
    if sha(image)!=tested['image_sha256']: raise ValueError('Tested NCM image changed')
    return unpack(payload(image,parse(image,strict=True),'ramdisk'))


def runtime_files():
    root=ROOT/'artifacts/graphics-candidate'
    manifest=json.loads((root/'runtime-manifest.json').read_text())
    if manifest['smoke_source_sha256']!=sha((ROOT/'graphics/vk_smoke.c').read_bytes()) or manifest['package_lock_sha256']!=sha((ROOT/'graphics/runtime-dependencies-lock.json').read_bytes()):
        raise ValueError('Runtime source/dependency evidence stale')
    if not manifest['host_loader_test']['passed'] or manifest['target_executed']:
        raise ValueError('Runtime validation state inconsistent')
    if manifest.get('query_source_sha256')!=sha((ROOT/'graphics/probe.c').read_bytes()) or not manifest.get('query_worker_memory_test',{}).get('passed'):
        raise ValueError('Query worker source/memory-limit evidence missing or stale')
    files={}
    for path,record in manifest['elf_records'].items():
        allowed=path in ('opt/graphics/bin/graphics-query','opt/graphics/bin/vulkan-offscreen','lib/ld-linux-aarch64.so.1')
        allowed=allowed or bool(re.fullmatch(r'opt/graphics/lib/(?:lib[\w+.-]+|ld-linux-aarch64)\.so(?:\.[\w.-]+)*',path))
        if not allowed: raise ValueError('Runtime path outside strict namespace: '+path)
        data=(root/'runtime'/path).read_bytes()
        if len(data)!=record['bytes'] or sha(data)!=record['sha256']: raise ValueError('Runtime file hash mismatch')
        parsed=inspect_elf(data)
        for key in ('needed','interpreter','soname'):
            if parsed[key]!=record[key]: raise ValueError('ELF manifest mismatch')
        mode=0o755 if '/bin/' in path or path=='lib/ld-linux-aarch64.so.1' else 0o644
        files[path]=dict(name=path,mode=stat.S_IFREG|mode,data=data)
    closure({path:inspect_elf(entry['data']) for path,entry in files.items()})
    icd_path='opt/graphics/freedreno_icd.aarch64.json'
    icd=(root/'runtime'/icd_path).read_bytes()
    if json.loads(icd)!=manifest['icd'] or len(icd)>1024: raise ValueError('ICD mismatch')
    if manifest['icd']['ICD']['library_path']!='/opt/graphics/lib/libvulkan_freedreno.so': raise ValueError('Wrong ICD driver')
    files[icd_path]=dict(name=icd_path,mode=stat.S_IFREG|0o644,data=icd)
    firmware=json.loads((ROOT/'artifacts/graphics-review/android-baseline.json').read_text())['firmware']
    expected={'a650_gmu.bin','a650_sqe.fw','a650_zap.b00','a650_zap.b01','a650_zap.b02','a650_zap.elf','a650_zap.mdt'}
    if {f['name'] for f in firmware}!=expected: raise ValueError('Firmware names differ')
    for record in firmware:
        data=(ROOT/'artifacts/graphics-review/firmware'/record['name']).read_bytes()
        if len(data)!=record['bytes'] or sha(data)!=record['sha256']: raise ValueError('Firmware hash mismatch')
        path='lib/firmware/'+record['name'];files[path]=dict(name=path,mode=stat.S_IFREG|0o644,data=data)
    directories={'run'}
    for path in files:
        parent=Path(path).parent
        while str(parent)!='.':
            directories.add(parent.as_posix());parent=parent.parent
    for path in sorted(directories): files[path]=dict(name=path,mode=stat.S_IFDIR|0o755,data=b'')
    ordered=sorted(files,key=lambda path:(0 if stat.S_ISDIR(files[path]['mode']) else 1,path.count('/'),path))
    return {path:files[path] for path in ordered},manifest


def validate(data,config,limit,init_sha):
    entries=unpack(data,max_archive=32*1024*1024);byname={e['name']:e for e in entries}
    base={e['name']:e for e in base_entries()}
    additions,runtime=runtime_files()
    if set(base)&set(additions): raise ValueError('Runtime overrides baseline files')
    if set(byname)!=set(base)|set(additions): raise ValueError('Graphics archive exact allowlist differs')
    for path,expected in base.items():
        if byname[path]['mode']!=expected['mode'] or byname[path]['rdev']!=expected['rdev']:
            raise ValueError('Baseline metadata differs: '+path)
    for path,expected in additions.items():
        actual=byname[path]
        if actual['mode']!=expected['mode'] or actual['data']!=expected['data'] or actual['rdev']!=(0,0):
            raise ValueError('Graphics runtime entry differs: '+path)
    if json.loads(byname['etc/apollo/policy.json']['data'])!=policy(limit): raise ValueError('Graphics policy differs')
    if sha(byname['init']['data'])!=init_sha: raise ValueError('Graphics PID1 hash differs')
    init=elf_report(byname['init']['data'])
    normalized=[]
    for path in base:
        item=dict(byname[path])
        if path in ('init','etc/apollo/policy.json','etc/apollo/BUILD-STATUS'): item=base[path]
        normalized.append(item)
    original=check_ncm(newc(normalized),config)
    if not original['kernel']['profile_eligible']: raise ValueError('Storage/NCM contract failed')
    return dict(profile='temporary-graphics-validation',archive_check_ok=True,sha256=sha(data),
        entry_count=len(entries),parent_directories_precede_children=True,expanded_file_bytes=sum(len(e['data']) for e in entries),
        init=init,policy=policy(limit),elf_closure=runtime['closure'],kernel=original['kernel'],
        parent_deadline_seconds=180,runtime_ready=False,hardware_validated=False,deployment_allowed=False)


def prepare(clang,limit):
    out=ROOT/'artifacts/graphics-candidate';out.mkdir(parents=True,exist_ok=True)
    source=render().encode();(out/'graphics-init.c').write_bytes(source)
    tests=json.loads((out/'integration-tests.json').read_text())
    if not tests['passed'] or tests['source_sha256']!=sha(source): raise ValueError('Integration test evidence stale')
    target=out/('query' if limit==2 else 'offscreen');target.mkdir(exist_ok=True)
    executable=target/'init'
    flags=['--target=aarch64-linux-android28','-static','-O2','-Wall','-Wextra','-Werror',
        '-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-Wl,--build-id=none','-Wl,-z,noexecstack',
        '-Wl,-z,max-page-size=4096','-ffile-prefix-map='+str(ROOT)+'=/src','-DAPOLLO_GRAPHICS_STAGE_LIMIT='+str(limit)]
    subprocess.run([str(clang),*flags,str(out/'graphics-init.c'),'-o',str(executable)],check=True,timeout=90)
    entries=base_entries()
    for e in entries:
        if e['name']=='init': e['data']=executable.read_bytes()
        if e['name']=='etc/apollo/policy.json': e['data']=json.dumps(policy(limit),sort_keys=True).encode()
        if e['name']=='etc/apollo/BUILD-STATUS': e['data']=b'OFFLINE GRAPHICS CANDIDATE. NO FLASH. NO TARGET VALIDATION.\n'
    additions,runtime=runtime_files();entries+=list(additions.values())
    archive=gzip.compress(newc(entries),mtime=0,compresslevel=9)
    report=validate(archive,(ROOT/'artifacts/kernel-review/final.config').read_text(),limit,sha(executable.read_bytes()))
    (target/'initramfs.cpio.gz').write_bytes(archive)
    (target/'ramfs-report.json').write_text(json.dumps(report,indent=2)+'\n')
    manifest=dict(stage_limit=limit,source_sha256=sha(source),init_sha256=sha(executable.read_bytes()),
        archive_sha256=sha(archive),archive_bytes=len(archive),compiler_sha256=sha(clang.read_bytes()),flags=flags,
        runtime_manifest_sha256=sha((out/'runtime-manifest.json').read_bytes()),integration_tests_sha256=sha((out/'integration-tests.json').read_bytes()))
    (target/'build-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
    print(json.dumps(dict(stage_limit=limit,archive_bytes=len(archive),entries=len(entries),static_check=True)))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--clang',required=True,type=Path)
    parser.add_argument('--limit',required=True,type=int,choices=(2,3));args=parser.parse_args();prepare(args.clang,args.limit)
