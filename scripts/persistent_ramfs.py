"""Offline checks for the Phase A persistent initramfs. No device tools."""
import json
import re
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from ramfs import CHARACTERS as BASE_CHARACTERS
from ramfs import STORAGE, digest, elf_report, parse_config, unpack

DIRECTORIES = ('dev', 'proc', 'sys', 'root', 'etc', 'etc/apollo')
FILES = ('init', 'etc/apollo/policy.json', 'etc/apollo/BUILD-STATUS')
# /dev/kmsg is added so the bounded rescue path leaves a record that a pstore
# console-ramoops dump can still read after the device returns to Android.
CHARACTERS = dict(BASE_CHARACTERS, **{'dev/kmsg': (1, 11)})
# Boot-critical capabilities; every one of these must be built in, not modular.
REQUIRED = ('CONFIG_BLK_DEV_INITRD', 'CONFIG_RD_GZIP', 'CONFIG_BINFMT_ELF',
            'CONFIG_PROC_FS', 'CONFIG_SYSFS', 'CONFIG_TMPFS',
            'CONFIG_EXT4_FS', 'CONFIG_JBD2', 'CONFIG_SCSI', 'CONFIG_BLK_DEV_SD',
            'CONFIG_SCSI_UFSHCD', 'CONFIG_SCSI_UFS_QCOM', 'CONFIG_PHY_QCOM_UFS')
# The persistent image must never need these; they stay disabled by contract.
# CONFIG_KEXEC left this list at the boot-menu stage: the selector hands control
# back to the untouched LineageOS payload with kexec_load().
FORBIDDEN = ()
UUID = re.compile(r'[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}')


def persistent_kernel_report(text):
    values = parse_config(text)
    missing = {key: values.get(key, 'absent') for key in REQUIRED if values.get(key) != 'y'}
    forbidden = {key: values[key] for key in FORBIDDEN if values.get(key) not in (None, 'n')}
    enabled_storage = {key: values[key] for key in STORAGE if values.get(key) not in (None, 'n')}
    return dict(required_missing=missing, forbidden_enabled=forbidden,
                enabled_storage=enabled_storage,
                profile_eligible=not missing and not forbidden,
                note='Persistent profile requires UFS/SCSI/ext4 built in and now '
                     're-enables the storage writes the RAM candidate removed')


def load_provision(path):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    if data.get('schema') != 1:
        raise ValueError('Unexpected provisioning schema')
    if data.get('filesystem') != 'ext4':
        raise ValueError('Only ext4 is reviewed for the persistent root')
    if data.get('gpt_partition_name') != 'linux':
        raise ValueError('Unexpected GPT partition name')
    partuuid, uuid = data.get('root_partuuid'), data.get('root_ext4_uuid')
    if (partuuid is None) != (uuid is None):
        raise ValueError('Both identifiers must be set or both unset')
    if partuuid is not None:
        for value, label in ((partuuid, 'root_partuuid'), (uuid, 'root_ext4_uuid')):
            if not isinstance(value, str) or not UUID.fullmatch(value):
                raise ValueError('Invalid lowercase UUID for ' + label)
    return dict(partuuid=partuuid, uuid=uuid, provisioned=partuuid is not None,
                status=data.get('status'))


def build_entries(init_bytes, policy_bytes, status_bytes):
    entries = [dict(name=name, mode=stat.S_IFDIR | 0o755) for name in DIRECTORIES]
    entries += [dict(name=name, mode=stat.S_IFCHR | 0o600, rdev=dev) for name, dev in CHARACTERS.items()]
    entries += [dict(name='init', mode=stat.S_IFREG | 0o755, data=init_bytes),
                dict(name='etc/apollo/policy.json', mode=stat.S_IFREG | 0o644, data=policy_bytes),
                dict(name='etc/apollo/BUILD-STATUS', mode=stat.S_IFREG | 0o644, data=status_bytes)]
    return entries


def inspect_archive(data, config_text, provision, mode):
    entries = unpack(data)
    found = {entry['name']: entry for entry in entries}
    expected = set(DIRECTORIES) | set(CHARACTERS) | set(FILES)
    if set(found) != expected:
        raise ValueError('Archive allowlist mismatch: ' + str(sorted(set(found) ^ expected)))
    for name, entry in found.items():
        entry_mode = entry['mode']
        if entry_mode & 0o7000:
            raise ValueError('Special privilege bits forbidden')
        if name in DIRECTORIES:
            if entry_mode != stat.S_IFDIR | 0o755 or entry['data'] or entry['rdev'] != (0, 0):
                raise ValueError('Unexpected directory metadata: ' + name)
        elif name in CHARACTERS:
            if entry_mode != stat.S_IFCHR | 0o600 or entry['rdev'] != CHARACTERS[name] or entry['data']:
                raise ValueError('Character device not allowlisted: ' + name)
        elif entry_mode != stat.S_IFREG | (0o755 if name == 'init' else 0o644) or entry['rdev'] != (0, 0):
            raise ValueError('Unexpected file type/mode: ' + name)
    policy = json.loads(found['etc/apollo/policy.json']['data'])
    expected_purpose = 'persistent-root-offline-reviewed' if mode == 'root' else 'persistent-rescue-offline-reviewed'
    if policy.get('schema') != 2 or policy.get('purpose') != expected_purpose:
        raise ValueError('Unexpected persistent policy purpose or schema')
    for key in ('shell', 'remote_access', 'automatic_repair', 'runtime_validated',
                'android_partitions_mounted'):
        if policy.get(key) is not False:
            raise ValueError('Forbidden persistent policy option: ' + key)
    seconds = policy.get('rescue_seconds')
    if not isinstance(seconds, int) or not 5 <= seconds <= 3600:
        raise ValueError('Rescue window outside the reviewed bounds')
    if policy.get('root_partuuid') != provision['partuuid'] or policy.get('root_ext4_uuid') != provision['uuid']:
        raise ValueError('Policy identifiers differ from the provisioning record')
    init = found['init']['data']
    if provision['provisioned']:
        for value in (provision['partuuid'], provision['uuid']):
            if value.encode() not in init:
                raise ValueError('Compiled init does not embed the provisioned identifier')
    kernel = persistent_kernel_report(config_text)
    return dict(archive_check_ok=True, archive_sha256=digest(data), mode=mode,
                files=[dict(name=e['name'], mode=oct(e['mode']), size=len(e['data']),
                            sha256=digest(e['data'])) for e in entries],
                init_elf=elf_report(init), policy=policy,
                provisioned=provision['provisioned'],
                kernel=kernel,
                runtime_ready=False,
                blockers=['No hardware validation of this initramfs or kernel',
                          'Root partition not provisioned in this build'] if not provision['provisioned']
                else ['No hardware validation of this initramfs or kernel'])
