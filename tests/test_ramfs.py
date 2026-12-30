"""Offline negative tests: malformed archives, ELF dependencies and profile gates."""
import gzip
import json
from pathlib import Path
import re
import stat
import struct
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from ramfs import CHARACTERS, DIRECTORIES, REQUIRED, STORAGE, inspect_archive, kernel_report, newc, unpack


def elf():
    header = bytearray(176)
    header[:16] = b'\x7fELF\x02\x01\x01' + bytes(9)
    struct.pack_into('<HHIQQQIHHHHHH', header, 16, 2, 183, 1, 0x400000, 64, 0, 0, 64, 56, 2, 0, 0, 0)
    struct.pack_into('<IIQQQQQQ', header, 64, 1, 5, 0, 0x400000, 0x400000, 176, 176, 4096)
    struct.pack_into('<IIQQQQQQ', header, 120, 0x6474e551, 6, 0, 0, 0, 0, 0, 16)
    return bytes(header)


def entries():
    result = [dict(name=name, mode=stat.S_IFDIR | 0o755) for name in DIRECTORIES]
    result += [dict(name=name, mode=stat.S_IFCHR | 0o600, rdev=dev) for name, dev in CHARACTERS.items()]
    result += [dict(name='init', mode=stat.S_IFREG | 0o755, data=elf()),
               dict(name='etc/apollo/policy.json', mode=stat.S_IFREG | 0o644, data=(ROOT/'initramfs/policy.json').read_bytes()),
               dict(name='etc/apollo/BUILD-STATUS', mode=stat.S_IFREG | 0o644, data=b'OFFLINE REVIEW ONLY\n')]
    return result


def ideal_config():
    return '\n'.join([key+'=y' for key in REQUIRED] +
                     [f'# {key} is not set' for key in STORAGE] +
                     ['CONFIG_USB_DWC3_QCOM=y', 'CONFIG_USB_DWC3_DUAL_ROLE=y'])


class RamfsTests(unittest.TestCase):
    def check(self, files):
        return inspect_archive(newc(files), ideal_config())

    def test_archive_pass_is_never_runtime_approval(self):
        result = self.check(entries())
        self.assertTrue(result['archive_check_ok'])
        self.assertTrue(result['kernel']['profile_eligible'])
        self.assertFalse(result['runtime_ready'])

    def test_packing_is_deterministic(self):
        self.assertEqual(gzip.compress(newc(entries()),mtime=0), gzip.compress(newc(entries()),mtime=0))

    def test_path_traversal_rejected(self):
        with self.assertRaises(ValueError):
            unpack(newc([dict(name='../init',mode=stat.S_IFREG | 0o755)]))

    def test_children_cannot_precede_archive_parent_directories(self):
        directory=dict(name='opt',mode=stat.S_IFDIR|0o755)
        child=dict(name='opt/probe',mode=stat.S_IFREG|0o755,data=elf())
        with self.assertRaises(ValueError): unpack(newc([child,directory]))
        self.assertEqual(len(unpack(newc([directory,child]))),2)

    def test_duplicate_paths_rejected(self):
        files = entries()
        files.append(files[0])
        with self.assertRaises(ValueError): self.check(files)

    def test_block_node_rejected(self):
        files = entries()
        next(x for x in files if x['name']=='dev/null')['mode'] = stat.S_IFBLK | 0o600
        with self.assertRaises(ValueError): self.check(files)

    def test_symlink_rejected(self):
        files = entries()
        node = next(x for x in files if x['name']=='init')
        node.update(mode=stat.S_IFLNK | 0o755,data=b'/system/bin/sh')
        with self.assertRaises(ValueError): self.check(files)

    def test_runtime_enable_file_rejected(self):
        files = entries() + [dict(name='etc/apollo/enable-ncm',mode=stat.S_IFREG | 0o644)]
        with self.assertRaises(ValueError): self.check(files)

    def test_suid_rejected(self):
        files = entries()
        next(x for x in files if x['name']=='init')['mode'] |= stat.S_ISUID
        with self.assertRaises(ValueError): self.check(files)

    def mutate_elf(self, offset, fmt, value):
        files = entries()
        node = next(x for x in files if x['name']=='init')
        data = bytearray(node['data'])
        struct.pack_into(fmt, data, offset, value)
        node['data'] = bytes(data)
        with self.assertRaises(ValueError): self.check(files)

    def test_wrong_elf_machine_rejected(self): self.mutate_elf(18,'<H',62)
    def test_interpreter_rejected(self): self.mutate_elf(120,'<I',3)
    def test_dynamic_section_rejected(self): self.mutate_elf(120,'<I',2)
    def test_writable_executable_segment_rejected(self): self.mutate_elf(68,'<I',7)
    def test_executable_stack_rejected(self): self.mutate_elf(124,'<I',7)

    def test_truncation_and_concatenated_gzip_rejected(self):
        data = gzip.compress(newc(entries()),mtime=0)
        for bad in (data[:-5],data+data,newc(entries())[:-20]):
            with self.subTest(size=len(bad)), self.assertRaises(ValueError): unpack(bad)

    def test_modular_ncm_is_not_eligible_without_modules(self):
        result = kernel_report(ideal_config().replace('CONFIG_USB_F_NCM=y','CONFIG_USB_F_NCM=m'))
        self.assertFalse(result['profile_eligible'])

    def test_modular_storage_also_blocks(self):
        result = kernel_report(ideal_config().replace('# CONFIG_SCSI_UFSHCD is not set','CONFIG_SCSI_UFSHCD=m'))
        self.assertEqual(result['disallowed_storage']['CONFIG_SCSI_UFSHCD'],'m')
        self.assertFalse(result['profile_eligible'])

    def test_conflicting_kernel_config_rejected(self):
        with self.assertRaises(ValueError): kernel_report(ideal_config()+'\nCONFIG_SCSI_UFSHCD=y')

    def test_extra_policy_capability_rejected(self):
        files = entries()
        node = next(x for x in files if x['name']=='etc/apollo/policy.json')
        policy = json.loads(node['data'])
        policy['mass_storage'] = True
        node['data'] = json.dumps(policy).encode()
        with self.assertRaises(ValueError): self.check(files)

    def test_source_mounts_are_pseudo_filesystems_only(self):
        source = (ROOT/'initramfs/init.c').read_text()
        calls = re.findall(r'\bmount\("([^"]+)",\s*"([^"]+)",\s*"([^"]+)"',source)
        self.assertEqual(set(calls), {('proc','/proc','proc'),('sysfs','/sys','sysfs'),
                                     ('tmpfs','/dev','tmpfs'),('configfs','/config','configfs')})
        self.assertEqual(len(calls),4)
        self.assertIsNone(re.search(r'\b(system|popen|execve|execl|execvp|fork|vfork|reboot|swapon|pivot_root)\s*\(',source))
        self.assertIn('getpid() != 1',source)

    def test_ncm_ifname_is_resolved_after_udc_bind(self):
        source = (ROOT/'initramfs/init.c').read_text()
        self.assertLess(source.index('write_attribute(GADGET "/UDC", udc)'),
                        source.index('read_line(GADGET "/functions/ncm.usb0/ifname"'))
        self.assertLess(source.index('"/functions/ncm.usb0/ifname", "apncm%d"'),
                        source.index('symlink(GADGET'))


if __name__ == '__main__': unittest.main()
