from pathlib import Path
import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
from capstone.x86 import *

path = Path(r'C:\Program Files (x86)\Macs Fan Control\applesmc.sys')
pe = pefile.PE(str(path))
image_base = pe.OPTIONAL_HEADER.ImageBase
text = next(s for s in pe.sections if s.Name.rstrip(b'\0') == b'.text')
code = text.get_data()
addr = image_base + text.VirtualAddress
md = Cs(CS_ARCH_X86, CS_MODE_64)
md.detail = True

interesting = []
for ins in md.disasm(code, addr):
    # Look for IOCTL-like immediates in comparisons/moves. Windows IOCTLs often
    # have low 2 bits = method and device bits set; common custom codes are >0x1000.
    for op in ins.operands:
        if op.type == X86_OP_IMM:
            v = op.imm & 0xffffffff
            if v in (0x77E80004, 0x222000, 0x222004, 0x222008, 0x80002000) or (0x1000 <= v <= 0xffffffff and (v & 3) in (0,1,2,3)):
                if ins.mnemonic in {'cmp','sub','mov','lea','and','or','test'}:
                    interesting.append((ins.address, ins.mnemonic, ins.op_str, v))

# De-dupe and print likely IOCTL-sized constants around cmp/sub only first.
seen=set()
print('cmp/sub candidates:')
for a,m,o,v in interesting:
    if m not in {'cmp','sub'}: continue
    key=(a,m,o,v)
    if key in seen: continue
    seen.add(key)
    print(f'{a:016X}: {m:5} {o:30} imm=0x{v:08X}')

print('\nnear 0x22/0x8000/0x77 constants all:')
seen=set()
for a,m,o,v in interesting:
    if not (0x220000 <= v <= 0x22ffff or 0x80000000 <= v <= 0x8000ffff or 0x77e80000 <= v <= 0x77e8ffff or 0x9c400000 <= v <= 0x9c40ffff):
        continue
    key=(a,m,o,v)
    if key in seen: continue
    seen.add(key)
    print(f'{a:016X}: {m:5} {o:30} imm=0x{v:08X}')
