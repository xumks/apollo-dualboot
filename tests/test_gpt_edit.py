"""Offline tests for the P3 GPT drill: synthetic GPT, independent re-parse."""
import json
from pathlib import Path
import struct
import sys
import tempfile
import unittest
import uuid
import zlib

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import gpt_edit

SECTOR = 4096
COUNT = 64
ENTRY = 128
TOTAL = 62201856
LAST_USABLE = 62201850
# Same 34 entries P0 measured on sda; only the last LBA is needed for the drill.
SDA = (
    ('switch', 6, 7), ('ssd', 8, 15), ('dbg', 16, 23), ('bk01', 24, 31),
    ('bk02', 32, 63), ('bk03', 64, 127), ('bk04', 128, 255),
    ('keystore', 256, 383), ('frp', 384, 511), ('bk05', 512, 1023),
    ('misc', 1024, 2047), ('bk06', 2048, 4095), ('logfs', 4096, 6143),
    ('bk07', 6144, 8191), ('oops', 8192, 12287), ('devinfo', 12288, 16383),
    ('oem_misc1', 16384, 16639), ('metadata', 16640, 20735),
    ('bk08', 20736, 24575), ('splash', 24576, 32767), ('bk09', 32768, 40959),
    ('persist', 40960, 57343), ('persistbak', 57344, 73727),
    ('logdump', 73728, 90111), ('rawdump', 90112, 122879),
    ('minidump', 122880, 147455), ('mtdblk', 147456, 155647),
    ('recovery', 155648, 188415), ('cache', 188416, 286719),
    ('exaid', 286720, 385023), ('cust', 385024, 647167),
    ('super', 647168, 2875391), ('bk010', 2875392, 2883583),
    ('userdata', 2883584, 62201850),
)
DATA_TYPE = uuid.UUID('EBD0A0A2-B9E5-4433-87C0-68B6B72699C7')


def entry_bytes(name, first, last, kind=DATA_TYPE):
    return struct.pack('<16s16sQQQ72s', kind.bytes_le,
                       uuid.uuid5(uuid.NAMESPACE_OID, name + str(first)).bytes_le,
                       first, last, 0, name.encode('utf-16-le')[:72].ljust(72, b'\x00'))


def header(lba, alternate, entries_lba, array_crc, total=TOTAL, count=COUNT):
    body = bytearray(struct.pack(
        '<8sIIIIQQQQ16sQIII', b'EFI PART', 0x00010000, 92, 0, 0, lba, alternate,
        6, LAST_USABLE, uuid.UUID('DE925AAE-B85F-2115-0A4C-DE8D0C056987').bytes_le,
        entries_lba, count, ENTRY, array_crc))
    struct.pack_into('<I', body, 16, zlib.crc32(bytes(body)) & 0xFFFFFFFF)
    return bytes(body)


def build(partitions=SDA, total=TOTAL, count=COUNT):
    blob = bytearray(count * ENTRY)
    for index, (name, first, last) in enumerate(partitions):
        blob[index * ENTRY:(index + 1) * ENTRY] = entry_bytes(name, first, last)
    array_crc = zlib.crc32(bytes(blob)) & 0xFFFFFFFF
    head = bytearray(34 * SECTOR)
    head[446 + 4] = 0xEE
    struct.pack_into('<II', head, 446 + 8, 1, total - 1)
    head[SECTOR:SECTOR + 92] = header(1, total - 1, 2, array_crc, total, count)
    head[2 * SECTOR:2 * SECTOR + len(blob)] = blob
    tail = bytearray(34 * SECTOR)
    base = total - 34
    tail[:len(blob)] = blob
    tail[(total - 1 - base) * SECTOR:(total - 1 - base) * SECTOR + 92] = header(
        total - 1, 1, base, array_crc, total, count)
    return bytes(head), bytes(tail)


