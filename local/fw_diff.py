"""Show what the F1.4 -> F1.5 changes in the LCD firmware actually do.

Disassembles (ARM Thumb) the code around every byte that differs between the
two official images, side by side, and lists the SPI-flash command bytes
loaded nearby. Reads two files; touches no hardware.

  python3 -I fw_diff.py
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.append(str(ROOT / "tools"))

import capstone                                   # noqa: E402

OLD = (ROOT / "firmware/extracted_f14/AP").read_bytes()
NEW = (ROOT / "firmware/extracted_f15/AP1").read_bytes()
BASE = 0x1000                                     # the image is programmed at flash address 0x1000
SPI = {0x02: "page program", 0x03: "read", 0x05: "read status", 0x06: "write enable",
       0x20: "4 KB sector erase", 0xD8: "64 KB block erase", 0xB7: "enter 4-byte address mode"}

md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB + capstone.CS_MODE_MCLASS)


def dis(image, start, end):
    return [(i.address - BASE, i.mnemonic, i.op_str)
            for i in md.disasm(image[start:end], BASE + start)]


def main():
    diff = [i for i in range(len(OLD)) if OLD[i] != NEW[i]]
    print(f"sizes {len(OLD)} / {len(NEW)}; {len(diff)} bytes differ at {[hex(i) for i in diff]}")
    groups = []
    for i in diff:
        if groups and i - groups[-1][-1] <= 1:
            groups[-1].append(i)
        else:
            groups.append([i])
    for g in groups:
        at = g[0] & ~1
        # start a few instructions earlier, on a 2-byte boundary that decodes cleanly
        for back in (10, 8, 12, 6, 14, 4):
            start = at - back
            a, b = dis(OLD, start, at + 12), dis(NEW, start, at + 12)
            if a and b and len(a) == len(b) and any(x[0] <= g[0] < x[0] + 4 for x in a):
                break
        print(f"\n--- change at file offset {g[0]:#06x} (flash address {g[0] + BASE:#06x})")
        for (off, m1, o1), (_, m2, o2) in zip(a, b):
            mark = "   <-- changed" if (m1, o1) != (m2, o2) else ""
            new = f"   F1.5: {m2} {o2}" if mark else ""
            print(f"  {off:#06x}: {m1:7s} {o1:28s}{new}{mark}")
        # SPI command bytes loaded in the 0x180 bytes before this spot
        seen = []
        for off, m, o in dis(OLD, max(0, at - 0x180) & ~1, at + 0x40):
            if m in ("movs", "mov") and o.startswith("r0, #"):
                try:
                    v = int(o.split("#")[1], 0)
                except ValueError:
                    continue
                if v in SPI:
                    seen.append(f"{off:#06x} r0=#{v:#04x} ({SPI[v]})")
        print("  flash commands loaded into r0 nearby:", "; ".join(seen) or "none found")


if __name__ == "__main__":
    main()
