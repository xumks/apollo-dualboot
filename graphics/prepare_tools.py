"""Install only the locked pure-Python Meson wheel into the WSL build cache."""
import hashlib
import json
from pathlib import Path,PurePosixPath
import shutil
import subprocess
import urllib.request
import zipfile
from build_runtime import ROOT,CACHE


def main():
    lock=json.loads((ROOT/'graphics/host-build-tools-lock.json').read_text())
    CACHE.mkdir(parents=True,exist_ok=True);wheel=CACHE/lock['wheel']
    if not wheel.exists():
        with urllib.request.urlopen(lock['url'],timeout=60) as response: wheel.write_bytes(response.read())
    with wheel.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=lock['sha256']: raise ValueError('Meson wheel lock mismatch')
    target=CACHE/'tools/meson-python';target.mkdir(parents=True,exist_ok=True)
    with zipfile.ZipFile(wheel) as archive:
        for name in archive.namelist():
            path=PurePosixPath(name)
            if path.is_absolute() or '..' in path.parts or '\\' in name: raise ValueError('Unsafe wheel path')
        archive.extractall(target)
    command=CACHE/'tools/bin/meson';command.parent.mkdir(parents=True,exist_ok=True)
    command.write_text('#!/usr/bin/python3\nimport sys\nsys.path.insert(0,'+repr(str(target))+')\nfrom mesonbuild.mesonmain import main\nsys.exit(main())\n')
    command.chmod(0o755)
    tools={}
    for name,version_arg in [('aarch64-linux-gnu-gcc','--version'),('aarch64-linux-gnu-g++','--version'),
            ('aarch64-linux-gnu-ld','--version'),('glslangValidator','--version'),('ninja','--version'),('qemu-aarch64','--version')]:
        binary=Path(shutil.which(name) or '')
        if not binary.is_file(): raise ValueError('Required host tool missing: '+name)
        result=subprocess.run([name,version_arg],capture_output=True,text=True,check=True,timeout=10)
        with binary.open('rb') as f: digest=hashlib.file_digest(f,'sha256').hexdigest()
        tools[name]=dict(version=result.stdout.splitlines()[0],sha256=digest)
    (ROOT/'graphics/native-toolchain-record.json').write_text(json.dumps(dict(meson=lock,tools=tools),indent=2)+'\n')
    print('Locked Meson prepared; native cross-toolchain versions and hashes recorded')


if __name__=='__main__': main()
