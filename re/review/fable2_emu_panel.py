"""Fable review, round 2: the planned firmware image as a bus transport.

`EmulatedPanel` is a Transport whose far end is lcd_f15_gif16.bin running in
Unicorn: every 256-byte write goes through the firmware's own I2C parser
(0x7db8) and its upload worker (0xcfd4) runs in simulated time between frames.
Only the SPI flash leaves are stubbed. The project's real upload code
(aorus_lcd.panel.TwoPassUpload, local/upload_twopass.py) can then be run
against it, with faults injected on the panel's side.

Nothing here talks to hardware.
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

from aorus_lcd import protocol as P                 # noqa: E402
from aorus_lcd.transport import LCD_ADDRESS, Transport, TransportError   # noqa: E402
from emu_drawpath import Board, boot_ram            # noqa: E402

IMAGE = (ROOT / "re/patch/out/lcd_f15_gif16.bin").read_bytes()

FRAME_BUF, RX_INDEX, REPLY = 0x2000250C, 0x20000324, 0x2000033C
DATA_MODE, PHASE, ERASES_LEFT, CHUNKS_LEFT = 0x20000321, 0x20000307, 0x20000316, 0x20000318
BASE_ADDR, OFFSET, IDLE_MS, THRESHOLD = 0x2000030C, 0x20000310, 0x200000A8, 0x20000308
RAW_MODE, BANK, FLAG_1, FLAG_2 = 0x2000001F, 0x20000029, 0x2000002A, 0x2000002B
COUNT, DELAY, FRAME_BYTE, LATCH, LOADING = 0x20000076, 0x20000028, 0x20000021, 0x20000057, 0x20000042
SAVE_REQUEST, GIF_VALID, DEMO_LATCH = 0x2000004F, 0x20000055, 0x2000001D
SAVED = ((RAW_MODE, 1), (BANK, 1), (FLAG_1, 1), (FLAG_2, 1), (COUNT, 2), (DELAY, 1), (GIF_VALID, 1))

ERASE_SECONDS, PROGRAM_SECONDS, FRAME_SECONDS = 0.030, 0.001, 0.0065
DEAF_AFTER_RESET, BOOT_ANIMATION = 0.4, 3.5
_BOOT = {}


def boot(image):
    if image not in _BOOT:
        _BOOT[image] = boot_ram(image)
    return _BOOT[image]


class EmulatedPanel(Transport):
    """The firmware in GIF mode, playing `bank`, with a 239-frame GIF.

    Faults (all off by default):
      late_after_chunk     the main loop is 50 ms late after this data chunk (the next one overwrites it)
      idle_after_chunk     after this data chunk the idle limit passes (the panel rolls back by itself)
      restart_after_erases the chip resets when this many sectors are erased
      restart_after_chunk  the chip resets after this data chunk
      deaf                 seconds a reset chip does not answer on the bus
      lose_frame           called with (number, frame); True = the panel misses that frame (a lost byte)
    """
    name = "emulated firmware"

    def __init__(self, bank=1, image=IMAGE, late_after_chunk=None, idle_after_chunk=None,
                 restart_after_erases=None, restart_after_chunk=None, deaf=DEAF_AFTER_RESET, lose_frame=None):
        self.image = image
        b = self.b = Board(image)
        b.uc.mem_write(0x20000000, boot(image))
        self.erases, self.programs, self.writes, self.restarts = [], [], [], 0
        b.stub(0xB49C, lambda *a: 1)
        b.stub(0xB910, lambda addr, *a: self.erases.append(addr) or 1)
        b.stub(0xB4D0, lambda addr, *a: self.erases.append(("64K", addr)) or 1)
        b.stub(0xB6CC, self._program)
        b.stub(0x9330, self._i2c_interrupt_enable)
        b.stub(0xC370, lambda *a: 0)
        for address, size, value in ((RAW_MODE, 1, 6), (BANK, 1, bank), (FLAG_1, 1, 1 if bank == 1 else 2),
                                     (FLAG_2, 1, 2 if bank == 1 else 1), (COUNT, 2, 239), (DELAY, 1, 101),
                                     (GIF_VALID, 1, 1)):
            b.w(address, size, value)
        self.saved_config = self._config()
        self.now = self.deaf_until = self.blocked_until = 0.0
        self.reply_ready = False
        self.chunks_seen = 0
        self.late_after_chunk, self.idle_after_chunk = late_after_chunk, idle_after_chunk
        self.restart_after_erases, self.restart_after_chunk = restart_after_erases, restart_after_chunk
        self.deaf, self.lose_frame = deaf, lose_frame or (lambda number, frame: False)

    # -- the firmware -----------------------------------------------------------------
    def _program(self, buf, addr, length, _r3):
        self.programs.append((addr, bytes(self.b.uc.mem_read(buf, length))))
        return 1

    def _i2c_interrupt_enable(self, _i2c, flags, on, _r3):
        if flags == 0x20000 and on == 1:               # transmit interrupt on: a reply was queued
            self.reply_ready = True
        return 0

    def _config(self):
        return [self.b.r(address, size) for address, size in SAVED]

    def r(self, address, size=1):
        return self.b.r(address, size)

    def _parser(self):
        self.b.call(0x7DB8, sp=0x20003A00)

    def _worker(self):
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

    def _save_config_if_asked(self):
        """The main loop saves the config when a handler asks for it."""
        if self.r(SAVE_REQUEST):
            self.b.w(SAVE_REQUEST, 1, 0)
            self.saved_config = self._config()

    def restart(self):
        """A chip reset: RAM as start-up leaves it, then the saved config."""
        self.restarts += 1
        self.b.uc.mem_write(0x20000000, boot(self.image))
        for (address, size), value in zip(SAVED, self.saved_config):
            self.b.w(address, size, value)
        self.deaf_until = self.now + self.deaf
        self.blocked_until = self.deaf_until + BOOT_ANIMATION      # the main loop only plays the animation
        self.reply_ready = False

    def advance(self, seconds):
        """Let the main loop run for `seconds` of simulated time."""
        end = self.now + seconds
        while self.now < end:
            if self.now < self.blocked_until:
                self.now = min(end, self.blocked_until)
                continue
            phase = self.r(PHASE)
            if phase == 1:
                erased = len(self.erases)
                self._worker()
                self.now += ERASE_SECONDS if len(self.erases) > erased else 0.001
                if self.restart_after_erases is not None and len(self.erases) >= self.restart_after_erases:
                    self.restart_after_erases = None
                    self.restart()
            elif phase == 2:
                self._worker()
                self.now += PROGRAM_SECONDS
            else:
                step = min(end - self.now, 0.05)
                self.now += step
                self.b.w(IDLE_MS, 4, self.r(IDLE_MS, 4) + round(step * 1000) if self.r(DATA_MODE) == 1 else 0)
                self._worker()                          # the idle gate (rollback)
            self._save_config_if_asked()

    # -- the bus ----------------------------------------------------------------------
    def write(self, address, data):
        data = bytes(data)
        self.check(address, len(data))
        assert address == LCD_ADDRESS and len(data) == 256
        if self.now < self.deaf_until:
            self.now += 0.001
            raise TransportError("NACK (the chip is restarting)")
        self.advance(FRAME_SECONDS)
        if self.now < self.deaf_until:
            raise TransportError("NACK (the chip restarted during the frame)")
        number = len(self.writes)
        self.writes.append(data)
        self.reply_ready = False
        if self.lose_frame(number, data):
            return
        is_chunk = data[1:5] != P.MAGIC                 # the host sends only data chunks without the magic
        if is_chunk:                                    # one parser call, after the last byte (the parser acts
                                                        # only on a full frame unless it starts 40 CB 55 AC 38)
            self.b.uc.mem_write(FRAME_BUF, data)
            self.b.w(RX_INDEX, 2, 256)
            self._parser()
            self._after_chunk()
        else:                                           # as the interrupt does: after every byte
            for byte in data:
                index = self.r(RX_INDEX, 2)
                self.b.w(FRAME_BUF + index, 1, byte)
                self.b.w(RX_INDEX, 2, index + 1)
                self._parser()
        self._save_config_if_asked()

    def _after_chunk(self):
        number, self.chunks_seen = self.chunks_seen, self.chunks_seen + 1
        if number == self.late_after_chunk:
            self.blocked_until = self.now + 0.05
        if number == self.idle_after_chunk:
            self.advance(PROGRAM_SECONDS * 3)
            self.b.w(IDLE_MS, 4, self.r(THRESHOLD, 4))
            self.advance(0.002)
        if number == self.restart_after_chunk:
            self.restart()

    def read(self, address, length):
        self.check(address, length, write=False)
        self.advance(0.0005)
        if self.now < self.deaf_until:
            raise TransportError("NACK (the chip is restarting)")
        if not self.reply_ready:
            raise TransportError("timeout (the panel has no reply to send)")
        self.reply_ready = False
        return bytes(self.b.uc.mem_read(REPLY, length))

    def ping(self, address):
        return address == LCD_ADDRESS and self.now >= self.deaf_until

    # -- simulated time for Panel(sleep=..., clock=...) ---------------------------------
    def sleep(self, seconds):
        self.advance(seconds)

    def clock(self):
        return self.now

    # -- what the tests look at -------------------------------------------------------
    def state(self):
        return {"data_mode": self.r(DATA_MODE), "phase": self.r(PHASE), "chunks_left": self.r(CHUNKS_LEFT, 4),
                "raw_mode": self.r(RAW_MODE), "bank": self.r(BANK), "flags": (self.r(FLAG_1), self.r(FLAG_2)),
                "count": self.r(COUNT, 2), "delay": self.r(DELAY), "latch": self.r(LATCH),
                "loading": self.r(LOADING), "demo_latch": self.r(DEMO_LATCH)}

    def end_markers(self):
        return sum(frame[:6] == P.upload_marker(False)[:6] for frame in self.writes)

    def programmed(self):
        return b"".join(data for _, data in self.programs)
