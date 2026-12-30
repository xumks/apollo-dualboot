"""Offline tests for the Android sparse image encoder used for fastboot uploads."""
from pathlib import Path
import struct
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
import sparse_image


class SparseImageTests(unittest.TestCase):
    def roundtrip(self, raw):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/'raw.img'
            source.write_bytes(raw)
            sparse = Path(folder)/'image.simg'
            report = sparse_image.encode(source, sparse)
            rebuilt = Path(folder)/'rebuilt.img'
            decoded = sparse_image.decode(sparse, rebuilt)
            self.assertEqual(rebuilt.read_bytes(), raw)
            self.assertEqual(report['total_blocks'], len(raw) // sparse_image.BLOCK)
            self.assertEqual(decoded['blocks'], report['total_blocks'])
            self.assertEqual(decoded['chunks'], report['chunks'])
            return report, sparse.read_bytes()

    def test_zeros_and_data_survive_a_round_trip(self):
        block = sparse_image.BLOCK
        raw = b'\x00' * (block * 8) + b'\xaa' * (block * 3) + b'\x00' * (block * 5)
        report, _ = self.roundtrip(raw)
        self.assertEqual(report['total_blocks'], 16)
        self.assertLess(report['target_bytes'], report['source_bytes'])

    def test_holes_and_interior_zeros_are_rebuilt_exactly(self):
        block = sparse_image.BLOCK
        raw = bytearray(block * 64)
        raw[block * 4:block * 6] = b'\xff' * (block * 2)
        raw[block * 40 + 7] = 1
        report, encoded = self.roundtrip(bytes(raw))
        self.assertEqual(report['total_blocks'], 64)
        kinds = set()
        offset = sparse_image.FILE_HEADER.size
        while offset < len(encoded):
            kind, _, count, total = sparse_image.CHUNK_HEADER.unpack_from(encoded, offset)
            kinds.add(kind)
            self.assertGreaterEqual(count, 1)
            offset += total
        self.assertIn(sparse_image.RAW, kinds)
        self.assertEqual(offset, len(encoded))

    def test_header_matches_the_documented_layout(self):
        raw = b'\x11' * sparse_image.BLOCK
        report, encoded = self.roundtrip(raw)
        magic, major, minor, file_hdr, chunk_hdr, block, total, chunks, checksum = \
            struct.unpack_from('<IHHHHIIII', encoded)
        self.assertEqual(magic, 0xED26FF3A)
        self.assertEqual((major, minor), (1, 0))
        self.assertEqual((file_hdr, chunk_hdr), (28, 12))
        self.assertEqual((block, total, chunks, checksum), (4096, 1, 1, 0))
        self.assertEqual(report['chunks'], 1)

    def test_misaligned_image_is_refused(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/'raw.img'
            source.write_bytes(b'\x00' * 1000)
            with self.assertRaises(sparse_image.SparseError):
                sparse_image.encode(source, Path(folder)/'image.simg')

    def test_not_sparse_is_refused_by_the_decoder(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder)/'image.simg'
            source.write_bytes(b'\x00' * 64)
            with self.assertRaises(sparse_image.SparseError):
                sparse_image.decode(source, Path(folder)/'raw.img')


if __name__ == '__main__':
    unittest.main()
