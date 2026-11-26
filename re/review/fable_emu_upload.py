"""Fable review: run the planned upload (media/badapple_full_2level.gif, built
by the project's own code) through the I2C parser (0x7db8) and the upload
worker (0xcfd4) of the image planned for the panel (lcd_f15_gif16.bin), in
Unicorn. Only the SPI flash leaves are stubbed. Nothing here talks to hardware.

  python3 -I -B fable_emu_upload.py

It answers:
  A. Does the firmware erase and program exactly the payload, for 20,478 chunks
     and 1,280 sectors (counter widths, addresses, special-cased chunks)?
  B. What does one lost chunk look like to the host afterwards?
  C. What does F2 END do after the panel left upload mode by itself?
  D. Which reply bytes tell a restarted panel from one that did not restart?
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from unicorn import UC_HOOK_CODE                    # noqa: E402
from unicorn import arm_const as A                  # noqa: E402

from aorus_lcd import config as C                   # noqa: E402
from aorus_lcd import content                       # noqa: E402
from aorus_lcd import protocol as P                 # noqa: E402
from emu_drawpath import Board, boot_ram            # noqa: E402

IMAGE = (ROOT / "re/patch/out/lcd_f15_gif16.bin").read_bytes()
GIF = ROOT / "media/badapple_full_2level.gif"

FRAME_BUF, RX_INDEX, REPLY = 0x2000250C, 0x20000324, 0x2000033C
DATA_MODE, PHASE, ERASES_LEFT, CHUNKS_LEFT = 0x20000321, 0x20000307, 0x20000316, 0x20000318
BASE_ADDR, OFFSET, IDLE_MS = 0x2000030C, 0x20000310, 0x200000A8
RAW_MODE, BANK, FLAG_A, FLAG_B = 0x2000001F, 0x20000029, 0x2000002A, 0x2000002B
COUNT, DELAY, FRAME_BYTE, LATCH, LOADING = 0x20000076, 0x20000028, 0x20000021, 0x20000057, 0x20000042
OLD_COUNT, OLD_DELAY = 239, 101


class Panel:
    """The firmware after start-up, in GIF mode, playing bank `bank`."""

    def __init__(self, boot, bank=1):
        b = self.b = Board(IMAGE)
        b.uc.mem_write(0x20000000, boot)
        self.erases, self.programs = [], []
        b.stub(0xB49C, lambda *a: 1)                                   # chip select
        b.stub(0xB910, lambda addr, *a: self.erases.append(addr) or 1)  # 4 KB erase
        b.stub(0xB4D0, lambda addr, *a: self.erases.append(("64K", addr)) or 1)
        b.stub(0xB6CC, self._program)                                  # page program
        b.stub(0x9330, lambda *a: 0)                                   # I2C interrupt enable
        b.stub(0xC370, lambda *a: 0)                                   # watchdog feed
        b.w(RAW_MODE, 1, 6)
        b.w(BANK, 1, bank)
        b.w(FLAG_A, 1, 1 if bank == 1 else 2)
        b.w(FLAG_B, 1, 2 if bank == 1 else 1)
        b.w(COUNT, 2, OLD_COUNT)
        b.w(DELAY, 1, OLD_DELAY)

    def _program(self, buf, addr, length, _r3):
        self.programs.append((addr, bytes(self.b.uc.mem_read(buf, length))))
        return 1

    def frame(self, data, per_byte=True):
        """One 256-byte write. per_byte: the parser runs after every byte, as in
        the ISR. Otherwise it runs once, after the last byte."""
        b = self.b
        assert len(data) == 256
        if per_byte:
            for byte in data:
                index = b.r(RX_INDEX, 2)
                b.w(FRAME_BUF + index, 1, byte)
                b.w(RX_INDEX, 2, index + 1)
                b.call(0x7DB8, sp=0x20003A00)
        else:
            assert b.r(RX_INDEX, 2) == 0
            b.uc.mem_write(FRAME_BUF, data)
            b.w(RX_INDEX, 2, 256)
            b.call(0x7DB8, sp=0x20003A00)
        return bytes(b.uc.mem_read(REPLY, 4))

    def worker(self):
        """One pass of the main loop's upload worker, registers as main keeps them."""
        uc = self.b.uc
        for register, value in ((A.UC_ARM_REG_R4, 0), (A.UC_ARM_REG_R6, 1), (A.UC_ARM_REG_R7, 0x20000010),
                                (A.UC_ARM_REG_R8, 0x2000030C), (A.UC_ARM_REG_SB, 0x20000090),
                                (A.UC_ARM_REG_SL, 0x0001A901), (A.UC_ARM_REG_FP, 0x200001B0),
                                (A.UC_ARM_REG_SP, 0x20003A00)):
            uc.reg_write(register, value)
        reached = []

        def stop(uc_, address, _size, _user):
            reached.append(address)
            uc_.emu_stop()
        hooks = [uc.hook_add(UC_HOOK_CODE, stop, begin=a, end=a) for a in (0xCD06, 0xCD8E, 0xD15A)]
        uc.emu_start(0xCFD4 | 1, 0, count=200000)
        for hook in hooks:
            uc.hook_del(hook)
        assert reached and reached[0] != 0xD15A, f"worker ended at {reached}"

    def state(self):
        b = self.b
        return {"data_mode": b.r(DATA_MODE, 1), "phase": b.r(PHASE, 1), "erases_left": b.r(ERASES_LEFT, 2),
                "chunks_left": b.r(CHUNKS_LEFT, 4), "base": hex(b.r(BASE_ADDR, 4)), "offset": hex(b.r(OFFSET, 4)),
                "raw_mode": b.r(RAW_MODE, 1), "bank": b.r(BANK, 1), "flags": (b.r(FLAG_A, 1), b.r(FLAG_B, 1)),
                "count": b.r(COUNT, 2), "delay": b.r(DELAY, 1), "frame_byte": b.r(FRAME_BYTE, 1),
                "latch": b.r(LATCH, 1), "loading": b.r(LOADING, 1)}

    def erase_pass(self, upload):
        self.frame(P.set_loop([]))
        self.frame(P.set_mode(upload.mode))
        self.frame(P.upload_marker(True))
        self.frame(upload.header())
        self.frame(P.upload_quiet_exit())

    def begin_data_pass(self, upload):
        self.frame(P.upload_marker(True))
        self.frame(upload.header(P.ERASE_NONE))


