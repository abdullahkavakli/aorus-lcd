"""Reconstruct the initial .data image (0x20000010..0x2000033B) of the F1.4 app.

Port of the scatter-load decompressor at 0x1718 (ARM/Keil LZ-style
'__decompress1'), driven by the region table at 0xF2A0:
  {src 0xF2C0, dst 0x20000010, len 0x32C, func 0x1718}   (.data, compressed)
  {src 0xF3D8, dst 0x2000033C, len 0x37D4, func 0xC96C}  (.bss, zero-init)
usage: python3 -I initram.py <image> [addr_hex ...]   -> prints initial words
Static analysis only.
"""
import struct
import sys

BASE = 0x1000


def decompress(img, src, dst, length):
    out = {}
    r0, r1 = src, dst
    end = dst + length
    rd = lambda a: img[a - BASE]
    while r1 < end:
        r5 = rd(r0); r0 += 1
        r3 = r5 & 7
        if r3 == 0:
            r3 = rd(r0); r0 += 1
        r2 = r5 >> 4
        if r2 == 0:
            r2 = rd(r0); r0 += 1
        r3 -= 1
        while r3 != 0:                     # literal bytes
            out[r1] = rd(r0); r0 += 1; r1 += 1
            r3 -= 1
        if not (r5 & 8):                   # zero run of r2 bytes
            for _ in range(r2):
                out[r1] = 0; r1 += 1
        else:                              # back reference, r2 + 2 bytes
            back = rd(r0); r0 += 1
            s = r1 - back
            for _ in range(r2 + 2):
                out[r1] = out.get(s, 0); r1 += 1; s += 1
    return out


def main():
    img = open(sys.argv[1], "rb").read()
    ram = decompress(img, 0xF2C0, 0x20000010, 0x32C)
    if len(sys.argv) == 2:
        for a in range(0x20000010, 0x2000033C, 16):
            row = bytes(ram.get(a + i, 0) for i in range(16))
            print("%08x  %s" % (a, row.hex(" ")))
        return
    for q in sys.argv[2:]:
        a = int(q, 16)
        b = bytes(ram.get(a + i, 0) for i in range(4))
        print("%08x: bytes %s  u8=%d u16=%d u32=%d" % (a, b.hex(" "), b[0],
              struct.unpack("<H", b[:2])[0], struct.unpack("<I", b)[0]))


if __name__ == "__main__":
    main()
