"""Independent little-endian boot-v2 reader for offline format validation."""
import hashlib
import struct


def align(value,page): return (value+page-1)//page*page


def parse(data,strict=False):
    if len(data)<1660 or data[:8]!=b'ANDROID!': raise ValueError('Not a boot-v2 image')
    u32=lambda at:struct.unpack_from('<I',data,at)[0]
    if u32(40)!=2 or u32(1644)!=1660: raise ValueError('Expected v2 header size/version')
    page=u32(36)
    if page not in (2048,4096,8192,16384): raise ValueError('Invalid page size')
    if page>len(data): raise ValueError('Truncated header page')
    sizes=dict(kernel=u32(8),ramdisk=u32(16),second=u32(24),recovery_dtbo=u32(1632),dtb=u32(1648))
    if not sizes['kernel'] or not sizes['ramdisk'] or not sizes['dtb']: raise ValueError('Missing payload')
    sections={}
    offset=page
    for name in ('kernel','ramdisk','second','recovery_dtbo','dtb'):
        length=sizes[name]
        if offset+length>len(data): raise ValueError('Section exceeds image: '+name)
        sections[name]=(offset,length)
        offset+=align(length,page)
    recovery_offset=struct.unpack_from('<Q',data,1636)[0]
    if recovery_offset!=(sections['recovery_dtbo'][0] if sizes['recovery_dtbo'] else 0):
        raise ValueError('Invalid recovery DTBO offset')
    if strict:
        if sizes['second'] or sizes['recovery_dtbo']: raise ValueError('Review candidate must not contain a second loader or recovery DTBO')
        if len(data)!=offset: raise ValueError('Unexpected truncation or trailing payload')
        if any(data[1660:page]): raise ValueError('Nonzero header padding')
        for begin,length in sections.values():
            if any(data[begin+length:begin+align(length,page)]): raise ValueError('Nonzero section padding')
        # Legacy image-id correctness only; not an authenticity or boot permission check.
        checksum=hashlib.sha1()
        for name in ('kernel','ramdisk','second','recovery_dtbo','dtb'):
            begin,length=sections[name]
            checksum.update(data[begin:begin+length])
            checksum.update(struct.pack('<I',length))
        if data[576:608]!=checksum.digest()+bytes(12): raise ValueError('Legacy image-id mismatch')
    command=data[64:576]+data[608:1632]
    prefix,separator,suffix=command.partition(b'\0')
    if strict and (not separator or any(suffix)): raise ValueError('Invalid command line padding')
    cmdline=prefix.decode('ascii')
    return dict(page=page,header_version=2,sections=sections,kernel_addr=u32(12),ramdisk_addr=u32(20),
                second_addr=u32(28),tags_addr=u32(32),dtb_addr=struct.unpack_from('<Q',data,1652)[0],
                board=data[48:64],os_version=u32(44),cmdline=cmdline,image_id=data[576:608].hex(),
                file_payload_end=offset)


def payload(data,header,name):
    begin,length=header['sections'][name]
    return data[begin:begin+length]


def arm64_header(data):
    if len(data)<64 or data[56:60]!=b'ARM\x64': raise ValueError('Expected raw ARM64 Image header')
    text_offset,image_size,flags=struct.unpack_from('<QQQ',data,8)
    if not image_size or image_size<len(data): raise ValueError('Invalid ARM64 memory footprint')
    return dict(text_offset=text_offset,image_size=image_size,flags=flags)
