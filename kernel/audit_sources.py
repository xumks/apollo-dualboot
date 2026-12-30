"""Read fixed Linux source files and record static dependency evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import re

PATHS = (
 'techpack/Kbuild','techpack/display/Makefile','techpack/display/config/konadisp.conf',
 'techpack/display/config/konadispconf.h','drivers/usb/dwc3/Kconfig',
 'drivers/power/supply/qcom/Kconfig','drivers/power/supply/qcom/qpnp-smb5.c',
 'drivers/power/supply/qcom/qpnp-fg-gen4.c','drivers/scsi/ufs/Kconfig',
 'drivers/usb/gadget/function/f_ncm.c','drivers/usb/gadget/function/u_ether.c')


def audit(source):
    hashes, missing = {}, []
    for name in PATHS:
        path = source/name
        if not path.is_file(): missing.append(name); continue
        hashes[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    techpack = (source/'techpack/display/config/konadisp.conf').read_text()
    overrides = dict(re.findall(r'^export (CONFIG_\w+)=(\w+)$',techpack,re.M))
    header = (source/'techpack/display/config/konadispconf.h').read_text()
    defines = dict(re.findall(r'^#define (CONFIG_\w+) (\w+)$',header,re.M))
    references = []
    pattern = re.compile(r'request_firmware|filp_open|nvmem_device_(?:read|write)|CONFIG_(?:SCSI_UFS|MMC|BLK_DEV_DM)')
    for folder in ('techpack/display','drivers/usb/dwc3','drivers/power/supply/qcom'):
        for path in (source/folder).rglob('*'):
            if path.suffix not in ('.c','.h') or not path.is_file(): continue
            for number,line in enumerate(path.read_text(errors='replace').splitlines(),1):
                if pattern.search(line):
                    references.append(dict(path=str(path.relative_to(source)),line=number,text=line.strip()[:220]))
    return dict(files=hashes,missing=missing,display_make_overrides=overrides,
                display_header_defines=defines,references=references,
                caveat='Selected static evidence, not a complete dependency or no-write proof',hardware_validated=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args()
    source=Path.home()/'.cache/apollo-dualboot/kernel-6b34d2476532/source'
    report=audit(source)
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(report,indent=2))
    print(json.dumps(dict(files=len(report['files']),missing=report['missing'],references=len(report['references']),
                         display_make_overrides=report['display_make_overrides']),indent=2))


if __name__=='__main__': main()
