"""Offline archive/ELF/kernel-profile checks. No device tools are imported."""
import hashlib
import json
from pathlib import PurePosixPath
import re
import stat
import struct
import zlib

MAX_ARCHIVE = 16 * 1024 * 1024
DIRECTORIES = ('dev', 'proc', 'sys', 'config', 'etc', 'etc/apollo')
FILES = ('init', 'etc/apollo/policy.json', 'etc/apollo/BUILD-STATUS')
CHARACTERS = {'dev/console': (5, 1), 'dev/null': (1, 3), 'dev/zero': (1, 5), 'dev/urandom': (1, 9)}
REQUIRED = ('CONFIG_BLK_DEV_INITRD', 'CONFIG_RD_GZIP', 'CONFIG_BINFMT_ELF',
            'CONFIG_PROC_FS', 'CONFIG_SYSFS', 'CONFIG_TMPFS', 'CONFIG_NET',
            'CONFIG_INET', 'CONFIG_CONFIGFS_FS', 'CONFIG_USB_GADGET',
            'CONFIG_USB_LIBCOMPOSITE', 'CONFIG_USB_CONFIGFS', 'CONFIG_USB_CONFIGFS_NCM',
            'CONFIG_USB_F_NCM', 'CONFIG_USB_U_ETHER', 'CONFIG_USB_DWC3')
STORAGE = ('CONFIG_SCSI_UFSHCD', 'CONFIG_SCSI_UFS_QCOM', 'CONFIG_PHY_QCOM_UFS', 'CONFIG_SCSI_UFS_BSG',
           'CONFIG_MMC', 'CONFIG_BLK_DEV_NVME', 'CONFIG_MTD', 'CONFIG_ATA', 'CONFIG_IDE',
           'CONFIG_USB_STORAGE', 'CONFIG_USB_UAS', 'CONFIG_BLK_DEV_SD', 'CONFIG_CHR_DEV_SG',
           'CONFIG_BLK_DEV_BSG', 'CONFIG_PSTORE_BLK', 'CONFIG_PSTORE_PMSG',
           'CONFIG_QCOM_APOLLO_BREADCRUMB', 'CONFIG_USB_CONFIGFS_MASS_STORAGE', 'CONFIG_USB_F_MASS_STORAGE',
           'CONFIG_BLK_DEV_LOOP', 'CONFIG_BLK_DEV_RAM', 'CONFIG_ZRAM', 'CONFIG_BLK_DEV_DM')


def digest(data):
    return hashlib.sha256(data).hexdigest()


def align4(number):
    return (number + 3) & ~3


def newc(entries):
    result = bytearray()
    for inode, entry in enumerate(entries + [dict(name='TRAILER!!!', mode=0, data=b'')], 1):
        name = entry['name'].encode() + b'\0'
        payload = entry.get('data', b'')
        major, minor = entry.get('rdev', (0, 0))
        values = (inode, entry['mode'], 0, 0, 1, 0, len(payload), 0, 0,
                  major, minor, len(name), 0)
        result += b'070701' + ''.join(f'{v:08x}' for v in values).encode() + name
        result += bytes(align4(len(result)) - len(result))
        result += payload
        result += bytes(align4(len(result)) - len(result))
    return bytes(result)


def unpack(data, *, max_archive=MAX_ARCHIVE):
    if not isinstance(max_archive,int) or not 1<=max_archive<=64*1024*1024:
        raise ValueError('Archive limit outside supported bounds')
    if data[:2] == b'\x1f\x8b':
        inflater = zlib.decompressobj(31)
        data = inflater.decompress(data, max_archive + 1)
        if len(data) > max_archive or not inflater.eof or inflater.unused_data:
            raise ValueError('Archive too large, truncated, or concatenated gzip')
    if len(data) > max_archive:
        raise ValueError('Archive too large')
    entries, seen, directories, pos = [], set(), {'.'}, 0
    while pos < len(data):
        if len(data) - pos < 110 or data[pos:pos+6] != b'070701':
            raise ValueError('Invalid/truncated newc header')
        fields = [int(data[pos+6+i*8:pos+14+i*8], 16) for i in range(13)]
        _, mode, uid, gid, links, mtime, size, devmajor, devminor, rmajor, rminor, namesize, check = fields
        pos += 110
        if not namesize or namesize > 4096 or pos + namesize > len(data):
            raise ValueError('Invalid newc filename bounds')
        raw = data[pos:pos+namesize]
        if raw[-1:] != b'\0' or b'\0' in raw[:-1]:
            raise ValueError('Invalid newc filename')
        name = raw[:-1].decode('utf-8', errors='strict')
        pos = align4(pos + namesize)
        if pos + size > len(data):
            raise ValueError('Truncated newc payload')
        payload = data[pos:pos+size]
        pos = align4(pos + size)
        if name == 'TRAILER!!!':
            if size or any(data[pos:]):
                raise ValueError('Invalid trailer or trailing payload')
            return entries
        parts = PurePosixPath(name)
        if name in seen or not name or name.startswith('/') or '\\' in name or '..' in parts.parts or str(parts) != name:
            raise ValueError('Duplicate or unsafe archive path')
        if str(parts.parent) not in directories:
            raise ValueError('Archive child precedes parent directory: '+name)
        if stat.S_ISDIR(mode): directories.add(name)
        seen.add(name)
        if uid or gid or mtime or links != 1 or check or devmajor or devminor:
            raise ValueError('Unexpected ownership/timestamp/hardlink/metadata')
        entries.append(dict(name=name, mode=mode, data=payload, rdev=(rmajor, rminor)))
    raise ValueError('Missing newc trailer')


