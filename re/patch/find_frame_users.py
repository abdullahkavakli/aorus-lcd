"""Find instructions in the F1.4 image that touch the shared frame byte
(0x20000021) or the loop flag next to it (0x20000022). The two rules below
find the accesses this firmware's compiler produces; see "Limits".

  python3 -I find_frame_users.py

The firmware forms RAM addresses from literal-pool constants, so an access is
found by knowing which constant its base register holds:

  1. Linear tracking follows literal loads, add/sub immediates and register
     moves in address order. This is exact for the common pattern
     `ldr r0, =address` followed directly by the access.
  2. A mode handler loads S = 0x20000010 once and uses it everywhere, across
     branches the linear pass cannot follow. So every access at offset 0x11 or
     0x12 is also reported when its base register is given S anywhere in the
     same function.

Offset 0x11/0x12 accesses that neither rule explains are printed last, with
the constants their base register is given, so they can be ruled out by hand.

Limits: a function is taken to start at `push {..., lr}`; an address built by
a register index ([base, reg]) or passed in from a caller is not followed.
"""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "tools"))

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB      # noqa: E402
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_OP_REG              # noqa: E402

BASE = 0x1000
S = 0x20000010
WATCHED = {0x20000021: "frame byte", 0x20000022: "loop flag"}
ACCESS_SIZE = {"ldrb": 1, "strb": 1, "ldrsb": 1, "ldrh": 2, "strh": 2, "ldrsh": 2,
               "ldr": 4, "str": 4, "ldrd": 8, "strd": 8}
CALL_CLOBBERED = ("r0", "r1", "r2", "r3", "ip", "lr")


def disassemble(image):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.detail = True
    md.skipdata = True
    return [insn for insn in md.disasm(image, BASE) if insn.id != 0]


def opcode(insn):
    return insn.mnemonic.split(".")[0]


def is_function_start(insn):
    return insn.mnemonic.startswith("push") and "lr" in insn.op_str


def literal_load(insn, image):
    """(register, value) for `ldr reg, [pc, #n]`, else None."""
    if opcode(insn) != "ldr" or len(insn.operands) != 2:
        return None
    source = insn.operands[1]
    if source.type != ARM_OP_MEM or insn.reg_name(source.mem.base) != "pc":
        return None
    address = ((insn.address + 4) & ~3) + source.mem.disp
    if not BASE <= address <= BASE + len(image) - 4:
        return None
    return insn.reg_name(insn.operands[0].reg), struct.unpack_from("<I", image, address - BASE)[0]


def add_or_sub_immediate(insn):
    """(destination, source, signed immediate) for add/sub with an immediate, else None."""
    name = opcode(insn)
    if name not in ("add", "adds", "addw", "sub", "subs", "subw"):
        return None
    ops = insn.operands
    sign = 1 if name.startswith("add") else -1
    if len(ops) == 3 and ops[1].type == ARM_OP_REG and ops[2].type == ARM_OP_IMM:
        return insn.reg_name(ops[0].reg), insn.reg_name(ops[1].reg), sign * ops[2].imm
    if len(ops) == 2 and ops[1].type == ARM_OP_IMM:
        register = insn.reg_name(ops[0].reg)
        return register, register, sign * ops[1].imm
    return None


def register_move(insn):
    """(destination, source) for `mov reg, reg`, else None."""
    ops = insn.operands
    if opcode(insn) in ("mov", "movs") and len(ops) == 2 and ops[1].type == ARM_OP_REG:
        return insn.reg_name(ops[0].reg), insn.reg_name(ops[1].reg)
    return None


def memory_access(insn):
    """(base register, displacement, size) for a plain [base, #disp] access, else None."""
    size = ACCESS_SIZE.get(opcode(insn))
    if size is None:
        return None
    for operand in insn.operands:
        if operand.type == ARM_OP_MEM and operand.mem.base and not operand.mem.index:
            base = insn.reg_name(operand.mem.base)
            if base not in ("pc", "sp"):
                return base, operand.mem.disp, size
    return None


