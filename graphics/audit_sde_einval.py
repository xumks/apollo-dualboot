"""Offline source provenance and rejection-site index; no phone operations."""
import hashlib,json,tarfile
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
FILES={'techpack/display/msm/sde/'+name for name in ('sde_plane.c','sde_crtc.c','sde_encoder.c','sde_connector.c','sde_rm.c','sde_core_perf.c')}
FILES.update({'techpack/display/msm/msm_gem.c','techpack/display/msm/msm_fb.c','include/uapi/drm/drm_mode.h'})

def main():
    lock=json.loads((ROOT/'kernel/source-lock.json').read_text());archive=ROOT/'local/upstream'/lock['archive']
    with archive.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=lock['sha256']: raise ValueError('Source archive mismatch')
    records=[]
    with tarfile.open(archive,'r:gz') as tar:
        for member in tar:
            path=member.name.partition('/')[2]
            if path not in FILES: continue
            data=tar.extractfile(member).read();target=ROOT/'local/upstream/graphics-kernel-review'/path
            if target.read_bytes()!=data: raise ValueError('Cached source differs: '+path)
            markers=[]
            for i,line in enumerate(data.decode().splitlines(),1):
                if any(word in line for word in ('_sde_plane_validate_shared_crtc','_sde_plane_validate_fb','sde_crtc_atomic_check(',
                    '_sde_encoder_atomic_check_reserve','msm_gem_dumb_create','fb_translation_mode','DRM_MODE_ATOMIC_TEST_ONLY')):
                    markers.append(dict(line=i,marker=line.strip()))
            records.append(dict(path=path,sha256=hashlib.sha256(data).hexdigest(),markers=markers))
    if {r['path'] for r in records}!=FILES: raise ValueError('Audit source incomplete')
    report=dict(kernel_commit=lock['commit'],archive_sha256=lock['sha256'],files=records,
        confirmed_root_cause=False,findings=[
        'Continuous-splash SSPP ownership may reject a CRTC that appears idle in standard DRM properties.',
        'Framebuffer nonsecure/secure attributes must match fb_translation_mode; old tool relied on defaults.',
        'Plane geometry/scaler/multirect, CRTC ROI/performance, encoder topology reservation can all reject an active configuration.',
        'Dumb buffers use driver-aligned pitch and MSM_BO_SCANOUT|MSM_BO_WC; 4352-byte pitch alone is not evidence of error.',
        'A successful inactive restore TEST_ONLY does not exercise the forward enable/modeset path.'],
        correction_scope='Compatibility handling and diagnostic observability; no assertion that EINVAL is fixed on hardware')
    (ROOT/'docs/sde-einval-source-audit.json').write_text(json.dumps(report,indent=2)+'\n')
    print('Verified '+str(len(records))+' fixed source files; exact runtime rejection remains unconfirmed')

if __name__=='__main__': main()