def read_gpt(head, tail, total=TOTAL):
    """Second, independent reader written straight from the GPT spec."""
    def unpack(block, offset):
        fields = struct.unpack_from('<8sIIIIQQQQ16sQIII', block, offset)
        size = fields[2]
        body = bytearray(block[offset:offset + size])
        body[16:20] = b'\x00\x00\x00\x00'
        return dict(signature=fields[0], my_lba=fields[5], alternate=fields[6],
                    first_usable=fields[7], last_usable=fields[8],
                    entries_lba=fields[10], count=fields[11], entry_size=fields[12],
                    array_crc=fields[13], crc_ok=(zlib.crc32(bytes(body)) & 0xFFFFFFFF)
                    == fields[3])
    main = unpack(head, SECTOR)
    spare = unpack(tail, (total - 1 - (total - 34)) * SECTOR)
    main_array = head[main['entries_lba'] * SECTOR:
                      main['entries_lba'] * SECTOR + main['count'] * main['entry_size']]
    spare_array = tail[(spare['entries_lba'] - (total - 34)) * SECTOR:
                       (spare['entries_lba'] - (total - 34)) * SECTOR
                       + spare['count'] * spare['entry_size']]
    entries = []
    for index in range(main['count']):
        raw = main_array[index * main['entry_size']:(index + 1) * main['entry_size']]
        kind, unique, first, last, attrs, label = struct.unpack('<16s16sQQQ72s', raw)
        if kind == bytes(16):
            continue
        entries.append(dict(name=label.decode('utf-16-le').rstrip('\x00'),
                            first=first, last=last, raw=raw, index=index + 1))
    mbr_ok = (head[446 + 4] == 0xEE
              and struct.unpack_from('<I', head, 446 + 8)[0] == 1)
    return dict(main=main, spare=spare, entries=entries, mbr_ok=mbr_ok,
                main_array=main_array, spare_array=spare_array)


