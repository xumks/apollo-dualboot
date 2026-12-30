"""Check completed offscreen GPU and automatic-return evidence; publish summary."""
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
    result=json.loads((folder/'live-offscreen-attempt-1.json').read_text())
    assert result['expected_stages']==3 and result['observe_auto_return'] and result['return_post_attempts']==0
    assert result['android_return']['boot_completed']=='1' and result['android_return']['bootanim']=='stopped'
    samples=result['samples'];assert samples
    for sample in samples:
        assert sample['status']['root']=='RAM' and sample['status']['block_devices']==0
        assert sample['graphics']['planned_stages']==3
    latest=samples[-1];assert latest['assessment']['complete'] and latest['assessment']['passed']
    workers=latest['graphics']['results']
    assert all(w['done'] and w['exit_code']==0 and not w['timed_out'] and not w['truncated'] for w in workers)
    drm,kgsl,gpu=[json.loads(w['stdout']) for w in workers]
    assert kgsl['gpu_id_from_chip']==650 and not drm['modeset_performed']
    assert gpu['passed'] and gpu['gpu']=='Turnip Adreno (TM) 650' and gpu['vendor_id']==0x5143
    assert gpu['pixels_checked']==64 and gpu['vk_result']==0 and gpu['failure']=='none'
    assert not gpu['display_changed'] and not gpu['shader_pipeline_tested']
    image=folder/'offscreen/apollo-graphics-offscreen-UNTESTED.img'
    digest=hashlib.sha256(image.read_bytes()).hexdigest()
    assert digest=='35d4d8b305ed3856f2fa9d196cd098d3a67ad243e338bc420eb02722fa4d4011'
    checks={}
    for prefix in ('before','after'):
        capture=json.loads((ROOT/'artifacts/live-validation'/(prefix+'-graphics-offscreen-1.json')).read_text())
        assert capture['all_match'] and len(capture['matches_golden'])==8
        checks[prefix]=capture['matches_golden']
    android=subprocess.run(['adb','-s',args.serial,'shell',
        'id; getprop sys.boot_completed; getprop init.svc.bootanim; cat /proc/sys/kernel/random/boot_id'],
        capture_output=True,text=True,encoding='utf-8',check=True,timeout=10)
    lines=android.stdout.strip().splitlines()
    assert len(lines)==4 and 'uid=2000(shell)' in lines[0] and lines[1:3]==['1','stopped']
    assert lines[3]==result['android_return']['boot_id']
    runtime=json.loads((folder/'runtime-manifest.json').read_text())
    report=dict(recorded_utc=datetime.now(timezone.utc).isoformat(),phase='native offscreen GPU live validation complete',
        image_sha256=digest,image_bytes=image.stat().st_size,method='fastboot boot, no persistent image installation',
        mesa_commit=runtime['mesa_commit'],mesa_version=runtime['mesa_version'],kernel=samples[-1]['status']['kernel'],
        ncm_status_verified=True,ncm_graphics_verified=True,ram_root=True,block_devices=0,
        gpu_result=gpu,worker_exit_codes={w['name']:w['exit_code'] for w in workers},
        test=dict(width=8,height=8,format='R8G8B8A8_UNORM',operations=['GPU image clear','GPU image-to-buffer copy','fence completion','CPU readback verification'],
            expected_rgba=[255,0,0,255],pixels_verified=64,software_renderer_accepted=False),
        minimal_gpu_command_path_verified=True,explicit_shader_pipeline_verified=False,
        auto_return=dict(pid1_deadline_seconds=180,return_post_attempts=0,status_samples=len(samples),
            first_remaining_seconds=samples[0]['status']['return_in_seconds'],last_remaining_seconds=samples[-1]['status']['return_in_seconds'],
            android_completed_monitor_seconds=result['android_return']['seconds'],verified=True),
        lineage_version=result['android_return']['lineage'],lineage_boot_completed=True,bootanim_stopped=True,
        hash_checks=checks,existing_dtbo_preserved=True,final_adb_uid=2000,
        flash_performed=False,partition_edit_performed=False,display_modeset_performed=False,desktop_started=False,
        limitations=['This verifies only clear/copy/readback through the native Adreno GPU command path, not an application shader pipeline, full graphics API conformance or performance.',
                    'Scanout, KGSL/SDE buffer sharing, desktop composition and persistent dual boot remain unvalidated.',
                    'Eight startup-partition hashes do not attest all partitions or firmware/PMIC state.',
                    'The timer cannot guarantee recovery from a global kernel hang.'])
    (ROOT/'docs/graphics-offscreen-live-validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(dict(gpu=gpu['gpu'],pixels_verified=64,automatic_return=True,eight_hashes_match=True,
        final_adb_uid=2000,display_modeset=False,desktop_started=False),indent=2))


if __name__=='__main__': main()
