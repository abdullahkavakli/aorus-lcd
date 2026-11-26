# Emulates the Keil scatter-load decompressor at 0x1718 (verified against the
# disassembly) to rebuild the initial .data image 0x20000010..0x2000033b.
# usage: python3 -I rwdata.py <image> [addr ...]
import sys, struct
img = open(sys.argv[1], 'rb').read()
BASE = 0x1000
def rd(a): return img[a - BASE]
def decompress(src, dst, length):
    out = bytearray()
    r0 = src
    while len(out) < length:
        r5 = rd(r0); r0 += 1
        r3 = r5 & 7
        if r3 == 0:
            r3 = rd(r0); r0 += 1
        r2 = r5 >> 4
        if r2 == 0:
            r2 = rd(r0); r0 += 1
        for _ in range(r3 - 1):          # literal bytes
            out.append(rd(r0)); r0 += 1
        if r5 & 8:                        # back-reference
            off = rd(r0); r0 += 1
            start = len(out) - off
            for i in range(r2 + 2):
                out.append(out[start + i])
        else:                             # zero run
            out.extend(b'\0' * r2)
    return bytes(out[:length]), r0
tab = struct.unpack_from('<8I', img, 0xf2a0 - BASE)
src, dst, ln, fn = tab[0:4]
data, end = decompress(src, dst, ln)
print('RW: src=%#x dst=%#x len=%#x decompressor=%#x consumed_to=%#x (next table src %#x)' % (src, dst, ln, fn, end, tab[4]))
open('/home/user/aorus-lcd/re/f15/rwdata_init.bin', 'wb').write(data)
def u8(a): return data[a - dst]
def u16(a): return struct.unpack_from('<H', data, a - dst)[0]
def u32(a): return struct.unpack_from('<I', data, a - dst)[0]
for a in sys.argv[2:]:
    a = int(a, 16)
    print('%#010x: u8=%#04x u16=%#06x u32=%#010x (%d)' % (a, u8(a), u16(a) if a+1 < dst+ln else 0, u32(a) if a+3 < dst+ln else 0, u32(a) if a+3 < dst+ln else 0))
