from pathlib import Path
import pefile
from capstone import Cs, CS_ARCH_X86, CS_MODE_64

path = Path(r'C:\Program Files (x86)\Macs Fan Control\applesmc.sys')
pe = pefile.PE(str(path))
image_base = pe.OPTIONAL_HEADER.ImageBase
text = next(s for s in pe.sections if s.Name.rstrip(b'\0') == b'.text')
code = text.get_data()
base = image_base + text.VirtualAddress
md = Cs(CS_ARCH_X86, CS_MODE_64)
md.detail = True

for start,end in [(0x140001380,0x140001560),(0x140001660,0x140001760),(0x140001760,0x140001900)]:
    off = start - base
    print(f'\n--- {start:016X}-{end:016X} ---')
    for ins in md.disasm(code[off:off+(end-start)], start):
        print(f'{ins.address:016X}: {ins.mnemonic:7} {ins.op_str}')
