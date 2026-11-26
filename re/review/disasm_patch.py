"""Independent disassembly of the patched GIF handler (review check, read-only).

  python3 -I disasm_patch.py
"""
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB  # noqa: E402

BASE = 0x1000
orig = (ROOT / "re/f14/lcd_f14.bin").read_bytes()
pat = (ROOT / "re/patch/out/lcd_f14_gif16.bin").read_bytes()
print("orig sha", hashlib.sha256(orig).hexdigest())
print("pat  sha", hashlib.sha256(pat).hexdigest())
diff = [i for i in range(len(orig)) if orig[i] != pat[i]]
print("len", len(orig), len(pat), "changed", len(diff), hex(diff[0] + BASE), hex(diff[-1] + BASE))

md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
md.detail = True
off = 0x982C - BASE
end = 0x98A8 - BASE
for insn in md.disasm(pat[off:end], 0x982C):
    print(f"0x{insn.address:05x} {insn.size} {insn.bytes.hex():10s} {insn.mnemonic:8s} {insn.op_str}")
    if insn.address >= 0x98A0:
        break
print("literal @0x98a0:", pat[0x98A0 - BASE:0x98A4 - BASE][::-1].hex())
print("bytes  @0x98a4:", pat[0x98A4 - BASE:0x98A8 - BASE][::-1].hex())
