"""Verify and summarize the saved stage-window run without accessing a device."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
folder = root / 'artifacts/kms-candidate'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    raw = read(folder / 'live-stage-window-1.json')
    samples = raw['samples']
    assert raw['observe_auto_return'] and not raw['return_requested'] and raw['return_post_attempts'] == 0
    before, after = [read(root / f'artifacts/live-validation/{label}-kms-stage-window-1.json')
                     for label in ('before', 'after')]
    golden = {p['partition']: p['sha256'] for p in read(root / 'backups/20261228T032658Z/manifest.json')}
    assert len(golden) == 8 and before['partition_sha256'] == after['partition_sha256'] == golden
    android = raw['android_return']
    assert android['boot_completed'] == '1' and android['bootanim'] == 'stopped'
    assert android['boot_id'] == after['identity'].splitlines()[-1]
    assert android['lineage'] == before['identity'].splitlines()[1] == after['identity'].splitlines()[1]
    assert (folder / 'stage-window-uid.txt').read_text().strip() == '2000'
    boot = samples[0]['status']['boot_id']
    assert len({boot, before['identity'].splitlines()[-1], android['boot_id']}) == 3
    assert all(s['status']['boot_id'] == boot and s['status']['root'] == 'RAM'
               and s['status']['block_devices'] == 0 for s in samples)
    complete = [s for s in samples if s['assessment']['complete']]
    workers = complete[-1]['graphics']['results']
    assert all(s['graphics']['results'] == workers for s in complete)
    assert all(w['done'] and not w['truncated'] and not w['timed_out'] for w in workers)
    assert [w['exit_code'] for w in workers] == [0,0,1]
    assert all(complete[-1]['assessment']['checks'][q] for q in ('drm-query','kgsl-query'))
    kms = json.loads(workers[2]['stdout'])
    assert not kms['display_changed'] and not kms['restored']
    assert kms['steps'] == [0,0,0,22,22,22,0] and kms['crtc_id'] == 184 and kms['plane_id'] == 58
    assert kms['windows'] == [127,65,0] and kms['klog'][0:8] == [0,0,0,8,756,0,4,0]
    assert kms['klog_stages'] == [2,0,0,1,1,1,3] and kms['klog_matches'] == [0,0,0,1,1,1,0]
    assert kms['linear_in_formats'] == -1 and kms['in_formats_errno'] == 0
    assert '_sde_plane_validate_shared_crtc:2556' in kms['klog'][8]
    assert 'plane58 pipe:1 used in cont-splash on crtc:129' in kms['klog'][8]
    audit = read(root / 'docs/kms-plane-source-audit.json')
    for name in ('sde_plane.c','sde_kms.c'):
        path = 'techpack/display/msm/sde/' + name
        data = (root / 'local/upstream/graphics-kernel-review' / path).read_bytes()
        assert hashlib.sha256(data).hexdigest() == audit['files'][path]['sha256']
    image = hashlib.sha256((folder/'test-only/apollo-kms-test-only-UNTESTED.img').read_bytes()).hexdigest()
    assert image == read(root/'docs/kms-stage-window-validation.json')['image_sha256']
    timer = [s['status']['return_in_seconds'] for s in samples]
    assert timer == sorted(timer,reverse=True)
    report = dict(image_sha256=image, kms=kms, completed_samples=len(complete),
                  ncm_countdown=[timer[0], timer[-1]], return_post_attempts=0,
                  android_return={k:v for k,v in android.items() if k!='boot_id'},
                  distinct_boot_ids=True, partition_matches={p:True for p in golden},
                  final_adb_uid=2000, drm_and_kgsl_queries_passed=True,
                  rejection='SSPP 1 reserved by continuous splash on CRTC 129, requested on CRTC 184',
                  forward_test_passed=False, real_display_commit=False)
    (root/'docs/kms-stage-window-live.json').write_text(json.dumps(report,indent=2)+'\n')
    print(len(complete), timer[0], timer[-1], android['seconds'])


if __name__ == '__main__':
    main()
