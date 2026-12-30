"""Offline validation of G4 attempts and the automatic Android return."""
import hashlib,json,sys
from pathlib import Path
from monitor_kms import valid_g3
root=Path(__file__).resolve().parents[1]
folder=root/'artifacts/kms-g4'
def read(path):
    return json.loads(path.read_text(encoding='utf8'))
def main(n,visual):
    if not __debug__:raise RuntimeError('Verification requires assertions')
    first=n==1
    candidate=read(root/('docs/kms-g4-first-validation.json' if first else 'docs/kms-g4-validation.json'))['candidates']['short-display']
    img=folder/'first.img' if first else folder/'short-display'/candidate['image']
    assert hashlib.sha256(img.read_bytes()).hexdigest()==candidate['image_sha256']
    raw=read(folder/f'live-{n}.json')
    assert raw['observe_auto_return'] and not raw['return_requested'] and raw['return_post_attempts']==0
    samples=raw['samples']
    t=[s['status']['return_in_seconds'] for s in samples]
    assert t==sorted(t,reverse=True) and t[0]>145 and t[-1]<10
    linux=samples[0]['status']['boot_id']
    assert all(s['status']['root']=='RAM' and not s['status']['block_devices'] and s['status']['boot_id']==linux for s in samples)
    complete=[s for s in samples if s['assessment']['complete']]
    workers=complete[-1]['graphics']['results']
    assert all(s['graphics']['results']==workers for s in complete)
    before,after=[read(root/f'artifacts/live-validation/{k}-g4-{n}.json') for k in ['before','after']]
    golden={e['partition']:e['sha256'] for e in read(root/'backups/20261228T032658Z/manifest.json')}
    assert len(golden)==8 and golden==before['partition_sha256']==after['partition_sha256']
    android=raw['android_return']
    assert android['boot_completed']=='1' and android['bootanim']=='stopped'
    assert android['lineage']==before['identity'].splitlines()[1]==after['identity'].splitlines()[1]
    assert android['boot_id']==after['identity'].splitlines()[-1]
    assert len({linux,android['boot_id'],before['identity'].splitlines()[-1]})==3
    assert (folder/f'uid-{n}.txt').read_text().strip()=='2000'
    w=workers[2]
    report=dict(image_sha256=candidate['image_sha256'],worker_exit=w['exit_code'],visual=visual,
        completed_samples=len(complete),transport_errors=len(raw['errors']),countdown=[t[0],t[-1]],
        return_post_attempts=0,android_return={k:v for k,v in android.items() if k!='boot_id'},
        partitions_match={k:True for k in golden},adb_uid=2000,direct_usb_host=False,desktop=False)
    if first:
        assert w['exit_code']==153 and not w['stdout']
        report.update(graphics_passed=False)
    else:
        assert candidate['zero_file_limit_test'] and candidate['parent_deadline_seconds']==180
        for k,v in candidate['wayland_sources'].items():
            assert hashlib.sha256((root/'graphics'/k).read_bytes()).hexdigest()==v
        assert all(r['done'] and not r['timed_out'] and not r['truncated'] and not r['exit_code'] for r in workers)
        b=json.loads(w['stdout'])
        assert valid_g3(b) and b['g4'] and b['commits']==2 and b['restored']
        assert b['events']==[0,0,0,0,0,-1,-1] and (b['plane_id'],b['crtc_id'])==(80,184)
        checks=complete[-1]['assessment']['checks']
        assert checks['wayland_gpu'] and checks['drm-query'] and checks['kgsl-query']
        report.update(graphics_passed=True,kms=b,checks=checks,pixel_checks=7*b['rendered'],
                      commit_fps=round(239000/b['elapsed_ms'],3),input_transport='NCM')
    (root/f'docs/kms-g4-live-{n}.json').write_text(json.dumps(report,indent=2)+'\n')
    print(len(complete),t[0],t[-1],android['seconds'],len(raw['errors']))
if __name__=='__main__':main(int(sys.argv[1]),sys.argv[2])
