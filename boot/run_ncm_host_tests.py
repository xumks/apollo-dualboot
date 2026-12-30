"""Linux host compilation/protocol test only; host reboot is compiled out."""
from pathlib import Path
import json
import subprocess
import hashlib
ROOT=Path(__file__).resolve().parents[1]


def main():
    out=ROOT/'artifacts/ncm-validation'
    executable=out/'host-protocol-test'
    command=['gcc','-O2','-Wall','-Wextra','-Werror','-I'+str(out),
             str(ROOT/'initramfs/validation/host_test.c'),'-o',str(executable)]
    with (out/'host-test-build.log').open('w') as log:
        subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,check=True)
    result=subprocess.run([str(executable)],capture_output=True,text=True,timeout=15,check=True)
    (out/'host-tests.json').write_text(json.dumps(dict(passed=True,stdout=result.stdout,stderr=result.stderr,
        host_reboot_compiled_out=True,target_code_booted=False,
        source_sha256=hashlib.sha256((out/'validation-init.c').read_bytes()).hexdigest(),
        host_test_sha256=hashlib.sha256((ROOT/'initramfs/validation/host_test.c').read_bytes()).hexdigest()),indent=2))
    print(result.stdout)


if __name__=='__main__': main()
