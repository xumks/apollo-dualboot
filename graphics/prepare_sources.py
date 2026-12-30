"""Verify locked source archives and stage a small graphics ABI/audit subset."""
import hashlib
import json
from pathlib import Path
import tarfile

ROOT=Path(__file__).resolve().parents[1]
FILES=('include/uapi/drm/drm.h','include/uapi/drm/drm_mode.h','include/uapi/linux/msm_kgsl.h',
       'drivers/gpu/msm/adreno-gpulist.h','drivers/gpu/msm/adreno_a6xx.c',
       'drivers/gpu/msm/adreno_a6xx_gmu.c','drivers/base/firmware_loader/main.c',
       'techpack/display/config/konadisp.conf','techpack/display/config/konadispconf.h',
       'techpack/display/msm/dsi/dsi_display.c','techpack/display/msm/sde/sde_kms.c',
       'techpack/display/msm/msm_drv.c','techpack/display/msm/msm_gem.c',
       'techpack/display/msm/msm_fb.c','techpack/display/msm/msm_gem_prime.c',
       'drivers/soc/qcom/subsys-pil-tz.c','drivers/soc/qcom/peripheral-loader.c')


def main():
    lock=json.loads((ROOT/'kernel/source-lock.json').read_text())
    archive=ROOT/'local/upstream'/lock['archive']
    if hashlib.file_digest(archive.open('rb'),'sha256').hexdigest()!=lock['sha256']:
        raise ValueError('Kernel archive lock mismatch')
    out=ROOT/'local/upstream/graphics-kernel-review';out.mkdir(parents=True,exist_ok=True)
    records=[]
    with tarfile.open(archive,'r:gz') as source:
        for member in source:
            relative=member.name.partition('/')[2]
            if relative not in FILES: continue
            if not member.isfile(): raise ValueError('Expected regular source file')
            data=source.extractfile(member).read()
            target=out/relative;target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(data)
            records.append(dict(path=relative,bytes=len(data),sha256=hashlib.sha256(data).hexdigest()))
    if {f['path'] for f in records}!=set(FILES): raise ValueError('Source subset incomplete')
    result=dict(repository=lock['repository'],commit=lock['commit'],archive_sha256=lock['sha256'],files=records)
    (ROOT/'graphics/kernel-source-lock.json').write_text(json.dumps(result,indent=2)+'\n')
    print('Verified and staged '+str(len(records))+' fixed graphics source/header files')


if __name__=='__main__': main()