def watched_bytes(address, size):
    return [name for byte, name in WATCHED.items() if address <= byte < address + size]


def new_value(insn, image, value_of):
    """(register, constant) if `insn` gives a register a known constant.
    `value_of(register)` returns that register's current constant or None."""
    loaded = literal_load(insn, image)
    if loaded:
        return loaded
    arithmetic = add_or_sub_immediate(insn)
    if arithmetic and value_of(arithmetic[1]) is not None:
        return arithmetic[0], (value_of(arithmetic[1]) + arithmetic[2]) & 0xFFFFFFFF
    move = register_move(insn)
    if move and value_of(move[1]) is not None:
        return move[0], value_of(move[1])
    return None


def bases_known_exactly(instructions, image):
    """instruction address -> value of its base register, for every memory access
    whose base register holds a constant the linear pass could follow."""
    known, bases = {}, {}
    for insn in instructions:
        if is_function_start(insn):
            known = {}
        access = memory_access(insn)
        if access and access[0] in known:
            bases[insn.address] = known[access[0]]
        assigned = new_value(insn, image, known.get)
        for register in (insn.reg_name(r) for r in insn.regs_access()[1]):
            known.pop(register, None)
        if opcode(insn) in ("bl", "blx"):
            for register in CALL_CLOBBERED:
                known.pop(register, None)
        if assigned:
            known[assigned[0]] = assigned[1]
    return bases


def constants_per_function(instructions, image):
    """function start -> register -> every constant the register is given there."""
    table, function = {}, BASE
    for insn in instructions:
        if is_function_start(insn):
            function = insn.address
        registers = table.setdefault(function, {})
        loaded = literal_load(insn, image)
        if loaded:
            registers.setdefault(loaded[0], set()).add(loaded[1])
            continue
        arithmetic = add_or_sub_immediate(insn)
        if arithmetic:
            destination, source, delta = arithmetic
            derived = {(value + delta) & 0xFFFFFFFF for value in registers.get(source, ())}
            registers.setdefault(destination, set()).update(derived)
    return table


def main():
    image = (HERE.parent / "f14" / "lcd_f14.bin").read_bytes()
    instructions = disassemble(image)
    exact_base = bases_known_exactly(instructions, image)
    constants = constants_per_function(instructions, image)

    found, unexplained, function = [], [], BASE
    for insn in instructions:
        if is_function_start(insn):
            function = insn.address
        access = memory_access(insn)
        if not access:
            continue
        base, displacement, size = access
        text = f"0x{insn.address:05x}  {insn.mnemonic:7s} {insn.op_str:22s} function 0x{function:05x}"
        given = constants[function].get(base, set())

        if insn.address in exact_base:                       # rule 1
            touched = watched_bytes(exact_base[insn.address] + displacement, size)
            reason = f"base {base} = 0x{exact_base[insn.address]:08x}"
        elif S in given:                                     # rule 2
            touched = watched_bytes(S + displacement, size)
            reason = f"base {base} is given S in this function"
        else:
            touched, reason = [], ""

        if touched:
            found.append(f"{text}  {', '.join(touched)} ({reason})")
        elif insn.address not in exact_base and displacement in (0x11, 0x12):
            ram = sorted(f"0x{value:08x}" for value in given if 0x20000000 <= value < 0x20004000)
            shown = ", ".join(ram[:3]) + (", ..." if len(ram) > 3 else "")
            unexplained.append(f"{text}  {base} is given: {shown or 'no RAM constant'}")

    print(f"Accesses to the shared frame byte or the loop flag ({len(found)}):")
    print("\n".join(found))
    print(f"\nOther accesses at offset 0x11 or 0x12 ({len(unexplained)}), to be ruled out by hand:")
    print("\n".join(unexplained))


if __name__ == "__main__":
    main()
