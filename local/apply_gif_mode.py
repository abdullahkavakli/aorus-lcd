"""Make the panel stay on the uploaded GIF.

The "clean apply" sequence the gigabyte-gpu-lcd project validated on LCD
firmware F1.4: clear the stats overlay, lock the mode carousel to GIF mode
only, select GIF mode, save, select again, save again. Then watch the mode for
a while to confirm it holds. Uploads nothing.

  python3 apply_gif_mode.py [WATCH_SECONDS]
"""
import sys
import time
from pathlib import Path

sys.path.append(str(Path(__file__).resolve().parent.parent))

from aorus_lcd import protocol as P                                # noqa: E402
from aorus_lcd.panel import Panel                                  # noqa: E402
from aorus_lcd.transport import find_gpu, open_transport           # noqa: E402


def main():
    watch = float(sys.argv[1]) if len(sys.argv) > 1 else 30.0
    with open_transport("nvrm", find_gpu()) as t:
        p = Panel(t)
        print("before:", p.status())
        p.send(P.cmd_frame(P.OP_SET_DISPLAY, bytes(8) + bytes([1])))     # E1: no widgets
        time.sleep(0.1)
        p.carousel([P.MODE_GIF], 1)                                      # F3: loop = GIF only
        time.sleep(0.1)
        p.set_mode(P.MODE_GIF)
        time.sleep(0.3)
        p.save()
        time.sleep(0.3)
        p.set_mode(P.MODE_GIF)
        time.sleep(0.1)
        p.save()
        t0 = time.monotonic()
        while True:
            time.sleep(min(5.0, max(0.5, watch / 6)))
            print(f"+{time.monotonic() - t0:5.1f}s:", p.status())
            if time.monotonic() - t0 >= watch:
                break


if __name__ == "__main__":
    main()
