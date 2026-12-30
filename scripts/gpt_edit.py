"""Offline GPT edit for the P3 drill. PC files only; no device tooling code.

The tool rebuilds a primary and a backup GPT from the two read-only dumps that
P0 collected (34 head sectors, 34 tail sectors), shrinks `userdata`, appends the
`linux` entry and rewrites both entry arrays and both header CRCs. It refuses
any request that would overlap a preserved partition, cross the last usable
LBA, exceed the 64 entry slots or leave too little free space on `userdata`.
"""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import uuid
import zlib

SECTOR = 4096
HEADER_SIZE = 92
ENTRY_SIZE = 128
HEADER_FORMAT = '<8sIIIIQQQQ16sQIII'
ENTRY_FORMAT = '<16s16sQQQ72s'
LINUX_FS = '0FC63DAF-8483-4772-8E79-3D69D8477DE4'
ALIGN_LBA = 256  # 1 MiB at a 4096-byte LBA
MIN_HEADROOM_GIB = 20
PROTECTED = ('boot', 'recovery', 'dtbo', 'vbmeta', 'vbmeta_system',
             'vbmeta_vendor', 'vbmeta_product', 'vbmeta_odm', 'super')


def crc32(data):
    return zlib.crc32(data) & 0xFFFFFFFF


def guid(raw):
    return str(uuid.UUID(bytes_le=bytes(raw))).upper()


def derived_guid(*parts):
    """Deterministic replacement for a random GUID so drills are reproducible."""
    raw = bytearray(hashlib.sha256('\x00'.join(parts).encode()).digest()[:16])
    raw[6] = (raw[6] & 0x0F) | 0x50
    raw[8] = (raw[8] & 0x3F) | 0x80
    return bytes(raw)


def parse_header(block, expected_lba):
    if len(block) < HEADER_SIZE:
        raise ValueError('Short GPT header block')
    (signature, revision, size, stored_crc, reserved, my_lba, alternate_lba,
     first_usable, last_usable, disk_guid, entries_lba, count, entry_size,
     entries_crc) = struct.unpack_from(HEADER_FORMAT, block, 0)
    if signature != b'EFI PART':
        raise ValueError('Missing GPT signature at LBA %d' % expected_lba)
    if size != HEADER_SIZE or reserved != 0:
        raise ValueError('Unexpected GPT header size or reserved field')
    scratch = bytearray(block[:HEADER_SIZE])
    scratch[16:20] = b'\x00' * 4
    return dict(lba=expected_lba, revision=revision, my_lba=my_lba,
                alternate_lba=alternate_lba, first_usable_lba=first_usable,
                last_usable_lba=last_usable, disk_guid=guid(disk_guid),
                disk_guid_raw=bytes(disk_guid), entries_lba=entries_lba,
                entries_count=count, entry_size=entry_size,
                entries_crc=entries_crc, header_crc_ok=crc32(scratch) == stored_crc)


def parse_entries(blob, count, entry_size):
    entries = []
    for index in range(count):
        raw = blob[index * entry_size:(index + 1) * entry_size]
        if len(raw) != entry_size:
            raise ValueError('Truncated GPT entry array')
        type_guid, unique_guid, first_lba, last_lba, attributes, name = \
            struct.unpack(ENTRY_FORMAT, raw)
        entries.append(dict(index=index + 1, type_guid=guid(type_guid),
                            unique_guid=guid(unique_guid), type_raw=bytes(type_guid),
                            unique_raw=bytes(unique_guid), first_lba=first_lba,
                            last_lba=last_lba, attributes=attributes,
                            name=name.decode('utf-16-le').rstrip('\x00'),
                            raw=bytes(raw)))
    return entries


