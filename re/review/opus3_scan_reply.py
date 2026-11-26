"""Find every store that can hit a RAM range, by a linear sweep that tracks
registers loaded from literal pools (plus simple adds and moves) inside each
straight run of code. Also lists every literal-pool load of a value near the
range, so a human can check uses the tracker cannot follow. Never touches hardware.

  python3 -I opus3_scan_reply.py IMAGE LOW HIGH [NEAR]
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import capstone  # noqa: E402
from capstone import arm  # noqa: E402

BASE = 0x1000
STORES = {"str", "strb", "strh", "strd", "stm", "stmia", "stmdb", "push"}


def literal(image, insn):
    for op in insn.operands:
        if op.type == arm.ARM_OP_MEM and op.mem.base == arm.ARM_REG_PC:
            addr = ((insn.address + 4) & ~3) + op.mem.disp
            if BASE <= addr < BASE + len(image) - 3:
                return struct.unpack_from("<I", image, addr - BASE)[0]
    return None


def main():
    image = Path(sys.argv[1]).read_bytes()
    low, high = int(sys.argv[2], 16), int(sys.argv[3], 16)
    near = int(sys.argv[4], 16) if len(sys.argv) > 4 else 0x40
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
    md.detail = True
    md.skipdata = True
    known = {}
    hits, loads = [], []
    for insn in md.disasm(image, BASE):
        if insn.id == 0:                                 # data, not code
            known = {}
            continue
        name = insn.mnemonic.split(".")[0]
        if name in ("b", "bx", "pop") and "pc" in insn.op_str or name == "push" and "lr" in insn.op_str:
            known = {}                                   # a new straight run starts
        value = literal(image, insn) if name.startswith("ldr") else None
        if value is not None:
            if low - near <= value <= high + near:
                loads.append(f"{insn.address:#07x}: {insn.mnemonic} {insn.op_str}   ; {value:#010x}")
            dest = insn.operands[0].reg
            known[dest] = value
            continue
        ops = insn.operands
        if name in ("mov", "movs") and len(ops) == 2 and ops[1].type == arm.ARM_OP_REG:
            if ops[1].reg in known:
                known[ops[0].reg] = known[ops[1].reg]
            else:
                known.pop(ops[0].reg, None)
            continue
        if name in ("add", "adds", "add.w", "addw") and len(ops) >= 2 and ops[-1].type == arm.ARM_OP_IMM:
            src = ops[1].reg if len(ops) == 3 else ops[0].reg
            if src in known:
                known[ops[0].reg] = known[src] + ops[-1].imm
            else:
                known.pop(ops[0].reg, None)
            continue
        if name in STORES or name.startswith("str") or name.startswith("stm"):
            for op in ops:
                if op.type == arm.ARM_OP_MEM and op.mem.base in known:
                    target = known[op.mem.base] + op.mem.disp
                    width = 8 if name == "strd" else 4 if name == "str" else 2 if name == "strh" else 1
                    if target <= high and target + width - 1 >= low:
                        hits.append(f"{insn.address:#07x}: {insn.mnemonic} {insn.op_str}   ; -> {target:#010x}")
                    if op.mem.index != 0:
                        hits.append(f"{insn.address:#07x}: {insn.mnemonic} {insn.op_str}   ; INDEXED from {known[op.mem.base]:#010x}")
            continue
        # any other instruction that writes a register forgets it
        regs_written = insn.regs_access()[1]
        for r in regs_written:
            known.pop(r, None)
    print(f"stores that can hit {low:#x}..{high:#x}:")
    print("\n".join("  " + h for h in hits) or "  none")
    print(f"literal loads of values within {near:#x} of the range:")
    print("\n".join("  " + line for line in loads))


if __name__ == "__main__":
    main()
