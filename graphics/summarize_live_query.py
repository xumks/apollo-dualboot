"""Verify completed query-only live evidence and publish a sanitized summary."""
import argparse
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--serial',required=True)
    args=parser.parse_args();folder=ROOT/'artifacts/graphics-candidate'
    attempts=[]
    images=['7c6b8ec187b1e94f9699a37adbe43af30c4a1b42b03700031e82e0c9f5170d30',
            'a5995f7c4cf14719be7c6b57db7d5cbbc5a3d97d731c808a61b2417bb737590e',
            '4f4ef995968e9e2bcd5c7e8f971b9004cffd780a706889b8410de82e0c60abf8']
    raw=[]
    for number,image in enumerate(images,1):
        result=json.loads((folder/('live-query-attempt-'+str(number)+'.json')).read_text())
        assert result['expected_stages']==2 and result['observe_auto_return'] and result['return_post_attempts']==0
        assert result['android_return']['boot_completed']=='1' and result['android_return']['bootanim']=='stopped'
        assert result['samples']
        for sample in result['samples']:
            assert sample['status']['block_devices']==0 and sample['status']['root']=='RAM'
            assert sample['graphics']['planned_stages']==2
            third=sample['graphics']['results'][2]
            assert not third['done'] and not third['stdout']
        hashes={}
        for prefix in ('before','after'):
            evidence=json.loads((ROOT/'artifacts/live-validation'/(prefix+'-graphics-query-'+str(number)+'.json')).read_text())
            assert evidence['all_match'] and len(evidence['matches_golden'])==8
            hashes[prefix]=evidence['matches_golden']
        latest=result['samples'][-1]
        attempts.append(dict(attempt=number,image_sha256=image,
            query_passed=latest['assessment']['passed'],worker_exit_codes=[r['exit_code'] for r in latest['graphics']['results'][:2]],
            samples=len(result['samples']),first_remaining_seconds=result['samples'][0]['status']['return_in_seconds'],
            last_remaining_seconds=latest['status']['return_in_seconds'],android_completed_monitor_seconds=result['android_return']['seconds'],
            automatic_return_verified=True,return_post_attempts=0,hash_checks=hashes))
        raw.append(result)
    final=raw[-1];latest=final['samples'][-1]
    assert latest['assessment']['passed']
    drm=json.loads(latest['graphics']['results'][0]['stdout']);kgsl=json.loads(latest['graphics']['results'][1]['stdout'])
    assert not drm['modeset_performed'] and not drm['gpu_submission'] and not kgsl['gpu_submission']
    image=folder/'query/apollo-graphics-query-UNTESTED.img'
    assert hashlib.sha256(image.read_bytes()).hexdigest()==images[-1]
    adb=subprocess.run(['adb','-s',args.serial,'shell',
        'id; getprop sys.boot_completed; getprop init.svc.bootanim; cat /proc/sys/kernel/random/boot_id'],
        capture_output=True,text=True,encoding='utf-8',check=True,timeout=10)
    lines=adb.stdout.strip().splitlines()
    assert len(lines)==4 and 'uid=2000(shell)' in lines[0] and lines[1:3]==['1','stopped']
    assert lines[3]==final['android_return']['boot_id']
    memory=json.loads((folder/'query-memory-host-test.json').read_text())
    report=dict(recorded_utc=datetime.now(timezone.utc).isoformat(),phase='query-only live validation complete',
        successful_image_sha256=images[-1],successful_image_bytes=image.stat().st_size,
        ncm_status_verified=True,ncm_graphics_verified=True,query_passed=True,
        drm=dict(driver_version=drm['driver_version'],crtc_count=drm['crtc_count'],connector_count=drm['connector_count'],
            dsi_connectors=[c for c in drm['connectors'] if c['type']==16]),
        kgsl=kgsl,automatic_return_seconds_from_pid1=180,automatic_return_verified=True,return_post_attempts=0,
        lineage_boot_completed=True,bootanim_stopped=True,final_adb_uid=2000,
        attempts=attempts,fixes=[
            'Initial archive placed runtime files before their parent directories; worker exec returned 127. Parent-first packing and unpack validation were added.',
            'The directory-fixed Bionic query aborted with signal 6. A host 512 MiB AS-limit comparison reproduced Scudo map failure, while GNU static libc passed. The packaged query now uses GNU static libc with the existing memory limit retained.'],
        host_memory_comparison=dict(bionic_exit=memory['cases']['bionic']['exit_code'],glibc_exit=memory['cases']['glibc']['exit_code']),
        offscreen_candidate_booted=False,gpu_command_submission=False,modeset_performed=False,
        hardware_acceleration_proven=False,original_dtbo_preserved=True,
        flash_performed=False,partition_edit_performed=False,
        limitations=['Queries do not validate shader execution, offscreen rendering, scanout or performance.',
                    'Eight startup-partition hashes do not attest all partitions or firmware/PMIC state.',
                    'The timer cannot guarantee recovery from a global kernel hang.'])
    (ROOT/'docs/graphics-query-live-validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(query_passed=True,automatic_return=True,all_six_hash_captures_match=True,final_adb_uid=2000,offscreen_booted=False),indent=2))


if __name__=='__main__': main()
