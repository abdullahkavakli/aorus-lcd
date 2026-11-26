"""Fable review: what a D8 query sent after the last data chunk, before F2 END,
would answer in a good upload, after a lost chunk and after the panel's own
rollback. Unicorn, the planned image. Nothing here talks to hardware.

  python3 -I -B fable_emu_before_end.py
"""
import sys
from pathlib import Path

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import fable_emu_upload as E                        # noqa: E402
from fable_emu_upload import P                      # noqa: E402


def data_pass(boot, upload, chunks, lose=None, rollback_after=None):
    p = E.Panel(boot, 1)
    p.frame(P.query(P.OP_GET_GIF_BANK))             # the script's pre-check ends with D8
    p.erase_pass(upload)
    while p.b.r(E.PHASE, 1) == 1:
        p.worker()
    p.begin_data_pass(upload)
    for number, chunk in enumerate(chunks):
        p.frame(chunk, per_byte=False)
        if number != lose:
            p.worker()
        if number == rollback_after:
            p.b.w(E.IDLE_MS, 4, 30001)
            p.worker()
    return p


def main():
    upload = P.gif_upload([bytes(P.FRAME_BYTES)] * 300, 100)       # 300 black frames, a few chunks
    chunks = P.chunks(upload.payload)
    boot = E.boot_ram(E.IMAGE)
    for label, options in (("good upload", {}), ("chunk 5 lost", {"lose": 5}),
                           ("rollback after chunk 5", {"rollback_after": 5})):
        p = data_pass(boot, upload, chunks, **options)
        before = p.state()
        reply = p.frame(P.query(P.OP_GET_GIF_BANK))
        print(f"{label:24s} {len(chunks)} chunks: before END data_mode {before['data_mode']}, "
              f"chunks_left {before['chunks_left']}, flags {before['flags']}; D8 before END -> {reply.hex(' ')}")
        p.worker()
        p.frame(P.upload_marker(False))
        after = p.state()
        print(f"{'':24s} after F2 END: bank {after['bank']}, flags {after['flags']}, raw mode {after['raw_mode']}, "
              f"D8 -> {p.frame(P.query(P.OP_GET_GIF_BANK)).hex(' ')}")


if __name__ == "__main__":
    main()
