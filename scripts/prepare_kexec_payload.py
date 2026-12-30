"""Extract the LineageOS boot payload for kexec from the verified backup.

Reads backups/20261228T032658Z/boot.img with the independent boot-v2 reader and
writes kernel/ramdisk/dtb plus the exact command line into a directory. No
device access, no image writing.
"""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'boot'))
import bootv2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--boot', type=Path,
                        default=ROOT / 'backups/20261228T032658Z/boot.img')
    parser.add_argument('--output', type=Path,
                        default=ROOT / 'artifacts/kexec-payload')
    args = parser.parse_args()

    data = args.boot.read_bytes()
    header = bootv2.parse(data)
    args.output.mkdir(parents=True, exist_ok=True)
    kernel = bootv2.payload(data, header, 'kernel')
    ramdisk = bootv2.payload(data, header, 'ramdisk')
    dtb = bootv2.payload(data, header, 'dtb')
    (args.output / 'kernel').write_bytes(kernel)
    (args.output / 'ramdisk').write_bytes(ramdisk)
    (args.output / 'dtb').write_bytes(dtb)
    (args.output / 'cmdline.txt').write_text(header['cmdline'] + '\n')

    kind = 'gzip' if kernel[:2] == b'\x1f\x8b' else (
        'arm64-image' if kernel[56:60] == b'ARM\x64' else 'unknown')
    report = dict(
        source=str(args.boot),
        cmdline=header['cmdline'],
        kernel=dict(bytes=len(kernel), kind=kind),
        ramdisk=dict(bytes=len(ramdisk)),
        dtb=dict(bytes=len(dtb), trees=dtb.count(b'\xd0\x0d\xfe\xed')),
    )
    (args.output / 'payload.json').write_text(json.dumps(report, indent=2))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
