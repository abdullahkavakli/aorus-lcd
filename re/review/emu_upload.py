"""Review check: feed the two-pass upload's frames, byte by byte, through the
firmware's own I2C parser (0x7db8, called the way the ISR calls it) and run
the main loop's upload worker (0xcfd4) between frames, with the SPI flash
leaves stubbed. Shows what state each host frame leaves. No hardware.

  python3 -I emu_upload.py
"""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from unicorn import UC_HOOK_CODE  # noqa: E402
from unicorn import arm_const as A  # noqa: E402

from aorus_lcd import protocol as P  # noqa: E402
from emu_drawpath import ORIG, Board, boot_ram  # noqa: E402

FRAME_BUF, IDX = 0x2000250C, 0x20000324
WATCH = {
    "data_mode": (0x20000321, 1), "phase": (0x20000307, 1), "erases_left": (0x20000316, 2),
    "chunks_left": (0x20000318, 4), "offset": (0x20000310, 4), "base": (0x2000030C, 4),
    "f1_b17": (0x20000314, 1), "idle": (0x200000A8, 4), "threshold": (0x20000308, 4),
    "loading": (0x20000042, 1), "saved_mode": (0x20000322, 1), "raw_mode": (0x2000001F, 1),
    "count": (0x20000076, 2), "saved_count": (0x2000007A, 2), "delay": (0x20000028, 1),
    "saved_delay": (0x20000078, 1), "selector": (0x20000029, 1), "S+0x2e": (0x2000003E, 1),
    "save_req": (0x2000004F, 1), "frame_byte": (0x20000021, 1), "gif_latch": (0x20000057, 1),
    "gif_ready_55": (0x20000055, 1),
}


class Panel:
    def __init__(self):
        self.ram = boot_ram(ORIG)
        b = self.b = Board(ORIG)
        b.uc.mem_write(0x20000000, self.ram)
        self.erases, self.programs = [], []
        b.stub(0xB49C, lambda *a: 1)
        b.stub(0xB910, lambda addr, *a: self.erases.append(("4K", addr)) or 1)
        b.stub(0xB4D0, lambda addr, *a: self.erases.append(("64K", addr)) or 1)
        b.stub(0xB6CC, lambda buf, addr, n, *a: self.programs.append((addr, bytes(b.uc.mem_read(buf, 8)))) or 1)
        b.stub(0x9330, lambda *a: 0)       # I2C interrupt enable for the reply
        b.stub(0xC370, lambda *a: 0)       # WDT feed
        self.reply = None
        # state after boot + first E3: GIF mode, bank 1 live
        b.w(0x2000001F, 1, 6)
        b.w(0x20000029, 1, 1)
        b.w(0x20000076, 2, 120)
        b.w(0x20000028, 1, 40)

    def state(self):
        return {k: self.b.r(a, n) for k, (a, n) in WATCH.items()}

    def frame(self, data):
        """The ISR stores each byte and calls the parser; the parser acts on the 256th."""
        b = self.b
        assert len(data) == 256
        for byte in data:
            idx = b.r(IDX, 2)
            b.w(FRAME_BUF + idx, 1, byte)
            b.w(IDX, 2, idx + 1)
            b.call(0x7DB8, sp=0x20003A00)
        q = bytes(b.uc.mem_read(0x2000033C, 4))
        self.reply = q

    def worker(self, passes=1):
        """Run the upload worker the way main's loop does (registers as in main)."""
        b, uc = self.b, self.b.uc
        for _ in range(passes):
            regs = {A.UC_ARM_REG_R4: 0, A.UC_ARM_REG_R6: 1, A.UC_ARM_REG_R7: 0x20000010,
                    A.UC_ARM_REG_R8: 0x2000030C, A.UC_ARM_REG_SB: 0x20000090,
                    A.UC_ARM_REG_SL: 0x0001A901, A.UC_ARM_REG_FP: 0x200001B0,
                    A.UC_ARM_REG_SP: 0x20003A00}
            for r, v in regs.items():
                uc.reg_write(r, v)
            stops = (0xCD06, 0xCD8E, 0xD15A)
            hit = []

            def stop(uc_, address, size, user):
                hit.append(address)
                uc_.emu_stop()
            hooks = [uc.hook_add(UC_HOOK_CODE, stop, begin=a, end=a) for a in stops]
            uc.emu_start(0xCFD4 | 1, 0, count=200000)
            for h in hooks:
                uc.hook_del(h)
            assert hit, "worker did not reach the loop top"
            if hit[0] == 0xD15A:
                raise RuntimeError("worker returned out of main")

    def tick_ms(self, ms):
        """The BFTM ISR's upload counters for `ms` milliseconds (only the idle counter)."""
        if self.b.r(0x20000321, 1) == 1:
            self.b.w(0x200000A8, 4, self.b.r(0x200000A8, 4) + ms)
        else:
            self.b.w(0x200000A8, 4, 0)


