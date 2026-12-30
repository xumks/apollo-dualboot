"""Read-only ADB evidence collection for an explicitly authorized validation run."""
import argparse
import json
from pathlib import Path
import subprocess
from datetime import datetime,timezone

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial',required=True)
    parser.add_argument('--label',required=True)
    args=parser.parse_args()
    if not args.label or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for c in args.label):
        raise ValueError('Invalid evidence label')
    def shell(command):
        result=subprocess.run(['adb','-s',args.serial,'shell',command],capture_output=True,text=True,timeout=30,check=True)
        return result.stdout.strip()
    if shell('getprop ro.product.device')!='apollo': raise ValueError('Unexpected device')
    if 'uid=0' not in shell('id'): raise ValueError('Read-only hash capture requires existing root ADB')
    golden=json.loads((ROOT/'backups/20261228T032658Z/manifest.json').read_text())
    paths=['/dev/block/by-name/'+entry['partition'] for entry in golden]
    result=shell('sha256sum '+' '.join(paths))
    hashes={line.split()[-1].rsplit('/',1)[-1]:line.split()[0] for line in result.splitlines()}
    matches={entry['partition']:hashes.get(entry['partition'])==entry['sha256'] for entry in golden}
    report=dict(captured_utc=datetime.now(timezone.utc).isoformat(),label=args.label,
                identity=shell('getprop ro.product.model; getprop ro.lineage.version; getprop sys.boot_completed; cat /proc/sys/kernel/random/boot_id'),
                uid=shell('id'),battery=shell('dumpsys battery'),
                udc=shell('ls -l /sys/class/udc; cat /sys/class/udc/*/uevent'),
                gadget=shell('ls /config/usb_gadget; cat /config/usb_gadget/*/UDC; cat /config/usb_gadget/*/idVendor; cat /config/usb_gadget/*/idProduct'),
                partition_sha256=hashes,matches_golden=matches,all_match=all(matches.values()))
    out=ROOT/'artifacts/live-validation'
    out.mkdir(parents=True,exist_ok=True)
    (out/(args.label+'.json')).write_text(json.dumps(report,indent=2))
    print(json.dumps(dict(label=args.label,all_match=report['all_match'],udc=report['udc'],gadget=report['gadget']),indent=2))
    if not report['all_match']: raise SystemExit('Partition hash mismatch; stop validation')


if __name__=='__main__': main()
