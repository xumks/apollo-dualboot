"""Read-only binary P5 probe retrieval from the already provisioned Apollo."""
from pathlib import Path
import json,os,subprocess,uuid,sys,re,hashlib
root=Path(__file__).resolve().parents[1]
def serial():
    if os.environ.get('APOLLO_SERIAL'): return os.environ['APOLLO_SERIAL']
    listed=subprocess.run(['adb','devices'],capture_output=True,text=True,timeout=15).stdout.split()
    for index,item in enumerate(listed):
        if item=='device' and index: return listed[index-1]
    raise SystemExit('no adb device; set APOLLO_SERIAL')
def shell(cmd):
    return subprocess.run(['adb','-s',serial(),'exec-out','su','-c',cmd],
                          check=True,timeout=30,stdout=subprocess.PIPE).stdout
def read(block,n):
    b=shell(f'dd if=/dev/block/sda35 bs=4096 skip={block} count={n} 2>/dev/null')
    if len(b)!=4096*n: raise ValueError('Short or invalid read')
    return b
def main():
    if not re.fullmatch('[a-z0-9-]+',sys.argv[1]):raise ValueError()
    if shell('getprop ro.product.device').strip()!=b'apollo':raise ValueError('Wrong device')
    if shell('getprop sys.boot_completed').strip()!=b'1':raise ValueError('Android not ready')
    if shell('readlink /dev/block/by-name/linux').strip()!=b'/dev/block/sda35':raise ValueError('Wrong partition')
    sb=read(0,1)[1024:]
    if str(uuid.UUID(bytes=sb[104:120]))!=json.loads((root/'initramfs/root-provision.json').read_text())['root_ext4_uuid']:
        raise ValueError('Wrong root UUID')
    golden={p['partition']:p['sha256'] for p in json.loads((root/'backups/20261228T032658Z/manifest.json').read_text())}
    if len(golden)!=8 or any(not re.fullmatch('[a-z_]+',p) for p in golden):raise ValueError('Backup list')
    out=shell('sha256sum '+' '.join('/dev/block/by-name/'+p for p in golden)).decode()
    checks={line.split()[-1].split('/')[-1]:line.split()[0] for line in out.splitlines()}
    if checks!=golden:raise ValueError('Protected partition mismatch')
    folder=root/'artifacts/p5-evidence'/sys.argv[1]
    folder.mkdir(parents=True,exist_ok=False)
    result=dict(lineage=shell('getprop ro.lineage.version').decode().strip(),protected=checks,probes={})
    for name,block,size in [('gadget',2247,128),('early',2255,64),('boot',2251,128)]:
        data=read(block,4)
        (folder/(name+'.bin')).write_bytes(data)
        result['probes'][name]=hashlib.sha256(data).hexdigest()
        rows=[data[i:i+size].split(b'\0')[0].decode('utf8','replace').strip() for i in range(0,len(data),size)]
        lines=[f'{name} {i} {v}' for i,v in enumerate(rows) if v.strip('.')]
        (folder/(name+'.txt')).write_text('\n'.join(lines),encoding='utf8')
        print('\n'.join(lines[:35]))
    (folder/'result.json').write_text(json.dumps(result,indent=2))
    print('All eight protected hashes match')
if __name__=='__main__':main()
