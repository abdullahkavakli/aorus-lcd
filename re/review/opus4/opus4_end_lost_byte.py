"""Opus 4 review: the new second bank query after F2 END. One byte of the F2 END
frame is lost on the panel's side, so the first byte of the following D8 query
completes that frame. Does the retry report the truth?

Real upload code (current), emulated lcd_f15_gif16.bin (re/review/fable2_emu_panel.py),
bytes after the slip fed one at a time with a 1 s frame watchdog, as in
re/review/fable2_lost_byte.py. Nothing here talks to hardware.

  python3 -I -B opus4_end_lost_byte.py
"""
import sys
from pathlib import Path

ROOT = Path("/home/user/aorus-lcd")
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "re/review"))
import fable2_emu_panel as E                        # noqa: E402
import fable2_run_uploads as R                      # noqa: E402
from fable2_emu_panel import P                      # noqa: E402
from aorus_lcd.panel import Panel                   # noqa: E402
from aorus_lcd.transport import TransportError      # noqa: E402

FRAME_WATCHDOG = 1.0


class LosesAByteOfEnd(E.EmulatedPanel):
    def __init__(self, lost_index, **kw):
        super().__init__(**kw)
        self.lost_index, self.slipped, self.partial_since = lost_index, False, None

    def advance(self, seconds):
        super().advance(seconds)
        if self.partial_since is not None and self.now - self.partial_since > FRAME_WATCHDOG:
            self.b.w(E.RX_INDEX, 2, 0)
            self.partial_since = None

    def write(self, address, data):
        data = bytes(data)
        is_end = data[0] == P.OP_UPLOAD_MARK and data[1:5] == P.MAGIC and data[5] == 2
        if is_end and not self.slipped:
            self.slipped, data = True, data[:self.lost_index] + data[self.lost_index + 1:]
        if not self.slipped:
            return super().write(address, data)
        self.advance(E.FRAME_SECONDS)
        self.writes.append(data)
        self.reply_ready = False
        for byte in data:
            index = self.r(E.RX_INDEX, 2)
            self.b.w(E.FRAME_BUF + index, 1, byte)
            self.b.w(E.RX_INDEX, 2, index + 1)
            self._parser()
            self._save_config_if_asked()
        self.partial_since = self.now if self.r(E.RX_INDEX, 2) else None


def main():
    upload = P.gif_upload([bytes(P.FRAME_BYTES)] * 300, 100)       # 2 sectors
    for lost_index, what in ((200, "a padding byte"), (3, "a magic byte"), (5, "the END byte")):
        emulated = LosesAByteOfEnd(lost_index)
        panel = Panel(emulated, lock=R.LOCK, sleep=emulated.sleep, clock=emulated.clock)
        lines = []
        try:
            panel.upload(upload, two_pass=True, log=lines.append)
            verdict = "ok"
        except TransportError as error:
            verdict = "FAILED: " + str(error).split(";")[0]
        s = emulated.state()
        print(f"== byte {lost_index} of F2 END lost ({what})")
        print(f"   code : {verdict}")
        print(f"   panel: bank {s['bank']} flags {s['flags']} latch {s['latch']} loading {s['loading']}; "
              f"programmed {len(emulated.programs)} of {len(P.chunks(upload.payload))} chunks")
        print("   log  :", *[line for line in lines if "bank query" in line], sep="\n     ")


if __name__ == "__main__":
    main()
