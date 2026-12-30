"""Linux host: stage only the needed arm64 libraries and test loader resolution."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import resource
from build_runtime import ROOT,CACHE,run,sha
from elf_runtime import inspect,closure


def main():
    out=ROOT/'artifacts/graphics-candidate';out.mkdir(parents=True,exist_ok=True)
    bundle=out/'runtime';library=bundle/'opt/graphics/lib';binary=bundle/'opt/graphics/bin'
    library.mkdir(parents=True,exist_ok=True);binary.mkdir(parents=True,exist_ok=True)
    meson=CACHE/'tools/bin/meson'
    install=CACHE/'install'
    with (CACHE/'install.log').open('w') as log:
        run([meson,'install','-C',CACHE/'build','--no-rebuild','--destdir',install,'--tags','runtime','--strip'],stdout=log,stderr=subprocess.STDOUT)
    driver=install/'opt/graphics/lib/libvulkan_freedreno.so'
    if not driver.is_file(): raise ValueError('Installed Turnip library not found')
    shutil.copyfile(driver,library/driver.name)
    sysroot=CACHE/'sysroot'
    flags=['aarch64-linux-gnu-gcc','--sysroot='+str(sysroot),'-O2','-Wall','-Wextra','-Werror',
           '-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-Wl,-z,relro,-z,now,-z,noexecstack',
           '-Wl,-rpath-link,'+str(sysroot/'usr/lib/aarch64-linux-gnu')]
    run([*flags,ROOT/'graphics/vk_smoke.c','-o',binary/'vulkan-offscreen','-lvulkan'])
    run(['aarch64-linux-gnu-strip','--strip-unneeded',binary/'vulkan-offscreen'])
    run([*flags,'-static','-I'+str(ROOT/'local/upstream/graphics-kernel-review/include/uapi'),
         ROOT/'graphics/probe.c','-o',binary/'graphics-query'])
    run(['aarch64-linux-gnu-strip','--strip-unneeded',binary/'graphics-query'])
    def query_limits():
        resource.setrlimit(resource.RLIMIT_AS,(512*1024*1024,512*1024*1024))
        resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    limited=subprocess.run(['qemu-aarch64','-R','0',str(binary/'graphics-query'),'--selftest'],
        capture_output=True,text=True,timeout=15,preexec_fn=query_limits)
    if limited.returncode!=0 or json.loads(limited.stdout).get('device_access') is not False:
        raise ValueError('Packaged query failed the worker address-space test')
    records={}
    search=[sysroot/'usr/lib/aarch64-linux-gnu',sysroot/'lib/aarch64-linux-gnu',sysroot/'lib']
    pending=[library/'libvulkan_freedreno.so',binary/'vulkan-offscreen',binary/'graphics-query']
    while pending:
        file=pending.pop();path=file.relative_to(bundle).as_posix()
        if path in records: continue
        record=inspect(file.read_bytes());record.update(bytes=file.stat().st_size,sha256=sha(file))
        records[path]=record
        for name in record['needed']:
            target=library/name
            if not target.exists():
                source=next((folder/name for folder in search if (folder/name).is_file()),None)
                if source is None: raise ValueError('Missing sysroot library '+name)
                shutil.copyfile(source.resolve(),target)
            pending.append(target)
        if record['interpreter']:
            target=bundle/record['interpreter'].lstrip('/')
            target.parent.mkdir(parents=True,exist_ok=True)
            if not target.exists():
                source=next((folder/target.name for folder in search if (folder/target.name).is_file()),None)
                if source is None: raise ValueError('Missing target ELF interpreter')
                shutil.copyfile(source.resolve(),target)
            pending.append(target)
    check=closure(records)
    icd=dict(file_format_version='1.0.0',ICD=dict(library_path='/opt/graphics/lib/libvulkan_freedreno.so',api_version='1.3.0'))
    (bundle/'opt/graphics/freedreno_icd.aarch64.json').write_text(json.dumps(icd,sort_keys=True)+'\n')
    # Only an AArch64 userspace program runs here, under the host kernel. No boot
    # image, VM, phone or graphics device is used. Absence of KGSL is expected.
    if Path('/dev/kgsl-3d0').exists(): raise ValueError('Host KGSL present; refuse hardware-independent loader test')
    command=['qemu-aarch64','-strace','-L',bundle,'-E','LD_LIBRARY_PATH='+str(library),
        '-E','VK_DRIVER_FILES='+str(bundle/'opt/graphics/freedreno_icd.aarch64.json'),
        '-E','VK_LOADER_LAYERS_DISABLE=*','-E','HOME=/run/graphics',
        '-E','XDG_CACHE_HOME=/run/graphics/cache',
        '-E','MESA_SHADER_CACHE_DISABLE=true','-E','VK_LOADER_DEBUG=all',binary/'vulkan-offscreen']
    emulated=subprocess.run(list(map(str,command)),capture_output=True,text=True,timeout=20)
    (out/'loader-host-test.log').write_text(emulated.stdout+'\n'+emulated.stderr)
    if emulated.returncode!=1 or '"passed":false' not in emulated.stdout:
        raise ValueError('Expected clean no-GPU failure, inspect loader-host-test.log')
    if 'libvulkan_freedreno.so' not in emulated.stderr or 'cannot open shared object' in emulated.stderr:
        raise ValueError('Turnip loader resolution not verified')
    kgsl_missing=[line for line in emulated.stderr.splitlines() if '/dev/kgsl-3d0' in line and 'errno=2' in line]
    if not kgsl_missing: raise ValueError('Turnip did not reach the expected missing-KGSL open')
    options=json.loads((CACHE/'build/meson-info/intro-buildoptions.json').read_text())
    values={o['name']:o['value'] for o in options}
    if values['freedreno-kmds']!=['kgsl'] or values['vulkan-drivers']!=['freedreno'] or values['shader-cache']!='disabled':
        raise ValueError('Unexpected effective Mesa driver/cache configuration')
    package_lock=json.loads((ROOT/'graphics/runtime-dependencies-lock.json').read_text())
    report=dict(mesa_commit=json.loads((ROOT/'graphics/mesa-source-lock.json').read_text())['commit'],
        mesa_version=(CACHE/'source/VERSION').read_text().strip(),mesa_source_patches=False,
        libraries_built=True,loader_origin='Ubuntu arm64 binary dependency package, not locally source-built',
        elf_records=records,closure=check,icd=icd,total_elf_bytes=sum(r['bytes'] for r in records.values()),
        effective_options={k:values[k] for k in ('freedreno-kmds','vulkan-drivers','gallium-drivers','platforms','shader-cache','egl','gbm','opengl')},
        host_loader_test=dict(passed=True,method='qemu-aarch64 userspace only; no boot image',gpu_available=False,kgsl_open_enoent_verified=True,
            expected_no_gpu_exit=emulated.returncode,stdout=emulated.stdout),target_executed=False,
        package_lock_sha256=sha(ROOT/'graphics/runtime-dependencies-lock.json'),
        compiler=run(['aarch64-linux-gnu-gcc','--version'],capture_output=True,text=True).stdout.splitlines()[0],
        smoke_source_sha256=sha(ROOT/'graphics/vk_smoke.c'),query_source_sha256=sha(ROOT/'graphics/probe.c'),
        query_libc='GNU static libc; avoids Bionic Scudo multi-GiB address reservations',
        query_worker_memory_test=dict(passed=True,address_space_limit_bytes=512*1024*1024,stdout=limited.stdout))
    (out/'runtime-manifest.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(elf_files=len(records),elf_bytes=report['total_elf_bytes'],closure=True,host_loader_test=True,target_executed=False),indent=2))


if __name__=='__main__': main()
