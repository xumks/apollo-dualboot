"""Synthetic boot-v2 negative tests; no image or device is executed."""
import hashlib
from pathlib import Path
import struct
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'boot'))
from bootv2 import align,arm64_header,parse
from check_candidate import validate


def fixture(kernel=b'kernel',ramdisk=b'ramdisk',dtb=b'dtb',cmdline='rdinit=/init ro panic=0'):
    page=4096
    header=bytearray(page)
    header[:8]=b'ANDROID!'
    for offset,value in ((8,len(kernel)),(12,0x8000),(16,len(ramdisk)),(20,0x1000000),
                         (32,0x100),(36,page),(40,2),(44,0x220001ab),(1644,1660),(1648,len(dtb))):
        struct.pack_into('<I',header,offset,value)
    struct.pack_into('<Q',header,1652,0x1f00000)
    header[64:64+len(cmdline)]=cmdline.encode()
    identity=hashlib.sha1()
    for payload in (kernel,ramdisk,b'',b'',dtb):
        identity.update(payload);identity.update(struct.pack('<I',len(payload)))
    header[576:608]=identity.digest()+bytes(12)
    result=bytes(header)
    for payload in (kernel,ramdisk,dtb): result+=payload+bytes(align(len(payload),page)-len(payload))
    return result


def inputs():
    data=fixture()
    return dict(original=parse(data),plan=dict(cmdline='rdinit=/init ro panic=0'),kernel=b'kernel',
                ramdisk=b'ramdisk',dtb=b'dtb',backup=data,original_dtbo=b'original partition',ram_report={})


class CandidateTests(unittest.TestCase):
    def test_arm64_raw_header_footprint(self):
        data=bytearray(64);data[56:60]=b'ARM\x64'
        struct.pack_into('<QQQ',data,8,0x80000,4096,0xa)
        self.assertEqual(arm64_header(bytes(data))['image_size'],4096)

    def test_arm64_invalid_header_rejected(self):
        with self.assertRaises(ValueError): arm64_header(bytes(64))

    def test_strict_header_and_payload_boundaries(self):
        result=parse(fixture(),strict=True)
        self.assertEqual(result['sections']['kernel'],(4096,6))
        self.assertEqual(result['sections']['dtb'],(12288,3))
        self.assertEqual(result['file_payload_end'],16384)

    def test_valid_candidate_never_implies_boot_permission(self):
        report=validate(fixture(),inputs())
        self.assertTrue(report['structural_checks_passed'])
        self.assertFalse(report['runtime_ready'])
        self.assertFalse(report['deployment_allowed'])

    def test_payload_corruption_rejected(self):
        data=bytearray(fixture());data[4096]^=1
        with self.assertRaises(ValueError): parse(bytes(data),strict=True)

    def test_header_padding_rejected(self):
        data=bytearray(fixture());data[2000]=1
        with self.assertRaises(ValueError): parse(bytes(data),strict=True)

    def test_component_padding_rejected(self):
        data=bytearray(fixture());data[4103]=1
        with self.assertRaises(ValueError): parse(bytes(data),strict=True)

    def test_appended_payload_rejected(self):
        with self.assertRaises(ValueError): parse(fixture()+b'additional bytes',strict=True)

    def test_oversized_component_rejected(self):
        data=bytearray(fixture());struct.pack_into('<I',data,8,0xffffffff)
        with self.assertRaises(ValueError): parse(bytes(data),strict=True)

    def test_recovery_dtbo_offset_without_payload_rejected(self):
        data=bytearray(fixture());struct.pack_into('<Q',data,1636,4096)
        with self.assertRaises(ValueError): parse(bytes(data),strict=True)

    def test_changed_load_field_rejected_even_with_valid_id(self):
        data=bytearray(fixture());struct.pack_into('<I',data,12,0x10000)
        with self.assertRaises(ValueError): validate(bytes(data),inputs())

    def test_valid_but_wrong_component_rejected(self):
        with self.assertRaises(ValueError): validate(fixture(kernel=b'WRONG!'),inputs())

    def test_changed_cmdline_rejected(self):
        with self.assertRaises(ValueError): validate(fixture(cmdline='rdinit=/other'),inputs())

    def test_changed_os_metadata_rejected(self):
        data=bytearray(fixture());struct.pack_into('<I',data,44,0)
        with self.assertRaises(ValueError): validate(bytes(data),inputs())

    def test_size_envelope_is_enforced(self):
        evidence=inputs();evidence['ramdisk']=b'larger-ramdisk'
        with self.assertRaises(ValueError): validate(fixture(ramdisk=evidence['ramdisk']),evidence)


if __name__=='__main__': unittest.main()
