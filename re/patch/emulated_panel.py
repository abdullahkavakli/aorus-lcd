"""The LCD panel's firmware running in a Cortex-M3 emulator (Unicorn), as a bus device
with a screen. For tests; nothing here talks to the hardware.

  panel = EmulatedPanel(image)     # the image's start-up code and main init have run
  panel.write(frame)               # 256 bytes, byte by byte through its I2C interrupt
  reply = panel.read(4)            # through the same interrupt
  panel.run(ticks=10)              # 1 ms ticks: its timer interrupt, then one main-loop pass
  panel.lcd.picture()              # the visible 320x170 pixels as RGB565 values

What runs is the image's own code: start-up, main init, the main loop, both interrupts,
the command parser and every display path. What is replaced, because it is hardware:
  * the SPI flash chips: the leaf routines that talk to them read `flash` (one bytearray
    per chip) and record erases and page programs;
  * the internal flash: the config page is read from emulated memory at 0xF800, and a
    config save (0xc908) copies the 1 KB block there and is recorded;
  * busy-wait delays (0xc986) return at once;
  * the LCD bus: writes land in `Lcd`, an emulated ST7789;
  * other peripherals are plain memory. An interrupt is run as a call on the main stack,
    below an 8-word exception frame, with every register saved and restored around it.

What it does not model, so what its results do not show:
  * interrupts arrive only between main-loop passes, never inside a draw or a fallback;
  * of the interrupt enables only the I2C transmit-empty one (a reply's bytes after the
    first need it); the watchdog does not run;
  * the bootloader: 0x0-0xFFF reads as zeros;
  * 64 KB of RAM are mapped where the chip has 16 KB;
  * the CPU stall of a config save (about 9 ms) and the byte the I2C interrupt then drops;
  * the bus speed and the LCD's own timing.
"""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "tools"))

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_WRITE,             # noqa: E402
                     UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn import arm_const as A                                                 # noqa: E402

# ---- firmware addresses (F1.4 and F1.5 alike; README.md, f15-btop; re/f14/REPORT.md) ------
START_UP, MAIN, MAIN_LOOP = 0x11FC, 0xCB54, 0xCD06
TIMER_INTERRUPT, I2C_INTERRUPT = 0x181C, 0x7C80
STACK_TOP = 0x20003B10
CONFIG_PAGE = 0xF800
DELAY_MS = 0xC986
CONFIG_WRITE = 0xC908                     # r0 = 256 words in RAM, r1 = flash address
SPI_CHIP_SELECT, SPI_READ, SPI_DMA_READ, SPI_DMA_WAIT = 0xB49C, 0xB54C, 0xB760, 0xB9C4
SPI_COMMAND, SPI_BYTE = 0xB6A0, 0xB990
SPI_ERASE_4K, SPI_ERASE_64K, SPI_PROGRAM = 0xB910, 0xB4D0, 0xB6CC
FMC_CHIP_ID = 0x40080180                  # the RLE decoder checks its top half (0xca2e)
CHIP_ID_EXPECTED = 0x03760000
I2C1 = 0x40049000
I2C_INTERRUPT_ENABLE, I2C_STATUS, I2C_DATA = I2C1 + 0x04, I2C1 + 0x0C, I2C1 + 0x18
TX_EMPTY_INTERRUPT = 0x20000              # switched on by a query handler (0x9330), off when its reply is sent
I2C_ADDRESSED_FOR_WRITE, I2C_BYTE_RECEIVED = 0x00080004, 0x00090000
I2C_ADDRESSED_FOR_READ, I2C_TRANSMIT_EMPTY, I2C_READ_DONE = 0x002A0004, 0x002A0000, 0x00000202
LCD_COMMAND, LCD_DATA = 0x60000000, 0x60000002

# ---- RAM (S = 0x20000010, the display state block) ----------------------------------------
RAW_MODE, FLASH_CHIP = 0x2000001F, 0x20000020
FRAME_DELAY, GIF_BANK = 0x20000028, 0x20000029
GIF_VALID, GIF_LATCH = 0x20000055, 0x20000057
FRAME_COUNT = 0x20000076
DEMO_LATCH = 0x2000001D
GIF_CHIP = 2                              # FLASH_CHIP value of the GIF chip (PD1)

