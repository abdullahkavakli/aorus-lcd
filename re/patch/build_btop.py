"""Build f15-btop: f15-gif16 plus command B0, which draws two-colour bitmaps sent by the
computer while the panel is in raw mode 9 (btop on the side screen).

  python3 -I build_btop.py            # writes out/lcd_f15_btop.bin
  python3 -I build_btop.py --listing  # also prints the new code

Input : f15-gif16, rebuilt from the official F1.5 by build_patch.py (sha256 checked).
Change: btop.s replaces the demo routine at 0x2034-0x2377, and the five sites in SITES
        are patched. Every changed byte lies in 0x1000-0xEFFF, the range the bootloader
        erases. Why each site: README.md, "f15-btop: drawing from the computer".
Nothing here talks to the hardware.
"""
import argparse
import hashlib
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "tools"))
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB      # noqa: E402
from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB                       # noqa: E402

import build_patch                                                         # noqa: E402
from aorus_lcd.firmware import ERASE_END, app_header, crc16               # noqa: E402

BASE = build_patch.BASE
OUTPUT = HERE / "out/lcd_f15_btop.bin"
# If btop.s or SITES change: read the listing, rerun emu_test_btop.py and update this hash.
OUTPUT_SHA256 = "90ddac4c9dae5d0a0f8ce09188d589d8fe6f12b36d73a169f2c6a530dd65678d"

DEMO_START, DEMO_END = 0x2034, 0x2378      # the demo routine and its literal pool (scan_btop_facts.py)
HOST_DRAWING_TICK, RECEIVE_FRAME = 0x2034, 0x2038   # btop.s starts with a branch to each

# Firmware routines the new code may call (named at the top of btop.s).
ALLOWED_CALLS = {0xC370: "feed the watchdog", 0x9B90: "LCD landscape", 0x9CF8: "LCD window",
                 0xA0F8: "LCD RAMWR", 0x9330: "I2C interrupt enable"}


class Site(NamedTuple):
    """One patched place outside the demo span: its address, the bytes found there in
    f15-gif16, and the new instruction, assembled at that address."""
    address: int
    original: bytes
    new: str
    why: str


SITES = [
    Site(0x8048, bytes.fromhex("0221"), "movs r1, #0xb0",
         "D6 reply byte 3: 02 becomes B0, so the host can tell this image apart"),
    Site(0x81B2, bytes.fromhex("7728"), "cmp r0, #0xb0",
         "the opcode test of the 0x77 demo latch tests for B0"),
    Site(0x8296, bytes.fromhex("f8480570f848"), f"bl {RECEIVE_FRAME:#x}\nb 0x82c8",
         "the 0x77 handler calls receive_frame, then goes on to the E1 test"),
    Site(0xCD92, bytes.fromhex("f0b1"), "b 0xcdd2",
         "the demo branch of the main loop is never taken"),
    Site(0xCEE2, bytes.fromhex("fff745fa"), f"bl {HOST_DRAWING_TICK:#x}",
         "the watchdog feed before the mode dispatch calls host_drawing_tick"),
]


def constant(name):
    """The value of `.equ NAME, value` in btop.s, so that the tests use the same numbers."""
    for line in (HERE / "btop.s").read_text().splitlines():
        fields = line.split("@")[0].replace(",", " ").split()
        if fields[:2] == [".equ", name]:
            return int(fields[2], 0)
    raise KeyError(name)


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def assemble(source, address):
    lines = (line.split("@")[0] for line in source.splitlines())
    code, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB).asm("\n".join(lines), address)
    return bytes(code)


def disassemble(code, address):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.detail = True
    md.skipdata = True
    return list(md.disasm(code, address))


def new_code():
    """btop.s assembled at the start of the demo span."""
    code = assemble((HERE / "btop.s").read_text(), DEMO_START)
    assert DEMO_START + len(code) <= DEMO_END, f"btop.s is {len(code)} bytes, only {DEMO_END - DEMO_START} fit"
    return code


BRANCHES = {"b", "b.w", "cbz", "cbnz"} | {f"b{condition}{width}" for condition in
            ("eq", "ne", "hs", "lo", "hi", "ls", "gt", "lt", "ge", "le", "mi", "pl", "vs", "vc", "cs", "cc")
            for width in ("", ".w")}


def direct_target(insn):
    """The target of a direct branch or call, or None for any other instruction."""
    if insn.mnemonic in BRANCHES or insn.mnemonic == "bl":
        return insn.operands[-1].imm
    return None


def ends_a_path(insn):
    return insn.mnemonic in ("b", "b.w", "bx") or (insn.mnemonic == "pop" and "pc" in insn.op_str)


