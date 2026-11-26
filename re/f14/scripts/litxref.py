"""Cross-check helper (capstone linear sweep) for the F1.4 image.

usage: python3 -I litxref.py <image> lit <hexvalue> [...]   who loads this literal
       python3 -I litxref.py <image> bl <hexaddr> [...]     who calls this address
       python3 -I litxref.py <image> dump <out.lst>         write full linear listing
The image is mapped at 0x1000. Static analysis only; no hardware access.
Rizin (through rea) is the primary tool; this is only a cross-check/indexer.
"""
import struct
import sys

sys.path.append("/home/user/aorus-lcd/tools")
import capstone  # noqa: E402

BASE = 0x1000


def sweep(data):
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB + capstone.CS_MODE_MCLASS)
    addr, end = BASE + 0x154, BASE + len(data)   # skip the vector table
    out = []
    while addr < end:
        off = addr - BASE
        got = list(md.disasm(data[off:off + 4], addr, 1))
        if not got:
            out.append((addr, 2, ".short", "0x%04x" % struct.unpack_from("<H", data, off)[0], None))
            addr += 2
            continue
        i = got[0]
        lit = None
        if i.mnemonic.startswith("ldr") and "[pc" in i.op_str:
            try:
                imm = int(i.op_str.split("#")[-1].rstrip("]"), 0)
            except ValueError:
                imm = 0
            la = ((i.address + 4) & ~3) + imm
            if BASE <= la < end - 3:
                lit = struct.unpack_from("<I", data, la - BASE)[0]
        out.append((i.address, i.size, i.mnemonic, i.op_str, lit))
        addr += i.size
    return out


def main():
    data = open(sys.argv[1], "rb").read()
    mode = sys.argv[2]
    ins = sweep(data)
    if mode == "dump":
        with open(sys.argv[3], "w") as f:
            for a, s, m, o, lit in ins:
                f.write("%06x  %-8s %s%s\n" % (a, m, o, "" if lit is None else "   ; =0x%08x" % lit))
        return
    for q in sys.argv[3:]:
        v = int(q, 16)
        hits = []
        for a, s, m, o, lit in ins:
            if mode == "lit" and lit == v:
                hits.append("%x(%s %s)" % (a, m, o.split(",")[0]))
            if mode == "bl" and m in ("bl", "b.w", "blx", "b") and o.strip("#") in (hex(v),):
                hits.append("%x" % a)
        print(q, len(hits), " ".join(hits))


if __name__ == "__main__":
    main()