def show(label, panel, keys):
    s = panel.state()
    print(f"  {label:34s} " + ", ".join(f"{k}={s[k]:#x}" if k in ("base", "offset") else f"{k}={s[k]}"
                                          for k in keys))


def main():
    gif = P.Upload("gif", P.FB_GIF, P.MODE_GIF, bytes(range(256)) * 40, flag=2, nframes=3, delay_ms=100)
    chunks = P.chunks(gif.payload)
    print(f"payload {len(gif.payload)} B, {len(chunks)} chunks")
    p = Panel()
    keys = ["data_mode", "phase", "erases_left", "chunks_left", "base", "offset", "loading", "saved_mode",
            "raw_mode", "count", "saved_count", "delay", "saved_delay", "selector", "save_req", "frame_byte"]
    print("two-pass upload through the real parser + worker (old GIF: 120 frames, 40 ms; new: 3 frames, 100 ms)")
    show("initial", p, keys)
    p.frame(P.set_mode(P.MODE_GIF)); show("E5 gif", p, keys)
    p.frame(P.upload_marker(True)); show("F2 BEGIN", p, keys)
    p.frame(gif.header()); p.b.w(0x2000004F, 1, 0); show("F1 erase (save request cleared)", p, keys)
    p.worker(1); show("worker x1 (one erase step)", p, keys)
    p.frame(P.upload_quiet_exit()); show("quiet exit", p, keys)
    p.frame(P.query(P.OP_GET_FLASH_JOB)); print(f"  D7 reply during erase: {p.reply.hex(' ')}")
    p.worker(5); show("worker x5", p, keys)
    p.frame(P.query(P.OP_GET_FLASH_JOB)); print(f"  D7 reply after erase: {p.reply.hex(' ')}")
    p.b.w(0x2000004F, 1, 0)
    p.frame(P.upload_marker(True)); show("F2 BEGIN (pass 2)", p, keys)
    p.frame(gif.header(P.ERASE_NONE)); show("F1 no erase", p, keys)
    p.worker(3); show("worker x3 (nothing to erase)", p, keys)
    for c in chunks[:3]:
        p.frame(c); p.worker(1)
    show("3 chunks + worker", p, keys)
    print(f"  erases: {p.erases}")
    print(f"  programs: {[hex(a) for a, _ in p.programs]}")

    print("\nabort after pass 1 (quiet exit worked, the host gives up waiting): E5 is the next frame")
    p = Panel()
    p.frame(P.set_mode(P.MODE_GIF)); p.frame(P.upload_marker(True)); p.frame(gif.header())
    p.frame(P.upload_quiet_exit()); p.worker(5); p.frame(P.set_mode(P.MODE_GIF))
    show("after E5", p, ["data_mode", "phase", "loading", "raw_mode", "count", "delay", "selector",
                         "frame_byte", "gif_ready_55"])

    print("\npass 2 dies after a few chunks; the panel rolls back after the idle limit")
    p = Panel()
    p.frame(P.set_mode(P.MODE_GIF)); p.frame(P.upload_marker(True)); p.frame(gif.header())
    p.frame(P.upload_quiet_exit()); p.worker(5)
    p.frame(P.upload_marker(True)); p.frame(gif.header(P.ERASE_NONE))
    for c in chunks[:3]:
        p.frame(c); p.worker(1)
    p.tick_ms(30001); p.worker(1)
    show("after rollback", p, ["data_mode", "phase", "loading", "raw_mode", "count", "saved_count",
                               "delay", "saved_delay", "selector"])

    print("\nsingle-pass for comparison: the same death, same rollback")
    p = Panel()
    p.frame(P.set_mode(P.MODE_GIF)); p.frame(P.upload_marker(True)); p.frame(gif.header())
    p.worker(5)
    for c in chunks[:3]:
        p.frame(c); p.worker(1)
    p.tick_ms(30001); p.worker(1)
    show("after rollback", p, ["data_mode", "phase", "loading", "raw_mode", "count", "saved_count",
                               "delay", "saved_delay", "selector"])

    print("\na data chunk whose bytes 1..4 are CB 55 AC 38 (pass 2)")
    p = Panel()
    p.frame(P.set_mode(P.MODE_GIF)); p.frame(P.upload_marker(True)); p.frame(gif.header())
    p.frame(P.upload_quiet_exit()); p.worker(5)
    p.frame(P.upload_marker(True)); p.frame(gif.header(P.ERASE_NONE))
    p.frame(chunks[0]); p.worker(1)
    evil = bytes([0x00]) + P.MAGIC + bytes(251)
    p.frame(evil); print(f"  reply: {p.reply.hex(' ')}; idle={p.state()['idle']}")
    p.worker(1)
    show("next main-loop pass", p, ["data_mode", "phase", "loading", "chunks_left"])


if __name__ == "__main__":
    main()
