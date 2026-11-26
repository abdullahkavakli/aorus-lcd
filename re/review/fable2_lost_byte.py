"""Fable review, round 2: one byte of one data chunk is lost on the panel's
side (the I2C interrupt was late), so every later frame is shifted by a byte.
What do the upload code's checks make of it, and what if the bank query before
F2 END were simply repeated?

  python3 -I -B fable2_lost_byte.py

The real upload code runs against the emulated firmware (fable2_emu_panel.py),
with every byte after the slip fed through the parser one at a time, as the
interrupt does. Nothing here talks to hardware.
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fable2_emu_panel as E                        # noqa: E402
import fable2_run_uploads as R                      # noqa: E402
from fable2_emu_panel import P                      # noqa: E402

from aorus_lcd.panel import Panel, TwoPassUpload    # noqa: E402
from aorus_lcd.transport import TransportError      # noqa: E402

FRAME_WATCHDOG = 1.0        # seconds: the main loop drops a frame that stays incomplete this long


class LosesOneByte(E.EmulatedPanel):
    """The panel misses one byte of data chunk `slip_at_chunk`."""

    def __init__(self, slip_at_chunk):
        super().__init__()
        self.slip_at_chunk, self.slipped, self.partial_since = slip_at_chunk, False, None

    def advance(self, seconds):
        super().advance(seconds)
        if self.partial_since is not None and self.now - self.partial_since > FRAME_WATCHDOG:
            self.b.w(E.RX_INDEX, 2, 0)                  # the frame watchdog
            self.partial_since = None

    def write(self, address, data):
        data = bytes(data)
        is_chunk = data[1:5] != P.MAGIC
        if is_chunk and not self.slipped and self.chunks_seen == self.slip_at_chunk:
            self.slipped, data = True, data[:100] + data[101:]
        if not self.slipped:
            return super().write(address, data)
        self.advance(E.FRAME_SECONDS)
        self.writes.append(data)
        self.reply_ready = False
        self.chunks_seen += is_chunk
        for byte in data:
            index = self.r(E.RX_INDEX, 2)
            self.b.w(E.FRAME_BUF + index, 1, byte)
            self.b.w(E.RX_INDEX, 2, index + 1)
            self._parser()
            self._save_config_if_asked()
        self.partial_since = self.now if self.r(E.RX_INDEX, 2) else None


class RepeatsTheBankQuery(TwoPassUpload):
    """NOT the project's code: the same upload, but a bank query that gets no
    answer is repeated once after 1.5 s, to see what that would do."""

    def gif_bank_reply(self, when):
        try:
            return super().gif_bank_reply(when)
        except TransportError as error:
            self.log(f"GIF bank query {when} failed ({error}); repeated")
            self.panel.sleep(1.5)
            return super().gif_bank_reply(when)


def run(upload, slip_at_chunk, job_class=None):
    emulated = LosesOneByte(slip_at_chunk)
    panel = Panel(emulated, lock=R.LOCK, sleep=emulated.sleep, clock=emulated.clock)
    lines = []
    try:
        if job_class is None:
            panel.upload(upload, two_pass=True, log=lines.append)
        else:
            panel.set_mode(upload.mode)
            job_class(panel, upload, log=lines.append).run(upload.mode)
        verdict = "no error: the upload counts as good"
    except TransportError as error:
        verdict = f"TransportError: {str(error).split(';')[0]}"
    return emulated, verdict, lines


def main():
    upload = R.gif("numbered_300.gif")
    chunks = P.chunks(upload.payload)
    slip = len(chunks) - 60
    for title, job_class in (("the project's code", None),
                             ("with the bank query repeated once (not the project's code)", RepeatsTheBankQuery)):
        emulated, verdict, lines = run(upload, slip, job_class)
        print(f"== byte 100 of chunk {slip} lost; {title}")
        print(f"   code says : {verdict}")
        print(f"   panel has : {R.truth(emulated, upload)}")
        print("   log tail  :", *lines[-4:], sep="\n     ")


if __name__ == "__main__":
    main()
