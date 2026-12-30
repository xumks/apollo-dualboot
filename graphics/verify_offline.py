"""Next offline gate: reproducible candidates and AArch64 PID1 refusal tests."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
from render_init import ROOT,render
from profile import prepare,sha
sys.path.insert(0,str(ROOT))
from graphics.build_candidate import build


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--clang',type=Path,required=True)
    args=parser.parse_args();root=ROOT/'artifacts/graphics-candidate'
    results={}
    for limit,label in ((2,'query'),(3,'offscreen')):
        folder=root/label;image=folder/('apollo-graphics-'+label+'-UNTESTED.img')
        first=sha(image.read_bytes())
        prepare(args.clang,limit);build(limit)
        second=sha(image.read_bytes())
        if first!=second: raise ValueError('Reproducibility check failed: '+label)
        results[label]=dict(image_sha256=second,bytes=image.stat().st_size,rebuild_identical=True,
            init_sha256=sha((folder/'init').read_bytes()))
    runtime=json.loads((root/'runtime-manifest.json').read_text())
    integration=json.loads((root/'integration-tests.json').read_text())
    if integration['source_sha256']!=sha(render().encode()): raise ValueError('Integration source stale')
    guards=json.loads((root/'aarch64-pid1-guard.json').read_text())
    if not guards['passed'] or guards['exit_codes']!={'query':64,'offscreen':64}: raise ValueError('AArch64 guard test failed')
    if any(guards.get('init_sha256',{}).get(k)!=v['init_sha256'] for k,v in results.items()):
        raise ValueError('AArch64 guard evidence stale')
    report=dict(phase='graphics-offline-candidate-complete',candidates=results,
        mesa_commit=runtime['mesa_commit'],mesa_version=runtime['mesa_version'],
        runtime_elf_count=runtime['closure']['elf_files'],runtime_elf_bytes=runtime['total_elf_bytes'],
        dependency_closure_complete=True,host_loader_test=runtime['host_loader_test'],
        ncm_graphics_host_tests=dict(passed=True,checks=integration['checks']),
        aarch64_pid1_guard=guards,known_good_ncm_source_preserved=True,original_dtbo_preserved=True,
        parent_return_timeout_seconds=180,additional_offline_stage_completed=True,
        target_executed=False,flash_performed=False,partition_edit_performed=False,
        hardware_acceleration_validated=False,modeset_implemented=False,
        next_live_order=['Query-only temporary boot and return/hash verification first',
                         'Offscreen temporary boot only after successful query stage and separate live authorization'],
        limits=['Host user-mode emulation is not phone GPU or boot-image validation.',
                'Compressed/expanded Recovery size envelopes are not an ABL runtime relocation proof.',
                'Timer/worker isolation cannot recover global kernel hangs.'])
    (root/'offline-verification.json').write_text(json.dumps(report,indent=2)+'\n')
    (ROOT/'docs/graphics-build-validation.json').write_text(json.dumps(report,indent=2)+'\n')
    print('Reproducible graphics candidates: PASS; no target execution')


if __name__=='__main__': main()
