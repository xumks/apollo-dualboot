"""Graphics isolation checks: bounded ELF parsing, closure and exact archive."""
import gzip
import hashlib
import json
from pathlib import Path
import stat
import struct
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'graphics'))
sys.path.insert(0,str(ROOT/'scripts'))
from elf_runtime import inspect,closure
from ramfs import unpack,newc,MAX_ARCHIVE
from profile import validate
from test_ramfs import elf


class RuntimeElfTests(unittest.TestCase):
    def test_architecture_and_stack_checks(self):
        self.assertEqual(inspect(elf())['machine'],'AArch64')
        for offset,fmt,value in ((18,'<H',62),(124,'<I',7),(54,'<H',12)):
            data=bytearray(elf());struct.pack_into(fmt,data,offset,value)
            with self.subTest(offset=offset),self.assertRaises(ValueError): inspect(bytes(data))

    def test_missing_library_and_interpreter_are_rejected(self):
        for record in (dict(needed=['libmissing.so.1'],interpreter=None),
                       dict(needed=[],interpreter='/lib/ld-linux-aarch64.so.1')):
            with self.subTest(record=record),self.assertRaises(ValueError): closure({'opt/graphics/bin/test':record})

    @unittest.skipUnless((ROOT/'artifacts/graphics-candidate/runtime/opt/graphics/bin/vulkan-offscreen').exists(),'Runtime bundle required')
    def test_unreviewed_runtime_search_path_rejected(self):
        data=bytearray((ROOT/'artifacts/graphics-candidate/runtime/opt/graphics/bin/vulkan-offscreen').read_bytes())
        offset=struct.unpack_from('<Q',data,32)[0];count=struct.unpack_from('<H',data,56)[0]
        changed=False
        for index in range(count):
            ptype,_,pos,_,_,size,_,_=struct.unpack_from('<IIQQQQQQ',data,offset+index*56)
            if ptype!=2: continue
            for at in range(pos,pos+size,16):
                tag=struct.unpack_from('<q',data,at)[0]
                if tag==1:
                    struct.pack_into('<q',data,at,15);changed=True;break
        self.assertTrue(changed)
        with self.assertRaises(ValueError): inspect(bytes(data))

    def test_large_graphics_limit_does_not_relax_default_archive_limit(self):
        blob=gzip.compress(newc([dict(name='large',mode=stat.S_IFREG|0o644,data=bytes(MAX_ARCHIVE))]),mtime=0)
        with self.assertRaises(ValueError): unpack(blob)
        self.assertEqual(len(unpack(blob,max_archive=32*1024*1024)),1)
        for limit in (0,128*1024*1024):
            with self.assertRaises(ValueError): unpack(blob,max_archive=limit)


@unittest.skipUnless((ROOT/'artifacts/graphics-candidate/query/initramfs.cpio.gz').exists(),'Local graphics build required')
class GraphicsArchiveTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        folder=ROOT/'artifacts/graphics-candidate/query'
        cls.archive=(folder/'initramfs.cpio.gz').read_bytes()
        cls.files=unpack(cls.archive,max_archive=32*1024*1024)
        cls.manifest=json.loads((folder/'build-manifest.json').read_text())
        cls.config=(ROOT/'artifacts/kernel-review/final.config').read_text()

    def check_bad(self,files):
        with self.assertRaises(ValueError): validate(newc(files),self.config,2,self.manifest['init_sha256'])

    def test_valid_graphics_archive_is_never_deployment_permission(self):
        result=validate(self.archive,self.config,2,self.manifest['init_sha256'])
        self.assertTrue(result['archive_check_ok'])
        self.assertFalse(result['deployment_allowed'])
        self.assertFalse(result['hardware_validated'])

    def test_unknown_executable_rejected(self):
        self.check_bad(self.files+[dict(name='opt/graphics/bin/sh',mode=stat.S_IFREG|0o755,data=elf())])

    def test_block_device_rejected(self):
        self.check_bad(self.files+[dict(name='dev/sda',mode=stat.S_IFBLK|0o600,rdev=(8,0))])

    def test_firmware_substitution_rejected(self):
        files=[dict(f) for f in self.files]
        next(f for f in files if f['name']=='lib/firmware/a650_gmu.bin')['data']=b'unreviewed'
        self.check_bad(files)

    def test_init_privilege_bits_rejected(self):
        files=[dict(f) for f in self.files]
        next(f for f in files if f['name']=='init')['mode']|=stat.S_ISUID
        self.check_bad(files)

    def test_offscreen_policy_cannot_replace_query_gate(self):
        files=[dict(f) for f in self.files]
        p=next(f for f in files if f['name']=='etc/apollo/policy.json')
        value=json.loads(p['data']);value['graphics_stage_limit']=3;p['data']=json.dumps(value).encode()
        self.check_bad(files)
