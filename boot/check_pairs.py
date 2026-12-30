"""Linux host-only application of the original Apollo overlay to original DTBs."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from inspect_boot import inspect_image,parse_fdt,describe


def sha(data): return hashlib.sha256(data).hexdigest()


def verified_backup(name):
    folder=ROOT/'backups/20261228T032658Z'
    records=json.loads((folder/'manifest.json').read_text())
    record=next(x for x in records if x['partition']==name)
    path=folder/(name+'.img')
    data=path.read_bytes()
    if len(data)!=record['size'] or sha(data)!=record['sha256']: raise ValueError('Backup mismatch: '+name)
    return path,data


def main():
    out=ROOT/'artifacts/boot-review/pairs'
    out.mkdir(parents=True,exist_ok=True)
    source=Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532/source/scripts/dtc/libfdt'
    helper=out/'overlay-apply-host'
    command=['gcc','-O2','-Wall','-Wextra','-include','limits.h','-I'+str(source),str(ROOT/'boot/overlay_apply.c'),
             *map(str,sorted(source.glob('*.c'))),'-o',str(helper)]
    with (out/'host-build.log').open('w') as log:
        subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
    boot_path,boot=verified_backup('boot')
    dtbo_path,dtbo=verified_backup('dtbo')
    original=inspect_image(boot_path)
    overlay_table=inspect_image(dtbo_path)
    apollo=next(entry for entry in overlay_table['entries'] if any('xiaomi apollo' in v for v in entry['tree']['root'].get('model',[])))
    overlay=dtbo[apollo['offset']:apollo['offset']+apollo['declared_size']]
    overlay_path=out/'original-apollo.dtbo'
    overlay_path.write_bytes(overlay)
    offset,size=original['sections']['dtb']
    bundle=boot[offset:offset+size]
    results=[]
    compatible_tokens=('dwc3','dsi-display','smb5','fg-gen4')
    for index,tree in enumerate(original['dtbs']):
        base=bundle[tree['offset']:tree['offset']+tree['size']]
        base_path=out/f'original-base-{index}.dtb'
        result_path=out/f'merged-base-{index}-original-apollo.dtb'
        base_path.write_bytes(base)
        subprocess.run([str(helper),str(base_path),str(overlay_path),str(result_path)],check=True)
        nodes,total=parse_fdt(result_path.read_bytes())
        devices=[]
        for path,properties in nodes.items():
            compatibles=properties.get('compatible',b'').decode(errors='replace').split('\0')
            if any(token in item for token in compatible_tokens for item in compatibles):
                devices.append(dict(path=path,compatible=[x for x in compatibles if x],
                                    status=describe(properties.get('status',b'okay\0'))))
        results.append(dict(index=index,base_sha256=sha(base),merged_sha256=sha(result_path.read_bytes()),
                            merged_fdt_bytes=total,nodes=len(nodes),overlay_applied=True,device_nodes=devices))
    report=dict(kernel_source_commit='6b34d24765327d746074c8e53b5ad0d24a51acc7',
                original_boot_sha256=sha(boot),original_dtbo_partition_sha256=sha(dtbo),
                original_apollo_overlay_sha256=sha(overlay),overlay_index=apollo['index'],
                helper_source_sha256=sha((ROOT/'boot/overlay_apply.c').read_bytes()),
                host_extra_include='limits.h (same C limits definitions; no libfdt source patch)',
                libfdt_sources={p.name:sha(p.read_bytes()) for p in source.glob('*.c')},
                pairs=results,all_pairs_applied=True,runtime_selection_verified=False,hardware_validated=False)
    (ROOT/'artifacts/boot-review/original-pair-report.json').write_text(json.dumps(report,indent=2))
    print(json.dumps(dict(pairs=len(results),all_pairs_applied=True,merged_nodes=[x['nodes'] for x in results]),indent=2))


if __name__=='__main__': main()