def check_whole_upload(boot, upload, chunks):
    print("A. the whole upload, as upload_twopass.py sends it")
    for bank, base in ((1, 0x1000000), (2, 0)):
        p = Panel(boot, bank)
        p.erase_pass(upload)
        after_exit = p.state()
        assert after_exit["data_mode"] == 0 and after_exit["phase"] == 1, after_exit
        assert after_exit["erases_left"] == 1280 and after_exit["chunks_left"] == len(chunks), after_exit
        during = p.frame(P.query(P.OP_GET_FLASH_JOB))
        passes = 0
        while p.b.r(PHASE, 1) == 1:
            p.worker()
            passes += 1
        assert p.erases == [base + 0x1000 * n for n in range(1280)], "erase addresses"
        assert passes == 1281
        after = p.frame(P.query(P.OP_GET_FLASH_JOB))
        mode = p.frame(P.query(P.OP_GET_MODE))
        bank_reply = p.frame(P.query(P.OP_GET_GIF_BANK))
        erased_to = p.erases[-1] + 0x1000
        p.begin_data_pass(upload)
        assert p.state()["phase"] == 0 and p.state()["data_mode"] == 1
        for number, chunk in enumerate(chunks):
            p.frame(chunk, per_byte=number < 40 or number >= len(chunks) - 40)
            p.worker()
        end_state = p.state()
        assert end_state["data_mode"] == 0 and end_state["chunks_left"] == 0, end_state
        written = b"".join(data for _, data in p.programs)
        assert [addr for addr, _ in p.programs] == [base + 256 * n for n in range(len(chunks))], "program addresses"
        assert written == b"".join(chunks), "programmed data differs from the payload"
        assert p.programs[-1][0] + 256 <= erased_to, "programmed past the erased area"
        before_end = p.frame(P.query(P.OP_GET_FLASH_JOB))
        p.frame(P.upload_marker(False))
        final = p.state()
        assert final["bank"] == 3 - bank and final["frame_byte"] == 1 and final["latch"] == 0
        assert final["count"] == upload.nframes and final["delay"] == upload.delay_ms and final["raw_mode"] == 6
        print(f"   on-screen bank {bank}: 1280 erases {base:#x}..{erased_to - 1:#x}, {len(p.programs)} page programs "
              f"{base:#x}..{p.programs[-1][0] + 255:#x}, data identical to the payload")
        print(f"     D7 during erase {during.hex(' ')}, after {after.hex(' ')}; DE {mode.hex(' ')}; "
              f"D8 after erase {bank_reply.hex(' ')}; D7 before F2 END {before_end.hex(' ')}")
        print(f"     after F2 END: {final}")


