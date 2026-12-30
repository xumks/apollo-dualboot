"""Read fixed NCM graphics results; never boots, flashes or changes networking."""
import argparse
import json
from pathlib import Path
import sys
import time
import subprocess
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'boot'))
from monitor_ncm import interfaces,request


def assess(status,graphics,limit):
    if status.get('profile')!='temporary-graphics-validation' or status.get('root')!='RAM' or status.get('block_devices')!=0:
        raise ValueError('Unexpected kernel profile or block inventory')
    if 'apollo-ram-review' not in status.get('kernel',''): raise ValueError('Unexpected kernel')
    if graphics.get('profile')!='temporary-graphics-validation' or graphics.get('planned_stages')!=limit:
        raise ValueError('Unexpected graphics profile/stage gate')
    results=graphics.get('results',[])
    if len(results)!=3: raise ValueError('Unexpected result count')
    if limit==2 and (results[2].get('done') or results[2].get('stdout') or results[2].get('timed_out')):
        raise ValueError('Offscreen activity detected in query-only experiment')
    checks={}
    for index,name in enumerate(('drm-query','kgsl-query','vulkan-offscreen')[:limit]):
        item=results[index]
        if item.get('name')!=name: raise ValueError('Unexpected worker name')
        valid=item.get('done') and item.get('exit_code')==0 and not item.get('timed_out') and not item.get('truncated')
        try: body=json.loads(item.get('stdout',''))
        except (ValueError,TypeError): body={};valid=False
        if name=='drm-query':
            valid=valid and any(c.get('type')==16 and c.get('connection')==1 and
                any(m.get('width')==1080 and m.get('height')==2400 for m in c.get('modes',[])) for c in body.get('connectors',[]))
        elif name=='kgsl-query': valid=valid and body.get('gpu_id_from_chip')==650 and body.get('gpu_submission') is False
        else: valid=valid and body.get('passed') is True and body.get('vendor_id')==0x5143 and '650' in body.get('gpu','') and body.get('pixels_checked')==64
        checks[name]=bool(valid)
    return dict(complete=graphics.get('state') in ('complete','stopped'),passed=all(checks.values()),checks=checks,
                display_modeset_tested=False,shader_pipeline_tested=False)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--expected-stages',type=int,choices=(2,3),default=2)
    parser.add_argument('--seconds',type=int,default=210)
    parser.add_argument('--return-after-results',action='store_true')
    parser.add_argument('--observe-auto-return',action='store_true')
    parser.add_argument('--serial')
    args=parser.parse_args();started=time.monotonic();last_notice=0
    if args.observe_auto_return and (args.return_after_results or not args.serial):
        parser.error('Auto-return observation requires --serial and forbids --return-after-results')
    report=dict(expected_stages=args.expected_stages,samples=[],errors=[],return_requested=False,return_post_attempts=0,
                observe_auto_return=args.observe_auto_return,host_network_changed=False)
    out=ROOT/'artifacts/graphics-candidate'/('live-results-'+str(args.expected_stages)+'.json')
    while time.monotonic()-started<args.seconds:
        for interface in interfaces():
            try:
                status=request(interface['ifIndex'],'GET','/status')
                graphics=request(interface['ifIndex'],'GET','/graphics')
                assessment=assess(status,graphics,args.expected_stages)
                report['samples'].append(dict(seconds=round(time.monotonic()-started,2),status=status,graphics=graphics,assessment=assessment))
                out.write_text(json.dumps(report,indent=2)+'\n')
                if assessment['complete'] and not args.observe_auto_return:
                    if args.return_after_results:
                        report['return_post_attempts']+=1
                        acknowledgment=request(interface['ifIndex'],'POST','/return')
                        report['return_requested']=acknowledgment.get('return_requested') is True
                        out.write_text(json.dumps(report,indent=2)+'\n')
                    print(json.dumps(assessment,indent=2));return
            except (OSError,ValueError,StopIteration) as error:
                report['errors'].append(dict(seconds=round(time.monotonic()-started,2),error=str(error)))
                out.write_text(json.dumps(report,indent=2)+'\n')
        if args.observe_auto_return and report['samples']:
            try:
                android=subprocess.run(['adb','-s',args.serial,'shell',
                    'getprop sys.boot_completed; getprop init.svc.bootanim; getprop ro.lineage.version; cat /proc/sys/kernel/random/boot_id'],
                    capture_output=True,text=True,encoding='utf-8',timeout=5)
                lines=android.stdout.strip().splitlines()
                if android.returncode==0 and len(lines)==4 and lines[:2]==['1','stopped'] and lines[2]=='24.0-20261107-NIGHTLY-apollon':
                    if lines[3]==report['samples'][-1]['status'].get('boot_id'): raise ValueError('Android boot ID did not change')
                    report['android_return']=dict(seconds=round(time.monotonic()-started,2),boot_completed=lines[0],
                        bootanim=lines[1],lineage=lines[2],boot_id=lines[3])
                    out.write_text(json.dumps(report,indent=2)+'\n')
                    print('Observed fully booted LineageOS after automatic return; POST attempts=0',flush=True)
                    return
            except subprocess.TimeoutExpired:
                pass
        if time.monotonic()-last_notice>20:
            last=report['samples'][-1] if report['samples'] else None
            print('Graphics observation: '+json.dumps(dict(elapsed=round(time.monotonic()-started),
                remaining=last['status'].get('return_in_seconds') if last else None,
                assessment=last['assessment'] if last else None,post_attempts=report['return_post_attempts'])),flush=True)
            last_notice=time.monotonic()
        time.sleep(2)
    out.write_text(json.dumps(report,indent=2)+'\n')
    raise SystemExit('No complete graphics result; verify Android return independently')


if __name__=='__main__': main()
