"""Host-only comparative userspace test under the graphics worker AS limit."""
import json
from pathlib import Path
import resource
import subprocess
from build_runtime import ROOT,CACHE


def main():
    out=ROOT/'artifacts/graphics-candidate';target=out/'graphics-query-glibc-test'
    subprocess.run(['aarch64-linux-gnu-gcc','--sysroot='+str(CACHE/'sysroot'),'-static','-O2','-Wall','-Wextra','-Werror',
        '-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-Wl,-z,noexecstack',
        '-I'+str(ROOT/'local/upstream/graphics-kernel-review/include/uapi'),str(ROOT/'graphics/probe.c'),'-o',str(target)],check=True,timeout=30)
    def limits():
        resource.setrlimit(resource.RLIMIT_AS,(512*1024*1024,512*1024*1024))
        resource.setrlimit(resource.RLIMIT_CORE,(0,0))
    cases={}
    for name,binary in [('bionic',ROOT/'artifacts/graphics-review/graphics-query-UNTESTED'),('glibc',target)]:
        result=subprocess.run(['qemu-aarch64','-R','0',str(binary),'--selftest'],capture_output=True,text=True,timeout=15,preexec_fn=limits)
        cases[name]=dict(exit_code=result.returncode,stdout=result.stdout,stderr=result.stderr)
    (out/'query-memory-host-test.json').write_text(json.dumps(dict(method='Host userspace QEMU with reserved guest VA disabled and 512 MiB host AS limit',
        phone_executed=False,cases=cases),indent=2)+'\n')
    print(json.dumps(cases,indent=2))
    if cases['glibc']['exit_code']!=0: raise ValueError('GNU query selftest failed under worker memory limit')


if __name__=='__main__': main()
