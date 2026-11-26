"""Fable review, round 2: the project's real upload code against the planned
firmware image (see fable2_emu_panel.py), healthy and with faults.

  python3 -I -B fable2_run_uploads.py [quick]

For each case it prints what the upload code concluded and what the emulated
panel really holds. "quick" leaves out the cases that send the whole song.
Nothing here talks to hardware; the wrapper script's log goes to a list.
"""
import importlib.util
import sys
import types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(HERE))

import fable2_emu_panel as E                        # noqa: E402
from fable2_emu_panel import EmulatedPanel, P       # noqa: E402

from aorus_lcd import config as C                   # noqa: E402
from aorus_lcd import content                       # noqa: E402
from aorus_lcd.panel import BusLock, Panel          # noqa: E402
from aorus_lcd.transport import TransportError      # noqa: E402

LOCK = BusLock("fable2-emulation")                  # not the real tool's lock


def wrapper_script(emulated):
    """local/upload_twopass.py with its pauses running on the emulated panel's clock."""
    spec = importlib.util.spec_from_file_location("upload_twopass", ROOT / "local/upload_twopass.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.time = types.SimpleNamespace(sleep=emulated.sleep)
    return module


def gif(name):
    return content.build(C.ContentConfig(type="gif", source=str(ROOT / "media" / name)))


def run(upload, through_script=True, **faults):
    """Returns (emulated panel, verdict, log lines)."""
    emulated = EmulatedPanel(**faults)
    panel = Panel(emulated, lock=LOCK, sleep=emulated.sleep, clock=emulated.clock)
    lines = []
    if through_script:
        code = wrapper_script(emulated).upload_and_report(panel, upload, lines.append)
        verdict = f"exit {code}: {lines[-1]}"
    else:
        try:
            panel.upload(upload, two_pass=True, log=lines.append)
            verdict = "no error"
        except TransportError as error:
            verdict = f"TransportError: {error}"
    return emulated, verdict, lines


def truth(emulated, upload):
    """What the emulated panel really holds, in a few words."""
    chunks = P.chunks(upload.payload)
    state = emulated.state()
    whole = emulated.programmed() == b"".join(chunks)
    return (f"{len(emulated.erases)} erases, {len(emulated.programs)} of {len(chunks)} chunks programmed, "
            f"data {'identical' if whole else 'NOT the payload'}; F2 END sent {emulated.end_markers()}x; "
            f"bank {state['bank']} flags {state['flags']} raw mode {state['raw_mode']} upload mode {state['data_mode']} "
            f"count {state['count']} loading {state['loading']} demo latch {state['demo_latch']}; "
            f"restarts {emulated.restarts}; {emulated.now:.0f} s")


def show(title, upload, **options):
    emulated, verdict, lines = run(upload, **options)
    print(f"\n== {title}")
    print(f"   code says : {verdict}")
    print(f"   panel has : {truth(emulated, upload)}")
    return emulated, verdict, lines


def lose(opcode, occurrence=1, also=lambda frame: True):
    """A lose_frame fault: the panel misses the n-th frame with this opcode."""
    seen = [0]

    def decide(_number, frame):
        if frame[0] == opcode and frame[1:5] == P.MAGIC and also(frame):
            seen[0] += 1
            return seen[0] == occurrence
        return False
    return decide


def main():
    quick = "quick" in sys.argv[1:]
    numbered = gif("numbered_300.gif")
    last = len(P.chunks(numbered.payload)) - 1
    print(f"numbered_300.gif: {len(numbered.payload)} B, {last + 1} chunks, "
          f"{P.erase_count(len(numbered.payload), 1)} sectors")

    for bank in (1, 2):
        _, _, lines = show(f"healthy panel, bank {bank} on screen", numbered, bank=bank)
        if bank == 1:
            print("   log:", *lines, sep="\n     ")

    show("the main loop is late once: chunk 100 is overwritten", numbered, late_after_chunk=100)
    show("the main loop is late after the chunk before the last", numbered, late_after_chunk=last - 1)
    show("the main loop is late after the last chunk (50 ms)", numbered, late_after_chunk=last)
    show("the panel rolls back by itself after chunk 1000 and runs the rest as commands", numbered,
         idle_after_chunk=1000)
    show("the panel rolls back by itself after the chunk before the last", numbered, idle_after_chunk=last - 1)
    for deaf in (0.0, 0.2, 0.4, 5.0):
        show(f"reset after 60 of 138 erases, deaf for {deaf} s", numbered, restart_after_erases=60, deaf=deaf)
    show("reset after the last erase, deaf for 0 s", numbered, restart_after_erases=138, deaf=0.0)
    for deaf in (0.0, 0.4):
        show(f"reset after data chunk 1000, deaf for {deaf} s", numbered, restart_after_chunk=1000, deaf=deaf)
    show("the panel misses the first F1 (erase header)", numbered,
         lose_frame=lose(P.OP_UPLOAD_HEADER, 1))
    show("the panel misses the quiet exit", numbered, lose_frame=lose(P.OP_UPLOAD_EXIT))
    show("the panel misses the erase query that would have answered idle (config save)", numbered,
         lose_frame=lose(P.OP_GET_FLASH_JOB, 16))
    show("the panel misses five erase queries in a row", numbered,
         lose_frame=lambda number, frame: frame[0] == P.OP_GET_FLASH_JOB and 14 <= number <= 30)
    show("the panel misses the second F1 (no erase): the data runs as commands", numbered,
         lose_frame=lose(P.OP_UPLOAD_HEADER, 2))
    show("the panel misses the bank query before F2 END", numbered, lose_frame=lose(P.OP_GET_GIF_BANK, 2))
    show("the panel misses F2 END", numbered, lose_frame=lose(P.OP_UPLOAD_MARK, 1, lambda frame: frame[5] == 2))

    small = P.gif_upload([bytes(P.FRAME_BYTES)] * 300, 100)      # 2 sectors: under the "saw erasing" limit
    show("small upload (2 sectors), the panel misses the first F1", small, lose_frame=lose(P.OP_UPLOAD_HEADER, 1))
    show("small upload (2 sectors), healthy", small)

    if not quick:
        song = gif("badapple_full_2level.gif")
        print(f"\nbadapple_full_2level.gif: {len(song.payload)} B, {len(P.chunks(song.payload))} chunks")
        _, _, lines = show("the whole song, healthy panel", song)
        print("   log tail:", *lines[-9:], sep="\n     ")
        show("the whole song, chunk 15000 overwritten", song, late_after_chunk=15000)
        for chunk in (80, 1700, 14560):
            show(f"the whole song, the panel rolls back after chunk {chunk}, the rest runs as commands", song,
                 idle_after_chunk=chunk)


if __name__ == "__main__":
    main()
