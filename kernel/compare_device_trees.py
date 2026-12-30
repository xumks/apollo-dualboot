"""Offline DTB/DTBO identity comparison against the existing backup analysis."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    baseline=json.loads((ROOT/'local/research/boot-dtbo-report.json').read_text())
    expected=baseline[0]['dtbs']
    apollo=next(entry for entry in baseline[2]['entries'] if any('xiaomi apollo' in value
                      for value in entry['tree']['root'].get('model',[])))
    output=Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532/out/arch/arm64/boot/dts'
    available={}
    for pattern in ('*.dtb','*.dtbo'):
        for path in output.rglob(pattern):
            data=path.read_bytes()
            digest=hashlib.sha256(data).hexdigest()
            available.setdefault(digest,[]).append(str(path.relative_to(output)))
    report=dict(compiled_tree_files=sum(len(x) for x in available.values()),
        base_dtbs=[dict(model=tree['root']['model'],sha256=tree['sha256'],matching_files=available.get(tree['sha256'],[]))
                   for tree in expected],
        apollo_overlay_sha256=apollo['tree']['sha256'],
        matching_apollo_overlay_files=available.get(apollo['tree']['sha256'],[]),
        existing_dtbo_partition_modified=False,hardware_validated=False)
    report['base_dtbs_byte_identical']=all(item['matching_files'] for item in report['base_dtbs'])
    report['apollo_overlay_byte_identical']=bool(report['matching_apollo_overlay_files'])
    report['all_generated_trees_byte_identical']=report['base_dtbs_byte_identical'] and report['apollo_overlay_byte_identical']
    args.report.write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__=='__main__': main()
