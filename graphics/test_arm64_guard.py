"""Host-only AArch64 userspace check: PID1 binaries refuse ordinary execution."""
import hashlib
import json
from pathlib import Path
import subprocess
ROOT=Path(__file__).resolve().parents[1]


def main():
    folder=ROOT/'artifacts/graphics-candidate';results={};hashes={}
    for label in ('query','offscreen'):
        program=folder/label/'init'
        result=subprocess.run(['qemu-aarch64',str(program)],capture_output=True,text=True,timeout=10)
        if result.returncode!=64 or 'outside PID 1' not in result.stderr:
            raise ValueError('AArch64 PID1 refusal check failed')
        results[label]=result.returncode;hashes[label]=hashlib.sha256(program.read_bytes()).hexdigest()
    report=dict(passed=True,userspace_only=True,target_executed=False,exit_codes=results,init_sha256=hashes)
    (folder/'aarch64-pid1-guard.json').write_text(json.dumps(report,indent=2)+'\n')
    print('AArch64 userspace PID1 refusal: PASS; no boot image executed')


if __name__=='__main__': main()
