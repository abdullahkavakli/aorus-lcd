"""Build the 16-bit GIF frame counter patch for LCD firmware F1.4 and F1.5.

  python3 -I build_patch.py     # writes out/lcd_f14_gif16.bin and out/lcd_f15_gif16.bin

Input : an official image, ../f14/lcd_f14.bin or ../f15/lcd_f15.bin (sha256 checked)
Change: the GIF mode handler at 0x982c..0x98a7 is replaced by gif16.s.
        Nothing else in the image changes; the size stays 58,328 bytes.

The two official images differ in 8 bytes, none of them in the handler, so the
same replacement goes into both.
Nothing here talks to the hardware.
"""
import hashlib
import re
import sys
from pathlib import Path
from typing import NamedTuple

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "tools"))
sys.path.insert(0, str(HERE.parent.parent))

from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB      # noqa: E402
from keystone import Ks, KS_ARCH_ARM, KS_MODE_THUMB                       # noqa: E402

from aorus_lcd.firmware import app_header, crc16                          # noqa: E402

BASE = 0x1000
FUNC, FUNC_END = 0x982C, 0x98A8            # next function starts at 0x98a8
LITERALS = 0x98A0                          # the handler's literal pool; code must end before it
ORIG_HEAD = bytes.fromhex("70b51c4c94f84700")        # push {r4-r6,lr}; ldr r4,=S; ldrb.w r0,[r4,#0x47]
BRANCH = re.compile(r"^(b|b(eq|ne|hi|lo|hs|ls|gt|lt|ge|le|mi|pl|vs|vc|cc|cs)|cbz|cbnz)(\.[nw])?$")


class Base(NamedTuple):
    """An official image and the reviewed patched build made from it."""
    label: str
    official: Path
    official_sha256: str
    patched: Path
    patched_sha256: str


# If gif16.s changes, read the new listing, rerun emu_test.py and update the patched hashes.
BASES = {
    "f14": Base("F1.4", HERE.parent / "f14/lcd_f14.bin",
                "dfdbb0bfce3885c0d6438b6d9e07d06afd62b156dedf6b72fea92762f6d6fb9c",
                HERE / "out/lcd_f14_gif16.bin",
                "105d8d13846daef9c98b26445441f46932f6e65406cdb541f42b720ae0e2290d"),
    "f15": Base("F1.5", HERE.parent / "f15/lcd_f15.bin",
                "9b2f1f86193f5e2b48628f420137d06e51de6ff22f0b7a74b11aea9833772dc2",
                HERE / "out/lcd_f15_gif16.bin",
                "9434b0cb92c3d1377332f661c6b8765f37af809a73fedd329cb70d87d74874e3"),
}


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def handler(image):
    """The bytes of the GIF handler in an image."""
    return image[FUNC - BASE:FUNC_END - BASE]


def assemble():
    src = "\n".join(line.split("@")[0] for line in (HERE / "gif16.s").read_text().splitlines())
    code, _ = Ks(KS_ARCH_ARM, KS_MODE_THUMB).asm(src, FUNC)
    return bytes(code)


def build(name):
    """(official image, patched image) for the base called `name`."""
    base = BASES[name]
    official = base.official.read_bytes()
    assert sha256(official) == base.official_sha256, f"not the official {base.label} image"
    assert handler(official)[:len(ORIG_HEAD)] == ORIG_HEAD, "unexpected bytes at the GIF handler"
    code = assemble()
    room = FUNC_END - FUNC
    assert len(code) <= room, f"patch is {len(code)} bytes, only {room} fit"
    code += handler(official)[len(code):]            # bytes after the new literal stay as they were
    patched = official[:FUNC - BASE] + code + official[FUNC_END - BASE:]
    assert len(patched) == len(official)
    check_control_flow(official, patched)
    assert sha256(patched) == base.patched_sha256, f"the {base.label} patch differs from the reviewed build"
    return official, patched


def control_flow(image):
    """(call targets in order, other branch targets) of the handler's code."""
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.detail = True
    calls, branches = [], []
    for insn in md.disasm(image[FUNC - BASE:LITERALS - BASE], FUNC):
        if insn.mnemonic == "bl":
            calls.append(insn.operands[0].imm)
        elif BRANCH.match(insn.mnemonic):
            branches.append(insn.operands[-1].imm)
    return calls, branches


def check_control_flow(official, patched):
    """The patch must call the same routines in the same order as the original
    and never branch out of the handler."""
    original_calls, _ = control_flow(official)
    patched_calls, patched_branches = control_flow(patched)
    assert patched_calls == original_calls, f"calls changed: {[hex(c) for c in patched_calls]}"
    outside = [hex(target) for target in patched_branches if not FUNC <= target < LITERALS]
    assert not outside, f"branches leave the handler: {outside}"


def listing(handler_bytes):
    md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
    md.skipdata = True
    return [f"  0x{i.address:05x}  {i.bytes.hex():10s} {i.mnemonic} {i.op_str}"
            for i in md.disasm(handler_bytes, FUNC)]


def report(base, official, patched):
    changed = [BASE + i for i in range(len(official)) if official[i] != patched[i]]
    assert FUNC <= changed[0] and changed[-1] < FUNC_END, "bytes changed outside the handler"
    print(f"{base.label}: wrote {base.patched}")
    print(f"  changed bytes: {len(changed)}, all inside {changed[0]:#07x}..{changed[-1]:#07x} "
          f"(the handler is {FUNC:#07x}..{FUNC_END - 1:#07x}); size {len(patched)} bytes (unchanged)")
    print(f"  sha256 official: {sha256(official)}")
    print(f"  sha256 patched : {sha256(patched)}")
    print(f"  bootloader header (CRC16 | marker, length) official: {app_header(official).hex()}  "
          f"patched: {app_header(patched).hex()}  crc16 {crc16(patched[0x28:]):#06x}")


def main():
    builds = {name: build(name) for name in BASES}
    for name, (official, patched) in builds.items():
        base = BASES[name]
        base.patched.parent.mkdir(exist_ok=True)
        base.patched.write_bytes(patched)
        report(base, official, patched)
    handlers = {(handler(official), handler(patched)) for official, patched in builds.values()}
    assert len(handlers) == 1, "the handler differs between the bases"
    original_handler, patched_handler = handlers.pop()
    print("\noriginal handler (the same bytes in every base):")
    print("\n".join(listing(original_handler)))
    print("\npatched handler (the same bytes in every base):")
    print("\n".join(listing(patched_handler)))


if __name__ == "__main__":
    main()