RETURN_TRAP = 0x0000FF00                  # emulated calls and interrupts "return" here
EXCEPTION_FRAME = 32                      # r0-r3, r12, lr, pc, xpsr pushed by the hardware
SAVED_REGISTERS = [A.UC_ARM_REG_R0 + n for n in range(13)] + [A.UC_ARM_REG_SP, A.UC_ARM_REG_LR, A.UC_ARM_REG_PC]
INSTRUCTIONS_PER_PASS = 20_000_000        # a tick that draws a GIF frame runs about 2.3 million


class Lcd:
    """An ST7789-class controller on an 8-bit bus, as far as the firmware uses it:
    MADCTL, CASET, RASET, RAMWR and pixel data, two bytes per pixel, high byte first.

    Frame memory is kept in landscape order (MADCTL 0x60), which is how the firmware
    draws GIFs and how the new command draws. Pixels sent in another orientation are
    counted in `unplaced_pixels`. Data that follows any command but RAMWR is a parameter
    (the controller ignores extra ones), and pixel data continues until the next command.
    """
    WIDTH, HEIGHT = 320, 240               # landscape frame memory
    VISIBLE_TOP, VISIBLE_HEIGHT = 35, 170  # the rows the panel shows (0x9a14, 0x6aa0)
    MADCTL, CASET, RASET, RAMWR = 0x36, 0x2A, 0x2B, 0x2C
    LANDSCAPE = 0x60

    def __init__(self):
        self.memory = [[0] * self.WIDTH for _ in range(self.HEIGHT)]
        self.madctl = 0
        self.columns, self.rows = (0, self.WIDTH - 1), (0, self.HEIGHT - 1)
        self.command, self.parameters = None, []
        self.x = self.y = 0
        self.high_byte = None
        self.bus_writes = 0
        self.pixels_written = 0
        self.unplaced_pixels = 0

    def write_command(self, value):
        self.bus_writes += 1
        self.command, self.parameters, self.high_byte = value & 0xFF, [], None
        if self.command == self.RAMWR:
            self.x, self.y = self.columns[0], self.rows[0]

    def write_data(self, value):
        self.bus_writes += 1
        byte = value & 0xFF
        if self.command == self.RAMWR:
            self._pixel_byte(byte)
            return
        self.parameters.append(byte)
        if self.command == self.MADCTL and len(self.parameters) == 1:
            self.madctl = byte
        elif self.command in (self.CASET, self.RASET) and len(self.parameters) == 4:
            first, last = (self.parameters[0] << 8) | self.parameters[1], (self.parameters[2] << 8) | self.parameters[3]
            if self.command == self.CASET:
                self.columns = (first, last)
            else:
                self.rows = (first, last)

    def _pixel_byte(self, byte):
        if self.high_byte is None:
            self.high_byte = byte
            return
        colour, self.high_byte = (self.high_byte << 8) | byte, None
        self.pixels_written += 1
        if self.madctl != self.LANDSCAPE or not (self.x < self.WIDTH and self.y < self.HEIGHT):
            self.unplaced_pixels += 1
        else:
            self.memory[self.y][self.x] = colour
        self.x += 1
        if self.x > self.columns[1]:
            self.x = self.columns[0]
            self.y = self.y + 1 if self.y < self.rows[1] else self.rows[0]

    def picture(self):
        """The visible pixels: 170 rows of 320 RGB565 values."""
        return [list(row) for row in self.memory[self.VISIBLE_TOP:self.VISIBLE_TOP + self.VISIBLE_HEIGHT]]


class BusTimeout(OSError):
    """The firmware queued nothing to send: on the real bus the panel stretches the clock
    and the transfer times out."""


