"""Check the reviewed 20 s release, independent of the automatic trial."""
from pathlib import Path
from hashlib import sha256
import gzip
from bootv2 import parse,payload
from build_shared import read_archive

def verify(path,anthen=False):
    b=path.read_bytes()
    expected='0f3000fd5a32e5d82f4989786adfa1289d20c6cb72a38a632bdb600c2e051489' if anthen else '1ed1fdf12767d9ae7c147738c47a5a4776e2725cce75f8e82700d405c8f34922'
    if sha256(b).hexdigest()!=expected:
        raise ValueError('Not the reviewed release')
    h=parse(b,True)
    archive,_=read_archive(gzip.decompress(payload(b,h,'ramdisk')))
    dispatch=archive['dispatch'][1]
    if b'--choose-lineage' in dispatch or b'20000' not in dispatch:
        raise ValueError('Unexpected selector configuration')
    if not {'apollo.early=1','rdinit=/dispatch'}<=set(h['cmdline'].split()):
        raise ValueError('Missing early menu')
    for name in ['early/menu','dispatch']:
        for token in [b'/by-partlabel/',b'/boot/android',b'/dev/block/']:
            if token in archive[name][1]:
                raise ValueError(name)
    print('Reviewed shared boot image OK',len(b))
if __name__=='__main__':
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--anthen',action='store_true')
    anthen=parser.parse_args().anthen
    verify(Path('artifacts/shared')/('anthen.img' if anthen else 'shared.img'),anthen)
