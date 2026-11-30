"""Is a register read before it is written on any path from an address?
   liveness.py IMAGE START REG [REG...]   (follows b/bcc/cbz/cbnz, steps over bl as AAPCS calls,
   stops at returns; tbb/tbh tables are decoded)"""
import sys
sys.path.insert(0, "/home/user/aorus-lcd/tools")
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB
from capstone import arm_const as C
BASE = 0x1000
img = open(sys.argv[1], "rb").read()
start = int(sys.argv[2], 0)
names = sys.argv[3:]
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
md.detail = True
CALL_CLOBBERS = {"r0", "r1", "r2", "r3", "r12", "ip"}

def insn_at(a):
    return next(md.disasm(img[a - BASE:a - BASE + 4], a), None)

def regnames(insn):
    r, w = insn.regs_access()
    return {insn.reg_name(x) for x in r}, {insn.reg_name(x) for x in w}

seen = set()
work = [(start, frozenset(names))]
hits = []
steps = 0
while work:
    addr, live = work.pop()
    while True:
        if (addr, live) in seen or not live:
            break
        seen.add((addr, live))
        steps += 1
        i = insn_at(addr)
        if i is None:
            hits.append((addr, "undecodable")); break
        reads, writes = regnames(i)
        if i.mnemonic == "bl":
            # arguments r0-r3 are read by the callee; ip/flags clobbered
            argreads = {"r0", "r1", "r2", "r3"}
            for n in live & argreads:
                hits.append((addr, f"{n} maybe passed to {i.op_str}"))
            live = frozenset(live - CALL_CLOBBERS - {"r0","r1","r2","r3"})
            addr += i.size
            continue
        rr = {"ip" if x == "r12" else x for x in reads}
        ww = {"ip" if x == "r12" else x for x in writes}
        for n in live & rr:
            hits.append((addr, f"{n} read: {i.mnemonic} {i.op_str}"))
        live = frozenset(live - rr - ww)
        m = i.mnemonic
        if m in ("bx",) or (m.startswith("pop") and "pc" in i.op_str) or (m.startswith("ldm") and "pc" in i.op_str):
            break
        if m in ("tbb", "tbh"):
            # table follows the instruction; read entries until a target lands at or before table end
            table = addr + 4
            size = 1 if m == "tbb" else 2
            entries = []
            k = 0
            limit = None
            while True:
                off = table + k * size
                if limit is not None and off >= limit: break
                v = int.from_bytes(img[off - BASE:off - BASE + size], "little")
                tgt = table + 2 * v
                entries.append(tgt)
                limit = min(limit or tgt, tgt)
                k += 1
                if k > 256: break
            for t in entries:
                work.append((t, live))
            break
        if m in ("b", "b.w") and i.op_str.startswith("#"):
            addr = int(i.op_str[1:], 16); continue
        if (m.startswith("b") and m not in ("bl", "blx", "bic", "bics", "bfi", "bfc")) or m.startswith("cb"):
            if i.op_str.split(",")[-1].strip().startswith("#"):
                work.append((int(i.op_str.split("#")[-1], 16), live))
        if m.startswith("it"):
            pass
        addr += i.size
print(f"{steps} instructions visited")
for a, what in sorted(set(hits)):
    print(f"  0x{a:05x}: {what}")
if not hits:
    print("  no read before write")
