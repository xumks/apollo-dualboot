"""Offline revision evidence; never accesses a phone or DRM device."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def main():
    folder = ROOT / 'artifacts/kms-candidate'
    first = json.loads((folder / 'rotation-fix-first.json').read_text())
    report = json.loads((folder / 'report.json').read_text())
    candidate = report['candidates']['test-only']
    image = folder / 'test-only' / candidate['image']
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    assert digest == candidate['image_sha256'] == first['candidates']['test-only']['image_sha256']
    old = folder / 'before-rotation-fix/apollo-kms-test-only-UNTESTED.img'
    assert hashlib.sha256(old.read_bytes()).hexdigest() == '89592f639c0c8e906ed4442467164a33f40c793e8fe873c33935930e5405a861'
    worker = (folder / 'test-only/kms-colour-bars').read_bytes()
    assert b'display-commit\0' not in worker and b'invalid-restore-rotation\0' in worker
    # Size estimate from the actual prior device snapshot, with all new fields.
    # Future property values may differ; the existing truncation failure stays active.
    live = json.loads((folder / 'live-revised-attempt-1.json').read_text())
    results = live['samples'][-1]['graphics']['results']
    snapshot = json.loads(next(r['stdout'] for r in results if r['name'] == 'kms-colour-bars'))
    snapshot.update(baseline_errno=22, mode_only_errno=22, restore_omitted_rotation=68)
    estimate = len(json.dumps(snapshot, separators=(',', ':')).encode()) + 1
    assert estimate < 1024
    evidence = dict(image_sha256=digest, reproducible_build=True,
                    historical_live_candidate_preserved=True,
                    real_commit_marker_absent=True,
                    prior_snapshot_with_new_diagnostics_bytes=estimate,
                    stdout_limit_bytes=1024, truncation_must_fail=True,
                    python_regression_tests=68, phone_accessed=False,
                    candidate_booted=False, forward_einval_resolved=False,
                    rotation_fix_hardware_validated=False)
    (ROOT / 'docs/kms-rotation-offline-validation.json').write_text(json.dumps(evidence, indent=2) + '\n')
    print(json.dumps(evidence, indent=2))


if __name__ == '__main__':
    main()
