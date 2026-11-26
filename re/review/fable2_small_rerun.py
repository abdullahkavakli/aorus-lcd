"""Fable review, round 2: a small upload (2 sectors, under the "must have seen
the erase running" limit of 50) that is run again after an attempt that got as
far as the bank query before F2 END, when the panel misses the second run's
erase header. Real upload code, emulated firmware. Nothing here talks to hardware.

  python3 -I -B fable2_small_rerun.py
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fable2_emu_panel as E                        # noqa: E402
import fable2_run_uploads as R                      # noqa: E402
from fable2_emu_panel import P                      # noqa: E402

from aorus_lcd.panel import Panel                   # noqa: E402
from aorus_lcd.transport import TransportError      # noqa: E402


def attempt(emulated, panel, upload, lose_frame):
    emulated.lose_frame = lose_frame
    lines = []
    erases, programs = len(emulated.erases), len(emulated.programs)
    try:
        panel.upload(upload, two_pass=True, log=lines.append)
        verdict = "no error: the upload counts as good"
    except TransportError as error:
        verdict = f"TransportError: {str(error).split(';')[0]}"
    state = emulated.state()
    print(f"   code says : {verdict}")
    print(f"   panel     : {len(emulated.erases) - erases} erases and {len(emulated.programs) - programs} page "
          f"programs in this attempt; bank {state['bank']} flags {state['flags']} loading {state['loading']}")
    print("   bank queries:", [line.split(": ")[1] for line in lines if line.startswith("GIF bank query")])


def main():
    for frames, name in ((300, "2 sectors"), (15000, "60 sectors")):
        upload = P.gif_upload([bytes(P.FRAME_BYTES)] * frames, 100)
        print(f"== {name}: {len(upload.payload)} B, {P.erase_count(len(upload.payload), 1)} sector erases")
        emulated = E.EmulatedPanel()
        panel = Panel(emulated, lock=R.LOCK, sleep=emulated.sleep, clock=emulated.clock)
        print(" first attempt: the panel misses the bank query before F2 END")
        attempt(emulated, panel, upload, R.lose(P.OP_GET_GIF_BANK, 2))
        print(" second attempt: the panel misses the erase header (first F1)")
        attempt(emulated, panel, upload, R.lose(P.OP_UPLOAD_HEADER, 1))


if __name__ == "__main__":
    main()
