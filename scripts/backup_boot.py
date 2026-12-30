"""Read-only boot partition backup. Never writes device storage or reboots."""
import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import shutil
import struct
import subprocess

PARTITIONS = ('boot', 'recovery', 'dtbo', 'vbmeta', 'vbmeta_system',
              'vbmeta_vendor', 'vbmeta_product', 'vbmeta_odm')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--serial', required=True)
    parser.add_argument('--verify', type=Path, help='Verify an existing manifest without creating new images')
    args = parser.parse_args()
    adb = shutil.which('adb')
    if not adb:
        raise SystemExit('adb not found')
    prefix = [adb, '-s', args.serial]

    def shell(command):
        return subprocess.run(prefix + ['shell', command], check=True,
                              capture_output=True, timeout=30).stdout.decode().strip()

    if shell('getprop ro.product.device') not in ('apollo', 'apollon'):
        raise SystemExit('Unexpected device')
    direct_root = 'uid=0' in shell('id')
    if not direct_root and 'uid=0' not in shell('su -c id'):
        raise SystemExit('Existing root access required')
    def root_command(command):
        return command if direct_root else f'su -c "{command}"'
    if args.verify:
        records = json.loads(args.verify.read_text(encoding='utf-8'))
        results = []
        for record in records:
            name = record['partition']
            if name not in PARTITIONS:
                raise RuntimeError('Unexpected partition in manifest')
            block = '/dev/block/by-name/' + name
            digest = shell(root_command(f'sha256sum {block}')).split()[0].lower()
            image = args.verify.parent / (name + '.img')
            local_hash = hashlib.sha256(image.read_bytes()).hexdigest()
            if digest != record['sha256'] or local_hash != digest or image.stat().st_size != record['size']:
                raise RuntimeError(f'Post-test verification failed: {name}')
            results.append(dict(partition=name, sha256=digest, unchanged=True))
            print(f'Unchanged: {name}', flush=True)
        (args.verify.parent / 'post-rescue-verification.json').write_text(
            json.dumps(dict(verified_utc=datetime.now(timezone.utc).isoformat(), partitions=results), indent=2), encoding='utf-8')
        return
    out = Path(__file__).resolve().parents[1] / 'backups' / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    out.mkdir(parents=True, exist_ok=False)
    records = []
    for name in PARTITIONS:
        block = '/dev/block/by-name/' + name
        size = int(shell(root_command(f'blockdev --getsize64 {block}')))
        if not 0 < size <= 256 * 1024 * 1024:
            raise RuntimeError(f'Unexpected size for {name}: {size}')
        before = shell(root_command(f'sha256sum {block}')).split()[0].lower()
        target = out / (name + '.img')
        # Python binary stream preserves bytes on Windows PowerShell versions.
        with target.open('xb') as stream:
            subprocess.run(prefix + ['exec-out', root_command(f'cat {block}')],
                           stdout=stream, stderr=subprocess.PIPE, check=True, timeout=120)
        local_hash = hashlib.sha256(target.read_bytes()).hexdigest()
        after = shell(root_command(f'sha256sum {block}')).split()[0].lower()
        if target.stat().st_size != size or not before == local_hash == after:
            raise RuntimeError(f'Backup validation failed: {name}')
        record = dict(partition=name, size=size, sha256=local_hash, device_hash_before=before,
                      device_hash_after=after)
        if name in ('boot', 'recovery'):
            header = target.read_bytes()[:1660]
            record['magic'] = header[:8].decode('ascii', errors='replace')
            if header[:8] == b'ANDROID!':
                record['header_version'] = struct.unpack_from('<I', header, 40)[0]
                record['page_size'] = struct.unpack_from('<I', header, 36)[0]
                record['kernel_size'] = struct.unpack_from('<I', header, 8)[0]
                record['ramdisk_size'] = struct.unpack_from('<I', header, 16)[0]
        records.append(record)
        (out / 'manifest.json').write_text(json.dumps(records, indent=2), encoding='utf-8')
        print(f'Verified {name}: {size} bytes', flush=True)
    print(f'Private backup directory: {out}')


if __name__ == '__main__':
    main()
