"""Full linear listing with resolved PC-relative literals: lst.py IMAGE OUT"""
import sys
sys.path.insert(0, "/home/user/aorus-lcd/tools")
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
BASE = 0x1000
img = open(sys.argv[1], "rb").read()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
md.skipdata = True
md.detail = True
with open(sys.argv[2], "w") as out:
    for insn in md.disasm(img, BASE):
        extra = ""
        if insn.mnemonic.startswith("ldr") and "[pc" in insn.op_str:
            try:
                disp = insn.operands[1].mem.disp
                lit = ((insn.address + 4) & ~3) + disp
                if BASE <= lit < BASE + len(img) - 3:
                    extra = f"   ; =0x{int.from_bytes(img[lit - BASE:lit - BASE + 4], 'little'):08x}"
            except Exception:
                pass
        out.write(f"0x{insn.address:05x}  {insn.bytes.hex():10s} {insn.mnemonic:8s} {insn.op_str}{extra}\n")
