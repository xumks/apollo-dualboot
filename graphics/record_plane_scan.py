"""Verify and summarize the saved plane-scan run without accessing a device."""
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]
folder = root / 'artifacts/kms-candidate'


def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    raw = read(folder / 'live-plane-scan-1.json')
    samples = raw['samples']
    assert raw['observe_auto_return'] and not raw['return_requested'] and raw['return_post_attempts'] == 0
    before, after = [read(root / f'artifacts/live-validation/{label}-kms-plane-scan-1.json')
                     for label in ('before', 'after')]
    golden = {p['partition']: p['sha256'] for p in read(root / 'backups/20261228T032658Z/manifest.json')}
    assert len(golden) == 8 and before['partition_sha256'] == after['partition_sha256'] == golden
    android = raw['android_return']
    assert android['boot_completed'] == '1' and android['bootanim'] == 'stopped'
    assert android['boot_id'] == after['identity'].splitlines()[-1]
    assert android['lineage'] == before['identity'].splitlines()[1] == after['identity'].splitlines()[1]
    assert (folder / 'plane-scan-uid.txt').read_text().strip() == '2000'
    boot = samples[0]['status']['boot_id']
    assert len({boot, before['identity'].splitlines()[-1], android['boot_id']}) == 3
    assert all(s['status']['boot_id'] == boot and s['status']['root'] == 'RAM'
               and s['status']['block_devices'] == 0 for s in samples)
    complete = [s for s in samples if s['assessment']['complete']]
    workers = complete[-1]['graphics']['results']
    assert all(s['graphics']['results'] == workers for s in complete)
    assert all(w['done'] and not w['truncated'] and not w['timed_out'] for w in workers)
    assert all(w['exit_code']==0 for w in workers)
    assert all(s['assessment']['passed'] for s in complete)
    kms = json.loads(workers[2]['stdout'])
    from monitor_kms import scan_valid
    assert scan_valid(kms) and not kms['display_changed'] and not kms['restored']
    assert kms['scan']==[58,7,9,0] and kms['plane_id']==80 and kms['crtc_id']==184
    assert [row[0] for row in kms['planes']]==[80,83,86,89,95,98,101]
    assert all(row[3:10]==[0]*7 and row[10:]==[0]*5 for row in kms['planes'])
    assert all(row[2]==-1 for row in kms['planes']) and kms['log']==[0,'']
    image = hashlib.sha256((folder/'test-only/apollo-kms-test-only-UNTESTED.img').read_bytes()).hexdigest()
    assert image == read(root/'docs/kms-plane-scan-validation.json')['image_sha256']
    timer = [s['status']['return_in_seconds'] for s in samples]
    assert timer == sorted(timer,reverse=True) and timer[0]>150 and timer[-1]<10
    report = dict(image_sha256=image, kms=kms, completed_samples=len(complete),
                  ncm_countdown=[timer[0],timer[-1]], return_post_attempts=raw['return_post_attempts'],
                  transport_error_count=len(raw['errors']), android_return={k:v for k,v in android.items() if k!='boot_id'},
                  distinct_boot_ids=True, partition_matches={p:True for p in golden},
                  final_adb_uid=2000, drm_and_kgsl_queries_passed=True,
                  test_only_passed=True, real_display_commit=False, physical_restore_tested=False)
    (root/'docs/kms-plane-scan-live.json').write_text(json.dumps(report,indent=2)+'\n')
    print(len(complete),timer[0],timer[-1],android['seconds'],raw['errors'][:3])


if __name__ == '__main__':
    main()
