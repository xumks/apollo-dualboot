"""Publish measured TEST_ONLY outcomes, including a failed forward check."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--serial',required=True);args=p.parse_args()
    folder=ROOT/'artifacts/kms-candidate';attempts=[]
    for n in (1,2):
        raw=json.loads((folder/('live-test-only-attempt-'+str(n)+'.json')).read_text())
        assert raw['observe_auto_return'] and raw['return_post_attempts']==0 and raw['android_return']['boot_completed']=='1'
        samples=raw['samples'];assert samples
        for sample in samples:
            assert sample['status']['block_devices']==0 and sample['status']['root']=='RAM'
            worker=sample['graphics']['results'][2];assert worker['name']=='kms-colour-bars'
            if worker['stdout']: assert json.loads(worker['stdout'])['display_changed'] is False
        latest=samples[-1];worker=latest['graphics']['results'][2];body=json.loads(worker['stdout'])
        assert not worker['timed_out'] and not worker['truncated'] and not body['display_changed']
        hashes={}
        for prefix in ('before','after'):
            h=json.loads((ROOT/'artifacts/live-validation'/(prefix+'-kms-test-only-'+str(n)+'.json')).read_text())
            assert h['all_match'] and len(h['matches_golden'])==8;hashes[prefix]=h['matches_golden']
        attempts.append(dict(attempt=n,kms=body,worker_exit_code=worker['exit_code'],status_samples=len(samples),
            first_remaining_seconds=samples[0]['status']['return_in_seconds'],last_remaining_seconds=latest['status']['return_in_seconds'],
            android_completed_monitor_seconds=raw['android_return']['seconds'],return_post_attempts=0,automatic_return=True,hash_checks=hashes))
    assert body['forward_test_errno']==22 and body['restore_test_errno']==0
    current=subprocess.run(['adb','-s',args.serial,'shell','id; getprop sys.boot_completed; getprop init.svc.bootanim; cat /proc/sys/kernel/random/boot_id'],
        capture_output=True,text=True,encoding='utf-8',check=True,timeout=10).stdout.strip().splitlines()
    assert len(current)==4 and 'uid=2000(shell)' in current[0] and current[1:3]==['1','stopped'] and current[3]==raw['android_return']['boot_id']
    image=folder/'test-only/apollo-kms-test-only-UNTESTED.img';digest=hashlib.sha256(image.read_bytes()).hexdigest()
    assert digest=='47e1d731aa1c41e152d3c22a43353ec505b4ee7e3d864d570047a7e5e75c03df'
    report=dict(recorded_utc=datetime.now(timezone.utc).isoformat(),stage='TEST_ONLY live validation; forward configuration rejected',
        diagnostic_image_sha256=digest,ncm_verified=True,drm_query_verified=True,kgsl_query_verified=True,
        forward_atomic_check_passed=False,forward_errno=22,restore_atomic_check_passed=True,restore_errno=0,
        overall_atomic_checks_passed=False,selected_pipeline=body,attempts=attempts,
        parent_deadline_seconds=180,automatic_return_verified=True,lineage_boot_completed=True,final_adb_uid=2000,
        display_candidate_booted=False,real_modeset_performed=False,real_restore_performed=False,desktop_started=False,
        flash_performed=False,partition_edit_performed=False,existing_dtbo_preserved=True,
        next_step='Offline SDE atomic-property/mode/framebuffer compatibility review; do not advance to a real display commit.',
        limitations=['EINVAL identifies a rejected configuration, not its precise cause.',
        'Restoration TEST_ONLY success is not a real scanout restoration test.',
        'Eight startup-partition hashes do not attest all persistent hardware or user-data state.'])
    (ROOT/'docs/kms-test-only-live-validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(ncm=True,forward_errno=22,restore_test_passed=True,automatic_return=True,hashes_match=True,final_adb_uid=2000),indent=2))

if __name__=='__main__': main()