def load(head, tail, total_lba):
    head = bytes(head)
    tail = bytes(tail)
    if len(head) % SECTOR or len(tail) % SECTOR:
        raise ValueError('GPT dumps must be whole sectors')
    header = parse_header(head[SECTOR:SECTOR + HEADER_SIZE], 1)
    if header['my_lba'] != 1 or header['alternate_lba'] != total_lba - 1:
        raise ValueError('Header LBA fields do not match the disk size')
    span = header['entries_count'] * header['entry_size']
    if header['entries_lba'] * SECTOR + span > len(head):
        raise ValueError('Primary entry array is not inside the head dump')
    entries = parse_entries(head[header['entries_lba'] * SECTOR:
                                 header['entries_lba'] * SECTOR + span],
                            header['entries_count'], header['entry_size'])
    tail_base = total_lba - len(tail) // SECTOR
    backup_header_offset = (total_lba - 1 - tail_base) * SECTOR
    backup = parse_header(tail[backup_header_offset:backup_header_offset + HEADER_SIZE],
                          total_lba - 1)
    if backup['my_lba'] != total_lba - 1 or backup['alternate_lba'] != 1:
        raise ValueError('Backup header LBA fields are wrong')
    backup_entries_offset = (backup['entries_lba'] - tail_base) * SECTOR
    if backup_entries_offset < 0 or backup_entries_offset + span > len(tail):
        raise ValueError('Backup entry array is not inside the tail dump')
    backup_entries = tail[backup_entries_offset:backup_entries_offset + span]
    primary_entries = head[header['entries_lba'] * SECTOR:
                           header['entries_lba'] * SECTOR + span]
    mbr = head[:512]
    mbr_size = struct.unpack_from('<I', mbr, 446 + 12)[0]
    # The device firmware declares the 0xFFFFFFFF clamp even below 2 TiB.
    mbr_ok = (mbr[446 + 4] == 0xEE and struct.unpack_from('<I', mbr, 446 + 8)[0] == 1
              and mbr_size in (min(total_lba - 1, 0xFFFFFFFF), 0xFFFFFFFF))
    return dict(total_lba=total_lba, sector=SECTOR, head=head, tail=tail,
                head_base_lba=0, tail_base_lba=tail_base, header=header,
                backup_header=backup, entries=entries,
                primary_entries=primary_entries, backup_entries=backup_entries,
                entries_crc_ok=crc32(primary_entries) == header['entries_crc'],
                backup_entries_crc_ok=crc32(backup_entries) == backup['entries_crc'],
                entries_mirror_equal=primary_entries == backup_entries,
                protective_mbr_ok=mbr_ok,
                free_entry_slots=header['entries_count']
                - sum(1 for entry in entries if entry['type_raw'] != bytes(16)))


def used_entries(state):
    return [entry for entry in state['entries'] if entry['type_raw'] != bytes(16)]


def overlaps(state):
    typed = sorted(used_entries(state), key=lambda entry: entry['first_lba'])
    result = []
    for left, right in zip(typed, typed[1:]):
        if right['first_lba'] <= left['last_lba']:
            result.append([left['name'], right['name']])
    return result


def gaps(state):
    """Unallocated ranges inside the usable area, ignoring zero-type placeholders."""
    limits = [(state['header']['first_usable_lba'], state['header']['last_usable_lba'])]
    typed = sorted(used_entries(state), key=lambda entry: entry['first_lba'])
    free = []
    cursor = limits[0][0]
    for entry in typed:
        if entry['first_lba'] > cursor:
            free.append([cursor, entry['first_lba'] - 1])
        cursor = max(cursor, entry['last_lba'] + 1)
    if cursor <= limits[0][1]:
        free.append([cursor, limits[0][1]])
    return free


def integrity(state):
    return dict(primary_header_crc_ok=state['header']['header_crc_ok'],
                backup_header_crc_ok=state['backup_header']['header_crc_ok'],
                primary_entries_crc_ok=state['entries_crc_ok'],
                backup_entries_crc_ok=state['backup_entries_crc_ok'],
                entries_mirror_equal=state['entries_mirror_equal'],
                protective_mbr_ok=state['protective_mbr_ok'],
                overlaps=overlaps(state),
                free_extents=gaps(state),
                disk_guid_stable=state['header']['disk_guid'] == state['backup_header']['disk_guid'],
                free_entry_slots=state['free_entry_slots'])


