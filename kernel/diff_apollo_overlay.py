"""Offline structural byte-property diff; not applied-tree semantic equivalence."""
import argparse
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from inspect_boot import parse_fdt,describe


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--report',type=Path,required=True)
    args=parser.parse_args()
    report=json.loads((ROOT/'local/research/boot-dtbo-report.json').read_text())
    entry=next(e for e in report[2]['entries'] if any('xiaomi apollo' in v for v in e['tree']['root'].get('model',[])))
    original=(ROOT/'backups/20261228T032658Z/dtbo.img').read_bytes()[entry['offset']:entry['offset']+entry['declared_size']]
    before,before_size=parse_fdt(original)
    dtbs=Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532/out/arch/arm64/boot/dts'
    candidates=[]
    for path in dtbs.rglob('*.dtbo'):
        data=path.read_bytes();nodes,size=parse_fdt(data)
        if b'xiaomi apollo' in nodes['/'].get('model',b''):
            candidates.append((path,data,nodes,size))
    if len(candidates)!=1: raise ValueError('Expected one Apollo overlay')
    path,data,after,after_size=candidates[0]
    changes=[]
    for node in sorted(set(before)|set(after)):
        for prop in sorted(set(before.get(node,{}))|set(after.get(node,{}))):
            a,b=before.get(node,{}).get(prop),after.get(node,{}).get(prop)
            if a!=b:
                changes.append(dict(node=node,property=prop,before=None if a is None else describe(a),
                                    after=None if b is None else describe(b)))
    result=dict(candidate=str(path.relative_to(dtbs)),old_declared_bytes=len(original),old_fdt_bytes=before_size,
                new_file_bytes=len(data),new_fdt_bytes=after_size,
                old_nodes=len(before),new_nodes=len(after),added_nodes=sorted(set(after)-set(before)),
                removed_nodes=sorted(set(before)-set(after)),property_changes=changes,
                all_parsed_properties_identical=not changes and set(before)==set(after),
                original_payload_sha256=hashlib.sha256(original).hexdigest(),candidate_sha256=hashlib.sha256(data).hexdigest(),
                existing_dtbo_partition_modified=False)
    args.report.write_text(json.dumps(result,indent=2))
    print(json.dumps({k:result[k] for k in ('candidate','old_declared_bytes','old_fdt_bytes','new_file_bytes','new_fdt_bytes',
                     'old_nodes','new_nodes','all_parsed_properties_identical')},indent=2))
    print('Changed properties:',len(changes))


if __name__=='__main__': main()
