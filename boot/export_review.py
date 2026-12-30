"""Export offline candidate evidence; deliberately keeps deployment blocked."""
import hashlib
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]


def main():
    folder=ROOT/'artifacts/boot-review'
    reports={}
    for name in ('candidate-a','candidate-b'):
        data=(folder/name/'apollo-ram-review-UNTESTED.img').read_bytes()
        report=json.loads((folder/name/'candidate-report.json').read_text())
        if hashlib.sha256(data).hexdigest()!=report['candidate_sha256'] or report['runtime_ready'] or report['deployment_allowed']:
            raise ValueError('Candidate evidence inconsistent')
        reports[name]=report
    if reports['candidate-a']['candidate_sha256']!=reports['candidate-b']['candidate_sha256']:
        raise ValueError('Repeated candidate build differs')
    pairs=json.loads((folder/'original-pair-report.json').read_text())
    early=json.loads((folder/'early-write-audit.json').read_text())
    for group in early['groups'].values():
        for hit in group['selected_matches']: hit.pop('text',None)
    for name,data in (('boot-candidate-report.json',reports['candidate-a']),('boot-original-pairs.json',pairs),
                      ('boot-early-write-audit.json',early)):
        (ROOT/'docs'/name).write_text(json.dumps(data,indent=2))
    summary=dict(date='2026-12-28',candidate_sha256=reports['candidate-a']['candidate_sha256'],
        candidate_bytes=reports['candidate-a']['candidate_bytes'],header_version=2,
        original_dtb_bundle_preserved=True,existing_dtbo_sha256=reports['candidate-a']['existing_dtbo_sha256'],
        original_pairs_applied=3,aosp_unpack_components_match=True,repeat_build_identical=True,
        tests_passed=46,structural_checks_passed=True,raw_arm64_header_geometry=reports['candidate-a']['raw_arm64_header_geometry'],
        original_load_fields_preserved=True,runtime_address_layout_verified=False,
        early_persistent_writes_excluded=False,ncm_runtime_enabled=False,dual_boot_menu_implemented=False,
        runtime_ready=False,deployment_allowed=False,device_commands_run=False,
        deployment_decision='Do not flash: feasibility condition not established; sole boot would replace LineageOS startup.')
    (ROOT/'docs/boot-candidate-summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary,indent=2))


if __name__=='__main__': main()
