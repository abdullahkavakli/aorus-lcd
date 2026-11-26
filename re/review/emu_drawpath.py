"""Review check: run the firmware's real start-up copy and the real GIF draw path
in Unicorn, with only the SPI-flash leaf routines replaced by a synthetic GIF.
Nothing here talks to the hardware.

  python3 -I emu_drawpath.py

What it checks
  1. __main's scatter-load gives 0x20000021 = 1 (and matches re/f14/init_ram.txt).
  2. Calling the whole GIF handler (patched and original) with its callees NOT
     stubbed (0x9b90, 0x2cc0, 0x1c78, 0x9bf6 -> 0x3eb0 -> 0x7c3c/0x68c4/0x6b9c/
     0x6990/0x78e0 -> 0xca28 RLE): for frames above 255 the flash reads land in
     the right frame's data, the RLE decoder draws that frame's colour, and
     nothing but the GIF handler reads or writes 0x20000021.
  3. Deepest stack use of one handler call, original vs patched.
"""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.path.insert(0, str(ROOT / "tools"))

from unicorn import (Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_HOOK_MEM_READ, UC_HOOK_MEM_WRITE,  # noqa: E402
                     UC_MODE_MCLASS, UC_MODE_THUMB)
from unicorn import arm_const as A  # noqa: E402

BASE = 0x1000
S = 0x20000010
FRAME_BYTE = 0x20000021
PRIVATE = 0x20003C10
TRAP = 0xFF00
ORIG = (ROOT / "re/f14/lcd_f14.bin").read_bytes()
PATCHED = (ROOT / "re/patch/out/lcd_f14_gif16.bin").read_bytes()


def synthetic_gif(count):
    """Frame table + one tiny RLE frame per frame; frame n is solid colour n."""
    table = bytearray(count.to_bytes(2, "little"))
    data = bytearray()
    end = 2 + 10 * count
    blobs = []
    for n in range(count):
        px = n & 0xFFFF
        blob = struct.pack("<HHHH", 0x8000 | 0x7FFF, px, 0x8000 | (54400 - 0x7FFF), px)
        blobs.append(blob)
        end += len(blob)
        table += struct.pack("<IHHH", end - 1, 320, 170, 3)
    for b in blobs:
        data += b
    flash = bytes(table + data)
    ranges = []
    start = 2 + 10 * count
    for b in blobs:
        ranges.append((start, start + len(b) - 1))
        start += len(b)
    return flash, ranges


