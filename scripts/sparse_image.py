"""Encode an ext4 image as an Android sparse image, and decode it back.

`fastboot flash` accepts a sparse image and only transmits chunks that carry
data, so a 113 GiB filesystem holding a few GiB of files can be written over USB
instead of the whole partition. The format is the documented Android one
(system/core/libsparse): one 28-byte file header followed by 12-byte chunk
headers of type RAW, FILL, DONTCARE or CRC32.

Holes in the source file become DONTCARE chunks, which the bootloader turns into
skipped writes, so the sparse image stays close to the size of the real content.
"""
import argparse
import json
import os
from pathlib import Path
import struct
import sys
import tempfile

MAGIC = 0xED26FF3A
FILE_HEADER = struct.Struct('<IHHHHIIII')
CHUNK_HEADER = struct.Struct('<HHII')
RAW, FILL, DONTCARE, CRC32 = 0xCAC1, 0xCAC2, 0xCAC3, 0xCAC4
BLOCK = 4096
READ_BLOCKS = 256  # 1 MiB windows keep chunk headers small and memory flat


class SparseError(Exception):
    pass


def _extents(fd, size):
    """Yields (is_data, offset, length); falls back to one data extent when the
    platform or filesystem cannot answer SEEK_DATA/SEEK_HOLE (Windows, network
    shares), which costs the hole detection but stays correct."""
    seek_data = getattr(os, 'SEEK_DATA', None)
    seek_hole = getattr(os, 'SEEK_HOLE', None)
    if seek_data is None or seek_hole is None:
        yield True, 0, size
        return
    try:
        os.lseek(fd, 0, seek_data)
    except OSError:
        yield True, 0, size
        return
    offset = 0
    while offset < size:
        try:
            start = os.lseek(fd, offset, seek_data)
        except OSError:
            yield False, offset, size - offset
            return
        if start > offset:
            yield False, offset, start - offset
        end = min(os.lseek(fd, start, seek_hole), size)
        yield True, start, end - start
        offset = end


def _chunks(source, block=BLOCK):
    """Yields (type, block_count, payload) in file order for one raw image."""
    fd = os.open(source, os.O_RDONLY | getattr(os, 'O_BINARY', 0))
    try:
        size = os.fstat(fd).st_size
        if size % block:
            raise SparseError('Image size is not a multiple of the block size')
        for is_data, offset, length in _extents(fd, size):
            if not is_data:
                yield DONTCARE, length // block, b''
                continue
            os.lseek(fd, offset, os.SEEK_SET)
            remaining = length
            while remaining:
                take = min(remaining, READ_BLOCKS * block)
                window = os.read(fd, take)
                if len(window) != take:
                    raise SparseError('Short read from the source image')
                start = 0
                for index in range(0, take, block):
                    zero = not window[index:index + block].strip(b'\x00')
                    following = index + block
                    if following < take and zero == (not window[following:following + block].strip(b'\x00')):
                        continue
                    yield (FILL if zero else RAW), (following - start) // block, \
                        b'' if zero else window[start:following]
                    start = following
                remaining -= take
    finally:
        os.close(fd)


def encode(source, target, block=BLOCK):
    source, target = Path(source), Path(target)
    size = source.stat().st_size
    if size % block:
        raise SparseError('Image size is not a multiple of the block size')
    total_blocks = size // block
    written = chunks = transmitted = 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('wb') as out:
        header = dict(magic=MAGIC, major=1, minor=0, file_hdr=FILE_HEADER.size,
                      chunk_hdr=CHUNK_HEADER.size, block=block, total=total_blocks,
                      chunks=0, checksum=0)
        out.write(FILE_HEADER.pack(*header.values()))
        for kind, count, payload in _chunks(source, block):
            if not count:
                continue
            total = CHUNK_HEADER.size + max(len(payload), 4 if kind == FILL else 0)
            out.write(CHUNK_HEADER.pack(kind, 0, count, total))
            if kind == RAW:
                out.write(payload)
            elif kind == FILL:
                out.write(struct.pack('<I', 0))
            written += count
            chunks += 1
            transmitted += total
        if written != total_blocks:
            raise SparseError('Chunks cover %s of %s blocks' % (written, total_blocks))
        header['chunks'] = chunks
        out.seek(0)
        out.write(FILE_HEADER.pack(*header.values()))
    return dict(source=str(source), source_bytes=size, block=block, total_blocks=total_blocks,
                chunks=chunks, transmitted_bytes=transmitted, target=str(target),
                target_bytes=target.stat().st_size)


def decode(source, target):
    """Rebuilds the raw image; used by the tests and by manual verification."""
    source, target = Path(source), Path(target)
    data = source.read_bytes()
    if len(data) < FILE_HEADER.size:
        raise SparseError('Truncated sparse header')
    (magic, major, minor, file_hdr, chunk_hdr, block,
     total_blocks, total_chunks, checksum) = FILE_HEADER.unpack_from(data)
    if magic != MAGIC or (major, minor) != (1, 0):
        raise SparseError('Not an Android sparse image')
    if file_hdr != FILE_HEADER.size or chunk_hdr != CHUNK_HEADER.size:
        raise SparseError('Unexpected header sizes')
    if block != BLOCK:
        raise SparseError('Unexpected block size: %s' % block)
    offset = file_hdr
    written = 0
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open('wb') as out:
        for _ in range(total_chunks):
            kind, _, count, total = CHUNK_HEADER.unpack_from(data, offset)
            payload = data[offset + CHUNK_HEADER.size:offset + total]
            if total != len(payload) + CHUNK_HEADER.size:
                raise SparseError('Chunk length does not match its header')
            if kind == RAW:
                if len(payload) != count * block:
                    raise SparseError('Raw chunk size mismatch')
                out.write(payload)
            elif kind == FILL:
                if len(payload) != 4:
                    raise SparseError('Fill chunk size mismatch')
                out.write(payload * (count * block // 4))
            elif kind == DONTCARE:
                if payload:
                    raise SparseError('Dontcare chunk carries data')
                out.write(b'\x00' * (count * block))
            else:
                raise SparseError('Unsupported chunk type: %s' % hex(kind))
            written += count
            offset += total
        if written != total_blocks:
            raise SparseError('Chunk accounting mismatch')
        if offset != len(data):
            raise SparseError('Trailing bytes after the last chunk')
    return dict(target=str(target), blocks=written, chunks=total_chunks, block=block,
                checksum=checksum, bytes=target.stat().st_size)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('encode', 'decode', 'verify'))
    parser.add_argument('source', type=Path)
    parser.add_argument('target', type=Path, nargs='?')
    parser.add_argument('--block', type=int, default=BLOCK)
    args = parser.parse_args()
    if args.action == 'encode':
        report = encode(args.source, args.target, args.block)
    elif args.action == 'decode':
        report = decode(args.source, args.target)
    else:
        with tempfile.TemporaryDirectory() as folder:
            rebuilt = Path(folder)/'raw.img'
            decode(args.source, rebuilt)
            if rebuilt.read_bytes() != args.source.read_bytes():
                raise SparseError('Decoded image differs from the source')
        report = dict(verified=True, source=str(args.source))
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    try:
        main()
    except SparseError as error:
        print('sparse_image: %s' % error, file=sys.stderr)
        raise SystemExit(2)