def plan(state, userdata_gib, used_gib, min_headroom_gib=MIN_HEADROOM_GIB, name='linux'):
    first_usable = state['header']['first_usable_lba']
    last_usable = state['header']['last_usable_lba']
    candidates = [entry for entry in used_entries(state) if entry['name'] == 'userdata']
    if len(candidates) != 1:
        raise ValueError('Expected exactly one userdata entry')
    userdata = candidates[0]
    if userdata['last_lba'] != last_usable:
        raise ValueError('userdata does not end at the last usable LBA; layout changed')
    if float(userdata_gib) != int(userdata_gib):
        raise ValueError('Target must be a whole number of GiB')
    sectors = int(userdata_gib) * (1 << 30) // SECTOR
    if sectors * SECTOR != int(userdata_gib) * (1 << 30):
        raise ValueError('Target size is not an exact number of 4096-byte sectors')
    new_last = userdata['first_lba'] + sectors - 1
    if new_last >= userdata['last_lba']:
        raise ValueError('Target does not shrink userdata')
    if new_last > last_usable:
        raise ValueError('Target crosses the last usable LBA')
    new_gib = ceil_gib(new_last - userdata['first_lba'] + 1)
    if new_gib - used_gib < min_headroom_gib:
        raise ValueError('Target leaves %.3f GiB headroom, below the %.1f GiB minimum'
                         % (new_gib - used_gib, min_headroom_gib))
    for entry in used_entries(state):
        if entry is userdata:
            continue
        if entry['last_lba'] > new_last or entry['first_lba'] > new_last:
            raise ValueError('New userdata end would collide with %s' % entry['name'])
    if name in {entry['name'] for entry in used_entries(state)}:
        raise ValueError('Target name already exists')
    if state['free_entry_slots'] < 1:
        raise ValueError('No free GPT entry slots')
    linux_first = align_up(new_last + 1, ALIGN_LBA)
    linux_last = last_usable
    if linux_first >= linux_last:
        raise ValueError('No room left for the new partition')
    if linux_first < first_usable:
        raise ValueError('New partition starts before the first usable LBA')
    return dict(name=name, type_guid=LINUX_FS,
                userdata_first_lba=userdata['first_lba'],
                userdata_old_last_lba=userdata['last_lba'],
                userdata_new_last_lba=new_last,
                userdata_sectors=sectors,
                userdata_bytes=sectors * SECTOR,
                userdata_gib=target_gib(sectors),
                linux_first_lba=linux_first, linux_last_lba=linux_last,
                linux_sectors=linux_last - linux_first + 1,
                linux_bytes=(linux_last - linux_first + 1) * SECTOR,
                linux_gib=target_gib(linux_last - linux_first + 1),
                alignment_lba=ALIGN_LBA, gap_lba=linux_first - new_last - 1,
                headroom_gib=round(new_gib - used_gib, 3),
                first_usable_lba=first_usable, last_usable_lba=last_usable,
                total_lba=state['total_lba'],
                disk_guid=state['header']['disk_guid'])


def target_gib(sectors):
    return round(sectors * SECTOR / float(1 << 30), 6)


def ceil_gib(sectors):
    return sectors * SECTOR / float(1 << 30)


