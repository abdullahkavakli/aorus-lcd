"""Print the linear listing between two addresses: python3 -I lst.py 0x2034 0x2180 [orig|patched]"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB  # noqa: E402

BASE = 0x1000
start, end = int(sys.argv[1], 16), int(sys.argv[2], 16)
which = sys.argv[3] if len(sys.argv) > 3 else "orig"
path = ROOT / ("re/f14/lcd_f14.bin" if which == "orig" else "re/patch/out/lcd_f14_gif16.bin")
img = path.read_bytes()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
md.skipdata = True
for insn in md.disasm(img[start - BASE:end - BASE], start):
    extra = ""
    if insn.mnemonic.startswith("ldr") and "[pc" in insn.op_str:
        try:
            disp = int(insn.op_str.split("#")[-1].rstrip("]"), 16)
        except ValueError:
            disp = 0
        lit = ((insn.address + 4) & ~3) + disp
        if BASE <= lit < BASE + len(img) - 3:
            extra = f"   ; =0x{int.from_bytes(img[lit - BASE:lit - BASE + 4], 'little'):08x}"
    print(f"0x{insn.address:05x}  {insn.bytes.hex():10s} {insn.mnemonic:8s} {insn.op_str}{extra}")
