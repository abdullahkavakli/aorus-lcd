"""Opus 4 review: a prototype of the smallest fix I would make for the
stale-flag regression, tried against the emulated lcd_f15_gif16.bin. NOT the
project's code; the project's files are not changed.

Idea: when the bank this upload goes into is already flagged as filled and
the upload's own erase is short enough to be over before the first poll, the
erase-pass F1 declares a payload of ERASE_SURELY_SEEN_ABOVE sectors, so the
erase is still running at the first poll. The data-pass F1 is unchanged, so
the panel still expects exactly the upload's chunks. In every other case the
F1 headers are the ones tested on hardware.

  python3 -I -B opus4_fix_prototype.py
"""
import sys
from pathlib import Path

ROOT = Path("/home/user/aorus-lcd")
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "re/review"))
import aorus_lcd.panel as PANEL                     # noqa: E402
import fable2_emu_panel as E                        # noqa: E402
import fable2_run_uploads as R                      # noqa: E402
from fable2_emu_panel import P                      # noqa: E402
from aorus_lcd.transport import TransportError      # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from opus4_stale_flag import upload_of              # noqa: E402


class Prototype(PANEL.TwoPassUpload):
    def erase_header(self):
        """The F1 of the erase pass, and how many sectors it erases."""
        if self.sectors > self.ERASE_SURELY_SEEN_ABOVE or not self.new_bank_is_filled(self.bank_before):
            return self.upload.header(), self.sectors
        length = self.ERASE_SURELY_SEEN_ABOVE * P.ERASE_UNIT[P.ERASE_SECTOR]
        u = self.upload
        header = P.upload_header(u.fb_addr, length, u.flag, u.nframes, u.delay_ms, u.erase_mode)
        return header, P.erase_count(length, u.erase_mode)

    def erase_pass(self):
        header, self.erase_sectors = self.erase_header()
        self.write(P.upload_marker(True), P.PACE_BEGIN, "F2 BEGIN")
        self.first_header_sent = True
        started = self.panel.clock()
        self.write(header, P.PACE_EXIT, f"F1 with {self.erase_sectors} sector erases")
        self.write(P.upload_quiet_exit(), P.PACE_QUERY, "quiet exit")
        self.sectors, own = self.erase_sectors, self.sectors      # the poll budget and the rule use the erase
        try:
            self.wait_until_erased()
        finally:
            self.sectors = own
        self.log(f"erase finished in at most {self.panel.clock() - started:.1f} s")

    def erase_must_be_seen(self):
        return self.erase_sectors > self.ERASE_SURELY_SEEN_ABOVE or self.new_bank_is_filled(self.bank_before)


PANEL.TwoPassUpload = Prototype


def attempt(name, emulated, panel, upload, lose_frame=None):
    emulated.lose_frame = lose_frame or (lambda number, frame: False)
    erases, programs, first = len(emulated.erases), len(emulated.programs), len(emulated.writes)
    try:
        panel.upload(upload, two_pass=True)
        verdict = "ok"
    except TransportError as error:
        verdict = "FAILED: " + str(error).split(";")[0]
    s = emulated.state()
    headers = [w for w in emulated.writes[first:] if w[0] == P.OP_UPLOAD_HEADER and w[1:5] == P.MAGIC]
    same = len(headers) == 2 and headers[0][:17] == headers[1][:17] and headers[0][18:] == headers[1][18:]
    print(f"  {name:44s} code: {verdict}")
    print(f"  {'':44s} panel: {len(emulated.erases) - erases} erases, {len(emulated.programs) - programs} "
          f"programs, bank {s['bank']} flags {s['flags']}; the two F1 identical but byte 17: {same}")


def main():
    for sectors in (2, 20, 50):
        upload = upload_of(sectors)
        print(f"== {sectors} sectors")
        emulated = E.EmulatedPanel()
        panel = PANEL.Panel(emulated, lock=R.LOCK, sleep=emulated.sleep, clock=emulated.clock)
        attempt("healthy, flags normal", emulated, panel, upload)
        attempt("bank query before END lost (leaves 1, 1)", emulated, panel, upload, R.lose(P.OP_GET_GIF_BANK, 2))
        attempt("healthy, after that", emulated, panel, upload)
        attempt("bank query before END lost again", emulated, panel, upload, R.lose(P.OP_GET_GIF_BANK, 2))
        attempt("panel misses the first F1 (finding 3)", emulated, panel, upload, R.lose(P.OP_UPLOAD_HEADER, 1))
        attempt("healthy, after that", emulated, panel, upload)


if __name__ == "__main__":
    main()