def align_up(value, alignment):
    return -(-value // alignment) * alignment


def render_entries(entries, count, entry_size):
    blob = bytearray(count * entry_size)
    for entry in entries:
        if entry['type_raw'] == bytes(16):
            continue
        offset = (entry['index'] - 1) * entry_size
        blob[offset:offset + entry_size] = entry['raw']
    return bytes(blob)


def apply(state, plan_):
    """Return (new_head, new_tail). Only userdata.last_lba, one new entry and
    both CRCs change; everything else is copied byte for byte."""
    count = state['header']['entries_count']
    entry_size = state['header']['entry_size']
    entries = [dict(entry) for entry in state['entries']]
    unique = None
    for entry in entries:
        if entry['name'] == 'userdata' and entry['type_raw'] != bytes(16):
            if unique is not None:
                raise ValueError('Ambiguous userdata entry')
            unique = entry
    if unique is None:
        raise ValueError('userdata entry not found')
    raw = bytearray(unique['raw'])
    struct.pack_into('<Q', raw, 40, plan_['userdata_new_last_lba'])
    unique['raw'] = bytes(raw)
    unique['last_lba'] = plan_['userdata_new_last_lba']
    slot = None
    for entry in entries:
        if entry['type_raw'] == bytes(16):
            slot = entry
            break
    if slot is None:
        raise ValueError('No free GPT entry slot')
    name = plan_['name'].encode('utf-16-le')[:72].ljust(72, b'\x00')
    slot.update(type_raw=bytes(uuid.UUID(plan_['type_guid']).bytes_le),
                unique_raw=derived_guid(state['header']['disk_guid'], plan_['name'],
                                        str(plan_['linux_first_lba'])),
                type_guid=plan_['type_guid'], first_lba=plan_['linux_first_lba'],
                last_lba=plan_['linux_last_lba'], attributes=0, name=plan_['name'])
    slot['unique_guid'] = guid(slot['unique_raw'])
    slot['raw'] = struct.pack(ENTRY_FORMAT, slot['type_raw'], slot['unique_raw'],
                              slot['first_lba'], slot['last_lba'], slot['attributes'], name)
    blob = render_entries(entries, count, entry_size)
    new_head = bytearray(state['head'])
    new_tail = bytearray(state['tail'])
    head_entries_offset = state['header']['entries_lba'] * SECTOR
    new_head[head_entries_offset:head_entries_offset + len(blob)] = blob
    tail_entries_offset = (state['backup_header']['entries_lba']
                           - state['tail_base_lba']) * SECTOR
    new_tail[tail_entries_offset:tail_entries_offset + len(blob)] = blob
    array_crc = crc32(blob)
    for buffer, header_lba, header_offset in (
            (new_head, 1, SECTOR),
            (new_tail, state['total_lba'] - 1,
             (state['total_lba'] - 1 - state['tail_base_lba']) * SECTOR)):
        struct.pack_into('<I', buffer, header_offset + 88, array_crc)
        buffer[header_offset + 16:header_offset + 20] = b'\x00' * 4
        struct.pack_into('<I', buffer, header_offset + 16,
                         crc32(bytes(buffer[header_offset:header_offset + HEADER_SIZE])))
    return bytes(new_head), bytes(new_tail)


def audit_after(state, new_head, new_tail, plan_):
    after = load(new_head, new_tail, state['total_lba'])
    report = integrity(after)
    report['entry_count_used'] = len(used_entries(after))
    report['linux_entry'] = next((dict(name=entry['name'], type_guid=entry['type_guid'],
                                       first_lba=entry['first_lba'], last_lba=entry['last_lba'],
                                       unique_guid=entry['unique_guid'])
                                  for entry in used_entries(after) if entry['name'] == plan_['name']),
                                 None)
    report['userdata_last_lba'] = next((entry['last_lba'] for entry in used_entries(after)
                                        if entry['name'] == 'userdata'), None)
    preserved = [entry for entry in used_entries(after)
                 if entry['name'] not in ('userdata', plan_['name'])]
    before = {entry['name']: entry['raw'] for entry in used_entries(state)
              if entry['name'] != 'userdata'}
    after_map = {entry['name']: entry['raw'] for entry in preserved}
    report['preserved_entries_identical'] = before == after_map
    report['size_delta_bytes'] = (plan_['linux_bytes']
                                  - (plan_['userdata_old_last_lba']
                                     - plan_['userdata_new_last_lba']) * SECTOR)
    report['pass'] = bool(all(value is True for key, value in report.items()
                              if key.endswith('_ok')) and not report['overlaps']
                          and report['entries_mirror_equal']
                          and report['preserved_entries_identical']
                          and report['linux_entry'] is not None
                          and report['userdata_last_lba'] == plan_['userdata_new_last_lba'])
    return report


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--head', required=True, type=Path)
    parser.add_argument('--tail', required=True, type=Path)
    parser.add_argument('--total-lba', required=True, type=int)
    parser.add_argument('--userdata-gib', type=int, default=113)
    parser.add_argument('--used-gib', required=True, type=float,
                        help='measured /data usage; stale values are refused by policy')
    parser.add_argument('--min-headroom-gib', type=float, default=MIN_HEADROOM_GIB)
    parser.add_argument('--out', required=True, type=Path)
    args = parser.parse_args()
    state = load(args.head.read_bytes(), args.tail.read_bytes(), args.total_lba)
    before = integrity(state)
    if not all(before[key] for key in ('primary_header_crc_ok', 'backup_header_crc_ok',
                                       'primary_entries_crc_ok', 'backup_entries_crc_ok',
                                       'entries_mirror_equal', 'protective_mbr_ok')):
        raise SystemExit('Input GPT fails integrity checks: %s' % before)
    plan_ = plan(state, args.userdata_gib, args.used_gib, args.min_headroom_gib)
    new_head, new_tail = apply(state, plan_)
    after = audit_after(state, new_head, new_tail, plan_)
    if not after['pass']:
        raise SystemExit('Edited GPT fails verification: %s' % after)
    args.out.mkdir(parents=True, exist_ok=True)
    head_path = args.out / 'sda-head.p3.bin'
    tail_path = args.out / 'sda-tail.p3.bin'
    if head_path.exists() or tail_path.exists():
        raise SystemExit('Refusing to overwrite an existing drill output')
    head_path.write_bytes(new_head)
    tail_path.write_bytes(new_tail)
    report = dict(schema=1, role='p3-offline-gpt-drill', device_operations=False,
                  input=dict(head=args.head.name, head_sha256=sha256(state['head']),
                             tail=args.tail.name, tail_sha256=sha256(state['tail']),
                             total_lba=state['total_lba'], lba_bytes=SECTOR),
                  output=dict(head=head_path.name, head_sha256=sha256(new_head),
                              tail=tail_path.name, tail_sha256=sha256(new_tail)),
                  plan=plan_, before=before, after=after)
    (args.out / 'edit-report.json').write_text(json.dumps(report, indent=2),
                                               encoding='utf-8')
    print('userdata last LBA %d -> %d' % (plan_['userdata_old_last_lba'],
                                         plan_['userdata_new_last_lba']))
    print('linux %d-%d (%.3f GiB)' % (plan_['linux_first_lba'],
                                      plan_['linux_last_lba'], plan_['linux_gib']))
    print('report: %s' % (args.out / 'edit-report.json'))


if __name__ == '__main__':
    main()
