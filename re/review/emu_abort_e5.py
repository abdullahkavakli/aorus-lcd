"""Review follow-up: what E5 (previous mode) does after a two-pass abort, in
command mode and while the panel is still in upload mode. Emulation only.

  python3 -I emu_abort_e5.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

from emu_upload import P, Panel, show  # noqa: E402

KEYS = ["data_mode", "phase", "loading", "raw_mode", "count", "delay", "idle"]
gif = P.Upload("gif", P.FB_GIF, P.MODE_GIF, bytes(range(256)) * 40, flag=2, nframes=3, delay_ms=100)

print("quiet exit worked (command mode), host sends E5 text")
p = Panel()
p.frame(P.set_mode(P.MODE_GIF)); p.frame(P.upload_marker(True)); p.frame(gif.header())
p.frame(P.upload_quiet_exit()); p.worker(5)
p.frame(P.set_mode(P.MODE_TEXT))
show("after E5 text", p, KEYS)

print("quiet exit lost (still in upload mode, erase finished), host sends E5 text")
p = Panel()
p.frame(P.set_mode(P.MODE_GIF)); p.frame(P.upload_marker(True)); p.frame(gif.header())
p.worker(5)
p.frame(P.set_mode(P.MODE_TEXT)); print(f"  reply to E5: {p.reply.hex(' ')}")
show("after E5 text", p, KEYS)
p.worker(1)
show("next main-loop pass (rollback)", p, KEYS)
