"""Opus 4 review: list every store whose immediate offset could reach the GIF
bank flags 0x2000002a/0x2000002b from a plausible RAM base (0x20000000,
0x20000010, 0x20000020, 0x20000028, 0x20000029). Bases are not resolved; the
list is read by hand. Nothing here talks to hardware.
  python3 -I -B opus4_flag_stores.py IMAGE"""
import sys
sys.path.insert(0, "/home/user/aorus-lcd/tools")
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from capstone.arm import ARM_OP_MEM
img = open(sys.argv[1], "rb").read()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS); md.detail = True; md.skipdata = True
want = {0x2a: "base 0x20000000", 0x2b: "base 0x20000000", 0x1a: "base 0x20000010", 0x1b: "base 0x20000010",
        0x0a: "base 0x20000020", 0x0b: "base 0x20000020", 0x02: "base 0x20000028 or 29", 0x03: "base 0x20000028"}
W = {"strb": 1, "strh": 2, "str": 4, "strd": 8}
for i in md.disasm(img, 0x1000):
    m = i.mnemonic.split(".")[0]
    if m not in W:
        continue
    mem = [o for o in i.operands if o.type == ARM_OP_MEM]
    if not mem or mem[0].mem.index:
        continue
    d = mem[0].mem.disp
    for t in (0x2a, 0x2b, 0x1a, 0x1b):          # only the unambiguous bases
        if d <= t < d + W[m]:
            print(f"0x{i.address:05x}  {i.mnemonic} {i.op_str}")
            break
