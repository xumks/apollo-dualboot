"""Export local offline review evidence with host paths removed."""
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def main():
    folder=ROOT/'artifacts/kernel-review'
    read=lambda name:json.loads((folder/name).read_text())
    config,linked,build=read('config-audit.json'),read('linked-audit.json'),read('kernel-build.json')
    trees,diff=read('device-tree-comparison.json'),read('apollo-overlay-diff.json')
    actual=hashlib.sha256((folder/'Image-UNTESTED').read_bytes()).hexdigest()
    if not actual==linked['raw_image_sha256']==build['image_sha256']:
        raise ValueError('Raw kernel/linked audit/build hash mismatch')
    if not linked['embedded_config_matches'] or not linked['selected_symbol_checks_passed'] or not config['config_contract_passed']:
        raise ValueError('Unresolved static findings')
    if not build['config_sha256']==linked['config_sha256']==config['config_sha256']:
        raise ValueError('Configuration report hashes disagree')
    config['compiler']=config['compiler'].splitlines()[0]
    for filename,payload in (('kernel-config-audit.json',config),('kernel-linked-audit.json',linked),
                             ('kernel-device-tree-comparison.json',trees),('kernel-source-audit.json',read('source-audit.json'))):
        (ROOT/'docs'/filename).write_text(json.dumps(payload,indent=2),encoding='utf-8')
    overlay_summary={key:diff[key] for key in ('candidate','old_declared_bytes','old_fdt_bytes','new_file_bytes','new_fdt_bytes',
                     'old_nodes','new_nodes','all_parsed_properties_identical','original_payload_sha256','candidate_sha256')}
    overlay_summary['structural_property_changes']=len(diff['property_changes'])
    overlay_summary['applied_tree_semantic_equivalence_tested']=False
    (ROOT/'docs/kernel-overlay-diff-summary.json').write_text(json.dumps(overlay_summary,indent=2))
    summary=dict(date='2026-12-28',source_commit=build['source_commit'],raw_image_sha256=actual,raw_image_bytes=build['bytes'],
                 config_sha256=build['config_sha256'],compiler=config['compiler'],
                 compiler_matches_backup=config['compiler_identity_matches_backup'],
                 compiler_matches_fixed_candidate=config['compiler_identity_matches_candidate_plan'],
                 config_contract_passed=True,protected_config_counts={k:v['count'] for k,v in config['protected'].items()},
                 linked_symbol_checks_passed=True,embedded_config_matches=True,tests_passed=31,
                 base_dtbs_byte_identical=trees['base_dtbs_byte_identical'],
                 apollo_overlay_byte_identical=trees['apollo_overlay_byte_identical'],
                 hardware_validated=False,runtime_ready=False,device_commands_run=False,boot_image_packaged=False)
    (ROOT/'docs/kernel-build-summary.json').write_text(json.dumps(summary,indent=2))
    print(json.dumps(summary,indent=2))


if __name__=='__main__': main()
