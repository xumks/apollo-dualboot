"""Isolated Wayland dependencies and local protocol harness."""
from build_runtime import CACHE,ROOT,run,sha
import json

def prepare(output,flags):
    g=CACHE/'g4-root/usr'
    lib=g/'lib/aarch64-linux-gnu'
    lock=json.loads((ROOT/'graphics/g4-dependencies-lock.json').read_text())
    for pkg in lock['packages']:
        path=CACHE/'apt/wayland'/pkg['archive']
        if sha(path)!=pkg['sha256']: raise ValueError('Wayland package changed')
        run(['dpkg-deb','-x',path,g.parent])
    flags.extend(['-I'+str(g/'include'),'-L'+str(lib),'-Wl,-rpath-link,'+str(lib)])
    links=[ROOT/'graphics/g4_client.c',ROOT/'graphics/g4_server.c','-lwayland-client','-lwayland-server']
    libs={}
    extra=output/'lib';extra.mkdir(exist_ok=True,parents=True)
    for name in ('libwayland-client.so.0','libwayland-server.so.0','libffi.so.8'):
        data=(lib/name).read_bytes()
        libs['opt/graphics/lib/'+name]=data
        (extra/name).write_bytes(data)
    run([*flags,ROOT/'graphics/g4_test.c',*links,'-o',output/'waytest'])
    run(['qemu-aarch64','-L',ROOT/'artifacts/graphics-candidate/runtime','-E',
         'LD_LIBRARY_PATH='+str(extra)+':'+str(ROOT/'artifacts/graphics-candidate/runtime/opt/graphics/lib'),output/'waytest'],timeout=15)
    run(['qemu-aarch64','-L',ROOT/'artifacts/graphics-candidate/runtime','-E',
         'LD_LIBRARY_PATH='+str(extra)+':'+str(ROOT/'artifacts/graphics-candidate/runtime/opt/graphics/lib'),output/'waytest',output/'surfaces.bin'],timeout=15)
    return libs,links

if __name__=='__main__':
    prepare(ROOT/'artifacts/kms-g4',['aarch64-linux-gnu-gcc','--sysroot='+str(CACHE/'sysroot'),'-Wall','-Wextra','-Werror','-O2'])
