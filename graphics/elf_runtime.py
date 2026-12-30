"""Bounded ELF64/AArch64 runtime dependency inspection; never executes an ELF."""
import re
import struct


def inspect(data):
    if len(data)<64 or data[:7]!=b'\x7fELF\x02\x01\x01': raise ValueError('Expected ELF64 little-endian')
    kind,machine=struct.unpack_from('<HH',data,16)
    if kind not in (2,3) or machine!=183: raise ValueError('Expected AArch64 executable/shared object')
    phoff=struct.unpack_from('<Q',data,32)[0]
    size,count=struct.unpack_from('<HH',data,54)
    if size!=56 or not count or count>128 or phoff+size*count>len(data): raise ValueError('ELF program-header bounds')
    loads=[];dynamic=None;interpreter=None;stack=False;relro=False
    for i in range(count):
        ptype,flags,offset,vaddr,_,filesz,memsz,_=struct.unpack_from('<IIQQQQQQ',data,phoff+size*i)
        if offset+filesz>len(data) or memsz<filesz: raise ValueError('ELF segment bounds')
        if ptype==1:
            if flags&3==3: raise ValueError('Writable executable load segment')
            loads.append((vaddr,offset,filesz))
        elif ptype==2: dynamic=(offset,filesz)
        elif ptype==3:
            raw=data[offset:offset+filesz]
            if not raw.endswith(b'\0') or b'\0' in raw[:-1]: raise ValueError('Malformed ELF interpreter')
            interpreter=raw[:-1].decode('ascii')
            if interpreter!='/lib/ld-linux-aarch64.so.1': raise ValueError('Unreviewed ELF interpreter')
        elif ptype==0x6474e551:
            stack=True
            if flags&1: raise ValueError('Executable ELF stack')
        elif ptype==0x6474e552: relro=True
    if not loads or not stack: raise ValueError('Load/NX-stack declaration missing')
    tags=[]
    if dynamic:
        offset,length=dynamic
        if length%16: raise ValueError('Dynamic table alignment')
        ended=False
        for at in range(offset,offset+length,16):
            tag,value=struct.unpack_from('<qQ',data,at)
            if tag==0: ended=True;break
            tags.append((tag,value))
        if not ended: raise ValueError('Unterminated dynamic table')
    strings=next((v for t,v in tags if t==5),None)
    string_size=next((v for t,v in tags if t==10),None)
    table=b''
    if strings is not None:
        mapped=next((o+strings-v for v,o,n in loads if v<=strings<v+n and string_size is not None and strings+string_size<=v+n),None)
        if mapped is None: raise ValueError('Dynamic string table outside file-backed load')
        table=data[mapped:mapped+string_size]
    def string(index):
        if index>=len(table): raise ValueError('Dynamic string offset')
        end=table.find(b'\0',index)
        if end<0: raise ValueError('Unterminated dynamic string')
        return table[index:end].decode('ascii')
    needed=[string(v) for t,v in tags if t==1]
    for name in needed:
        if not re.fullmatch(r'(?:lib[\w+.-]+|ld-linux-aarch64)\.so(?:\.[\w.-]+)*',name):
            raise ValueError('Unsafe DT_NEEDED name')
    paths=[string(v) for t,v in tags if t in (15,29)]
    if any(paths): raise ValueError('Build/host RPATH or RUNPATH forbidden: '+repr(paths))
    return dict(machine='AArch64',elf_type=kind,interpreter=interpreter,needed=needed,
                soname=next((string(v) for t,v in tags if t==14),None),nx_stack=True,relro=relro,rpath=paths)


def closure(records):
    """Require every DT_NEEDED and interpreter to exist in the RAM allowlist."""
    names={path.rsplit('/',1)[-1]:path for path in records if '/lib/' in path}
    missing={}
    for path,record in records.items():
        absent=[name for name in record['needed'] if name not in names]
        if record['interpreter'] and record['interpreter'].lstrip('/') not in records:
            absent.append(record['interpreter'])
        if absent: missing[path]=absent
    if missing: raise ValueError('Unresolved runtime ELF dependencies: '+repr(missing))
    return dict(complete=True,elf_files=len(records),dependencies=sum(len(r['needed']) for r in records.values()))
