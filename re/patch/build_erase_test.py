"""Build the erase test image: the official F1.4, changed to report version 1.6.

  python3 -I build_erase_test.py     # writes out/lcd_f14_erase_test.bin

Why. Writing F1.4 over itself cannot show whether the bootloader's erase works,
because no bit has to go from 0 to 1. The first write that needs the erase
would be the patched firmware, and without an erase that write leaves a mix of
two images that Linux cannot repair. This image makes the erase visible first,
without that risk:

  - It differs from the official F1.4 in four bytes of the version (D6) handler.
  - Every changed bit goes from 0 to 1. Programming flash can only turn 1 into
    0, so if the erase does nothing, writing this image changes nothing: the
    panel keeps the official F1.4 and still reports 1.4.
  - Its CRC16 is that of F1.4, so the header the bootloader stores is the same
    either way.
  - If the erase works, the panel runs this image and reports 1.6.

1.6 and not 1.5, so that the write that follows can be told apart as well: a
patched F1.5 written over this image without an erase would report 1.4 (the
version byte would be 0x16 AND 0x15).

The first changed byte is the version. The other three are immediates that the
handler puts into reply bytes 4, 6 and 7. The version reply is 4 bytes long, so
this project's tools never see them; the firmware's 8-byte replies (to EB, EC,
ED and F4) can carry them. They are set so that the CRC16 comes out unchanged.
The values came from a search like the one in ../review/fable_canary_exists.py
(which looks for 1.5); build() checks the result, so nothing rests on the search.

The image is F1.4 code under another version number: it is for this one test,
not for uploads.

Nothing here talks to the hardware.
"""
import hashlib
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))

from aorus_lcd.firmware import crc16                               # noqa: E402

BASE = 0x1000
OFFICIAL = HERE.parent / "f14" / "lcd_f14.bin"
OFFICIAL_SHA256 = "dfdbb0bfce3885c0d6438b6d9e07d06afd62b156dedf6b72fea92762f6d6fb9c"
OUTPUT = HERE / "out" / "lcd_f14_erase_test.bin"
OUTPUT_SHA256 = "5186c6687bc6cb3c2006b3e935f15fe1b50490208d1ed97de816725fd3eaeabd"
# address: (byte in the official image, byte in the test image)
CHANGES = {
    0x803E: (0x14, 0x16),      # movs r1, #0x14: the version byte of the D6 reply
    0x804E: (0x03, 0x3F),      # movs r1, #3:    reply byte 4
    0x805C: (0x05, 0x0F),      # movs r1, #5:    reply byte 6
    0x8062: (0x50, 0x52),      # movs r1, #0x50: reply byte 7
}


def build():
    """(official image, test image)."""
    official = OFFICIAL.read_bytes()
    assert hashlib.sha256(official).hexdigest() == OFFICIAL_SHA256, "not the official F1.4 image"
    image = bytearray(official)
    for address, (old, new) in CHANGES.items():
        assert image[address - BASE] == old, f"unexpected byte at {address:#06x}"
        assert image[address - BASE + 1] == 0x21, f"{address:#06x} is not the immediate of a movs r1"
        assert new & old == old, f"{address:#06x}: a bit would have to go from 1 to 0"
        image[address - BASE] = new
    image = bytes(image)
    assert crc16(image[0x28:]) == crc16(official[0x28:]), "the CRC16 changed"
    assert hashlib.sha256(image).hexdigest() == OUTPUT_SHA256, "the image differs from the reviewed build"
    return official, image


def main():
    official, image = build()
    OUTPUT.parent.mkdir(exist_ok=True)
    OUTPUT.write_bytes(image)
    changed = [BASE + i for i in range(len(official)) if official[i] != image[i]]
    print(f"wrote {OUTPUT}")
    print(f"  changed bytes: {', '.join(f'{address:#06x}' for address in changed)}")
    print(f"  CRC16 of both images: {crc16(image[0x28:]):#06x}")
    print(f"  sha256: {hashlib.sha256(image).hexdigest()}")


if __name__ == "__main__":
    main()
