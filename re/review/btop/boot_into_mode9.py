"""A panel whose saved mode is 9 restarts and gets its first E3 before the boot step ends
(on the panel: during the boot animation). Then the hook's first call is in mode 9, with
whatever the patch's RAM held before the restart: the btop.s claim that the firmware always
passes through another mode first does not hold. Shows what the re-checks then do, and that
without the slot re-check a stale malformed slot hangs the main loop."""
import struct
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
for p in (ROOT / "tools", ROOT, ROOT / "re/patch", HERE):
    sys.path.insert(0, str(p))
import emu_test_btop as T          # noqa: E402
import emulated_panel as E         # noqa: E402
import mutate                      # noqa: E402

gif16, btop = T.images()
saver = T.booted(btop, gif_frames=4)
T.select(saver, T.HOST_DRAWING_MODE)
saver.write(T.command(0xAA))
saver.run(2)
saved = saver.saved_configs[-1]
assert saved[0] == T.HOST_DRAWING_MODE


def state_bytes(pending, heard, fallback, keepalive, rejected, silent):
    return bytes([pending, heard, fallback, keepalive, rejected, 0, 0, 0]) + struct.pack("<I", silent)


def restart(image, slot, state):
    ram = slot + bytes(T.STATE - T.SLOT - len(slot)) + state
    panel = E.EmulatedPanel(image, config_page=saved, ram_before_boot=(T.SLOT, ram))
    panel.write(T.SENSORS)                         # the first E3 arrives before the first tick
    first_hook_mode = []
    from unicorn import UC_HOOK_CODE
    def at_hook(uc, address, size, _):
        if not first_hook_mode:
            first_hook_mode.append(panel.r8(E.RAW_MODE))
    h = panel.uc.hook_add(UC_HOOK_CODE, at_hook, begin=0x2034, end=0x2034)
    panel.run(3)
    panel.uc.hook_del(h)
    return panel, first_hook_mode


marker = T.record(0, 0, 8, 8, 0x1234, 0x1234, [1] * 64)
valid = T.draw_command([marker], fallback=T.GIF_MODE)
panel, first = restart(btop, valid, state_bytes(1, 0, 6, 0, 0, 0))
print(f"1. stale valid frame in the slot, PENDING=1: first hook call in raw mode {first}; "
      f"marker drawn after the restart: {panel.lcd.picture()[0][0] == 0x1234}")

panel, first = restart(btop, b"", state_bytes(0, 0, 6, 1, 0, 5000))
print(f"2. stale KEEPALIVE=1, SILENT=5000: first hook call in raw mode {first}; raw mode after 3 ticks: "
      f"{panel.r8(E.RAW_MODE)} (6 = fell back at once)")

width0 = T.with_checksum(T.draw_command([T.record(10, 10, 5, 8, 1, 2, [0] * 40)])[:9]
                         + struct.pack("<HBBBHH", 0, 0, 0, 8, 1, 2) + bytes(254 - 18) + b"\0\0")
panel, first = restart(btop, width0, state_bytes(1, 0, 6, 0, 0, 0))
print(f"3. stale malformed slot (width 0), PENDING=1, real image: survives, raw mode {panel.r8(E.RAW_MODE)}")

mutant = mutate.build(mutate.MUTANTS["slot not re-checked before drawing"])
try:
    restart(mutant, width0, state_bytes(1, 0, 6, 0, 0, 0))
    print("4. without the slot re-check: survived")
except Exception as error:   # noqa: BLE001 - a hang or a stray read
    print(f"4. without the slot re-check: the main loop does not come back ({type(error).__name__}: {error})")
