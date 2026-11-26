"""Fable review, round 2: the erase test image (re/patch/out/lcd_f14_erase_test.bin).

  python3 -I -B fable2_erase_test_image.py

1. What differs from the official F1.4, and whether every changed bit goes 0 -> 1.
2. What the flash holds after each write of the plan, with and without a working
   erase (programming can only clear bits), and what the panel would report.
3. The image's own answers to D6 and to the 8-byte queries, in the emulator.
Nothing here talks to hardware.
"""
import binascii
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))

import fable2_emu_panel as E                        # noqa: E402
from fable2_emu_panel import P                      # noqa: E402

from aorus_lcd import firmware                      # noqa: E402

BASE = 0x1000
F14 = (ROOT / "re/f14/lcd_f14.bin").read_bytes()
TEST = (ROOT / "re/patch/out/lcd_f14_erase_test.bin").read_bytes()
GIF16 = (ROOT / "re/patch/out/lcd_f15_gif16.bin").read_bytes()
VERSION = 0x803E - BASE
ERASED_TO = 0xF000 - BASE                           # the erase command covers 0x1000..0xEFFF


def crc(image):
    return binascii.crc_hqx(image[0x28:], 0)


def write(flash, header, image, erase_works):
    """(flash, header) after the updater's plan for `image`."""
    new_header = firmware.app_header(image)
    if erase_works:
        flash = bytes([0xFF]) * ERASED_TO + flash[ERASED_TO:]
        # the header lies inside the erased range (0x1020)
        header = bytes([0xFF]) * 8
    return bytes(a & b for a, b in zip(flash, image)), bytes(a & b for a, b in zip(header, new_header))


def describe(flash, header):
    stored = int.from_bytes(header[:2], "little")
    names = {F14: "official F1.4", TEST: "the erase test image", GIF16: "f15-gif16"}
    what = names.get(flash, f"a mix ({sum(a != b for a, b in zip(flash, GIF16))} bytes differ from f15-gif16)")
    version = f"{flash[VERSION] >> 4}.{flash[VERSION] & 15}"
    return (f"{what}; header CRC {stored:#06x}, CRC of the flash {crc(flash):#06x} "
            f"({'match' if stored == crc(flash) else 'MISMATCH'}); would report {version}")


def replies(image, name):
    panel = E.EmulatedPanel(image=image)
    out = []
    for opcode, tail, length in ((P.OP_GET_FW, b"", 8), (P.OP_GET_TEMPLATE, b"\x03", 8), (0xEC, b"", 8),
                                 (P.OP_GET_TEMPLATE2, b"", 8), (0xF4, b"", 8)):
        panel.write(E.LCD_ADDRESS, P.query(opcode, tail))
        out.append(f"{opcode:02x}: {panel.read(E.LCD_ADDRESS, length).hex(' ')}")
    print(f"   {name}: " + " | ".join(out))


def main():
    changed = [(BASE + i, F14[i], TEST[i]) for i in range(len(F14)) if F14[i] != TEST[i]]
    print("1. erase test image vs official F1.4:",
          ", ".join(f"{a:#06x} {old:02x}->{new:02x}" for a, old, new in changed))
    print(f"   every changed bit 0->1: {all(old & new == old for _, old, new in changed)}; "
          f"CRC16 {crc(F14):#06x} and {crc(TEST):#06x}; headers "
          f"{firmware.app_header(F14).hex(' ')} / {firmware.app_header(TEST).hex(' ')}")
    pages = {a & ~0x1FF for a, _, _ in changed}
    print(f"   all changes in the 512-byte page(s) at {[hex(p) for p in sorted(pages)]}; "
          f"8-byte program chunks touched: {sorted({hex(a & ~7) for a, _, _ in changed})}")

    print("2. what the flash holds (programming = AND; an erase sets 0x1000..0xEFFF to FF first)")
    start = (F14, firmware.app_header(F14))
    for first in (True, False):
        after_test = write(*start, TEST, first)
        print(f"   erase test, erase {'works' if first else 'does nothing'}: {describe(*after_test)}")
        for second in (True, False):
            after_patch = write(*after_test, GIF16, second)
            print(f"      then f15-gif16, erase {'works' if second else 'does nothing'}: {describe(*after_patch)}")
    direct = write(*start, GIF16, False)
    print(f"   f15-gif16 straight over F1.4, erase does nothing: {describe(*direct)}")

    print("3. replies of the running image (8 bytes read; the tool reads 4)")
    replies(F14, "official F1.4       ")
    replies(TEST, "erase test image    ")


if __name__ == "__main__":
    main()
