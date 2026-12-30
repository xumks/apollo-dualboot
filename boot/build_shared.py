"""Build Apollo shared boot v2 from the two verified installed payloads."""
import gzip, hashlib, struct
from pathlib import Path
from bootv2 import parse, payload, align

def read_archive(b):
    i=0
    result={}
    while True:
        assert b[i:i+6]==b'070701'
        fields=[int(b[k:k+8],16) for k in range(i+6,i+110,8)]
        n=fields[11]
        name=b[i+110:i+109+n].decode()
        start=align(i+110+n,4)
        end=start+fields[6]
        assert end<=len(b) and name not in result
        if name=='TRAILER!!!':
            return result,b[:i]
        result[name]=(fields[1],b[start:end])
        i=align(end,4)

def pad(b,n=4):
    return b.ljust(align(len(b),n),b'\0')

def entry(i,name,mode,data):
    fields=[i,mode,0,0,1,0,len(data),0,0,0,0,len(name)+1,0]
    return pad(('070701'+''.join('%08x'%v for v in fields)+name).encode()+b'\0')+pad(data)

def digest(b):
    return hashlib.sha256(b).hexdigest()

def build(trial=False, *, anthen=False):
    if trial and anthen: raise ValueError('Interactive menu required')
    if not __debug__: raise RuntimeError('Checks required')
    base=Path('artifacts/shared')
    linux=Path('artifacts/persistent-boot-menu/root/omarchy-boot.img').read_bytes()
    android=Path('backups/20261228T032658Z/boot.img').read_bytes()
    assert digest(linux)=='b30d784cd4ebb50bc251716994ecfb864032d69cb4034cbbd0348e23fa84acfa'
    assert digest(android)=='3a4f3bd7d8df250cd61dee8ff06d0c4cb824bfa451cbc7c1f78c0eea81f0fceb'
    a,l=parse(android),parse(linux,True)
    assert payload(linux,l,'dtb')==payload(android,a,'dtb')
    original,raw=read_archive(gzip.decompress(payload(android,a,'ramdisk')))
    om,_=read_archive(gzip.decompress(payload(linux,l,'ramdisk')))
    dispatch='dispatch-trial' if trial else 'dispatch'
    extra={'early':(0o40755,b''),'dispatch':(0o100755,(base/dispatch).read_bytes()),'early/omarchy':om['init']}
    for name in ['menu','libdrm.so.2','libc.so.6','ld-linux-aarch64.so.1']:
        extra['early/'+name]=(0o100755,(base/'early'/name).read_bytes())
    if anthen:
        extra['early/menu']=(0o100755,Path('artifacts/anthen-menu').read_bytes())
    for name,(mode,data) in extra.items():
        if data: assert data[:5]==b'\x7fELF\x02' and data[18:20]==b'\xb7\x00' and mode&0o100
    assert b'by-partlabel' not in extra['early/menu'][1]
    for name in ('proc','root','etc','etc/apollo','etc/apollo/policy.json','etc/apollo/BUILD-STATUS'):
        if name not in original: extra[name]=om[name]
    for i,(name,(mode,data)) in enumerate(extra.items(),100):
        raw+=entry(i,name,mode,data)
    ram=gzip.compress(raw+entry(999,'TRAILER!!!',0,b''),mtime=0)
    header=bytearray(linux[:4096])
    cmd=l['cmdline'].replace('rdinit=/init','rdinit=/dispatch').replace('panic=0','panic=15')+' androidboot.fstab_suffix=qcom apollo.early=1'
    assert len(cmd)<512
    header[64:576]=cmd.encode().ljust(512,b'\0')
    struct.pack_into('<I',header,16,len(ram))
    chunks=[payload(linux,l,'kernel'),ram,b'',b'',payload(linux,l,'dtb')]
    h=hashlib.sha1()
    for c in chunks:
        h.update(c+struct.pack('<I',len(c)))
    header[576:608]=h.digest().ljust(32,b'\0')
    img=bytes(header)+b''.join(pad(c,4096) for c in chunks)
    check=parse(img,True)
    assert check['cmdline']==cmd and len(img)<len(android)
    for name in ['dtb','kernel']: assert payload(img,check,name)==payload(linux,l,name)
    assert read_archive(gzip.decompress(payload(img,check,'ramdisk')))[0]=={**original,**extra}
    print(len(img),digest(img),cmd)
    if anthen:
        old=(base/'shared.img').read_bytes()
        assert digest(old)=='1ed1fdf12767d9ae7c147738c47a5a4776e2725cce75f8e82700d405c8f34922'
        oh=parse(old,True)
        assert oh['cmdline']==cmd
        for k in ('kernel','dtb'): assert payload(old,oh,k)==payload(img,check,k)
        original_files,_=read_archive(gzip.decompress(payload(old,oh,'ramdisk')))
        assert original_files['early/menu']!=extra['early/menu']
        original_files['early/menu']=extra['early/menu']
        assert original_files=={**original,**extra}
        (base/'anthen.img').write_bytes(img)
        return
    (base/('lineage-trial.img' if trial else 'shared.img')).write_bytes(img)
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--anthen',action='store_true')
    build(anthen=parser.parse_args().anthen)
