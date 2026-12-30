"""Extract signed Ubuntu Wayland packages to an isolated cache only."""
from build_runtime import ROOT,CACHE,sha,run
import os,json
PACKAGES=('libwayland-dev','libwayland-client0','libwayland-server0','libffi8')
def deps():
    apt=CACHE/'apt';apt.mkdir(parents=True,exist_ok=True)
    (apt/'lists/partial').mkdir(parents=True,exist_ok=True)
    (apt/'archives/partial').mkdir(parents=True,exist_ok=True)
    download=apt/'wayland';download.mkdir(exist_ok=True)
    sources=apt/'arm64.list'
    sources.write_text('\n'.join('deb [arch=arm64] https://ports.ubuntu.com/ubuntu-ports '+suite+' main universe'
        for suite in ('noble','noble-updates','noble-security'))+'\n')
    options=['-o','Dir::Etc::sourcelist='+str(sources),'-o','Dir::Etc::sourceparts=-',
        '-o','Dir::State::lists='+str(apt/'lists'),'-o','Dir::Cache::archives='+str(apt/'archives'),
        '-o','Dir::Cache::pkgcache='+str(apt/'pkgcache.bin'),'-o','Dir::Cache::srcpkgcache='+str(apt/'srcpkgcache.bin'),
        '-o','APT::Architecture=arm64','-o','APT::Architectures=arm64','-o','APT::Sandbox::User='+os.environ.get('USER','xumk')]
    if not list((apt/'lists').glob('*Packages*')): run(['apt-get',*options,'update','-qq'])
    lock_path=ROOT/'graphics/g4-dependencies-lock.json'
    lock=json.loads(lock_path.read_text()) if lock_path.exists() else None
    names=[p['package']+':arm64='+p['version'] for p in lock['packages']] if lock else [p+':arm64' for p in PACKAGES]
    run(['apt-get',*options,'download',*names],cwd=download)
    sysroot=CACHE/'g4-root';sysroot.mkdir(exist_ok=True)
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


if __name__=="__main__": deps()
