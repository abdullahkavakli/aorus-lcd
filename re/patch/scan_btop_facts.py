"""Repeat the static scans behind the btop patch (README.md, "f15-btop: drawing from the computer"). Reads the
image files only; nothing here talks to the hardware.

  python3 -I scan_btop_facts.py

1. Which code can reach the LCD bus (0x60000000): nothing reachable from the I2C
   interrupt, the command parser or the timer interrupt, nor from the effect steps after
   the mode dispatch; in f15-gif16 and in f15-btop alike.
2. The demo routine at 0x2034: its code and literal pool, and every branch, call or
   pointer from elsewhere that lands in that span.
3. Every literal-pool load of the demo latch's address, 0x2000001D, and what is done with it.
   (A store through a base register plus an offset would not show here; the review of
   2026-11-29 searched for those separately and found none.)

A path is followed through branches, calls, tail calls and tbb/tbh tables (bounded by the
`cmp` before them) and ends at a return. The LCD address is never loaded from a literal
pool in these images; it is built with `mov.w rX, #0x60000000` or `movs rY, #k` followed by
`lsls rX, rY, #s`, and both forms are recognised.
"""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "tools"))

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB      # noqa: E402
from capstone.arm import ARM_OP_IMM, ARM_OP_MEM, ARM_OP_REG                # noqa: E402

BASE = 0x1000
GIF16 = HERE / "out/lcd_f15_gif16.bin"
BTOP = HERE / "out/lcd_f15_btop.bin"
LCD_ADDRESSES = (0x60000000, 0x60000002)
CONDITIONAL_BRANCHES = {"beq", "bne", "bhs", "blo", "bhi", "bls", "bgt", "blt", "bge", "ble", "bmi", "bpl",
                        "bvs", "bvc", "bcs", "bcc", "cbz", "cbnz"}

ENTRIES_THAT_MUST_NOT_DRAW = {0x7C80: "I2C interrupt", 0x7DB8: "command parser", 0x181C: "timer interrupt",
                              0xA204: "effect step 0x33", 0xC484: "effect step 0x34",
                              0xADDC: "effect step 0x35", 0x1EB8: "effect step 0x33 = 6 or 10"}
DEMO_ROUTINE = 0x2034
DEMO_LATCH = 0x2000001D
# A linear sweep decodes these literal-pool words as branches into the demo span. Each is
# a constant (0x0000e508, 0x0000e454) that an ldr loads; check_demo_routine shows which.
LITERAL_WORDS_THAT_LOOK_LIKE_BRANCHES = (0x2874, 0x2A64)


class Image:
    def __init__(self, path):
        self.path = path
        self.data = path.read_bytes()
        self.md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
        self.md.detail = True

    def instruction(self, address):
        return next(self.md.disasm(self.data[address - BASE:address - BASE + 4], address))

    def word(self, address):
        return struct.unpack_from("<I", self.data, address - BASE)[0]

    def literal_loads(self):
        """{literal address: [addresses of the ldr instructions that load it]}."""
        loads = {}
        for offset in range(0, len(self.data) - 1, 2):
            try:
                insn = self.instruction(BASE + offset)
            except StopIteration:
                continue
            literal = self.literal_address(insn)
            if literal is not None and BASE <= literal <= BASE + len(self.data) - 4:
                loads.setdefault(literal, []).append(insn.address)
        return loads

    def literal_address(self, insn):
        """The literal-pool address a pc-relative ldr reads, or None."""
        if not insn.mnemonic.startswith("ldr") or len(insn.operands) != 2:
            return None
        operand = insn.operands[1]
        if operand.type != ARM_OP_MEM or insn.reg_name(operand.mem.base) != "pc":
            return None
        return ((insn.address + 4) & ~3) + operand.mem.disp


def branch_target(insn):
    return insn.operands[-1].imm if insn.operands and insn.operands[-1].type == ARM_OP_IMM else None


def is_return(insn):
    return (insn.mnemonic == "bx" and insn.op_str == "lr") or (insn.mnemonic.startswith(("pop", "ldm"))
                                                               and "pc" in insn.op_str)


def table_targets(image, insn):
    """The targets of a tbb/tbh, sized by the `cmp rX, #n` a few instructions before it."""
    for back in range(2, 16, 2):
        guard = image.instruction(insn.address - back)
        if guard.mnemonic.startswith("cmp") and guard.operands[1].type == ARM_OP_IMM:
            width = 1 if insn.mnemonic == "tbb" else 2
            table = insn.address + 4
            return [table + 2 * int.from_bytes(image.data[table - BASE + k * width:table - BASE + (k + 1) * width],
                                               "little") for k in range(guard.operands[1].imm)]
    raise SystemExit(f"{insn.address:#x}: no bound found for its table")


