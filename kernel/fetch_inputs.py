"""Host-only input staging. Fetch locked source/toolchain; never runs them."""
import argparse
import hashlib
import json
from pathlib import Path
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[1]


def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for chunk in iter(lambda:stream.read(1024*1024),b''): h.update(chunk)
    return h.hexdigest()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kind',choices=('source','toolchain'))
    args=parser.parse_args()
    lock=json.loads((ROOT/'kernel'/f'{args.kind}-lock.json').read_text())
    if Path(lock['archive']).name!=lock['archive']: raise ValueError('Unsafe archive filename')
    destination=ROOT/'local/upstream'/lock['archive']
    destination.parent.mkdir(parents=True,exist_ok=True)
    if destination.exists():
        if destination.stat().st_size!=lock['bytes'] or digest(destination)!=lock['sha256']:
            raise ValueError('Existing input differs from lock; preserve and inspect it')
        print('Existing input matches lock')
        return
    partial=destination.with_name(destination.name+'.part')
    total=0
    last=time.monotonic()
    request=urllib.request.Request(lock['url'],headers={'User-Agent':'Apollo-DualBoot-input-staging'})
    with partial.open('xb') as target, urllib.request.urlopen(request,timeout=60) as response:
        while True:
            data=response.read(1024*1024)
            if not data: break
            total+=len(data)
            if total>lock['bytes']: raise ValueError('Input exceeds locked length')
            target.write(data)
            if time.monotonic()-last>15:
                print(f'{total//1048576} MiB staged',flush=True)
                last=time.monotonic()
    if total!=lock['bytes'] or digest(partial)!=lock['sha256']:
        raise ValueError('Downloaded input does not match lock; retained as .part')
    partial.rename(destination)
    print('Input verified; no execution performed')


if __name__=='__main__': main()
