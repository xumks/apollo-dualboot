"""WSL/Linux cross build of a locked headless Turnip KGSL runtime; no phone tools."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import tarfile

ROOT=Path(__file__).resolve().parents[1]
CACHE=Path.home()/'.cache/apollo-dualboot/graphics-e24dc5bd1e7f'
PACKAGES=('libc6','libc6-dev','linux-libc-dev','libgcc-s1','libstdc++6','libatomic1',
          'libdrm-dev','libdrm2','libelf-dev','libelf1t64','libzstd-dev','libzstd1',
          'zlib1g-dev','zlib1g','libexpat1-dev','libexpat1','libvulkan-dev','libvulkan1')


def run(args,**kwargs): return subprocess.run(list(map(str,args)),check=True,**kwargs)
def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()


def deps():
    apt=CACHE/'apt';apt.mkdir(parents=True,exist_ok=True)
    (apt/'lists/partial').mkdir(parents=True,exist_ok=True)
    (apt/'archives/partial').mkdir(parents=True,exist_ok=True)
    download=apt/'downloads';download.mkdir(exist_ok=True)
    sources=apt/'arm64.list'
    sources.write_text('\n'.join('deb [arch=arm64] https://ports.ubuntu.com/ubuntu-ports '+suite+' main universe'
        for suite in ('noble','noble-updates','noble-security'))+'\n')
    options=['-o','Dir::Etc::sourcelist='+str(sources),'-o','Dir::Etc::sourceparts=-',
        '-o','Dir::State::lists='+str(apt/'lists'),'-o','Dir::Cache::archives='+str(apt/'archives'),
        '-o','Dir::Cache::pkgcache='+str(apt/'pkgcache.bin'),'-o','Dir::Cache::srcpkgcache='+str(apt/'srcpkgcache.bin'),
        '-o','APT::Architecture=arm64','-o','APT::Architectures=arm64','-o','APT::Sandbox::User='+os.environ.get('USER','xumk')]
    run(['apt-get',*options,'update','-qq'])
    lock_path=ROOT/'graphics/runtime-dependencies-lock.json'
    lock=json.loads(lock_path.read_text()) if lock_path.exists() else None
    names=[p['package']+':arm64='+p['version'] for p in lock['packages']] if lock else [p+':arm64' for p in PACKAGES]
    run(['apt-get',*options,'download',*names],cwd=download)
    sysroot=CACHE/'sysroot';sysroot.mkdir(exist_ok=True)
    records=[]
    for package in sorted(download.glob('*.deb')):
        meta=run(['dpkg-deb','-f',package,'Package','Version','Architecture'],capture_output=True,text=True).stdout
        fields=dict(line.split(': ',1) for line in meta.strip().splitlines())
        entry=dict(package=fields['Package'],version=fields['Version'],architecture=fields['Architecture'],
                   archive=package.name,bytes=package.stat().st_size,sha256=sha(package))
        if entry['architecture'] not in ('arm64','all'): raise ValueError('Non-target package')
        if lock and entry not in lock['packages']: raise ValueError('Dependency lock mismatch: '+package.name)
        records.append(entry)
        run(['dpkg-deb','-x',package,sysroot])
    if {r['package'] for r in records}!=set(PACKAGES): raise ValueError('Target dependency set differs')
    result=dict(origin='Ubuntu signed noble/noble-updates/noble-security arm64 repositories',packages=records)
    lock_path.write_text(json.dumps(result,indent=2)+'\n')
    print('Target dependency archives locked and extracted',flush=True)


def source():
    lock=json.loads((ROOT/'graphics/mesa-archive-lock.json').read_text())
    archive=ROOT/'local/upstream'/lock['archive']
    if sha(archive)!=lock['sha256']: raise ValueError('Mesa archive mismatch')
    destination=CACHE/'source'
    if not destination.exists():
        stage=CACHE/'extract';stage.mkdir(parents=True,exist_ok=True)
        with tarfile.open(archive,'r:gz') as data: data.extractall(stage,filter='data')
        children=list(stage.iterdir())
        if len(children)!=1: raise ValueError('Unexpected Mesa archive root')
        children[0].rename(destination);stage.rmdir()
        (destination/'.apollo-archive-sha256').write_text(lock['sha256'])
    if (destination/'.apollo-archive-sha256').read_text()!=lock['sha256']: raise ValueError('Source marker mismatch')
    subset=json.loads((ROOT/'graphics/mesa-source-lock.json').read_text())
    for f in subset['files']:
        if sha(destination/f['path'])!=f['sha256']: raise ValueError('Reviewed source mismatch')
    print('Mesa source verified: '+lock['commit'],flush=True)


def configure():
    sysroot=CACHE/'sysroot'
    cross=CACHE/'aarch64-linux.ini'
    # GCC's cross-runtime supplies compiler support; all target user libraries are staged.
    cross.write_text("[binaries]\nc = 'aarch64-linux-gnu-gcc'\ncpp = 'aarch64-linux-gnu-g++'\nar = 'aarch64-linux-gnu-ar'\nstrip = 'aarch64-linux-gnu-strip'\npkg-config = 'pkg-config'\n"
        "[host_machine]\nsystem = 'linux'\ncpu_family = 'aarch64'\ncpu = 'aarch64'\nendian = 'little'\n"
        "[properties]\nneeds_exe_wrapper = true\nsys_root = '"+str(sysroot)+"'\npkg_config_libdir = ['"+str(sysroot/ 'usr/lib/aarch64-linux-gnu/pkgconfig')+"', '"+str(sysroot/'usr/share/pkgconfig')+"']\n"
        "[built-in options]\nc_args = ['--sysroot="+str(sysroot)+"']\ncpp_args = ['--sysroot="+str(sysroot)+"']\nc_link_args = ['--sysroot="+str(sysroot)+"', '-Wl,-rpath-link,"+str(sysroot/'usr/lib/aarch64-linux-gnu')+"']\ncpp_link_args = ['--sysroot="+str(sysroot)+"', '-Wl,-rpath-link,"+str(sysroot/'usr/lib/aarch64-linux-gnu')+"']\n")
    options=[line.strip() for line in (ROOT/'graphics/mesa-offscreen-options.txt').read_text().splitlines() if line.startswith('-D')]
    meson=str(CACHE/'tools/bin/meson') if (CACHE/'tools/bin/meson').exists() else 'meson'
    run([meson,'setup',CACHE/'build',CACHE/'source','--cross-file',cross,'--prefix=/opt/graphics',*options,'-Dbuild-tests=false','--wrap-mode=nodownload'])
    print('Cross configuration complete',flush=True)


def compile_runtime():
    with (CACHE/'compile.log').open('w') as log:
        run(['ninja','-C',CACHE/'build','-j','4','src/freedreno/vulkan/libvulkan_freedreno.so',
             'src/freedreno/vulkan/freedreno_icd.aarch64.json'],stdout=log,stderr=subprocess.STDOUT)
    print('Turnip KGSL library built',flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--stage',choices=('deps','source','configure','compile'),required=True)
    args=parser.parse_args();CACHE.mkdir(parents=True,exist_ok=True)
    {'deps':deps,'source':source,'configure':configure,'compile':compile_runtime}[args.stage]()
