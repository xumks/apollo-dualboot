"""Regression checks for P5 boot diagnostics and device evidence handling."""
import importlib.util
from pathlib import Path
import unittest
from unittest.mock import patch
import uuid
ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("p5_reader",ROOT/'scripts/read_p5_probes.py')
reader=importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)

class ProbeTests(unittest.TestCase):
    def test_invalid_label(self):
        with patch.object(reader.sys,'argv',['read','../backup']),patch.object(reader,'shell') as f:
            with self.assertRaises(ValueError):reader.main()
            f.assert_not_called()

    def test_wrong_device_or_uuid(self):
        for seq in [[b'other'],[b'apollo',b'0'],[b'apollo',b'1',b'/dev/block/sda1'],
                    [b'apollo',b'1',b'/dev/block/sda35',bytes(4096)]]:
            with patch.object(reader.sys,'argv',['read','mock']),patch.object(reader,'shell',side_effect=seq):
                with self.assertRaises(ValueError):reader.main()

    def test_short_read(self):
        with patch.object(reader,'shell',return_value=b'permission denied'):
            with self.assertRaises(ValueError):reader.read(2251,4)

    def test_wrong_digest(self):
        sb=bytearray(4096)
        sb[1128:1144]=uuid.UUID('394bf49f-d4a8-4577-bfef-06407f836dbb').bytes
        seq=[b'apollo',b'1',b'/dev/block/sda35',bytes(sb),b'bad  /dev/block/by-name/boot']
        with patch.object(reader.sys,'argv',['read','mock']),patch.object(reader,'shell',side_effect=seq):
            with self.assertRaisesRegex(ValueError,'mismatch'):reader.main()
