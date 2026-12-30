"""Small offline fixtures for binary parser boundaries; no device required."""
import importlib.util
from pathlib import Path
import struct
import tempfile
import unittest

spec = importlib.util.spec_from_file_location('inspect_boot', Path(__file__).resolve().parents[1]/'scripts/inspect_boot.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


def fdt():
    strings = b'compatible\0qcom,board-id\0'
    structure = struct.pack('>I', 1) + b'\0\0\0\0'
    structure += struct.pack('>III', 3, 5, 0) + b'test\0\0\0\0'
    structure += struct.pack('>III', 3, 8, 11) + struct.pack('>II', 0x2a, 0)
    structure += struct.pack('>II', 2, 9)
    offset = 56
    header = struct.pack('>10I', 0xd00dfeed, offset+len(structure)+len(strings),
                         offset, offset+len(structure), 40, 17, 16, 0, len(strings), len(structure))
    return header + bytes(16) + structure + strings


class OfflineParserTests(unittest.TestCase):
    def test_cell_values_do_not_become_strings(self):
        self.assertEqual(module.describe(struct.pack('>II', 0x2a, 0)), ['0x0000002a','0x00000000'])

    def test_fdt_properties_and_concatenation(self):
        trees = module.concatenated_fdt(fdt() + fdt())
        self.assertEqual(len(trees), 2)
        self.assertEqual(trees[1]['offset'], len(fdt()))
        self.assertEqual(trees[0]['root']['compatible'], ['test'])

    def test_truncated_fdt_rejected(self):
        with self.assertRaises(ValueError):
            module.parse_fdt(fdt()[:-1])

    def test_boot_sections_v2_and_invalid_bounds(self):
        blob = bytearray(8192)
        blob[:8] = b'ANDROID!'
        struct.pack_into('<I', blob, 36, 4096)
        struct.pack_into('<I', blob, 40, 2)
        struct.pack_into('<I', blob, 1648, len(fdt()))
        blob[4096:4096+len(fdt())] = fdt()
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'fixture.img'
            path.write_bytes(blob)
            self.assertEqual(len(module.inspect_image(path)['dtbs']), 1)
            struct.pack_into('<I', blob, 1648, 9000)
            path.write_bytes(blob)
            with self.assertRaises(ValueError):
                module.inspect_image(path)

    def test_invalid_dtbo_count_rejected(self):
        blob = struct.pack('>8I', 0xd7b7ab1e, 32, 32, 32, 100, 32, 4096, 0)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder)/'invalid.img'
            path.write_bytes(blob)
            with self.assertRaises(ValueError):
                module.inspect_image(path)


if __name__ == '__main__':
    unittest.main()