def reachable_instructions(code):
    """{address: instruction} for every instruction the CPU can reach from the two entry
    points, following branches and the code's own calls; a return ends a path."""
    instructions = {insn.address: insn for insn in disassemble(code, DEMO_START)}
    reached, work = {}, [HOST_DRAWING_TICK, RECEIVE_FRAME]
    while work:
        address = work.pop()
        while address not in reached:
            insn = reached[address] = instructions[address]
            target = direct_target(insn)
            if target is not None and (insn.mnemonic != "bl" or DEMO_START <= target < DEMO_END):
                work.append(target)
            if ends_a_path(insn):
                break
            address += insn.size
    return reached


def check_control_flow(code):
    """Every instruction of the new code is reachable from its two entry points (no dead
    code); it calls only ALLOWED_CALLS and its own routines, never branches out of itself,
    and loads its constants from the literal pool after its last instruction."""
    reached = reachable_instructions(code)
    code_end = max(insn.address + insn.size for insn in reached.values())
    every_instruction = {insn.address for insn in disassemble(code[:code_end - DEMO_START], DEMO_START)}
    assert set(reached) == every_instruction, f"unreachable: {sorted(map(hex, every_instruction - set(reached)))}"
    for insn in reached.values():
        target = direct_target(insn)
        inside = target is not None and DEMO_START <= target < code_end
        if insn.mnemonic == "bl":
            assert inside or target in ALLOWED_CALLS, f"{insn.address:#x} calls {target:#x}"
        elif target is not None:
            assert inside, f"{insn.address:#x} branches out to {target:#x}"
        if insn.mnemonic.startswith("ldr") and "[pc" in insn.op_str:
            literal = ((insn.address + 4) & ~3) + insn.operands[1].mem.disp
            assert code_end <= literal < DEMO_START + len(code), f"{insn.address:#x} loads from {literal:#x}"
    return len(reached)


def patch(base):
    """f15-gif16 with SITES and the new code applied."""
    image = bytearray(base)
    for site in SITES:
        offset = site.address - BASE
        found = bytes(image[offset:offset + len(site.original)])
        assert found == site.original, f"{site.address:#x}: found {found.hex()}, expected {site.original.hex()}"
        new = assemble(site.new, site.address)
        assert len(new) == len(site.original), f"{site.address:#x}: the new code is {len(new)} bytes"
        image[offset:offset + len(new)] = new
    code = new_code()
    check_control_flow(code)
    image[DEMO_START - BASE:DEMO_START - BASE + len(code)] = code
    return bytes(image)


def changed_ranges(old, new):
    """[(first, last)] addresses of the runs of changed bytes."""
    ranges = []
    for offset in (i for i in range(len(old)) if old[i] != new[i]):
        address = BASE + offset
        if ranges and address == ranges[-1][1] + 1:
            ranges[-1] = (ranges[-1][0], address)
        else:
            ranges.append((address, address))
    return ranges


def build():
    """(f15-gif16, f15-btop)."""
    _, base = build_patch.build("f15")
    image = patch(base)
    assert len(image) == len(base)
    allowed = [(DEMO_START, DEMO_END - 1)] + [(s.address, s.address + len(s.original) - 1) for s in SITES]
    for first, last in changed_ranges(base, image):
        assert any(a <= first and last <= b for a, b in allowed), f"{first:#x}..{last:#x} changed outside the plan"
        assert last <= ERASE_END, f"{first:#x}..{last:#x} is outside the range the bootloader erases"
    assert sha256(image) == OUTPUT_SHA256, f"f15-btop differs from the reviewed build: {sha256(image)}"
    return base, image


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--listing", action="store_true", help="print the new code")
    args = parser.parse_args()
    base, image = build()
    OUTPUT.write_bytes(image)
    code = new_code()
    changed = sum(a != b for a, b in zip(base, image))
    print(f"wrote {OUTPUT}: {len(image)} bytes (unchanged size), {changed} bytes changed, all in:")
    print(f"  {DEMO_START:#07x}  {len(code)} bytes of new code (btop.s) in the demo routine's "
          f"{DEMO_END - DEMO_START} bytes")
    for site in SITES:
        offset = site.address - BASE
        new = image[offset:offset + len(site.original)]
        print(f"  {site.address:#07x}  {site.original.hex()} -> {new.hex():12s} {site.why}")
    print(f"  sha256 f15-gif16: {sha256(base)}")
    print(f"  sha256 f15-btop : {sha256(image)}")
    print(f"  bootloader header (CRC16 | marker, length): {app_header(image).hex()}  crc16 {crc16(image[0x28:]):#06x}")
    if args.listing:
        for insn in disassemble(code, DEMO_START):
            print(f"  0x{insn.address:05x}  {insn.bytes.hex():10s} {insn.mnemonic} {insn.op_str}")


if __name__ == "__main__":
    main()