def reachable(image, entries, follow_calls=True):
    """(instructions reached, call targets, places that build the LCD address)."""
    seen, calls, lcd = {}, set(), []
    work = list(entries)
    while work:
        address = work.pop()
        constants = {}
        while address not in seen:
            insn = image.instruction(address)
            seen[address] = insn
            m, ops = insn.mnemonic, insn.operands
            if m.startswith("mov") and len(ops) == 2 and ops[1].type == ARM_OP_IMM:
                constants[ops[0].reg] = ops[1].imm & 0xFFFFFFFF
                if constants[ops[0].reg] in LCD_ADDRESSES:
                    lcd.append(address)
            elif m == "movt" and ops[1].imm == 0x6000:
                lcd.append(address)
            elif m.startswith("lsl") and len(ops) == 3 and ops[1].type == ARM_OP_REG and ops[1].reg in constants:
                if (constants[ops[1].reg] << ops[2].imm) & 0xFFFFFFFF in LCD_ADDRESSES:
                    lcd.append(address)
            target = branch_target(insn)
            if m == "bl":
                calls.add(target)
                if follow_calls:
                    work.append(target)
                constants.clear()
            elif m in ("b", "b.w"):
                work.append(target)
                break
            elif m.split(".")[0] in CONDITIONAL_BRANCHES:
                work.append(target)
            elif m in ("tbb", "tbh"):
                work.extend(table_targets(image, insn))
                break
            elif is_return(insn):
                break
            elif m in ("bx", "blx", "mov") and ops and insn.reg_name(ops[0].reg) == "pc":
                raise SystemExit(f"{address:#x}: an indirect branch the scan cannot follow")
            address += insn.size
    return seen, calls, lcd


def check_lcd_reachability(image):
    for entry, name in ENTRIES_THAT_MUST_NOT_DRAW.items():
        seen, _, lcd = reachable(image, [entry])
        assert not lcd, f"{image.path.name}: the {name} can reach the LCD at {[hex(a) for a in lcd]}"
        print(f"   {image.path.name}: {name} ({entry:#x}): {len(seen)} instructions reachable, none builds "
              "the LCD address")


def demo_span(image):
    """(first, last) address of the demo routine's own instructions and literal pool."""
    seen, _, _ = reachable(image, [DEMO_ROUTINE], follow_calls=False)
    code_end = max(address for address in seen if DEMO_ROUTINE <= address < DEMO_ROUTINE + 0x1000)
    literals = [image.literal_address(insn) for insn in seen.values() if DEMO_ROUTINE <= insn.address <= code_end]
    last = max(code_end + seen[code_end].size - 1, max(a for a in literals if a) + 3)
    return DEMO_ROUTINE, last


def references_into(image, first, last):
    """Branches and calls from outside [first, last] that land in it, by a linear sweep,
    and 32-bit words anywhere that point into it."""
    sweep = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    sweep.detail = True
    sweep.skipdata = True
    branches = []
    for insn in sweep.disasm(image.data, BASE):
        if first <= insn.address <= last or insn.mnemonic.split(".")[0] not in {"b", "bl"} | CONDITIONAL_BRANCHES:
            continue
        target = branch_target(insn)
        if target is not None and first <= target <= last:
            branches.append((insn.address, insn.mnemonic, target))
    pointers = [BASE + offset for offset in range(0, len(image.data) - 3, 2)
                if first <= (struct.unpack_from("<I", image.data, offset)[0] & ~1) <= last]
    return branches, pointers


def check_demo_routine(image):
    first, last = demo_span(image)
    branches, pointers = references_into(image, first, last)
    real = [(a, m, t) for a, m, t in branches if a not in LITERAL_WORDS_THAT_LOOK_LIKE_BRANCHES]
    print(f"   {image.path.name}: the demo routine spans {first:#x}..{last:#x} ({last - first + 1} bytes); "
          f"references from outside: {', '.join(f'{m} at {a:#x}' for a, m, _ in real) or 'none'}; "
          f"pointer words: {', '.join(map(hex, pointers)) or 'none'}")
    loads = image.literal_loads()
    for address in LITERAL_WORDS_THAT_LOOK_LIKE_BRANCHES:
        assert loads.get(address), f"{address:#x} is not a literal-pool word"
        print(f"   {address:#x} only looks like a branch: it is the literal {image.word(address):#010x}, "
              f"loaded by the ldr at {', '.join(map(hex, loads[address]))}")
    return real, pointers


def first_use_as_address(image, ldr):
    """The first instruction after `ldr` that reads or writes memory at the loaded address."""
    register = ldr.operands[0].reg
    address = ldr.address + ldr.size
    for _ in range(8):
        insn = image.instruction(address)
        if any(op.type == ARM_OP_MEM and op.mem.base == register for op in insn.operands):
            return insn
        address += insn.size
    raise SystemExit(f"{ldr.address:#x}: no use of the loaded address found")


def check_demo_latch_users(image):
    users = []
    for literal, loaders in sorted(image.literal_loads().items()):
        if image.word(literal) != DEMO_LATCH:
            continue
        for address in loaders:
            use = first_use_as_address(image, image.instruction(address))
            users.append((address, use.mnemonic))
            print(f"   {image.path.name}: {DEMO_LATCH:#x} loaded at {address:#x}, used at {use.address:#x}: "
                  f"{use.mnemonic} {use.op_str}")
    return users


def main():
    gif16, btop = Image(GIF16), Image(BTOP)
    print("1. LCD access")
    for image in (gif16, btop):
        check_lcd_reachability(image)
    print("2. The demo routine")
    real, pointers = check_demo_routine(gif16)
    assert [(a, t) for a, _, t in real] == [(0xCDCC, DEMO_ROUTINE)] and not pointers
    print("3. The demo latch")
    users = check_demo_latch_users(gif16)
    assert users == [(0x18A0, "ldrb"), (0x8296, "strb")], "the timer interrupt reads it, only 0x77 writes it"
    print("ALL SCANS AS EXPECTED")


if __name__ == "__main__":
    main()
