"""Disassemble a range of an LCD image (linked at 0x1000). Usage: fable_dis.py IMAGE START END"""
import sys
sys.path.insert(0, "/home/user/aorus-lcd/tools")
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
import struct

BASE = 0x1000

def dis(img, start, end):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.skipdata = True
    for i in md.disasm(img[start - BASE:end - BASE], start):
        extra = ""
        if "[pc" in i.op_str and i.mnemonic.startswith("ldr"):
            try:
                off = int(i.op_str.split("#")[1].rstrip("]"), 0)
                a = ((i.address + 4) & ~3) + off
                extra = f"   ; =0x{struct.unpack_from('<I', img, a - BASE)[0]:08x} @0x{a:x}"
            except Exception:
                pass
        print(f"  0x{i.address:05x}  {i.bytes.hex():10s} {i.mnemonic} {i.op_str}{extra}")

if __name__ == "__main__":
    img = open(sys.argv[1], "rb").read()
    dis(img, int(sys.argv[2], 0), int(sys.argv[3], 0))