class EmulatedPanel:
    """One panel: the image booted into its main loop, with `flash` as its SPI flash
    (chip number -> bytearray; erased bytes read 0xFF) and `lcd` as its screen.
    `config_page` is the saved config at 0xF800 (blank: the firmware writes its defaults).
    `ram_before_boot`, an (address, bytes) pair, is what RAM held at power-on there."""

    def __init__(self, image, flash=None, config_page=None, ram_before_boot=None):
        self.flash = flash or {}
        self.lcd = Lcd()
        self.saved_configs = []            # every 1 KB block a config save wrote
        self.erases, self.programs = [], []
        self.uc = uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.ctl_set_cpu_model(A.UC_CPU_ARM_CORTEX_M3)
        uc.mem_map(0x00000000, 0x10000)                # internal flash
        uc.mem_map(0x20000000, 0x10000)                # RAM (16 KB on the chip; more mapped)
        uc.mem_map(0x40000000, 0x100000)               # peripherals
        uc.mem_map(0x42000000, 0x2000000)              # their bit-band alias (clock enables)
        uc.mem_map(0x60000000, 0x1000)                 # the LCD bus
        uc.mem_map(0xE0000000, 0x100000)               # system control space (VTOR, NVIC)
        uc.mem_write(0x1000, image)
        uc.mem_write(CONFIG_PAGE, config_page if config_page is not None else b"\xff" * 0x400)
        uc.mem_write(RETURN_TRAP, b"\xfe\xe7")         # b .
        uc.mem_write(FMC_CHIP_ID, struct.pack("<I", CHIP_ID_EXPECTED))
        if ram_before_boot:
            uc.mem_write(*ram_before_boot)
        self._stubs = {}
        self._install_stubs()
        uc.hook_add(UC_HOOK_MEM_WRITE, self._lcd_write, begin=LCD_COMMAND, end=LCD_DATA + 1)
        self._boot()

    # -- running the firmware -------------------------------------------------------------
    def _boot(self):
        """Start-up (scatter-load) and main init, up to the first pass of the main loop."""
        uc = self.uc
        uc.reg_write(A.UC_ARM_REG_SP, STACK_TOP)
        uc.emu_start(START_UP | 1, MAIN, count=5_000_000)
        assert uc.reg_read(A.UC_ARM_REG_PC) == MAIN, "start-up did not reach main"
        uc.emu_start(MAIN | 1, MAIN_LOOP, count=50_000_000)
        assert uc.reg_read(A.UC_ARM_REG_PC) == MAIN_LOOP, "main init did not reach the main loop"

    def run(self, ticks=1):
        """`ticks` milliseconds: each one the timer interrupt, then one main-loop pass."""
        for _ in range(ticks):
            self._interrupt(TIMER_INTERRUPT)
            self._main_loop_pass()

    def _main_loop_pass(self):
        uc = self.uc
        passes = []

        def at_loop_top(uc_, address, _size, _user):
            passes.append(address)
            if len(passes) == 2:
                uc_.emu_stop()
        hook = uc.hook_add(UC_HOOK_CODE, at_loop_top, begin=MAIN_LOOP, end=MAIN_LOOP)
        try:
            uc.emu_start(MAIN_LOOP | 1, 0, count=INSTRUCTIONS_PER_PASS)
        finally:
            uc.hook_del(hook)
        assert len(passes) == 2, f"the main loop did not come back (stopped at {uc.reg_read(A.UC_ARM_REG_PC):#x})"

    def _interrupt(self, handler):
        self.call(handler)

    def call(self, routine, *args, count_instructions=False):
        """Run a firmware routine as an interrupt runs between two instructions of the main
        loop: on the main stack below an exception frame, with every register saved and
        restored around it. Returns r0, and the number of instructions it ran if asked."""
        uc = self.uc
        saved = [uc.reg_read(register) for register in SAVED_REGISTERS]
        for n, value in enumerate(args):
            uc.reg_write(A.UC_ARM_REG_R0 + n, value)
        uc.reg_write(A.UC_ARM_REG_SP, uc.reg_read(A.UC_ARM_REG_SP) - EXCEPTION_FRAME)
        uc.reg_write(A.UC_ARM_REG_LR, RETURN_TRAP | 1)
        executed = [0]
        hooks = [uc.hook_add(UC_HOOK_CODE, lambda *_: executed.__setitem__(0, executed[0] + 1))] \
            if count_instructions else []
        try:
            uc.emu_start(routine | 1, RETURN_TRAP, count=INSTRUCTIONS_PER_PASS)
        finally:
            for hook in hooks:
                uc.hook_del(hook)
        assert uc.reg_read(A.UC_ARM_REG_PC) == RETURN_TRAP, f"{routine:#x} did not return"
        result = uc.reg_read(A.UC_ARM_REG_R0)
        for register, value in zip(SAVED_REGISTERS, saved):
            uc.reg_write(register, value)
        return (result, executed[0]) if count_instructions else result

    # -- the bus ----------------------------------------------------------------------------
    def write(self, frame):
        """A bus write to 0x61: the address event, then one interrupt per byte."""
        self._i2c_event(I2C_ADDRESSED_FOR_WRITE)
        for byte in frame:
            self._i2c_event(I2C_BYTE_RECEIVED, byte)

    def read(self, length):
        """A bus read from 0x61. Raises BusTimeout if the firmware has nothing queued, or
        has its transmit interrupt off after the first byte (the address event comes anyway)."""
        reply = []
        for n in range(length):
            if n and not self.r32(I2C_INTERRUPT_ENABLE) & TX_EMPTY_INTERRUPT:
                raise BusTimeout(f"the transmit interrupt is off after {n} bytes")
            self.uc.mem_write(I2C_DATA, b"\xaa\xaa\xaa\xaa")       # a byte the firmware did not send
            self._i2c_event(I2C_ADDRESSED_FOR_READ if n == 0 else I2C_TRANSMIT_EMPTY)
            sent = self.r32(I2C_DATA)
            if sent == 0xAAAAAAAA:
                raise BusTimeout(f"the panel sent nothing after {n} bytes")
            reply.append(sent & 0xFF)
        if self.r32(I2C_INTERRUPT_ENABLE) & TX_EMPTY_INTERRUPT:
            self._i2c_event(I2C_TRANSMIT_EMPTY)   # the data register empties once more: ring empty, interrupt off
        self._i2c_event(I2C_READ_DONE)
        return bytes(reply)

    def _i2c_event(self, status, received=None):
        """One I2C interrupt with `status`; `received` is the byte in the data register."""
        self.w32(I2C_STATUS, status)
        if received is not None:
            self.w32(I2C_DATA, received)
        self._interrupt(I2C_INTERRUPT)

    # -- memory -------------------------------------------------------------------------------
    def r8(self, address):
        return self.uc.mem_read(address, 1)[0]

    def r32(self, address):
        return struct.unpack("<I", self.uc.mem_read(address, 4))[0]

    def w8(self, address, value):
        self.uc.mem_write(address, bytes([value & 0xFF]))

    def w16(self, address, value):
        self.uc.mem_write(address, struct.pack("<H", value & 0xFFFF))

    def w32(self, address, value):
        self.uc.mem_write(address, struct.pack("<I", value & 0xFFFFFFFF))

    # -- hardware that is replaced ------------------------------------------------------------
    def _lcd_write(self, _uc, _access, address, _size, value, _user):
        if address == LCD_COMMAND:
            self.lcd.write_command(value)
        elif address == LCD_DATA:
            self.lcd.write_data(value)

    def stub(self, address, behaviour):
        """Replace the routine at `address`: behaviour(r0, r1, r2, r3) gives its r0."""
        self._stubs[address] = behaviour
        self.uc.hook_add(UC_HOOK_CODE, self._run_stub, begin=address, end=address)

    def _run_stub(self, uc, address, _size, _user):
        args = [uc.reg_read(A.UC_ARM_REG_R0 + n) for n in range(4)]
        result = self._stubs[address](*args)
        uc.reg_write(A.UC_ARM_REG_R0, (result or 0) & 0xFFFFFFFF)
        uc.reg_write(A.UC_ARM_REG_PC, uc.reg_read(A.UC_ARM_REG_LR) | 1)

    def _install_stubs(self):
        self.stub(DELAY_MS, lambda *_: 0)
        self.stub(CONFIG_WRITE, self._config_write)
        self.stub(SPI_CHIP_SELECT, lambda *_: 1)
        self.stub(SPI_COMMAND, lambda *_: 1)
        self.stub(SPI_BYTE, lambda *_: 0)
        self.stub(SPI_DMA_WAIT, lambda *_: 1)
        self.stub(SPI_READ, lambda buffer, address, length, _: self._flash_read(address, buffer, length))
        self.stub(SPI_DMA_READ, lambda address, buffer, length, _: self._flash_read(address, buffer, length))
        self.stub(SPI_ERASE_4K, lambda address, *_: self.erases.append((self.r8(FLASH_CHIP), address)) or 1)
        self.stub(SPI_ERASE_64K, lambda address, *_: self.erases.append((self.r8(FLASH_CHIP), address)) or 1)
        self.stub(SPI_PROGRAM, self._flash_program)

    def _config_write(self, words, flash_address, *_):
        block = bytes(self.uc.mem_read(words, 0x400))
        self.uc.mem_write(flash_address, block)
        self.saved_configs.append(block)

    def _flash_read(self, address, buffer, length):
        chip = self.flash.get(self.r8(FLASH_CHIP), b"")
        data = bytes(chip[address:address + length])
        self.uc.mem_write(buffer, data + b"\xff" * (length - len(data)))
        return 1

    def _flash_program(self, buffer, address, length, _):
        self.programs.append((self.r8(FLASH_CHIP), address, bytes(self.uc.mem_read(buffer, length))))
        return 1
