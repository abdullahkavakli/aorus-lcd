"""Which registers does the parser read, after receive_frame returns, for a B0 frame, before
writing them? (dynamic trace through the f15-btop image)"""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
for p in (ROOT / "tools", ROOT, ROOT / "re/patch"):
    sys.path.insert(0, str(p))
from capstone import Cs, CS_ARCH_ARM, CS_MODE_MCLASS, CS_MODE_THUMB   # noqa: E402
from unicorn import UC_HOOK_CODE                                       # noqa: E402
import emu_test_btop as T                                              # noqa: E402

gif16, btop = T.images()
md = Cs(CS_ARCH_ARM, CS_MODE_THUMB | CS_MODE_MCLASS)
md.detail = True
panel = T.drawing_panel(btop)
frame = T.draw_command([T.record(0, 0, 5, 8, 0xFFFF, 0, [1] * 40)])
state = {"after": False, "written": set(), "reads": {}, "count": 0, "done": False}


def trace(uc, address, size, _):
    if state["done"]:
        return
    if address == 0x829A:
        state["after"] = True
        return
    if not state["after"]:
        return
    insn = next(md.disasm(bytes(uc.mem_read(address, size)), address))
    reads, writes = insn.regs_access()
    for r in reads:
        name = insn.reg_name(r)
        if name not in state["written"] and name not in ("pc", "sp"):
            state["reads"].setdefault(name, f"{address:#x} {insn.mnemonic} {insn.op_str}")
    state["written"] |= {insn.reg_name(r) for r in writes}
    state["count"] += 1
    if insn.mnemonic.startswith("pop") and "pc" in insn.op_str and address >= 0x7db8 and address < 0x9000:
        state["done"] = True


panel.uc.hook_add(UC_HOOK_CODE, trace, begin=0x7db8, end=0x9000)
panel.write(frame)
print(f"{state['count']} instructions after receive_frame until the parser returns")
for name, where in sorted(state["reads"].items()):
    print(f"  reads {name} first at {where}")
