"""Bounded read-only wait for the original LineageOS to finish booting."""
import argparse
import json
import subprocess
import time


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial',required=True)
    parser.add_argument('--seconds',type=int,default=120)
    args=parser.parse_args()
    deadline=time.monotonic()+args.seconds
    while time.monotonic()<deadline:
        try:
            result=subprocess.run(['adb','-s',args.serial,'shell',
                'getprop sys.boot_completed; getprop init.svc.bootanim; getprop ro.lineage.version; cat /proc/sys/kernel/random/boot_id'],
                capture_output=True,text=True,encoding='utf-8',timeout=5)
            lines=result.stdout.strip().splitlines()
            if result.returncode==0 and len(lines)==4 and lines[:2]==['1','stopped'] and lines[2]=='24.0-20261107-NIGHTLY-apollon':
                print(json.dumps(dict(boot_completed=lines[0],bootanim=lines[1],lineage=lines[2],boot_id=lines[3])))
                return
        except subprocess.TimeoutExpired:
            pass
        time.sleep(2)
    raise SystemExit('LineageOS full boot not verified within the bounded wait; inspect device before proceeding')


if __name__=='__main__': main()
