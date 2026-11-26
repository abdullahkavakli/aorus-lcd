"""Fable review: does an "erase canary" image exist? That is official F1.4 with
a few bits changed from 0 to 1, all inside one small stretch of the D6 handler,
so that (a) the CRC16 in the bootloader header stays that of F1.4 and (b) the
only visible change is the version byte 0x14 -> 0x15.

If the bootloader's erase does nothing, writing such an image leaves the flash
and the header exactly as they are (programming cannot set bits). If the erase
works, the panel reports 1.5. This script only shows that a solution exists; it
writes no image. Nothing here talks to hardware.

  python3 -I -B fable_canary_exists.py
"""
import binascii
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASE = 0x1000
F14 = (ROOT / "re/f14/lcd_f14.bin").read_bytes()

VERSION = (0x803E, 0)                    # 0x14 -> 0x15
# Immediates of the D6 handler that go into reply bytes 4, 6 and 7. The handler
# queues only 4 bytes (0x8054: count 4), so these values are never sent.
DONT_CARE = {0x804E: 0x03, 0x805C: 0x05, 0x8062: 0x50}


def crc(image):
    return binascii.crc_hqx(image[0x28:], 0)


def flipped(image, address, bit):
    out = bytearray(image)
    assert not out[address - BASE] >> bit & 1, "bit is already 1"
    out[address - BASE] |= 1 << bit
    return bytes(out)


def main():
    for address, value in DONT_CARE.items():
        assert F14[address - BASE] == value and F14[address - BASE + 1] == 0x21, hex(address)   # movs r1, #value
    assert F14[VERSION[0] - BASE] == 0x14
    base_crc = crc(F14)
    target = crc(flipped(F14, *VERSION)) ^ base_crc
    free = [(a, bit) for a, value in DONT_CARE.items() for bit in range(8) if not value >> bit & 1]
    deltas = [crc(flipped(F14, a, bit)) ^ base_crc for a, bit in free]
    # Gaussian elimination over GF(2): find a subset of `deltas` that XORs to `target`
    basis = {}                           # leading bit -> (value, set of indices)
    for index, delta in enumerate(deltas):
        value, used = delta, {index}
        for lead in sorted(basis, reverse=True):
            if value >> lead & 1:
                value ^= basis[lead][0]
                used ^= basis[lead][1]
        if value:
            basis[value.bit_length() - 1] = (value, used)
    value, used = target, set()
    for lead in sorted(basis, reverse=True):
        if value >> lead & 1:
            value ^= basis[lead][0]
            used ^= basis[lead][1]
    print(f"{len(free)} free bits, rank {len(basis)} of 16")
    if value:
        print("no solution with these bits")
        return
    image = flipped(F14, *VERSION)
    for index in sorted(used):
        image = flipped(image, *free[index])
    assert crc(image) == base_crc
    assert all(new & old == old for old, new in zip(F14, image)), "a bit went from 1 to 0"
    changed = [(BASE + i, F14[i], image[i]) for i in range(len(F14)) if F14[i] != image[i]]
    print(f"a canary exists: CRC16 stays {base_crc:#06x}; changed bytes "
          f"{[(hex(a), hex(old), hex(new)) for a, old, new in changed]}")


if __name__ == "__main__":
    main()
