"""Opus 4 review: the panel misses the SECOND F1 (no-erase header), so the data
runs as commands. With a payload whose chunks all start with 0x00 (no opcode),
does the current code notice? Real upload code, emulated lcd_f15_gif16.bin.
Pre-existing behaviour, not changed by the round-2 edits. No hardware.
  python3 -I -B opus4_missed_second_f1.py"""
import sys
from pathlib import Path
ROOT = Path("/home/user/aorus-lcd")
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools")); sys.path.insert(0, str(ROOT)); sys.path.insert(0, str(ROOT / "re/review"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import fable2_emu_panel as E
import fable2_run_uploads as R
from fable2_emu_panel import P
from aorus_lcd.panel import Panel
from aorus_lcd.transport import TransportError
from opus4_stale_flag import upload_of
for sectors in (2, 70):
    upload = upload_of(sectors)
    emulated = E.EmulatedPanel(lose_frame=R.lose(P.OP_UPLOAD_HEADER, 2))
    panel = Panel(emulated, lock=R.LOCK, sleep=emulated.sleep, clock=emulated.clock)
    lines = []
    try:
        panel.upload(upload, two_pass=True, log=lines.append); verdict = "ok"
    except TransportError as error:
        verdict = "FAILED: " + str(error).split(";")[0]
    s = emulated.state()
    print(f"== {sectors} sectors, zero payload, second F1 missed: code {verdict}")
    print(f"   panel: {len(emulated.erases)} erases, {len(emulated.programs)} of {len(P.chunks(upload.payload))} chunks "
          f"programmed, bank {s['bank']} flags {s['flags']} latch {s['latch']}")
    print("   ", [l for l in lines if "bank query" in l])
