"""Offline inspection of backed-up Android v2 images and DTBO containers.

No ADB, device access, execution of payloads, or image generation.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import zlib

FDT_MAGIC = b'\xd0\x0d\xfe\xed'


def u32(data, offset, endian='>'):
    return struct.unpack_from(endian + 'I', data, offset)[0]


def align(value, size=4):
    return (value + size - 1) // size * size


def cstring(data, offset, limit):
    end = data.index(0, offset, limit)
    return data[offset:end].decode('utf-8', errors='replace'), end + 1


def parse_fdt(data):
    if data[:4] != FDT_MAGIC or len(data) < 40:
        raise ValueError('Not FDT')
    total, off_struct, off_strings = struct.unpack_from('>III', data, 4)
    size_strings, size_struct = struct.unpack_from('>II', data, 32)
    if total > len(data) or off_struct + size_struct > total or off_strings + size_strings > total:
        raise ValueError('FDT bounds invalid')
    end = off_struct + size_struct
    pos = off_struct
    stack, nodes = [], {}
    ended = False
    while pos < end:
        token = u32(data, pos)
        pos += 4
        if token == 1:
            name, pos = cstring(data, pos, end)
            pos = align(pos)
            stack.append(name)
            path = '/' + '/'.join(stack[1:])
            nodes[path] = {}
        elif token == 2:
            if not stack:
                raise ValueError('Unbalanced FDT')
            stack.pop()
        elif token == 3:
            length, nameoff = struct.unpack_from('>II', data, pos)
            pos += 8
            if not stack or pos + length > end or nameoff >= size_strings:
                raise ValueError('FDT property bounds invalid')
            name, _ = cstring(data, off_strings + nameoff, off_strings + size_strings)
            nodes['/' + '/'.join(stack[1:])][name] = data[pos:pos+length]
            pos = align(pos + length)
        elif token == 4:
            continue
        elif token == 9:
            ended = True
            break
        else:
            raise ValueError(f'Unexpected FDT token {token}')
    if not ended or stack:
        raise ValueError('Incomplete FDT')
    return nodes, total


def describe(value):
    if value and value[0] != 0 and value[-1] == 0 and all(x == 0 or 32 <= x < 127 for x in value):
        return value[:-1].decode().split('\0')
    if len(value) % 4 == 0:
        return ['0x%08x' % n for n in struct.unpack('>' + 'I' * (len(value)//4), value)]
    return value.hex()


def summarize_fdt(blob):
    nodes, total = parse_fdt(blob)
    root = {k: describe(v) for k, v in nodes['/'].items()}
    targets = []
    for path, props in nodes.items():
        if path.startswith('/fragment@') and path.count('/') == 1:
            targets.append(dict(path=path, target=describe(props.get('target', b'')),
                                target_path=describe(props.get('target-path', b''))))
    fixups = {k: describe(v) for k, v in nodes.get('/__fixups__', {}).items()}
    phandles = {str(u32(v, 0)): p for p, props in nodes.items()
                for k, v in props.items() if k == 'phandle' and len(v) == 4}
    return dict(size=total, sha256=hashlib.sha256(blob[:total]).hexdigest(),
                root=root, node_count=len(nodes), targets=targets,
                external_fixups=fixups, phandles=phandles,
                symbols={k: describe(v) for k, v in nodes.get('/__symbols__', {}).items()})


def concatenated_fdt(payload):
    trees, pos = [], 0
    while pos < len(payload) and payload[pos:pos+4] == FDT_MAGIC:
        tree = summarize_fdt(payload[pos:])
        tree['offset'] = pos
        trees.append(tree)
        pos += tree['size']
    return trees


def inspect_image(path):
    data = path.read_bytes()
    base = dict(file=path.name, size=len(data), sha256=hashlib.sha256(data).hexdigest())
    if data[:8] == b'ANDROID!':
        version = u32(data, 40, '<')
        if version != 2:
            raise ValueError('Only Android header v2 supported')
        kernel, ramdisk, second = [u32(data, p, '<') for p in (8, 16, 24)]
        page = u32(data, 36, '<')
        if page not in (2048, 4096, 8192, 16384):
            raise ValueError('Invalid page size')
        recsize = u32(data, 1632, '<')
        recoff = struct.unpack_from('<Q', data, 1636)[0]
        dtbsize = u32(data, 1648, '<')
        dtbaddr = struct.unpack_from('<Q', data, 1652)[0]
        kerneloff = page
        ramdiskoff = kerneloff + align(kernel, page)
        secondoff = ramdiskoff + align(ramdisk, page)
        dtboff = secondoff + align(second, page) + align(recsize, page)
        sections = dict(kernel=(kerneloff, kernel), ramdisk=(ramdiskoff, ramdisk),
                        second=(secondoff, second), recovery_dtbo=(recoff, recsize), dtb=(dtboff, dtbsize))
        for offset, length in sections.values():
            if offset + length > len(data):
                raise ValueError('Section extends past image')
        cmdline = (data[64:576].split(b'\0')[0] + data[608:1632].split(b'\0')[0]).decode(errors='replace')
        base.update(header_version=version, page_size=page, sections=sections,
                    dtb_address=hex(dtbaddr), cmdline=cmdline,
                    kernel_magic=data[kerneloff:kerneloff+8].hex(),
                    ramdisk_magic=data[ramdiskoff:ramdiskoff+8].hex(),
                    dtbs=concatenated_fdt(data[dtboff:dtboff+dtbsize]))
        config_start = data.find(b'IKCFG_ST', kerneloff, kerneloff + kernel)
        config_end = data.find(b'IKCFG_ED', config_start + 8, kerneloff + kernel) if config_start >= 0 else -1
        if config_start >= 0 and config_end > config_start:
            config = zlib.decompress(data[config_start+8:config_end], 31).decode()
            wanted = ('CONFIG_KEXEC', 'CONFIG_IKCONFIG', 'CONFIG_BLK_DEV_INITRD',
                      'CONFIG_CMDLINE', 'CONFIG_CMDLINE_FORCE', 'CONFIG_CMDLINE_EXTEND',
                      'CONFIG_RELOCATABLE', 'CONFIG_SCSI_UFSHCD', 'CONFIG_SCSI_UFS_QCOM',
                      'CONFIG_USB_CONFIGFS', 'CONFIG_USB_CONFIGFS_ACM', 'CONFIG_USB_CONFIGFS_NCM',
                      'CONFIG_DEVTMPFS', 'CONFIG_DEVTMPFS_MOUNT', 'CONFIG_RD_GZIP')
            base['embedded_config_relevant'] = [line for line in config.splitlines() if any(
                line.startswith(p + '=') or line == '# ' + p + ' is not set' for p in wanted)]
        if recsize:
            base['recovery_dtbo_sha256'] = hashlib.sha256(data[recoff:recoff+recsize]).hexdigest()
    elif data[:4] == b'\xd7\xb7\xab\x1e':
        total, hdr, entrysize, count, entriesoff, page, version = struct.unpack_from('>7I', data, 4)
        if total > len(data) or hdr < 32 or entrysize < 32 or entriesoff + count * entrysize > total:
            raise ValueError('Invalid DT table bounds')
        entries = []
        for index in range(count):
            size, offset, ident, rev, *custom = struct.unpack_from('>8I', data, entriesoff + index * entrysize)
            if offset + size > total:
                raise ValueError('DT entry out of bounds')
            entries.append(dict(index=index, id=ident, rev=rev, custom=custom, offset=offset,
                                declared_size=size, tree=summarize_fdt(data[offset:offset+size])))
        base.update(container_total=total, entry_count=count, version=version, entries=entries)
    else:
        raise ValueError('Unknown image type')
    return base


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('images', type=Path, nargs='+')
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    report = [inspect_image(path) for path in args.images]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding='utf-8')
    for item in report:
        print(item['file'], 'DTBs:', len(item.get('dtbs', [])), 'overlays:', item.get('entry_count', 0))


if __name__ == '__main__':
    main()
