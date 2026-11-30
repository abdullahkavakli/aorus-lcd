"""Disassemble a range of an image: dis.py IMAGE START END"""
import sys
sys.path.insert(0, "/home/user/aorus-lcd/tools")
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
BASE = 0x1000
def dis(image, start, end):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.skipdata = True
    out = []
    for i in md.disasm(image[start - BASE:end - BASE], start):
        out.append(f"  0x{i.address:05x}  {i.bytes.hex():10s} {i.mnemonic} {i.op_str}")
    return out
if __name__ == "__main__":
    img = open(sys.argv[1], "rb").read()
    print("\n".join(dis(img, int(sys.argv[2], 0), int(sys.argv[3], 0))))
