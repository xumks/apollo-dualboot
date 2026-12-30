"""Separate temporary NCM validation profile; leaves review artifacts intact."""
import gzip
import json
from pathlib import Path
import stat
import subprocess
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'scripts'))
from ramfs import CHARACTERS,DIRECTORIES,inspect_archive,newc,unpack
from common import sha

EXTRAS={'etc/apollo/enable-ncm':b'TEMPORARY VALIDATION ONLY\n',
        'etc/apollo/usb-vid':b'0x0525\n','etc/apollo/usb-pid':b'0xa4a1\n',
        'etc/apollo/udc':b'a600000.dwc3\n'}
POLICY=dict(schema=1,purpose='temporary-ncm-validation',temporary_only=True,usb_vid='0x0525',usb_pid='0xa4a1',
            verified_udc='a600000.dwc3',device_ipv6='fe80::a11:0:0:2',port=8080,return_timeout_seconds=180,
            endpoints=['GET /status','POST /return'],remote_shell=False,mass_storage=False,
            default_route=False,host_network_changes=False,deployment_allowed=False)


def render_source():
    source=(ROOT/'initramfs/init.c').read_text()
    original_manifest=json.loads((ROOT/'artifacts/initramfs-review/build-manifest.json').read_text())
    if sha((ROOT/'initramfs/init.c').read_bytes())!=original_manifest['source_sha256']:
        raise ValueError('Review source has changed; re-review the transformation')
    if source.count('static void interface_ioctl(')!=1: raise ValueError('Unexpected review source shape')
    prefix=source.split('static void interface_ioctl(',1)[0]
    replacements={
      ' * No execution of programs, shells, modules, mount of block devices, or reboot.':
      ' * No shells/modules/block mounts. This profile adds a fixed timed reboot exit.',
      'static int gadget_bound;':'static int gadget_bound;\nstatic void validation_pause(void);',
      'staying in RAM; no automatic reboot':'staying in RAM until the timed return attempt',
      'for (;;) sleep(30);':'for (;;) validation_pause();',
      '/* These files are deliberately absent from the offline review archive. */':
      '/* Separate temporary validation archive includes these reviewed lab values. */',
      'write_attribute(GADGET "/bcdDevice", "0x0001");':
      'write_attribute(GADGET "/bcdDevice", "0x0002");\n'
      '    write_attribute(GADGET "/bDeviceClass", "0x02");\n'
      '    write_attribute(GADGET "/bDeviceSubClass", "0x00");\n'
      '    write_attribute(GADGET "/bDeviceProtocol", "0x00");'}
    for old,new in replacements.items():
        if prefix.count(old)!=1: raise ValueError('Review helper transformation mismatch: '+old)
        prefix=prefix.replace(old,new)
    extra='#include <time.h>\n#include <sys/reboot.h>\n#include <sys/utsname.h>\n#include <linux/ipv6.h>\n'
    return prefix+extra+(ROOT/'initramfs/validation/runtime.c').read_text()


def check_archive(data,config):
    entries=unpack(data)
    byname={e['name']:e for e in entries}
    for name,value in EXTRAS.items():
        item=byname.get(name)
        if not item or item['mode']!=stat.S_IFREG|0o600 or item['rdev']!=(0,0) or item['data']!=value:
            raise ValueError('Temporary profile file mismatch: '+name)
    if json.loads(byname['etc/apollo/policy.json']['data'])!=POLICY: raise ValueError('Temporary policy mismatch')
    normalized=[]
    for entry in entries:
        if entry['name'] in EXTRAS: continue
        item=dict(entry)
        if item['name']=='etc/apollo/policy.json': item['data']=(ROOT/'initramfs/policy.json').read_bytes()
        normalized.append(item)
    report=inspect_archive(newc(normalized),config)
    report.update(archive_sha256=sha(data),profile='temporary-ncm-validation',ncm_runtime_enabled=True,
                  policy=POLICY,review_normalization='Only four exact profile files and the exact declared policy are normalized for base structure checks.',
                  runtime_ready=False,deployment_allowed=False,
                  blockers=['Experimental NCM and timed return not yet validated on hardware',
                            'Kernel hangs require physical power-key recovery'])
    return report


def prepare(clang):
    out=ROOT/'artifacts/ncm-validation'
    out.mkdir(parents=True,exist_ok=True)
    source=out/'validation-init.c'
    source.write_text(render_source(),encoding='utf-8',newline='\n')
    flags=['--target=aarch64-linux-android28','-static','-O2','-Wall','-Wextra','-Werror',
       '-fstack-protector-strong','-D_FORTIFY_SOURCE=2','-Wl,--build-id=none','-Wl,-z,noexecstack',
       '-Wl,-z,max-page-size=4096','-ffile-prefix-map='+str(ROOT)+'=/src']
    executable=out/'init'
    subprocess.run([str(clang),*flags,str(source),'-o',str(executable)],check=True,timeout=90)
    entries=[dict(name=name,mode=stat.S_IFDIR|0o755) for name in DIRECTORIES]
    entries += [dict(name=name,mode=stat.S_IFCHR|0o600,rdev=dev) for name,dev in CHARACTERS.items()]
    entries += [dict(name='init',mode=stat.S_IFREG|0o755,data=executable.read_bytes()),
                dict(name='etc/apollo/policy.json',mode=stat.S_IFREG|0o644,data=json.dumps(POLICY,sort_keys=True).encode()),
                dict(name='etc/apollo/BUILD-STATUS',mode=stat.S_IFREG|0o644,data=b'TEMPORARY NCM VALIDATION. NO FLASH. AUTO RETURN ATTEMPT 180 SECONDS.\n')]
    entries += [dict(name=name,mode=stat.S_IFREG|0o600,data=value) for name,value in EXTRAS.items()]
    archive=gzip.compress(newc(entries),mtime=0,compresslevel=9)
    path=out/'initramfs-ncm.cpio.gz'
    path.write_bytes(archive)
    report=check_archive(archive,(ROOT/'artifacts/kernel-review/final.config').read_text())
    (out/'ramfs-report.json').write_text(json.dumps(report,indent=2))
    manifest=dict(source_sha256=sha(source.read_bytes()),review_source_sha256=sha((ROOT/'initramfs/init.c').read_bytes()),
       runtime_tail_sha256=sha((ROOT/'initramfs/validation/runtime.c').read_bytes()),init_sha256=sha(executable.read_bytes()),
       archive_sha256=sha(archive),bytes=len(archive),compiler_sha256=sha(clang.read_bytes()),compiler_flags=flags,
       udc_evidence='docs/original-recovery-live-validation.json and artifacts/live-validation/after-stock-tempboot.json',
       usb_id_source='Fixed kernel drivers/usb/gadget/legacy/ncm.c: donated CDC Ethernet-only IDs',
       temporary_only=True,deployment_allowed=False)
    (out/'build-manifest.json').write_text(json.dumps(manifest,indent=2))
    print(json.dumps(dict(archive_bytes=len(archive),static_check=True,temporary_only=True),indent=2))


if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clang',type=Path,required=True)
    prepare(parser.parse_args().clang)
