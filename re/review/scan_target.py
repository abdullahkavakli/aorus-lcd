"""Second, independent scan for code that can reach RAM byte 0x20000021 (review check).

  python3 -I scan_frame_byte.py

Different method from re/patch/find_frame_users.py: for every literal-pool load
of a RAM constant C with C <= 0x20000021 <= C + 0x1000 (positive offsets) or
0x20000021 < C <= 0x20000021 + 0xff (negative offsets), follow the loaded
register forward along the linear instruction stream (also through register
copies and add/sub immediates) until it is overwritten, and report every use:

  * a [reg, #imm] access that lands on 0x20000021,
  * a register-indexed access [reg, rX] (can reach any offset),
  * ldm/stm/ldrd/strd and push of the register,
  * the register passed in r0-r3 to a call (memcpy/memset/...),
  * the register used as an operand of any other ALU instruction (pointer math).

It is deliberately over-inclusive; the output is meant to be read by hand.
"""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB  # noqa: E402
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_OP_REG  # noqa: E402

BASE = 0x1000
TARGET = int(sys.argv[1], 16) if len(sys.argv) > 1 else 0x20000021
img = (ROOT / "re/f14/lcd_f14.bin").read_bytes()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
md.detail = True
md.skipdata = True
insns = [i for i in md.disasm(img, BASE)]
by_addr = {i.address: k for k, i in enumerate(insns)}


def lit(insn):
    if not insn.mnemonic.startswith("ldr") or len(insn.operands) != 2:
        return None
    op = insn.operands[1]
    if op.type != ARM_OP_MEM or insn.reg_name(op.mem.base) != "pc":
        return None
    a = ((insn.address + 4) & ~3) + op.mem.disp
    if not BASE <= a <= BASE + len(img) - 4:
        return None
    return insn.reg_name(insn.operands[0].reg), struct.unpack_from("<I", img, a - BASE)[0]


def reaches(c):
    return (c <= TARGET <= c + 0xFFF) or (TARGET < c <= TARGET + 0xFF)


ENDS = ("pop", "bx", "b", "b.w")
report = []
for k, insn in enumerate(insns):
    if insn.id == 0:
        continue
    loaded = lit(insn)
    if not loaded or not (0x20000000 <= loaded[1] < 0x20004000) or not reaches(loaded[1]):
        continue
    tracked = {loaded[0]: loaded[1]}
    uses = []
    for j in range(k + 1, min(k + 80, len(insns))):
        x = insns[j]
        if x.id == 0:
            break
        rd, wr = x.regs_access()
        rd = {x.reg_name(r) for r in rd}
        wr = {x.reg_name(r) for r in wr}
        hit = rd & set(tracked)
        if hit:
            note = None
            for op in x.operands:
                if op.type == ARM_OP_MEM:
                    b = x.reg_name(op.mem.base)
                    idx = x.reg_name(op.mem.index) if op.mem.index else None
                    if b in tracked:
                        if idx:
                            note = f"REG-INDEXED base={tracked[b]:#x}"
                        else:
                            addr = (tracked[b] + op.mem.disp) & 0xFFFFFFFF
                            size = {"b": 1, "h": 2, "d": 8}.get(x.mnemonic.split(".")[0][-1], 4)
                            if x.mnemonic.startswith(("ldm", "stm")):
                                size = 64
                            if addr <= TARGET < addr + size:
                                note = f"HIT {addr:#x} size {size}"
                    elif idx in tracked:
                        note = f"used as INDEX ({tracked[idx]:#x})"
            m = x.mnemonic.split(".")[0]
            if note is None:
                if m in ("ldm", "ldmia", "stm", "stmia", "push", "ldrd", "strd"):
                    note = "block access"
                elif m in ("bl", "blx"):
                    args = [r for r in ("r0", "r1", "r2", "r3") if r in tracked]
                    if args:
                        note = "CALL with pointer arg " + ",".join(f"{r}={tracked[r]:#x}" for r in args)
                elif m not in ("ldr", "ldrb", "ldrh", "str", "strb", "strh", "ldrsb", "ldrsh", "cmp", "b", "bl"):
                    note = f"ALU use ({m})"
            if note:
                uses.append(f"    0x{x.address:05x} {x.mnemonic} {x.op_str}   <- {note}")
        # propagate simple copies / add-sub immediates
        m = x.mnemonic.split(".")[0]
        newval = None
        if m in ("mov", "movs") and len(x.operands) == 2 and x.operands[1].type == ARM_OP_REG:
            s = x.reg_name(x.operands[1].reg)
            if s in tracked:
                newval = (x.reg_name(x.operands[0].reg), tracked[s])
        if m in ("add", "adds", "addw", "sub", "subs", "subw") and x.operands[-1].type == ARM_OP_IMM:
            s = x.reg_name(x.operands[-2].reg) if len(x.operands) == 3 else x.reg_name(x.operands[0].reg)
            if s in tracked:
                sign = 1 if m.startswith("add") else -1
                newval = (x.reg_name(x.operands[0].reg), (tracked[s] + sign * x.operands[-1].imm) & 0xFFFFFFFF)
        for r in wr:
            tracked.pop(r, None)
        if m in ("bl", "blx"):
            for r in ("r0", "r1", "r2", "r3", "ip", "lr"):
                tracked.pop(r, None)
        if newval:
            tracked[newval[0]] = newval[1]
        if not tracked or m in ("pop",) or (m in ("b", "bx") and not x.mnemonic.startswith("b.")
                                            and x.op_str.startswith("lr")):
            break
        if m == "pop" or (m == "bx"):
            break
    if uses:
        report.append(f"0x{insn.address:05x} {insn.mnemonic} {insn.op_str}  ; ={loaded[1]:#x}\n" + "\n".join(uses))

print("\n".join(report))
