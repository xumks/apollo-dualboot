"""Generate a separate supervised graphics PID1 from the tested NCM source."""
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'boot'))
from ncm_profile import render_source


def render():
    source=render_source()
    manifest=json.loads((ROOT/'artifacts/ncm-validation/build-manifest.json').read_text())
    if hashlib.sha256(source.encode()).hexdigest()!=manifest['source_sha256']:
        raise ValueError('Tested NCM source changed')
    changes={
      'static double validation_deadline;':'#include <sys/wait.h>\n#include <sys/resource.h>\nstatic void graphics_stop(void);\nstatic double validation_deadline;',
      'static void return_to_stock(void) {':'static void return_to_stock(void) {\n    graphics_stop();',
      'static int handle_request(int client) {':(ROOT/'graphics/supervisor.c').read_text()+'\nstatic int handle_request(int client) {',
      'char request[512]={0},body[1024],header[256];':'char request[512]={0},body[8192],header[256];',
      '    int count;\n    if (wants_status)':'    int wants_graphics=used>=24 && !strncmp(request,"GET /graphics HTTP/1.1\\r\\n",24);\n    int count;\n    if (wants_graphics) count=graphics_body(body,sizeof body);\n    else if (wants_status)',
      'wants_status || wants_return ? "200 OK":"404 Not Found"':'wants_status || wants_return || wants_graphics ? "200 OK":"404 Not Found"',
      '        if (!block_inventory_safe()) deny("unexpected block device");':'        graphics_tick();\n        if (!block_inventory_safe()) deny("unexpected block device");',
      '    serve_validation(setup_ipv6(interface));':'    int listener=setup_ipv6(interface);\n    graphics_init();\n    serve_validation(listener);',
      'temporary-ncm-validation':'temporary-graphics-validation',
    }
    for old,new in changes.items():
        if source.count(old)!=1: raise ValueError('NCM transformation mismatch: '+old)
        source=source.replace(old,new)
    # The actual deadline predicate and reboot API remain from the tested source.
    if source.count('validation_deadline=monotonic_now()+180;')!=1: raise ValueError('Parent deadline changed')
    return source


if __name__=='__main__':
    out=ROOT/'artifacts/graphics-candidate';out.mkdir(parents=True,exist_ok=True)
    (out/'graphics-init.c').write_text(render(),encoding='utf-8',newline='\n')
    print('Generated separate graphics PID1; tested NCM source untouched')
