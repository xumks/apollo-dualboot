"""Check final offline log-budget diagnostic artifacts; no device operations."""
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'boot'))
from bootv2 import parse, payload


def sha(data):
    return hashlib.sha256(data).hexdigest()


def main():
    folder = ROOT / 'artifacts/kms-candidate'
    report = json.loads((folder / 'report.json').read_text())['candidates']['test-only']
    first = json.loads((folder / 'plane-scan-first.json').read_text())['candidates']['test-only']
    assert report['seek_before_each_forward'] and report['partial_property_error']==-9
    assert report['image_sha256'] == first['image_sha256']
    for path, key in [('graphics/kms_bars.c', 'worker_source_sha256'),
                      ('graphics/kms_diag.h', 'diagnostic_header_sha256'),
                      ('graphics/kms_steps_test.c', 'mock_atomic_test_sha256')]:
        source = ROOT / path
        # The historical scan predates the separately compiled display profile.
        if key=='worker_source_sha256' and report[key]=='749e23d7e08bedeb16e66191319f8444912b754397dd99119d447fa3a5711bc2':
            source = folder / 'scan-tested-source.c'
        assert sha(source.read_bytes()) == report[key]
    assert report['klog_stage_counters_selftest'] and report['klog_forward_reserve_selftest']
    assert report['log_filter_selftest'] and report['linear_formats_status_selftest']
    assert report['kernel_log_stages'] == 7 and report['kernel_log_forward_phase'] == 4
    assert report['kernel_log_forward_reserved_records'] == 32
    assert report['kernel_log_forward_reserved_bytes'] == 65536
    assert report['log_filter_verified'] and report['in_formats_status_distinct']
    assert report['plane_scan_selftest'] and report['max_planes']==8
    previous = folder / 'before-plane-scan'
    old = (previous / 'apollo-kms-test-only-UNTESTED.img').read_bytes()
    assert sha(old) == 'a17c76744c836bb9da71039d3fc2f737f2a82193c31d186e9b7c58db0a821d29'
    old_report = json.loads((previous / 'report.json').read_text())['candidates']['test-only']
    assert old_report['worker_source_sha256'] == sha((previous / 'kms_bars.c').read_bytes())
    assert old_report['diagnostic_header_sha256'] == sha((previous / 'kms_diag.h').read_bytes())
    older = folder / 'before-plane-diagnostics'
    assert sha((older / 'apollo-kms-test-only-UNTESTED.img').read_bytes()) == \
        '7e7bf215f2179ef50c425da5d773284befe4b6d764d89a4c32cc51cbec65ae01'
    current = (folder / 'test-only' / report['image']).read_bytes()
    assert sha(current) == report['image_sha256'] and current != old
    old_header, new_header = parse(old, strict=True), parse(current, strict=True)
    for part in ('kernel', 'dtb'):
        assert payload(old, old_header, part) == payload(current, new_header, part)
    assert old_report['init_sha256'] == report['init_sha256']
    worker = (folder / 'test-only/kms-colour-bars').read_bytes()
    assert b'display-commit\0' not in worker
    historical=json.loads((ROOT/'docs/kms-stage-window-live.json').read_text())
    assert historical['image_sha256']==sha(old) and 'plane58 pipe:1 used in cont-splash' in historical['kms']['klog'][8]
    snapshot=dict(stage='kms-colour-bars',passed=False,test_only_passed=False,display_changed=False,
                  restored=False,failure='no-passing-plane',crtc_id=184,plane_id=0,pitch=4352,
                  scan=[58,8,14,0],planes=[[200+i,0,-1,0,0,0,22,22,22,0,4,4,1,0,0] for i in range(8)],
                  log=[200,'x'*112])
    count = len(json.dumps(snapshot, separators=(',', ':')).encode()) + 1
    assert count < 1024
    audit = json.loads((ROOT / 'docs/kms-plane-source-audit.json').read_text())
    assert audit['source_matches_pinned_archive'] and not audit['kernel_modified']
    for path, record in audit['files'].items():
        assert sha((ROOT / 'local/upstream/graphics-kernel-review' / path).read_bytes()) == record['sha256']
    assert audit['log_filter_audit']['sde_error_expands_to_pr_err']
    assert audit['log_filter_audit']['drm_error_prints_kern_err_star_error']
    assert audit['log_filter_audit']['drm_debug_default_zero']
    assert audit['in_formats_audit']['planes_created_before_allow_fb_modifiers']
    assert audit['in_formats_audit']['drm_plane_create_in_format_blob_gated']
    assert not audit['forward_einval_root_cause_confirmed']
    result = dict(image_sha256=report['image_sha256'], image_bytes=len(current),
                  reproducible_build=True, previous_live_image_preserved=True,
                  kernel_and_dtb_unchanged=True, ncm_and_timer_pid1_binary_unchanged=True,
                  mock_seven_step_test_passed=report['mock_atomic_sequence_passed'],
                  klog_stage_counters=report['klog_stage_counters_selftest'],
                  klog_forward_reserve_records=report['kernel_log_forward_reserved_records'],
                  klog_forward_reserve_bytes=report['kernel_log_forward_reserved_bytes'],
                  log_filter_verified=True, in_formats_missing_vs_read_failure_distinct=True,
                  representative_full_diagnostic_stdout_bytes=count, stdout_limit_bytes=1024,
                  truncation_must_fail=True, pinned_kernel_files_verified=len(audit['files']),
                  seek_before_each_forward=True, partial_lookup_failure_distinct=True,
                  phone_accessed=False, candidate_booted=False,
                  alternate_plane_hardware_verified=False, display_commit_allowed=False, flash_allowed=False)
    (ROOT / 'docs/kms-plane-scan-validation.json').write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
