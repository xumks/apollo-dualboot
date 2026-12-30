"""Check saved short-display, cycle and G3 runs offline. No device operations."""
import argparse
import hashlib
import json
from pathlib import Path

root = Path(__file__).resolve().parents[1]



def read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def main():
    parser=argparse.ArgumentParser()
    mode=parser.add_mutually_exclusive_group()
    mode.add_argument('--cycle',action='store_true')
    mode.add_argument('--g3',action='store_true')
    parser.add_argument('--visual',choices=['uncertain','sequence-restored','sequence-black','partial','none'],default='uncertain')
    args=parser.parse_args()
    if not (args.cycle or args.g3) and args.visual!='uncertain': parser.error('Original observation is fixed')
    label_name='g3' if args.g3 else 'cycle' if args.cycle else 'short-display'
    folder=root/f'artifacts/kms-{label_name}'
    candidate = read(root/f'docs/kms-{label_name}-validation.json')['candidates']['short-display']
    image = folder/'short-display'/candidate['image']
    assert hashlib.sha256(image.read_bytes()).hexdigest() == candidate['image_sha256']
    raw = read(folder/'live-1.json')
    assert raw['observe_auto_return'] and not raw['return_requested'] and not raw['return_post_attempts']
    samples = raw['samples']
    timer = [s['status']['return_in_seconds'] for s in samples]
    assert timer == sorted(timer, reverse=True) and timer[0]>150 and timer[-1]<10
    linux_id = samples[0]['status']['boot_id']
    assert all(s['status']['boot_id']==linux_id and s['status']['root']=='RAM'
               and s['status']['block_devices']==0 for s in samples)
    complete = [s for s in samples if s['assessment']['complete']]
    workers = complete[-1]['graphics']['results']
    assert all(s['assessment']['passed'] and s['graphics']['results']==workers for s in complete)
    assert all(w['done'] and not w['timed_out'] and not w['truncated'] and w['exit_code']==0 for w in workers)
    kms = json.loads(workers[2]['stdout'])
    assert kms['profile']=='short-display' and [kms['crtc_id'],kms['plane_id']]==[184,80]
    assert all(kms[k] is True for k in ('passed','test_only_passed','active_seen','display_changed','restored'))
    assert kms['events']==[0,0,0,0,0,-1,-1] and kms['rotation_omitted']==1
    if args.cycle:
        assert candidate['display_seconds']==15 and candidate['allowed_route']==[29,184,80]
        assert kms['holds_5s']==3 and kms['flips']==[0,0,0,0]
        assert candidate['parent_deadline_seconds']==180 and candidate['existing_dtbo_preserved']
    if args.g3:
        from monitor_kms import valid_g3
        assert valid_g3(kms) and all(s['assessment']['shader_pipeline_tested'] for s in complete)
        assert candidate['shader_validated'] and candidate['host_shader_frames']==240
        assert candidate['g2_pid1_match'] and candidate['allowed_route']==[29,184,80]
        assert candidate['parent_deadline_seconds']==180 and candidate['existing_dtbo_preserved']
        assert candidate['gpu_submission'] and not candidate['desktop']
        assert hashlib.sha256((folder/'g3.spv').read_bytes()).hexdigest()==candidate['shader_sha256']
        assert hashlib.sha256((root/'graphics/g3_gpu.h').read_bytes()).hexdigest()==candidate['gpu_source_sha256']
        assert 'Turnip Adreno (TM) 650' in (root/'graphics/g3_gpu.h').read_text()
    before, after = [read(root/f'artifacts/live-validation/{label}-{label_name}-1.json')
                     for label in ('before','after')]
    golden = {p['partition']:p['sha256'] for p in read(root/'backups/20261228T032658Z/manifest.json')}
    assert len(golden)==8 and before['partition_sha256']==after['partition_sha256']==golden
    android = raw['android_return']
    assert android['boot_completed']=='1' and android['bootanim']=='stopped'
    assert android['lineage']==before['identity'].splitlines()[1]==after['identity'].splitlines()[1]
    assert android['boot_id']==after['identity'].splitlines()[-1]
    assert len({linux_id,android['boot_id'],before['identity'].splitlines()[-1]})==3
    assert (folder/'uid-1.txt').read_text().strip()=='2000'
    report = dict(image_sha256=candidate['image_sha256'],kms=kms,requested_hold_seconds=candidate['display_seconds'],
                  visual_observation=args.visual,visible_bars_confirmed=args.visual.startswith('sequence-'),
                  physical_restore_confirmed=args.visual=='sequence-restored',
                  completed_samples=len(complete),transport_errors=len(raw['errors']),
                  countdown_observed=[timer[0],timer[-1]],return_post_attempts=raw['return_post_attempts'],
                  android_return={k:v for k,v in android.items() if k!='boot_id'},
                  distinct_boot_ids=True,partition_matches={p:True for p in golden},final_adb_uid=2000)
    if args.g3:
        report['visible_animation_confirmed']=report.pop('visible_bars_confirmed')
        report['target_seconds']=report.pop('requested_hold_seconds')
        report.update(gpu='Turnip Adreno (TM) 650',pixel_checks=5*kms['rendered'],
                      measured_commit_fps=round((kms['presented']-1)*1000/kms['elapsed_ms'],3),
                      fb_id_changes=kms['presented']-1,zero_copy=False,desktop=False,
                      shader_sha256=candidate['shader_sha256'])
    (root/f'docs/kms-{label_name}-live.json').write_text(json.dumps(report,indent=2)+'\n')
    print(len(complete),timer[0],timer[-1],android['seconds'],len(raw['errors']))


if __name__=='__main__':
    main()
