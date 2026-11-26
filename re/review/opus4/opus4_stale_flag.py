"""Opus 4 review of the round-2 fixes: what the "short erase must be seen if
the new bank was already flagged" rule does to HEALTHY uploads.

Real upload code (current, or the pre-edit copy in old_code/), the emulated
lcd_f15_gif16.bin of re/review/fable2_emu_panel.py. Nothing here talks to
hardware.

  python3 -I -B opus4_stale_flag.py current|old [sectors ...]

For each size: attempt A loses the bank query before F2 END (the panel took
every chunk; no F2 END; both bank flags stay 1). Attempts B and C are then
healthy (no fault at all). Attempt D is a healthy 70-sector upload, E a
healthy upload of the first size again.
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path("/home/user/aorus-lcd")
REVIEW = ROOT / "re/review"
sys.dont_write_bytecode = True
which = sys.argv[1] if len(sys.argv) > 1 else "current"
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE / "old_code" if which == "old" else ROOT))
import aorus_lcd.panel as PANEL                     # noqa: E402  (imported first: this copy is the one used)
from aorus_lcd import protocol as P                 # noqa: E402

sys.path.insert(0, str(REVIEW))
import fable2_emu_panel as E                        # noqa: E402
import fable2_run_uploads as R                      # noqa: E402
from aorus_lcd.transport import TransportError      # noqa: E402

expected = HERE / "old_code" if which == "old" else ROOT
assert Path(PANEL.__file__).resolve().parent.parent == expected, PANEL.__file__


def upload_of(sectors):
    payload = bytes(max(1, (sectors - 1) * 4096 - 1))
    upload = P.Upload("gif", P.FB_GIF, P.MODE_GIF, payload, flag=2, nframes=3, delay_ms=100)
    assert P.erase_count(len(payload), P.ERASE_SECTOR) == sectors, P.erase_count(len(payload), 1)
    return upload


def attempt(name, emulated, panel, upload, lose_frame=None):
    emulated.lose_frame = lose_frame or (lambda number, frame: False)
    lines = []
    erases, programs, ends = len(emulated.erases), len(emulated.programs), emulated.end_markers()
    try:
        panel.upload(upload, two_pass=True, log=lines.append)
        verdict = "ok"
    except TransportError as error:
        verdict = "FAILED: " + str(error).split(";")[0]
    s = emulated.state()
    polls = [line for line in lines if line.startswith("erase query")]
    print(f"  {name:34s} code: {verdict}")
    print(f"  {'':34s} panel: {len(emulated.erases) - erases} erases, {len(emulated.programs) - programs} programs, "
          f"F2 END {emulated.end_markers() - ends}x, bank {s['bank']} flags {s['flags']} count {s['count']}; "
          f"first erase poll: {polls[0].split(': ')[1] if polls else '-'}")
    return verdict


def main():
    sizes = [int(a) for a in sys.argv[2:]] or [2, 20, 26, 30, 50]
    print(f"code: {PANEL.__file__}")
    for sectors in sizes:
        upload = upload_of(sectors)
        print(f"== {sectors} sectors ({len(upload.payload)} B)")
        emulated = E.EmulatedPanel()
        panel = PANEL.Panel(emulated, lock=R.LOCK, sleep=emulated.sleep, clock=emulated.clock)
        attempt("A: bank query before END lost", emulated, panel, upload, R.lose(P.OP_GET_GIF_BANK, 2))
        attempt("B: healthy", emulated, panel, upload)
        attempt("C: healthy again", emulated, panel, upload)
        attempt("D: healthy, 70 sectors", emulated, panel, upload_of(70))
        attempt("E: healthy, first size again", emulated, panel, upload)


if __name__ == "__main__":
    main()