class Board:
    def __init__(self, image):
        uc = self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        uc.ctl_set_cpu_model(A.UC_CPU_ARM_CORTEX_M3)
        uc.mem_map(0x0, 0x10000)
        uc.mem_map(0x20000000, 0x10000)
        uc.mem_map(0x40000000, 0x100000)
        uc.mem_map(0x60000000, 0x1000)
        uc.mem_write(BASE, image)
        uc.mem_write(TRAP, b"\xfe\xe7")
        # FMC CIDR: the RLE decoder's anti-clone check wants 0x0376 in the top half
        uc.mem_write(0x40080180, struct.pack("<I", 0x03760000))
        self.flash = b""
        self.reads = []
        self.lcd = []
        self.frame_byte_access = []
        self.stubs = {}
        self.in_handler = False

    def stub(self, address, fn):
        self.stubs[address] = fn
        self.uc.hook_add(UC_HOOK_CODE, self._stub_hit, begin=address, end=address)

    def _stub_hit(self, uc, address, size, user):
        r = [uc.reg_read(x) for x in (A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2, A.UC_ARM_REG_R3)]
        result = self.stubs[address](*r)
        uc.reg_write(A.UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(A.UC_ARM_REG_PC, uc.reg_read(A.UC_ARM_REG_LR) | 1)

    def flash_bytes(self, address, length):
        out = bytearray(b"\xff" * length)
        if address < len(self.flash):
            chunk = self.flash[address:address + length]
            out[:len(chunk)] = chunk
        return bytes(out)

    def call(self, fn, *args, sp=0x20003AE8, limit=50_000_000):
        uc = self.uc
        for reg, v in zip((A.UC_ARM_REG_R0, A.UC_ARM_REG_R1, A.UC_ARM_REG_R2), args):
            uc.reg_write(reg, v)
        uc.reg_write(A.UC_ARM_REG_SP, sp)
        uc.reg_write(A.UC_ARM_REG_LR, TRAP | 1)
        uc.emu_start(fn | 1, TRAP, count=limit)
        pc = uc.reg_read(A.UC_ARM_REG_PC)
        assert pc == TRAP, f"{fn:#x} did not return, pc={pc:#x}"
        assert uc.reg_read(A.UC_ARM_REG_SP) == sp
        return uc.reg_read(A.UC_ARM_REG_R0)

    def r(self, a, n):
        return int.from_bytes(self.uc.mem_read(a, n), "little")

    def w(self, a, n, v):
        self.uc.mem_write(a, (v & ((1 << (8 * n)) - 1)).to_bytes(n, "little"))


def boot_ram(image):
    """Run __main (0x11fc) up to main (0xcb54): the real scatter-load."""
    b = Board(image)
    b.uc.mem_write(0x20000000, b"\xAA" * 0x10000)       # poison: shows what start-up leaves alone
    b.uc.reg_write(A.UC_ARM_REG_SP, 0x20003B10)
    b.uc.emu_start(0x11FC | 1, 0xCB54, count=2_000_000)
    assert b.uc.reg_read(A.UC_ARM_REG_PC) == 0xCB54
    return bytes(b.uc.mem_read(0x20000000, 0x10000))


def check_startup():
    ram = boot_ram(ORIG)
    assert ram[FRAME_BYTE - 0x20000000] == 1, ram[FRAME_BYTE - 0x20000000]
    # compare with the author's decoded .data
    lines = (ROOT / "re/f14/init_ram.txt").read_text().split("\n")
    mismatches = 0
    for line in lines:
        if not line.strip():
            continue
        parts = line.split()
        addr = int(parts[0], 16)
        for i, h in enumerate(parts[1:]):
            if ram[addr - 0x20000000 + i] != int(h, 16):
                mismatches += 1
    top = max(i for i in range(0x4000) if ram[i] != 0xAA)
    priv = ram[PRIVATE - 0x20000000:PRIVATE - 0x20000000 + 2]
    print(f"1. start-up: 0x20000021 = {ram[0x21]}, init_ram.txt mismatches: {mismatches}, "
          f"highest RAM byte written by start-up: {0x20000000 + top:#x}, "
          f"0x20003c10 after start-up: {priv.hex()} (AA = untouched)")
    return ram


def run_handler(image, ram, count, frame, delay=1, timer=5, shared=None):
    b = Board(image)
    b.uc.mem_write(0x20000000, ram)
    flash, ranges = synthetic_gif(count)
    b.flash = flash

    def flash_read(buf, addr, length, _r3):
        b.reads.append(("read", addr, length))
        b.uc.mem_write(buf, b.flash_bytes(addr, length))
        return 1

    def dma_read(addr, buf, length, _r3):
        b.reads.append(("dma", addr, length))
        b.uc.mem_write(buf, b.flash_bytes(addr, length))
        return 1

    b.stub(0xB49C, lambda *a: 1)          # chip select
    b.stub(0xB54C, flash_read)            # r0 buf, r1 addr, r2 len
    b.stub(0xB760, dma_read)              # r0 addr, r1 buf, r2 len
    b.stub(0xB9C4, lambda *a: 1)          # wait for DMA
    b.stub(0xB6A0, lambda *a: 1)          # flash command

    def lcd_write(uc, access, address, size, value, user):
        if address == 0x60000002:
            b.lcd.append(value & 0xFFFF)
    b.uc.hook_add(UC_HOOK_MEM_WRITE, lcd_write, begin=0x60000002, end=0x60000003)

    def frame_byte(uc, access, address, size, value, user):
        pc = uc.reg_read(A.UC_ARM_REG_PC)
        if not 0x982C <= pc < 0x98A8:
            b.frame_byte_access.append(pc)
    b.uc.hook_add(UC_HOOK_MEM_READ | UC_HOOK_MEM_WRITE, frame_byte, begin=FRAME_BYTE, end=FRAME_BYTE)

    b.w(S + 0x47, 1, 0)       # latch off
    b.w(S + 0x19, 1, 1)       # bank 1 -> base 0
    b.w(S + 0x66, 2, count)
    b.w(S + 0x18, 1, delay)
    b.w(S + 0x64, 2, timer)
    if image is PATCHED:
        b.w(FRAME_BYTE, 1, 0xFF if shared is None else shared)
        b.w(PRIVATE, 2, frame)
    else:
        b.w(FRAME_BYTE, 1, frame if shared is None else shared)
    # paint the stack to measure its depth
    lo, sp = 0x20002B10, 0x20003AE8
    b.uc.mem_write(lo, b"\x5c" * (sp - lo))
    b.call(0x982C, sp=sp)
    painted = bytes(b.uc.mem_read(lo, sp - lo))
    used = (sp - lo) - next(i for i, v in enumerate(painted) if v != 0x5C)
    return b, ranges, used


def check_draw(ram):
    print("2. full draw path, callees not stubbed (only SPI leaves):")
    worst = {}
    for count, frame in ((300, 1), (300, 255), (300, 256), (300, 299), (2190, 2189), (40000, 39999),
                         (65535, 65534)):
        b, ranges, used = run_handler(PATCHED, ram, count, frame)
        lo, hi = ranges[frame]
        dma = [(a, n) for kind, a, n in b.reads if kind == "dma"]
        ok_addr = dma and all(lo <= a and a + n - 1 <= hi + 0x280 for a, n in dma) and dma[0][0] == lo
        colours = set(b.lcd[-54400:]) if b.lcd else set()
        nxt = b.r(PRIVATE, 2)
        latch = b.r(S + 0x47, 1)
        worst["patched"] = max(worst.get("patched", 0), used)
        print(f"   patched count {count:5d} frame {frame:5d}: first data read {dma[0][0]:#x} "
              f"(frame data starts {lo:#x}) ok={bool(ok_addr)}, pixels drawn {len(b.lcd)}, "
              f"pixel values seen {sorted(colours)[:3]}{'...' if len(colours) > 3 else ''}, "
              f"next frame {nxt}, latch {latch}, other code touching 0x20000021: {b.frame_byte_access or 'none'}, "
              f"stack {used} B")
    for count, frame in ((200, 1), (200, 199), (255, 254)):
        b, ranges, used = run_handler(ORIG, ram, count, frame)
        worst["orig"] = max(worst.get("orig", 0), used)
    b, ranges, used = run_handler(PATCHED, ram, 200, 199)
    print(f"3. deepest stack of one handler call: original {worst['orig']} B, patched {max(worst['patched'], used)} B "
          f"(stack is 0x20002b10..0x20003b10 = 4096 B; main's frame is 40 B)")


def main():
    ram = check_startup()
    check_draw(ram)


if __name__ == "__main__":
    main()
