from pathlib import Path
import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64
path=Path(r'C:\Program Files (x86)\Macs Fan Control\applesmc.sys')
pe=pefile.PE(str(path)); ib=pe.OPTIONAL_HEADER.ImageBase
text=next(s for s in pe.sections if s.Name.rstrip(b'\0')==b'.text')
code=text.get_data(); base=ib+text.VirtualAddress
md=Cs(CS_ARCH_X86, CS_MODE_64); md.detail=True
start=0x140001500; end=0x140001670; off=start-base
for ins in md.disasm(code[off:off+end-start], start):
    print(f'{ins.address:016X}: {ins.mnemonic:7} {ins.op_str}')
