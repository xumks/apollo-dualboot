"""Compile and pack a review-only ARM64 initramfs locally. Never runs payloads."""
import argparse
import gzip
import json
from pathlib import Path
import stat
import struct
import subprocess
import sys
import zlib
from ramfs import CHARACTERS, DIRECTORIES, digest, inspect_archive, newc


def extract_config(boot):
    data = boot.read_bytes()
    manifest = json.loads((boot.parent / 'manifest.json').read_text(encoding='utf-8'))
    record = next(item for item in manifest if item['partition'] == 'boot')
    if digest(data) != record['sha256'] or len(data) != record['size']:
        raise ValueError('Boot backup hash/size mismatch')
    if data[:8] != b'ANDROID!' or struct.unpack_from('<I', data, 40)[0] != 2:
        raise ValueError('Expected v2 boot backup')
    page = struct.unpack_from('<I', data, 36)[0]
    size = struct.unpack_from('<I', data, 8)[0]
    payload = data[page:page+size]
    start = payload.index(b'IKCFG_ST') + 8
    end = payload.index(b'IKCFG_ED', start)
    return zlib.decompress(payload[start:end], 31).decode('utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--clang', type=Path, required=True)
    parser.add_argument('--boot-backup', type=Path, required=True)
    parser.add_argument('--output-name', default='initramfs-review')
    args = parser.parse_args()
    if not args.output_name or any(c not in 'abcdefghijklmnopqrstuvwxyz0123456789-_' for c in args.output_name):
        raise ValueError('Invalid artifact directory name')
    root = Path(__file__).resolve().parents[1]
    out = root / 'artifacts' / args.output_name
    out.mkdir(parents=True, exist_ok=True)
    source = root / 'initramfs/init.c'
    executable = out / 'init'
    flags = ['--target=aarch64-linux-android28', '-static', '-O2', '-Wall', '-Wextra', '-Werror',
             '-fstack-protector-strong', '-D_FORTIFY_SOURCE=2', '-Wl,--build-id=none',
             '-Wl,-z,noexecstack', '-Wl,-z,max-page-size=4096', '-ffile-prefix-map=' + str(root) + '=/src']
    version = subprocess.run([str(args.clang), '--version'], capture_output=True, text=True, check=True).stdout
    subprocess.run([str(args.clang), *flags, str(source), '-o', str(executable)], check=True, timeout=120)
    config = extract_config(args.boot_backup)
    (out / 'kernel.config').write_text(config, encoding='utf-8')
    entries = [dict(name=name, mode=stat.S_IFDIR | 0o755) for name in DIRECTORIES]
    entries += [dict(name=name, mode=stat.S_IFCHR | 0o600, rdev=dev) for name, dev in CHARACTERS.items()]
    entries += [dict(name='init', mode=stat.S_IFREG | 0o755, data=executable.read_bytes()),
                dict(name='etc/apollo/policy.json', mode=stat.S_IFREG | 0o644, data=(root/'initramfs/policy.json').read_bytes()),
                dict(name='etc/apollo/BUILD-STATUS', mode=stat.S_IFREG | 0o644,
                     data=b'OFFLINE REVIEW ONLY. NOT DEVICE VALIDATED. RUNTIME NCM ENABLE FILES ABSENT.\n')]
    payload = newc(entries)
    archive = gzip.compress(payload, compresslevel=9, mtime=0)
    target = out/'initramfs-review.cpio.gz'
    target.write_bytes(archive)
    report = inspect_archive(archive, config)
    (out/'static-report.json').write_text(json.dumps(report, indent=2), encoding='utf-8')
    build = dict(compiler=version, compiler_sha256=digest(args.clang.read_bytes()), target='aarch64-linux-android28',
                 flags=flags, source_sha256=digest(source.read_bytes()),
                 policy_sha256=digest((root/'initramfs/policy.json').read_bytes()),
                 init_sha256=digest(executable.read_bytes()), cpio_sha256=digest(payload),
                 gzip_sha256=digest(archive), kernel_config_sha256=digest(config.encode()),
                 boot_backup_sha256=digest(args.boot_backup.read_bytes()), runtime_ready=False)
    toolroot = args.clang.resolve().parent.parent
    inputs = [toolroot/'bin/ld.lld.exe', toolroot/'sysroot/usr/lib/aarch64-linux-android/libc.a',
              toolroot/'sysroot/usr/lib/aarch64-linux-android/28/crtbegin_static.o',
              toolroot/'sysroot/usr/lib/aarch64-linux-android/28/crtend_android.o',
              root/'scripts/prepare_initramfs.py',root/'scripts/ramfs.py']
    build['additional_input_hashes'] = {str(path.relative_to(toolroot) if path.is_relative_to(toolroot) else path.relative_to(root)):
                                       digest(path.read_bytes()) for path in inputs}
    build['python'] = sys.version
    build['zlib'] = zlib.ZLIB_RUNTIME_VERSION
    ndkroot = toolroot.parents[3]
    for name in ('NOTICE', 'NOTICE.toolchain'):
        path = ndkroot/name
        if path.is_file():
            (out/name).write_bytes(path.read_bytes())
    (out/'build-manifest.json').write_text(json.dumps(build, indent=2), encoding='utf-8')
    print(f'Prepared {target} ({len(archive)} bytes)')
    print('Static archive checks PASS. Experiment readiness BLOCKED.')


if __name__ == '__main__':
    main()
