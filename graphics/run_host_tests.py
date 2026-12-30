"""Native ABI/CLI checks; host builds compile out graphics-device entry points."""
import hashlib
import json
from pathlib import Path
import subprocess

ROOT=Path(__file__).resolve().parents[1]


def main():
    out=ROOT/'artifacts/graphics-review';out.mkdir(parents=True,exist_ok=True)
    executable=out/'graphics-query-host-selftest'
    subprocess.run(['gcc','-O2','-Wall','-Wextra','-Werror','-DAPOLLO_HOST_SELFTEST_ONLY',
        '-I'+str(ROOT/'local/upstream/graphics-kernel-review/include/uapi'),str(ROOT/'graphics/probe.c'),'-o',str(executable)],check=True,timeout=30)
    result=subprocess.run([str(executable),'--selftest'],capture_output=True,text=True,check=True,timeout=5)
    data=json.loads(result.stdout)
    if not data['selftest'] or data['device_access'] or data['kgsl_info_bytes']!=40 or data['kgsl_property_bytes']!=24:
        raise ValueError('ABI selftest failed')
    for flag in ('--drm-query','--kgsl-query','/dev/sda'):
        blocked=subprocess.run([str(executable),flag],capture_output=True,timeout=5)
        if blocked.returncode!=64: raise ValueError('Native host device-access guard failed')
    # Compare selected compiled ioctl encodings, not just macro names.
    fields=['KGSL_PROP_DEVICE_INFO','KGSL_PROP_UCHE_GMEM_VADDR','KGSL_PROP_HIGHEST_BANK_BIT','KGSL_PROP_UBWC_MODE',
            'IOCTL_KGSL_DEVICE_GETPROPERTY','IOCTL_KGSL_DRAWCTXT_CREATE','IOCTL_KGSL_DRAWCTXT_DESTROY',
            'IOCTL_KGSL_GPUMEM_ALLOC_ID','IOCTL_KGSL_GPUMEM_FREE_ID','IOCTL_KGSL_GPU_COMMAND','IOCTL_KGSL_TIMESTAMP_EVENT']
    headers={'kernel':ROOT/'local/upstream/graphics-kernel-review/include/uapi/linux/msm_kgsl.h',
             'mesa':ROOT/'local/upstream/mesa-graphics-review/src/freedreno/vulkan/msm_kgsl.h'}
    abi={}
    for label,header in headers.items():
        code='#include <stdio.h>\n#include <stdint.h>\n#define __user\n#include '+json.dumps(str(header))+'\nint main(void) {\n'
        code+='\n'.join('printf("%lu\\n",(unsigned long)'+field+');' for field in fields)+'\nreturn 0; }\n'
        source=out/(label+'-kgsl-abi.c');source.write_text(code)
        binary=out/(label+'-kgsl-abi')
        subprocess.run(['gcc','-Wall','-Wextra','-Werror',str(source),'-o',str(binary)],check=True,timeout=30)
        compiled=subprocess.run([str(binary)],capture_output=True,text=True,check=True,timeout=5)
        abi[label]=dict(zip(fields,map(int,compiled.stdout.splitlines())))
    if abi['kernel']!=abi['mesa']: raise ValueError('Selected kernel/Mesa ioctl encodings differ')
    (out/'host-tests.json').write_text(json.dumps(dict(passed=True,abi=data,host_device_entry_points_compiled_out=True,
        selected_kgsl_uapi_match=True,selected_kgsl_uapi=abi,
        source_sha256=hashlib.sha256((ROOT/'graphics/probe.c').read_bytes()).hexdigest()),indent=2)+'\n')
    print('Graphics host ABI/CLI checks passed; no device access')


if __name__=='__main__': main()
