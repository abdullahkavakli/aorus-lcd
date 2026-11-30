"""Does anything touch RAM the chip may not have (0x20004000+) or the patch's neighbourhood
(0x20003B10-0x20003FFF) from outside the new code, in the btop flows? And is the firmware's
own GIF path really doing unaligned word loads (0x69c8)?"""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
for p in (ROOT / "tools", ROOT, ROOT / "re/patch"):
    sys.path.insert(0, str(p))
from unicorn import UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE, UC_HOOK_CODE   # noqa: E402
from unicorn import arm_const as A                                      # noqa: E402
import emu_test_btop as T                                                # noqa: E402
import emulated_panel as E                                               # noqa: E402

gif16, btop = T.images()
NEW_CODE = (0x2034, 0x2378)
hits = {}


def watch(panel):
    def on_access(uc, access, address, size, value, _):
        pc = uc.reg_read(A.UC_ARM_REG_PC)
        sp = uc.reg_read(A.UC_ARM_REG_SP)
        inside_new = NEW_CODE[0] <= pc < NEW_CODE[1]
        if address >= 0x20004000 or (not inside_new and not (sp - 64 <= address < 0x20003B10)):
            key = (pc, "W" if access == 17 else "R", address & ~3)
            hits[key] = hits.get(key, 0) + 1
    panel.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, on_access, begin=0x20003B10, end=0x2000FFFF)


# flow: boot, GIF mode with overlay, E5 09, frames, fallback, E3, AA
panel = T.booted(btop, gif_frames=4)
watch(panel)
panel.write(T.OVERLAY_ON)
panel.write(T.SENSORS)
T.select(panel, T.GIF_MODE, ticks=20)
T.select(panel, T.HOST_DRAWING_MODE, ticks=5)
for seq in range(30):
    T.send(panel, T.most_pixels_frame() if seq % 2 else T.most_records_frame())
    panel.run(2)
T.send(panel, T.draw_command([], keepalive=1))
panel.run(1100)
print("raw mode after the fallback:", panel.r8(E.RAW_MODE))
panel.write(T.command(0xAA))
panel.run(3)
T.select(panel, 4, ticks=10)
T.select(panel, 5, ticks=10)
T.select(panel, 7, ticks=10)
# raw mode 10 (carousel) needs flash chip 1, which the emulator lacks
for (pc, kind, address), n in sorted(hits.items()):
    print(f"  pc {pc:#07x} {kind} {address:#010x} x{n}")
print(f"{len(hits)} distinct accesses above 0x20003B10 from outside the new code / outside the stack")

# unaligned word loads by the stock GIF path
seen = []
panel = T.booted(btop, gif_frames=4)
T.select(panel, T.GIF_MODE, ticks=1)
def at_69c8(uc, address, size, _):
    seen.append(uc.reg_read(A.UC_ARM_REG_R4) + 0x25)
panel.uc.hook_add(UC_HOOK_CODE, at_69c8, begin=0x69c8, end=0x69c8)
panel.run(3)
print("0x69c8 loads a word from:", sorted({hex(a) for a in seen}), "unaligned:", any(a % 4 for a in seen))
