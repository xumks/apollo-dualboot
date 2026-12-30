"""Summarize saved log-budget diagnostic evidence; no device commands."""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    def read(path):
        return json.loads((ROOT / path).read_text())
    raw = read('artifacts/kms-candidate/live-kms-log-budget-attempt-1.json')
    before = read('artifacts/live-validation/before-kms-log-budget-1.json')
    after = read('artifacts/live-validation/after-kms-log-budget-1.json')
    assert before['all_match'] and after['all_match']
    assert before['partition_sha256'] == after['partition_sha256']
    assert len(after['partition_sha256']) == 8
    assert raw['observe_auto_return'] and raw['return_post_attempts'] == 0 and not raw['return_requested']
    returned = raw['android_return']
    assert returned['boot_completed'] == '1' and returned['bootanim'] == 'stopped'
    assert returned['boot_id'] != before['identity'].splitlines()[-1]
    sample = raw['samples'][-1]
    assert sample['status']['root'] == 'RAM' and sample['status']['block_devices'] == 0
    assert sample['status']['boot_id'] != returned['boot_id']
    workers = sample['graphics']['results']
    assert [w['name'] for w in workers] == ['drm-query', 'kgsl-query', 'kms-colour-bars']
    assert all(w['done'] and not w['timed_out'] and not w['truncated'] for w in workers)
    assert all(w['exit_code'] == 0 for w in workers[:2])
    kms = json.loads(workers[2]['stdout'])
    assert kms['display_changed'] is False and kms['restored'] is False
    assert kms['steps'] == [0, 0, 0, 22, 22, 22, 0]
    assert kms['errno'] == 22 and kms['forward_test_errno'] == 22 and kms['restore_test_errno'] == 0
    assert kms['linear_in_formats'] == -1 and kms['in_formats_errno'] == 0
    log = kms['klog']
    assert len(log) == 9 and log[:8] == [0, 0, 0, 32, 1974, 1, -1, 0] and log[8] == ''
    assert len(kms['klog_stages']) == 7 and len(kms['klog_matches']) == 7
    assert kms['klog_stages'] == [16, 0, 0, 0, 16, 0, 0]
    assert kms['klog_matches'] == [0, 0, 0, 0, 0, 0, 0]
    assert kms['klog_reserve_hit'] == 1 and kms['klog_budget_phase'] == 0
    final_uid = (ROOT / 'artifacts/kms-candidate/kms-log-budget-final-adb-uid.txt').read_text()
    assert 'uid=2000(shell)' in final_uid
    digest = hashlib.sha256((ROOT / 'artifacts/kms-candidate/test-only/apollo-kms-test-only-UNTESTED.img').read_bytes()).hexdigest()
    assert digest == 'cf14a72c11fe730f241fa0ffcf5e10057f5157d0a5af1574b90cacb8ace562da'
    report = dict(recorded_utc=datetime.now(timezone.utc).isoformat(), image_sha256=digest,
                  ncm_verified=True, drm_and_kgsl_queries_passed=True, kms=kms,
                  in_formats=dict(status=-1, errno=0, property_missing_confirmed=False,
                                  read_failure_excluded=False),
                  kernel_log=dict(open_errno=log[0], seek_errno=log[1], read_errno=log[2],
                                  records=log[3], bytes=log[4], budget_exhausted=bool(log[5]),
                                  message_phase=log[6], text_truncated=bool(log[7]), text=log[8],
                                  stage_records=kms['klog_stages'], stage_matches=kms['klog_matches'],
                                  reserve_hit=bool(kms['klog_reserve_hit']),
                                  budget_phase=kms['klog_budget_phase']),
                  kernel_log_diagnosis_incomplete=True, kernel_error_message_captured=False,
                  worker_exit_code=workers[2]['exit_code'], worker_timeout=False, stdout_truncated=False,
                  minimum_observed_return_in_seconds=min(s['status']['return_in_seconds'] for s in raw['samples']),
                  auto_return_without_post=True, return_post_attempts=0, android_return=returned,
                  partition_sha256=after['partition_sha256'], all_eight_match_original_backup=True,
                  existing_dtbo_preserved=True, real_display_commit_performed=False,
                  display_mode_switched=False, desktop_started=False, final_adb_uid=2000,
                  flash_performed=False, partition_edit_performed=False,
                  forward_einval_root_cause_confirmed=False,
                  findings=[
                      'Legacy lookup did not find IN_FORMATS on plane 58. Individual property descriptor failures cannot be excluded.',
                      'Stage 0 consumed the 16-record pre-forward cap; stages 1-3 read nothing; stage 4 read 16 records and reached the global record cap (32 records, 1974 bytes), still with zero filter matches.',
                      'Reserved phase-4 budget was exercised, but no matching SDE/DRM error message was captured; related logs remain inconclusive.'])
    (ROOT / 'docs/kms-log-budget-live-validation.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()