def elf_report(data):
    if len(data) < 64 or data[:7] != b'\x7fELF\x02\x01\x01':
        raise ValueError('init must be ELF64 little-endian')
    kind, machine = struct.unpack_from('<HH', data, 16)
    phoff = struct.unpack_from('<Q', data, 32)[0]
    phsize, phnum = struct.unpack_from('<HH', data, 54)
    if kind != 2 or machine != 183 or phsize != 56 or not phnum or phoff + phsize * phnum > len(data):
        raise ValueError('init must be bounded AArch64 static ET_EXEC')
    executable, stack = False, False
    for index in range(phnum):
        ptype, flags, offset, _, _, size, memsize, _ = struct.unpack_from('<IIQQQQQQ', data, phoff + index * phsize)
        if offset + size > len(data) or memsize < size:
            raise ValueError('ELF segment bounds invalid')
        if ptype in (2, 3):
            raise ValueError('Dynamic section/interpreter forbidden')
        if ptype == 1:
            if flags & 2 and flags & 1:
                raise ValueError('Writable executable ELF segment')
            executable |= bool(flags & 1)
        if ptype == 0x6474e551:
            stack = True
            if flags & 1:
                raise ValueError('Executable stack forbidden')
    if not executable or not stack:
        raise ValueError('Executable load/NX-stack declaration missing')
    return dict(machine='AArch64', static=True, interpreter=False, executable_stack=False, sha256=digest(data))


def parse_config(text):
    values = {}
    for line in text.splitlines():
        match = re.fullmatch(r'(CONFIG_\w+)=(.*)', line)
        disabled = re.fullmatch(r'# (CONFIG_\w+) is not set', line)
        if match or disabled:
            key, value = (match.group(1), match.group(2)) if match else (disabled.group(1), 'n')
            if key in values:
                raise ValueError('Duplicate kernel config key: ' + key)
            values[key] = value
    return values


def kernel_report(text):
    values = parse_config(text)
    missing = {key: values.get(key, 'absent') for key in REQUIRED if values.get(key) != 'y'}
    enabled_storage = {key: values[key] for key in STORAGE if values.get(key) not in (None, 'n')}
    controller = {key: values[key] for key in ('CONFIG_USB_DWC3_MSM', 'CONFIG_USB_DWC3_QCOM') if values.get(key) == 'y'}
    peripheral = values.get('CONFIG_USB_DWC3_GADGET') == 'y' or values.get('CONFIG_USB_DWC3_DUAL_ROLE') == 'y'
    return dict(required_missing_or_modular=missing, disallowed_storage=enabled_storage,
                controller_glue_candidates=controller, peripheral_mode_configured=peripheral,
                profile_eligible=not missing and not enabled_storage and bool(controller) and peripheral,
                note='Config evidence only; does not prove pre-PID1 or firmware no-write behavior')


def inspect_archive(data, config_text):
    entries = unpack(data)
    found = {entry['name']: entry for entry in entries}
    expected = set(DIRECTORIES) | set(FILES) | set(CHARACTERS)
    if set(found) != expected:
        raise ValueError('Archive allowlist mismatch: ' + str(sorted(set(found) ^ expected)))
    for name, entry in found.items():
        mode, payload = entry['mode'], entry['data']
        if mode & 0o7000:
            raise ValueError('Special privilege bits forbidden')
        if name in DIRECTORIES:
            if mode != stat.S_IFDIR | 0o755 or payload or entry['rdev'] != (0, 0):
                raise ValueError('Unexpected directory metadata')
        elif name in CHARACTERS:
            if mode != stat.S_IFCHR | 0o600 or entry['rdev'] != CHARACTERS[name] or payload:
                raise ValueError('Character device not allowlisted')
        elif mode != stat.S_IFREG | (0o755 if name == 'init' else 0o644) or entry['rdev'] != (0, 0):
            raise ValueError('Unexpected file type/mode')
    policy = json.loads(found['etc/apollo/policy.json']['data'])
    if policy.get('schema') != 1 or policy.get('purpose') != 'offline-review-only' or policy.get('runtime_enable_files') != [] or any(
        policy.get(key) is not None for key in ('usb_vid','usb_pid','verified_udc')):
        raise ValueError('Review archive must not contain runtime approval or USB assignments')
    for key in ('default_route','dhcp','remote_shell','mass_storage','runtime_validated'):
        if policy.get(key) is not False:
            raise ValueError('Forbidden policy option: ' + key)
    if any(policy.get(k) != v for k, v in {'ncm_device_ipv4':'192.0.2.2','ncm_host_ipv4':'192.0.2.1',
           'netmask':'255.255.255.252','status_port':8080,'status_path':'/status'}.items()):
        raise ValueError('Unexpected NCM review network policy')
    elf = elf_report(found['init']['data'])
    kernel = kernel_report(config_text)
    return dict(archive_check_ok=True, archive_sha256=digest(data),
                files=[dict(name=e['name'], mode=oct(e['mode']), size=len(e['data']), sha256=digest(e['data'])) for e in entries],
                init_elf=elf, kernel=kernel, runtime_ready=False,
                blockers=['No hardware validation', 'No reviewed USB VID/PID or UDC',
                          'No pre-PID1 storage-write audit', 'Runtime enable files deliberately absent'] +
                         ([] if kernel['profile_eligible'] else ['Kernel profile is ineligible']))