def check_lost_chunk(boot, upload, chunks):
    print("B. one chunk overwritten in the staging buffer before the worker ran (chunk 100 lost)")
    p = Panel(boot, 1)
    p.erase_pass(upload)
    while p.b.r(PHASE, 1) == 1:
        p.worker()
    p.begin_data_pass(upload)
    for number, chunk in enumerate(chunks[:400]):
        p.frame(chunk, per_byte=False)
        if number != 100:
            p.worker()
    sent = 400
    state = p.state()
    print(f"   after {sent} chunks: {len(p.programs)} page programs, chunks_left {state['chunks_left']} "
          f"(host thinks {len(chunks) - sent}), data_mode {state['data_mode']}")
    # fast-forward: pretend the rest arrived, leaving the firmware one chunk short
    p.b.w(CHUNKS_LEFT, 4, 1)
    q = Panel(boot, 1)
    q.b.uc.mem_write(0x20000000, bytes(p.b.uc.mem_read(0x20000000, 0x4000)))
    reply = q.frame(P.query(P.OP_GET_FLASH_JOB))
    q.worker()
    print(f"   a D7 query sent instead of F2 END: reply {reply.hex(' ')} (D6 = still in upload mode); "
          f"next worker pass: {q.state()}")
    p.frame(P.upload_marker(False))
    print(f"   F2 END sent as the script does: {p.state()}")


def check_end_after_rollback(boot, upload, chunks):
    print("C. the panel leaves upload mode by itself after 3 chunks (idle rollback); the host sends F2 END later")
    p = Panel(boot, 1)
    p.erase_pass(upload)
    while p.b.r(PHASE, 1) == 1:
        p.worker()
    p.begin_data_pass(upload)
    for chunk in chunks[:3]:
        p.frame(chunk, per_byte=False)
        p.worker()
    p.b.w(IDLE_MS, 4, 30001)
    p.worker()
    print(f"   after the rollback: {p.state()}")
    p.frame(P.upload_marker(False))
    print(f"   after F2 END in command mode: {p.state()}")


def check_restart_marker(boot, upload):
    print("D. reply bytes before and after a restart")
    p = Panel(boot, 2)
    bank = p.frame(P.query(P.OP_GET_GIF_BANK))
    p.erase_pass(upload)
    polls = [p.frame(P.query(P.OP_GET_FLASH_JOB)) for _ in range(2)]
    for _ in range(5):
        p.worker()
    polls.append(p.frame(P.query(P.OP_GET_FLASH_JOB)))
    print(f"   no restart: D8 {bank.hex(' ')}, then D7 polls {[r.hex(' ') for r in polls]}")
    # a restart: RAM as start-up leaves it, config applied with the values F1 saved (GIF mode, same bank)
    r = Panel(boot, 2)
    first = r.frame(P.query(P.OP_GET_FLASH_JOB))
    mode = r.frame(P.query(P.OP_GET_MODE))
    print(f"   restarted, config says GIF mode: first D7 {first.hex(' ')}; DE {mode.hex(' ')} "
          f"(mode {P.parse_mode(mode)[0]}) until the boot animation ends")


def main():
    upload = content.build(C.ContentConfig(type="gif", source=str(GIF)))
    chunks = P.chunks(upload.payload)
    print(f"payload {len(upload.payload)} B, {upload.nframes} frames, {upload.delay_ms} ms, {len(chunks)} chunks")
    boot = boot_ram(IMAGE)
    check_restart_marker(boot, upload)
    check_end_after_rollback(boot, upload, chunks)
    check_lost_chunk(boot, upload, chunks)
    check_whole_upload(boot, upload, chunks)
    print("done")


if __name__ == "__main__":
    main()
