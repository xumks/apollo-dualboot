"""Offline tests for the Phase A persistent kernel config and initramfs gates."""
import json
from pathlib import Path
import re
import stat
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'kernel'))
sys.path.insert(0, str(ROOT/'scripts'))
from prepare_persistent import ALLOWED_CHANGES, REQUIRED_BUILTIN, audit_config, merge
from persistent_ramfs import build_entries, inspect_archive, load_provision, persistent_kernel_report
from ramfs import newc
from prepare_persistent_initramfs import policy_document

PARTUUID = '0fc63daf-8483-4772-8e79-3d69d8477de4'
UUID = '11121314-1516-1718-191a-1b1c1d1e1f20'


def elf(marker=b''):
    header = bytearray(176)
    header[:16] = b'\x7fELF\x02\x01\x01' + bytes(9)
    struct.pack_into('<HHIQQQIHHHHHH', header, 16, 2, 183, 1, 0x400000, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    struct.pack_into('<IIQQQQQQ', header, 64, 1, 5, 0, 0x400000, 0x400000, 176, 176, 4096)
    struct.pack_into('<IIQQQQQQ', header, 120, 0x6474e551, 6, 0, 0, 0, 0, 0, 16)
    return bytes(header) + marker


def provision(partuuid=None, uuid=None):
    return dict(partuuid=partuuid, uuid=uuid, provisioned=partuuid is not None, status='unprovisioned')


def config_text(**overrides):
    values = {key: 'y' for key in REQUIRED_BUILTIN}
    values['CONFIG_KEXEC'] = 'n'
    values.update(overrides)
    return '\n'.join(f'# {key} is not set' if value == 'n' else f'{key}={value}'
                     for key, value in values.items())


def archive(mode='root', prov=None, init=None, status=b'OFFLINE\n'):
    prov = prov or provision()
    return newc(build_entries(init if init is not None else elf(), policy_document(mode, prov), status))


class PersistentConfigTests(unittest.TestCase):
    def test_only_declared_changes_are_accepted(self):
        base = config_text(CONFIG_LOCALVERSION='"-perf"', CONFIG_LOCALVERSION_AUTO='y')
        same = base.replace('CONFIG_LOCALVERSION="-perf"', 'CONFIG_LOCALVERSION="-perf-omarchy"').replace(
            'CONFIG_LOCALVERSION_AUTO=y', 'CONFIG_LOCALVERSION_AUTO=n')
        result = audit_config(base, same)
        self.assertTrue(result['config_contract_passed'])
        self.assertLessEqual(set(result['all_changes']), ALLOWED_CHANGES)
        self.assertEqual(result['unexpected_changes'], {})

    def test_unexpected_change_is_a_blocker(self):
        base = config_text()
        result = audit_config(base, base.replace('CONFIG_EXT4_FS=y', 'CONFIG_EXT4_FS=m'))
        self.assertFalse(result['config_contract_passed'])
        self.assertIn('CONFIG_EXT4_FS', result['unexpected_changes'])

    def test_missing_builtin_storage_is_a_blocker(self):
        base = config_text()
        result = audit_config(base, base.replace('CONFIG_SCSI_UFSHCD=y', '# CONFIG_SCSI_UFSHCD is not set'))
        self.assertFalse(result['config_contract_passed'])
        self.assertIn('CONFIG_SCSI_UFSHCD', result['required_missing'])

    def test_enabling_kexec_is_accepted(self):
        # KEXEC became a declared change when the boot menu started handing over
        # to the untouched LineageOS payload.
        base = config_text()
        result = audit_config(base, base.replace('# CONFIG_KEXEC is not set', 'CONFIG_KEXEC=y'))
        self.assertTrue(result['config_contract_passed'])
        self.assertEqual(result['unexpected_changes'], {})

    def test_merge_keeps_storage_enabled_and_tags_the_version(self):
        merged = merge('CONFIG_SCSI_UFSHCD=y\nCONFIG_USB_F_NCM=y\n',
                       'CONFIG_LOCALVERSION="-perf-omarchy"\nCONFIG_SCSI_UFSHCD=y\n')
        self.assertIn('CONFIG_SCSI_UFSHCD=y', merged)
        self.assertIn('CONFIG_USB_F_NCM=y', merged)
        self.assertIn('CONFIG_LOCALVERSION="-perf-omarchy"', merged)

    def test_persistent_profile_reports_storage_writes(self):
        report = persistent_kernel_report(config_text())
        self.assertTrue(report['profile_eligible'])
        self.assertIn('CONFIG_SCSI_UFSHCD', report['enabled_storage'])

    def test_modular_ext4_is_not_eligible(self):
        report = persistent_kernel_report(config_text(CONFIG_EXT4_FS='m'))
        self.assertFalse(report['profile_eligible'])


class PersistentArchiveTests(unittest.TestCase):
    def inspect(self, data, prov=None, mode='root'):
        return inspect_archive(data, config_text(), prov or provision(), mode)

    def test_unprovisioned_archive_passes_and_stays_blocked(self):
        result = self.inspect(archive())
        self.assertTrue(result['archive_check_ok'])
        self.assertFalse(result['provisioned'])
        self.assertFalse(result['runtime_ready'])

    def test_provisioned_archive_must_embed_both_identifiers(self):
        prov = provision(PARTUUID, UUID)
        result = self.inspect(archive(prov=prov, init=elf((PARTUUID+' '+UUID).encode())), prov)
        self.assertTrue(result['archive_check_ok'])
        self.assertTrue(result['provisioned'])
        with self.assertRaises(ValueError):
            self.inspect(archive(prov=prov, init=elf(PARTUUID.encode())), prov)

    def test_only_one_identifier_is_rejected(self):
        record = json.loads((ROOT/'initramfs/root-provision.json').read_text())
        record['root_partuuid'] = PARTUUID
        record['root_ext4_uuid'] = None
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'provision.json'
            path.write_text(json.dumps(record), encoding='utf-8')
            with self.assertRaises(ValueError):
                load_provision(path)

    def test_unreviewed_filesystem_is_rejected(self):
        record = json.loads((ROOT/'initramfs/root-provision.json').read_text())
        record['filesystem'] = 'f2fs'
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'provision.json'
            path.write_text(json.dumps(record), encoding='utf-8')
            with self.assertRaises(ValueError):
                load_provision(path)

    def test_extra_file_is_rejected(self):
        entries = build_entries(elf(), policy_document('root', provision()), b'OFFLINE\n')
        entries.append(dict(name='etc/apollo/enable-shell', mode=stat.S_IFREG | 0o644))
        with self.assertRaises(ValueError):
            self.inspect(newc(entries))

    def test_root_directory_is_allowlisted_and_block_nodes_are_not(self):
        entries = build_entries(elf(), policy_document('root', provision()), b'OFFLINE\n')
        next(item for item in entries if item['name'] == 'dev/null')['mode'] = stat.S_IFBLK | 0o600
        with self.assertRaises(ValueError):
            self.inspect(newc(entries))

    def test_shell_policy_is_rejected(self):
        policy = json.loads(policy_document('root', provision()))
        policy['shell'] = True
        entries = build_entries(elf(), json.dumps(policy).encode(), b'OFFLINE\n')
        with self.assertRaises(ValueError):
            self.inspect(newc(entries))

    def test_policy_identifiers_must_match_the_provisioning_record(self):
        prov = provision(PARTUUID, UUID)
        with self.assertRaises(ValueError):
            self.inspect(archive(prov=prov, init=elf((PARTUUID+UUID).encode())), provision())

    def test_rescue_archive_purpose_differs(self):
        policy = json.loads(policy_document('rescue', provision()))
        self.assertEqual(policy['purpose'], 'persistent-rescue-offline-reviewed')
        with self.assertRaises(ValueError):
            self.inspect(archive(mode='rescue'), mode='root')

    def test_suid_is_rejected(self):
        entries = build_entries(elf(), policy_document('root', provision()), b'OFFLINE\n')
        next(item for item in entries if item['name'] == 'init')['mode'] |= stat.S_ISUID
        with self.assertRaises(ValueError):
            self.inspect(newc(entries))


class PersistentSourceTests(unittest.TestCase):
    # Diagnostic-only code lives inside APOLLO_STAGE_LOG guards and is never
    # compiled into the reviewed image, so the contract is checked without it.
    source = re.sub(r'#ifdef APOLLO_STAGE_LOG.*?#endif\n', '',
                    (ROOT/'initramfs/persistent.c').read_text(), flags=re.S)

    def test_block_devices_are_only_opened_read_only(self):
        self.assertEqual(self.source.count('O_RDWR'), 1)
        self.assertIn('open(ROOT_DEVICE, O_RDONLY | O_CLOEXEC | O_NOFOLLOW)', self.source)
        self.assertIn('open(DISK_DEVICE, O_RDONLY | O_CLOEXEC | O_NOFOLLOW)', self.source)

    def test_no_command_execution_or_repair_tools(self):
        for pattern in (r'\bsystem\s*\(', r'\bpopen\s*\(', r'\bfork\s*\(', r'\bvfork\s*\(',
                        r'\bexeclp?\s*\(', r'\bexecve\s*\(', r'\bposix_spawn\s*\(',
                        r'\bmkfs\b', r'\bfsck\b', r'\bswapon\s*\('):
            self.assertIsNone(re.search(pattern, self.source), pattern)

    def test_only_the_persistent_init_is_executed(self):
        calls = re.findall(r'execv\s*\(\s*([A-Za-z_][A-Za-z0-9_\[\]]*)', self.source)
        self.assertEqual(calls, ['argv[0]'])
        self.assertIn('{"/sbin/init", NULL}', self.source)
        self.assertEqual(self.source.count('execv('), 1)

    def test_block_mounts_only_happen_after_verification(self):
        self.assertIn('mount(ROOT_DEVICE, ROOT_POINT, "ext4", MS_RDONLY | MS_NOSUID | MS_NODEV, NULL)',
                      self.source)
        self.assertIn('mount(ROOT_DEVICE, ROOT_POINT, "ext4", MS_NOSUID | MS_NODEV, NULL)', self.source)
        self.assertEqual(self.source.count('mount(ROOT_DEVICE'), 2)
        self.assertLess(self.source.index('find_root_wait(detail, sizeof detail)'),
                        self.source.index('mount(ROOT_DEVICE'))

    def test_unclean_root_is_mounted_read_write_for_journal_replay(self):
        self.assertIn('static int root_needs_recovery;', self.source)
        self.assertIn('if (root_needs_recovery) {', self.source)
        self.assertIn('root_needs_recovery = 1;', self.source)
        self.assertIn('mounting read-write to replay the journal', self.source)
        self.assertIn('read-write ext4 mount with journal replay failed', self.source)
        self.assertNotIn('matching root needs journal recovery', self.source)

    def test_pseudo_filesystem_mounts_are_the_only_literal_sources(self):
        sources = set(re.findall(r'mount\("([a-z]+)"', self.source))
        self.assertEqual(sources, {'proc', 'sysfs', 'tmpfs'})

    def test_rescue_path_is_bounded_and_never_writes(self):
        self.assertIn('wait_window(APOLLO_RESCUE_SECONDS)', self.source)
        self.assertIn('clock_gettime(CLOCK_MONOTONIC', self.source)
        self.assertIn('reboot(RB_AUTOBOOT)', self.source)
        self.assertEqual(self.source.count('reboot('), 1)
        self.assertIn('MS_REMOUNT | MS_NOSUID | MS_NODEV', self.source)
        self.assertEqual(self.source.count('MS_REMOUNT'), 1)

    def test_pseudo_filesystems_are_left_to_the_target_init(self):
        self.assertNotIn('MS_MOVE, NULL', self.source)
        self.assertNotIn('mount("proc", ROOT_POINT', self.source)
        self.assertIn('chroot(".")', self.source)

    def test_root_scan_is_retried_for_async_storage(self):
        self.assertIn('ROOT_SCAN_ATTEMPTS 60', self.source)
        self.assertIn('usleep(ROOT_SCAN_PAUSE_US)', self.source)
        self.assertIn('find_root_wait(detail, sizeof detail)', self.source)

    def test_sysfs_value_may_end_with_a_newline(self):
        start = self.source.index('static int sysfs_dev')
        block = self.source[start:start + 900]
        self.assertIn("(*end && *end != '\\n')", block)

    def test_unprovisioned_build_refuses_every_block_device(self):
        self.assertIn('if (!*APOLLO_ROOT_PARTUUID || !*APOLLO_ROOT_UUID)', self.source)
        self.assertIn('#define APOLLO_ROOT_PARTUUID ""', self.source)
        self.assertIn('#define APOLLO_DEFAULT_MODE "rescue"', self.source)

    def test_dual_identifier_verification_is_required(self):
        self.assertIn('strcmp(uuid, APOLLO_ROOT_UUID)', self.source)
        self.assertIn('strcmp(partuuid, APOLLO_ROOT_PARTUUID)', self.source)
        self.assertIn('more than one partition matches', self.source)

    def test_pid1_guard_remains(self):
        self.assertIn('getpid() != 1', self.source)


if __name__ == '__main__':
    unittest.main()
