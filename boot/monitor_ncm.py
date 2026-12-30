"""Windows host: request return or observe the independent timeout without POST.

Reads adapter metadata; never changes IP, DNS, routes, firewall, or phone disks.
"""
import argparse
from datetime import datetime,timezone
import json
import os
from pathlib import Path
import socket
import subprocess
import time
ROOT=Path(__file__).resolve().parents[1]
DEVICE='fe80::a11:0:0:2'


def interfaces():
    command="[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new(); Get-NetAdapter | Where-Object { $_.MacAddress -eq '02-41-50-4F-4C-01' } | Select-Object Name,InterfaceDescription,ifIndex,Status,MacAddress | ConvertTo-Json -Compress"
    result=subprocess.run(['powershell','-NoProfile','-Command',command],capture_output=True,text=True,encoding='utf-8',timeout=12)
    if result.returncode or not result.stdout.strip(): return []
    data=json.loads(result.stdout)
    return data if isinstance(data,list) else [data]


def request(index,method,path):
    with socket.socket(socket.AF_INET6,socket.SOCK_STREAM) as client:
        client.settimeout(2)
        client.connect((DEVICE,8080,0,int(index)))
        client.sendall((method+' '+path+' HTTP/1.1\r\nHost: apollo-ncm\r\nContent-Length: 0\r\nConnection: close\r\n\r\n').encode())
        data=b''
        while len(data)<8192:
            chunk=client.recv(2048)
            if not chunk: break
            data+=chunk
        header,separator,body=data.partition(b'\r\n\r\n')
        if not separator or not header.startswith(b'HTTP/1.1 200 OK'): raise ValueError('Unexpected HTTP response')
        length=next(int(line.split(b':',1)[1]) for line in header.split(b'\r\n') if line.lower().startswith(b'content-length:'))
        if len(body)!=length: raise ValueError('HTTP body length mismatch')
        return json.loads(body)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--seconds',type=int,default=240)
    parser.add_argument('--mode',choices=('request','timeout'),default='request')
    args=parser.parse_args()
    out=ROOT/'artifacts/ncm-validation'
    report=dict(start_utc=datetime.now(timezone.utc).isoformat(),mode=args.mode,ncm_seen=False,status_verified=False,
                return_requested=False,return_post_attempts=0,host_network_changed=False,attempts=[],samples=[])
    destination=out/('live-ncm-'+args.mode+'.json')
    def save(): destination.write_text(json.dumps(report,indent=2))
    started=time.monotonic();last_notice=0
    while time.monotonic()-started<args.seconds:
        for interface in interfaces():
            report['ncm_seen']=True
            report['interface']=interface
            try:
                status=request(interface['ifIndex'],'GET','/status')
                if status.get('profile')!='temporary-ncm-validation' or status.get('root')!='RAM' or status.get('block_devices')!=0 or 'apollo-ram-review' not in status.get('kernel',''):
                    raise ValueError('Unexpected kernel/profile/status')
                report['status']=status;report['status_verified']=True
                report['samples'].append(dict(host_seconds=round(time.monotonic()-started,2),status=status))
                save()
                if args.mode=='timeout':
                    if time.monotonic()-last_notice>20:
                        print('Timeout-only observation: remaining '+str(status['return_in_seconds'])+'s; no POST sent',flush=True)
                        last_notice=time.monotonic()
                    continue
                print('Verified NCM status: '+json.dumps(status),flush=True)
                report['return_attempt_started']=True
                report['return_post_attempts']+=1
                save()
                result=request(interface['ifIndex'],'POST','/return')
                report['return_requested']=result.get('return_requested') is True
                print('Fixed stock-return request acknowledged',flush=True)
                save()
                return
            except (OSError,ValueError,StopIteration) as error:
                report['attempts'].append(dict(seconds=round(time.monotonic()-started,1),error=str(error)))
                save()
        if args.mode=='timeout' and report['status_verified']:
            android=subprocess.run(['adb']+([ '-s',os.environ['APOLLO_SERIAL'] ] if os.environ.get('APOLLO_SERIAL') else [])+['shell',
                'getprop sys.boot_completed; getprop ro.lineage.version; cat /proc/sys/kernel/random/boot_id'],
                capture_output=True,text=True,encoding='utf-8',timeout=8)
            lines=android.stdout.strip().splitlines()
            if android.returncode==0 and len(lines)==3 and lines[0]=='1' and 'apollon' in lines[1]:
                report['android_return']=dict(host_seconds=round(time.monotonic()-started,2),boot_completed=lines[0],lineage=lines[1],boot_id=lines[2])
                save()
                print('Timeout-only run returned to fully booted LineageOS; POST attempts='+str(report['return_post_attempts']),flush=True)
                return
        if time.monotonic()-last_notice>20:
            print('Waiting for the dedicated NCM interface/status; elapsed '+str(round(time.monotonic()-started))+'s',flush=True)
            last_notice=time.monotonic()
        time.sleep(2)
    save()
    print('Monitoring ended; status_verified='+str(report['status_verified'])+
          ', return_acknowledged='+str(report['return_requested'])+
          '; verify Android return independently',flush=True)


if __name__=='__main__': main()
