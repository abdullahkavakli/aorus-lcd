"""Read-only helpers for the flash-script review: disassemble a range of an app
image (linked at 0x1000) with literal-pool values resolved, and find literal
words.  Never touches hardware.

  python3 -I flashcheck_dis.py IMAGE dis START COUNT
  python3 -I flashcheck_dis.py IMAGE lit WORD [WORD...]     (hex words)
  python3 -I flashcheck_dis.py IMAGE refs WORD [WORD...]    (ldr-literal users)
"""
import struct
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools"))
import capstone  # noqa: E402

BASE = 0x1000


def disasm(image, start, count):
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
    md.detail = True
    off = start - BASE
    out = []
    for insn in md.disasm(image[off:], start):
        note = ""
        if insn.mnemonic.startswith("ldr") and "pc" in insn.op_str:
            for op in insn.operands:
                if op.type == capstone.arm.ARM_OP_MEM and op.mem.base == capstone.arm.ARM_REG_PC:
                    addr = ((insn.address + 4) & ~3) + op.mem.disp
                    if BASE <= addr < BASE + len(image) - 3:
                        note = f"   ; [{addr:#x}] = {struct.unpack_from('<I', image, addr - BASE)[0]:#010x}"
        out.append(f"{insn.address:#07x}: {insn.bytes.hex():<10} {insn.mnemonic:<8} {insn.op_str}{note}")
        if len(out) >= count:
            break
    return out


def literal_offsets(image, word):
    pat = struct.pack("<I", word)
    pos, hits = 0, []
    while (pos := image.find(pat, pos)) >= 0:
        if pos % 4 == 0:
            hits.append(BASE + pos)
        pos += 1
    return hits


def literal_users(image, word):
    """Instructions anywhere in the image that load `word` from a literal pool."""
    pools = set(literal_offsets(image, word))
    md = capstone.Cs(capstone.CS_ARCH_ARM, capstone.CS_MODE_THUMB | capstone.CS_MODE_MCLASS)
    md.detail = True
    users = []
    # Linear sweep from every halfword so data islands cannot hide a user.
    for start in range(0, len(image) - 4, 2):
        for insn in md.disasm(image[start:start + 4], BASE + start, count=1):
            if insn.mnemonic.startswith("ldr") and "pc" in insn.op_str:
                for op in insn.operands:
                    if op.type == capstone.arm.ARM_OP_MEM and op.mem.base == capstone.arm.ARM_REG_PC:
                        if ((insn.address + 4) & ~3) + op.mem.disp in pools:
                            users.append(f"{insn.address:#07x}: {insn.mnemonic} {insn.op_str}")
    return users


def main():
    image = Path(sys.argv[1]).read_bytes()
    what = sys.argv[2]
    if what == "dis":
        print("\n".join(disasm(image, int(sys.argv[3], 16), int(sys.argv[4]))))
    elif what == "lit":
        for w in sys.argv[3:]:
            print(f"{int(w, 16):#010x}: {[hex(a) for a in literal_offsets(image, int(w, 16))]}")
    elif what == "refs":
        for w in sys.argv[3:]:
            print(f"{int(w, 16):#010x}:")
            for u in literal_users(image, int(w, 16)):
                print("   ", u)


if __name__ == "__main__":
    main()
