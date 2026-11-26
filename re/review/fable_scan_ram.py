"""Find instructions that read or write given RAM addresses, by tracking
constants in registers through a linear sweep. Usage: fable_scan_ram.py IMAGE ADDR[:LEN] ...
Imprecise by design (no control flow); meant to list candidates to read by hand."""
import struct
import sys
sys.path.insert(0, "/home/user/aorus-lcd/tools")
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_OP_REG, ARM_REG_PC, ARM_REG_SP

BASE = 0x1000
WIDTH = {"ldrb": 1, "strb": 1, "ldrsb": 1, "ldrh": 2, "strh": 2, "ldrsh": 2, "ldr": 4, "str": 4,
         "ldrd": 8, "strd": 8}


def scan(img, targets):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.detail = True
    md.skipdata = True
    regs = {}
    hits = []
    for i in md.disasm(img, BASE):
        if i.id == 0:
            continue
        m = i.mnemonic.split(".")[0]
        ops = i.operands
        if m in ("push",) and "lr" in i.op_str:
            regs = {}
        if m in WIDTH and len(ops) >= 2 and ops[-1].type == ARM_OP_MEM or (m in WIDTH and any(o.type == ARM_OP_MEM for o in ops)):
            mem = [o for o in ops if o.type == ARM_OP_MEM][0]
            base, disp, index = mem.mem.base, mem.mem.disp, mem.mem.index
            if base == ARM_REG_PC and m == "ldr":
                addr = ((i.address + 4) & ~3) + disp
                if 0 <= addr - BASE <= len(img) - 4:
                    regs[ops[0].reg] = struct.unpack_from("<I", img, addr - BASE)[0]
                continue
            if base in regs and index == 0:
                addr = regs[base] + disp
                for t, tl in targets:
                    if addr < t + tl and t < addr + WIDTH[m]:
                        hits.append((i.address, f"{i.mnemonic} {i.op_str}", addr, "W" if m.startswith("str") else "R"))
                if i.writeback:
                    regs[base] = (regs[base] + disp) & 0xFFFFFFFF
            elif base in regs and index != 0:
                # indexed access from a tracked base at or below the target: report as possible
                for t, tl in targets:
                    if regs[base] <= t and t - regs[base] < 0x400:
                        hits.append((i.address, f"{i.mnemonic} {i.op_str}", regs[base], "?idx"))
            if m.startswith("ldr"):
                for o in ops[:-1]:
                    if o.type == ARM_OP_REG:
                        regs.pop(o.reg, None)
            continue
        # constant propagation for a few forms
        if m in ("add", "adds", "sub", "subs") and len(ops) == 3 and ops[1].type == ARM_OP_REG and ops[2].type == ARM_OP_IMM and ops[1].reg in regs:
            v = regs[ops[1].reg] + (ops[2].imm if m.startswith("add") else -ops[2].imm)
            regs[ops[0].reg] = v & 0xFFFFFFFF
            continue
        if m in ("add", "adds", "sub", "subs") and len(ops) == 2 and ops[1].type == ARM_OP_IMM and ops[0].reg in regs:
            v = regs[ops[0].reg] + (ops[1].imm if m.startswith("add") else -ops[1].imm)
            regs[ops[0].reg] = v & 0xFFFFFFFF
            continue
        if m in ("mov", "movs") and len(ops) == 2 and ops[1].type == ARM_OP_REG and ops[1].reg in regs:
            regs[ops[0].reg] = regs[ops[1].reg]
            continue
        if m in ("mov", "movs", "movw") and len(ops) == 2 and ops[1].type == ARM_OP_IMM:
            regs[ops[0].reg] = ops[1].imm & 0xFFFFFFFF
            continue
        if m == "bl" or m == "blx":
            for r in list(regs):
                name = i.reg_name(r)
                if name in ("r0", "r1", "r2", "r3", "ip", "lr"):
                    regs.pop(r)
            continue
        # anything else that writes a register: forget it (a pop in the middle
        # of a function is an early return, so the registers stay known)
        if m == "pop":
            continue
        try:
            _, written = i.regs_access()
            for r in written:
                regs.pop(r, None)
        except Exception:
            pass
    return hits


if __name__ == "__main__":
    img = open(sys.argv[1], "rb").read()
    targets = []
    for a in sys.argv[2:]:
        t, _, l = a.partition(":")
        targets.append((int(t, 0), int(l or "1", 0)))
    for addr, text, ea, kind in scan(img, targets):
        print(f"0x{addr:05x}  {kind:4s} [{ea:#x}]  {text}")
