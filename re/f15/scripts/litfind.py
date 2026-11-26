# find 32-bit little-endian literal values in the image; print addresses (file offset + 0x1000)
import sys, struct
img = open(sys.argv[1], 'rb').read()
for v in sys.argv[2:]:
    val = int(v, 16)
    pat = struct.pack('<I', val)
    i = img.find(pat)
    hits = []
    while i >= 0:
        hits.append(hex(i + 0x1000))
        i = img.find(pat, i + 1)
    print(v, hits)