class GptDrillTests(unittest.TestCase):
    def setUp(self):
        head, tail = build()
        self.state = gpt_edit.load(head, tail, TOTAL)

    def test_fixture_is_a_valid_gpt(self):
        report = gpt_edit.integrity(self.state)
        self.assertTrue(report['primary_header_crc_ok'])
        self.assertTrue(report['backup_header_crc_ok'])
        self.assertTrue(report['primary_entries_crc_ok'])
        self.assertTrue(report['backup_entries_crc_ok'])
        self.assertTrue(report['entries_mirror_equal'])
        self.assertTrue(report['protective_mbr_ok'])
        self.assertEqual(report['overlaps'], [])
        self.assertEqual(report['free_extents'], [])
        self.assertEqual(report['free_entry_slots'], 30)

    def test_plan_matches_the_measured_sectors(self):
        plan = gpt_edit.plan(self.state, 113, 16.342)
        self.assertEqual(plan['userdata_new_last_lba'], 32505855)
        self.assertEqual(plan['userdata_bytes'], 121332826112)
        self.assertEqual(plan['linux_first_lba'], 32505856)
        self.assertEqual(plan['linux_last_lba'], LAST_USABLE)
        self.assertEqual(plan['linux_bytes'], 121634795520)
        self.assertEqual(plan['gap_lba'], 0)
        self.assertEqual(plan['linux_first_lba'] % 256, 0)
        self.assertEqual(plan['userdata_bytes'] - 0, 113 * (1 << 30))

    def test_drill_preserves_every_other_entry(self):
        saved = self.state
        plan = gpt_edit.plan(saved, 113, 16.342)
        head, tail = gpt_edit.apply(saved, plan)
        after = read_gpt(head, tail)
        names = [entry['name'] for entry in after['entries']]
        self.assertEqual(len(names), 35)
        self.assertEqual(names[-1], 'linux')
        self.assertEqual(names[:-1], [name for name, _, _ in SDA])
        original = {entry['name']: entry['raw'] for entry in saved['entries']
                    if entry['name'] and entry['name'] != 'userdata'}
        kept = {entry['name']: entry['raw'] for entry in after['entries']
                if entry['name'] not in ('userdata', 'linux')}
        self.assertEqual(original, kept)
        userdata = [entry for entry in after['entries'] if entry['name'] == 'userdata'][0]
        self.assertEqual(userdata['first'], 2883584)
        self.assertEqual(userdata['last'], 32505855)
        linux = after['entries'][-1]
        self.assertEqual((linux['first'], linux['last']), (32505856, LAST_USABLE))

    def test_backup_table_is_rewritten_and_crcs_hold(self):
        plan = gpt_edit.plan(self.state, 113, 16.342)
        head, tail = gpt_edit.apply(self.state, plan)
        after = read_gpt(head, tail)
        self.assertTrue(after['main']['crc_ok'])
        self.assertTrue(after['spare']['crc_ok'])
        self.assertEqual(after['main_array'], after['spare_array'])
        self.assertEqual((after['main']['my_lba'], after['main']['alternate']), (1, TOTAL - 1))
        self.assertEqual((after['spare']['my_lba'], after['spare']['alternate']), (TOTAL - 1, 1))
        self.assertEqual(after['spare']['entries_lba'], TOTAL - 34)
        audit = gpt_edit.audit_after(self.state, head, tail, plan)
        self.assertTrue(audit['pass'])
        self.assertTrue(audit['preserved_entries_identical'])
        self.assertEqual(audit['entry_count_used'], 35)
        self.assertEqual(audit['overlaps'], [])
        self.assertEqual(audit['size_delta_bytes'], 0)

    def test_head_slack_and_mbr_are_untouched(self):
        head, tail = gpt_edit.apply(self.state, gpt_edit.plan(self.state, 113, 16.342))
        self.assertEqual(head[:512], self.state['head'][:512])
        self.assertEqual(head[SECTOR + 92:2 * SECTOR], self.state['head'][SECTOR + 92:2 * SECTOR])
        self.assertEqual(head[4 * SECTOR:], self.state['head'][4 * SECTOR:])
        self.assertEqual(tail[:len(tail) - 34 * SECTOR], b'')
        self.assertEqual(len(head), len(self.state['head']))
        self.assertEqual(len(tail), len(self.state['tail']))

    def test_refuses_insufficient_headroom(self):
        with self.assertRaises(ValueError):
            gpt_edit.plan(self.state, 20, 16.342)

    def test_refuses_non_sector_aligned_gib(self):
        with self.assertRaises(ValueError):
            gpt_edit.plan(self.state, 113.1, 16.342)

    def test_refuses_growth_or_foreign_last_partition(self):
        with self.assertRaises(ValueError):
            gpt_edit.plan(self.state, 300, 16.342)
        moved = SDA[:-1] + (('userdata', 2883584, 62201000),)
        head, tail = build(moved)
        with self.assertRaises(ValueError):
            gpt_edit.plan(gpt_edit.load(head, tail, TOTAL), 113, 16.342)

    def test_refuses_a_full_entry_table(self):
        head, tail = build(SDA, count=34)
        with self.assertRaises(ValueError):
            gpt_edit.plan(gpt_edit.load(head, tail, TOTAL), 113, 16.342)

    def test_refuses_a_name_clash(self):
        clash = SDA[:-1] + (('linux', 2883584, 62201850),)
        head, tail = build(clash)
        with self.assertRaises(ValueError):
            gpt_edit.plan(gpt_edit.load(head, tail, TOTAL), 113, 16.342)

    def test_protective_mbr_accepts_the_firmware_clamp(self):
        head, tail = build()
        clamped = bytearray(head)
        struct.pack_into('<I', clamped, 446 + 12, 0xFFFFFFFF)
        state = gpt_edit.load(bytes(clamped), tail, TOTAL)
        self.assertTrue(state['protective_mbr_ok'])

    def test_corrupt_array_is_reported(self):
        head, tail = build()
        broken = bytearray(head)
        broken[2 * SECTOR + 40] ^= 0xFF
        state = gpt_edit.load(bytes(broken), tail, TOTAL)
        self.assertFalse(state['entries_crc_ok'])
        self.assertFalse(gpt_edit.integrity(state)['primary_entries_crc_ok'])

    def test_mirror_mismatch_is_reported(self):
        head, tail = build()
        broken = bytearray(tail)
        broken[40] ^= 0xFF
        state = gpt_edit.load(head, bytes(broken), TOTAL)
        self.assertFalse(state['entries_mirror_equal'])

    def test_tool_contains_no_device_code(self):
        source = (ROOT/'scripts'/'gpt_edit.py').read_text(encoding='utf-8').lower()
        for token in ('subprocess', 'adb', 'fastboot', 'reboot', 'wipe'):
            self.assertNotIn(token, source)
        for name in ('boot', 'recovery', 'dtbo', 'vbmeta', 'super'):
            self.assertIn(name, gpt_edit.PROTECTED)

    def test_cli_writes_a_report_without_overwriting(self):
        head, tail = build()
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/'head.bin').write_bytes(head)
            (root/'tail.bin').write_bytes(tail)
            sys.argv = ['gpt_edit.py', '--head', str(root/'head.bin'),
                        '--tail', str(root/'tail.bin'), '--total-lba', str(TOTAL),
                        '--used-gib', '16.342', '--out', str(root/'drill')]
            gpt_edit.main()
            report = json.loads((root/'drill'/'edit-report.json').read_text(encoding='utf-8'))
            self.assertFalse(report['device_operations'])
            self.assertTrue(report['after']['pass'])
            self.assertEqual(report['plan']['linux_last_lba'], LAST_USABLE)


if __name__ == '__main__':
    unittest.main()
