"""Review check: what happens when an I2C command (E5/E6/F2 END run inside the
I2C interrupt) writes the restart request while the GIF handler is in the
middle of a call. emu_test.py only injects events between two calls.

  python3 -I race_check.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "patch"))

import emu_test as T  # noqa: E402


def run(image, write_during):
    """count 50, delay 1, playing at frame 20; the 'interrupt' writes 1 into
    the shared byte while the handler is inside `write_during`."""
    player = T.GifPlayer(image)
    m = player.machine
    original_callee = player._callee

    def callee(name, r0, r1, r2):
        if name == write_during:
            m.write(T.SHARED_FRAME, 1, 1)
        return original_callee(name, r0, r1, r2)
    m.on_stub = callee
    player.reset(frame_count=50, frame_delay=1, shared_frame=20)
    if image is not ORIG:
        player.tick()                      # adopt 20 into the private counter
        m.on_stub = callee
    else:
        player.tick()
    m.on_stub = original_callee
    drawn = []
    for _ in range(3):
        player.tick()
        drawn += player.frames_drawn()
    return drawn


ORIG, PATCHED = T.build_patch.build()
for where in ("draw", "validate", "overlay"):
    print(f"restart request written during '{where}': original then draws {run(ORIG, where)}, "
          f"patched {run(PATCHED, where)}")
