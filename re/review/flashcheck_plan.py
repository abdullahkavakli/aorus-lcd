"""Compare firmware.plan_flash for the official F1.4 image and the gif16 patch.
Pure computation: imports aorus_lcd.firmware, never opens a transport.

  python3 -I flashcheck_plan.py
"""
import hashlib
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
from aorus_lcd import firmware  # noqa: E402

F14 = ROOT / "firmware/extracted_f14/AP"
GIF16 = ROOT / "re/patch/out/lcd_f14_gif16.bin"
F15 = ROOT / "firmware/extracted_f15/AP1"


def describe(op):
    return op[0] if op[0] == "poll" else f"{op[0]} {op[1].hex(' ') if op[0] == 'write' else op[1]}"


def chunk_address(plan, index):
    """Flash address of the data chunk at plan[index], or None for a command."""
    first_chunk = next(i for i, op in enumerate(plan)
                       if op[0] == "write" and len(op[1]) == 10 and i > 12)
    if index < first_chunk or plan[index][0] != "write" or len(plan[index][1]) != 10:
        return None
    return firmware.APP_BASE + 8 * ((index - first_chunk) // 2)


def main():
    a, b = F14.read_bytes(), GIF16.read_bytes()
    print(f"f14   {len(a)} bytes sha256 {hashlib.sha256(a).hexdigest()}")
    print(f"gif16 {len(b)} bytes sha256 {hashlib.sha256(b).hexdigest()}")
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    print(f"image bytes that differ: {len(diff)}, flash {firmware.APP_BASE + diff[0]:#x}"
          f"..{firmware.APP_BASE + diff[-1]:#x}")
    print(f"image bytes at 0x1020..0x1027: f14 {a[0x20:0x28].hex(' ')} gif16 {b[0x20:0x28].hex(' ')}")
    for name, img in (("f14", a), ("gif16", b)):
        print(f"{name}: crc16(app[0x28:]) {firmware.crc16(img[0x28:]):#06x}, "
              f"header {firmware.app_header(img).hex(' ')}")

    pa, pb = firmware.plan_flash(a), firmware.plan_flash(b)
    kinds = lambda p: {k: sum(op[0] == k for op in p) for k in ("write", "poll", "sleep")}  # noqa: E731
    print(f"plan f14: {len(pa)} ops {kinds(pa)}; plan gif16: {len(pb)} ops {kinds(pb)}")
    assert [op[0] for op in pa] == [op[0] for op in pb], "plans differ in shape"
    assert [len(op[1]) for op in pa if op[0] == "write"] == [len(op[1]) for op in pb if op[0] == "write"]
    differing = [i for i, (x, y) in enumerate(zip(pa, pb)) if x != y]
    print(f"ops that differ: {len(differing)}")
    for i in differing:
        addr = chunk_address(pa, i)
        where = f"chunk {addr:#06x}..{addr + 7:#06x}" if addr is not None else "command"
        print(f"  op {i:5d} ({where}): f14 {describe(pa[i])[:60]}")
        print(f"  {'':5s}   {'':>{len(where) + 2}s}  gif16 {describe(pb[i])[:60]}")
    print("first 16 ops (identical for both):")
    for i, op in enumerate(pa[:16]):
        print(f"  {i:2d} {describe(op)}")
    print("last 4 ops:", [describe(op) for op in pa[-4:]])
    covered = sorted({chunk_address(pa, i) for i in differing if chunk_address(pa, i) is not None})
    print(f"differing chunks cover {covered[0]:#x}..{covered[-1] + 7:#x} ({len(covered)} chunks)")

    if F15.exists():
        c = F15.read_bytes()
        d15 = [i for i in range(len(a)) if a[i] != c[i]]
        print(f"f14 vs f15: {len(d15)} differing bytes at flash "
              + ", ".join(f"{firmware.APP_BASE + i:#x}" for i in d15))
        tail = [i for i in d15 if firmware.APP_BASE + i > firmware.ERASE_END]
        print(f"  of which above ERASE_END {firmware.ERASE_END:#x}: {len(tail)}")


if __name__ == "__main__":
    main()
