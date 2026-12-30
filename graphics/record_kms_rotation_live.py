"""Summarize saved rotation-fix experiment evidence; no device commands."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    def read(path):
        return json.loads((ROOT / path).read_text())
    raw = read('artifacts/kms-candidate/live-rotation-fix-attempt-1.json')
    before = read('artifacts/live-validation/before-kms-rotation-fix-1.json')
    after = read('artifacts/live-validation/after-kms-rotation-fix-1.json')
    assert before['all_match'] and after['all_match']
    assert before['partition_sha256'] == after['partition_sha256']
    assert len(after['partition_sha256']) == 8
    assert raw['return_post_attempts'] == 0 and not raw['return_requested']
    returned = raw['android_return']
    assert returned['boot_completed'] == '1' and returned['bootanim'] == 'stopped'
    assert returned['boot_id'] != before['identity'].splitlines()[-1]
    sample = raw['samples'][-1]
    assert sample['status']['root'] == 'RAM' and sample['status']['block_devices'] == 0
    assert sample['status']['boot_id'] != returned['boot_id']
    workers = sample['graphics']['results']
    assert all(w['done'] and not w['timed_out'] and not w['truncated'] for w in workers)
    assert all(w['exit_code'] == 0 for w in workers[:2])
    kms = json.loads(workers[2]['stdout'])
    assert kms['display_changed'] is False and kms['restored'] is False
    final_uid = (ROOT / 'artifacts/kms-candidate/rotation-fix-final-adb-uid.txt').read_text().strip()
    assert 'uid=2000(shell)' in final_uid
    digest = hashlib.sha256((ROOT / 'artifacts/kms-candidate/test-only/apollo-kms-test-only-UNTESTED.img').read_bytes()).hexdigest()
    assert digest == '7e7bf215f2179ef50c425da5d773284befe4b6d764d89a4c32cc51cbec65ae01'
    report = dict(recorded_utc=datetime.now(timezone.utc).isoformat(), image_sha256=digest,
                  ncm_verified=True, drm_and_kgsl_queries_passed=True, kms=kms,
                  worker_exit_code=workers[2]['exit_code'], worker_timeout=False, stdout_truncated=False,
                  minimum_observed_return_in_seconds=min(s['status']['return_in_seconds'] for s in raw['samples']),
                  auto_return_without_post=True, return_post_attempts=0, android_return=returned,
                  partition_sha256=after['partition_sha256'], all_eight_match_original_backup=True,
                  existing_dtbo_preserved=True, real_display_commit_performed=False,
                  final_adb_uid=2000,
                  desktop_started=False, flash_performed=False, partition_edit_performed=False,
                  forward_einval_root_cause_confirmed=False)
    (ROOT / 'docs/kms-rotation-live-validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
