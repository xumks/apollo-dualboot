"""Native host integration tests; target reboot/device/exec paths compiled out."""
import hashlib
import json
from pathlib import Path
import subprocess
from render_init import ROOT,render


def sha(data): return hashlib.sha256(data).hexdigest()


def main():
    out=ROOT/'artifacts/graphics-candidate';out.mkdir(parents=True,exist_ok=True)
    generated=render().encode();(out/'graphics-init.c').write_bytes(generated)
    protocol=(ROOT/'initramfs/validation/host_test.c').read_text().replace('"validation-init.c"','"graphics-init.c"').replace('temporary-ncm-validation','temporary-graphics-validation')
    marker='    puts("Native host checks passed:'
    if protocol.count(marker)!=1: raise ValueError('Host harness changed')
    protocol=protocol.replace(marker,'    if (exercise("GET /graphics HTTP/1.1\\r\\nHost: test\\r\\n\\r\\n","temporary-graphics-validation",0,0)) return 16;\n'+marker)
    protocol_file=out/'protocol-host-test.c';protocol_file.write_text(protocol)
    results={}
    for name,source in [('protocol',protocol_file),('supervisor',ROOT/'graphics/supervisor_host_test.c')]:
        executable=out/(name+'-host-test')
        subprocess.run(['gcc','-O2','-Wall','-Wextra','-Werror','-I'+str(out),str(source),'-o',str(executable)],check=True,timeout=30)
        result=subprocess.run([str(executable)],capture_output=True,text=True,check=True,timeout=15)
        results[name]=dict(stdout=result.stdout,stderr=result.stderr)
    body=json.loads(results['supervisor']['stdout'])
    assert body['results'][0]['done'] and body['results'][1]['timed_out']
    assert json.loads(body['results'][0]['stdout'])=={'quoted':'a"b'}
    report=dict(passed=True,parent_reboot_compiled_out=True,host_target_exec_compiled_out=True,
        source_sha256=sha(generated),supervisor_sha256=sha((ROOT/'graphics/supervisor.c').read_bytes()),
        harness_sha256=sha((ROOT/'graphics/supervisor_host_test.c').read_bytes()),checks=['status','return-ack','graphics-endpoint',
        'partial-HTTP-headers','child-completion','child-timeout','nonblocking-reap','child-output-overflow','parent-deadline-not-reset',
        'parent-deadline-exit','JSON-escaping','result-bounds'],results=results)
    (out/'integration-tests.json').write_text(json.dumps(report,indent=2)+'\n')
    print('Host NCM/graphics supervision integration: PASS (no device access or actual reboot)')


if __name__=='__main__': main()
