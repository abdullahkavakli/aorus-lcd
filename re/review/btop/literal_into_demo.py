"""PC-relative loads anywhere (all halfword offsets) whose literal lies in the demo span,
made by an instruction outside the span; and adr instructions pointing into it."""
import sys
sys.path.insert(0, "/home/user/aorus-lcd/tools")
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from capstone.arm import ARM_OP_MEM
BASE = 0x1000
img = open(sys.argv[1], "rb").read()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS); md.detail = True
FIRST, END = 0x2034, 0x2378
hits = []
for off in range(0, len(img) - 1, 2):
    a = BASE + off
    insn = next(md.disasm(img[off:off + 4], a), None)
    if insn is None or FIRST <= a < END:
        continue
    if insn.mnemonic.startswith("ldr") and len(insn.operands) >= 2 and insn.operands[1].type == ARM_OP_MEM \
            and insn.reg_name(insn.operands[1].mem.base) == "pc":
        lit = ((a + 4) & ~3) + insn.operands[1].mem.disp
        if FIRST <= lit < END:
            hits.append((a, insn.mnemonic, insn.op_str, lit))
    if insn.mnemonic.startswith("adr"):
        tgt = insn.operands[1].imm if len(insn.operands) > 1 else None
        if tgt is not None and FIRST <= tgt < END:
            hits.append((a, insn.mnemonic, insn.op_str, tgt))
for h in hits:
    print(f"  0x{h[0]:05x} {h[1]} {h[2]} -> 0x{h[3]:05x}")
print(f"{len(hits)} hits (any-offset decode, so some may be in data)")
