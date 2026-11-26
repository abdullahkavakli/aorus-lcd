"""Fable review: how many instructions does main() run before it switches the
I2C slave on (0x91e8), i.e. how long is a restarted panel deaf? Unicorn, the
planned image, peripherals as plain memory. Nothing here talks to hardware.

  python3 -I -B fable_emu_boot.py
"""
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(HERE))

from unicorn import UC_HOOK_BLOCK, UC_HOOK_CODE     # noqa: E402
from unicorn import arm_const as A                  # noqa: E402

from emu_drawpath import Board, boot_ram            # noqa: E402

IMAGE = (ROOT / "re/patch/out/lcd_f15_gif16.bin").read_bytes()
MAIN, I2C_INIT_CALL = 0xCB54, 0xCC6E


def main():
    b = Board(IMAGE)
    b.uc.mem_write(0x20000000, boot_ram(IMAGE))
    b.uc.mem_map(0xE0000000, 0x100000)      # system control space (VTOR, NVIC)
    # a saved config: GIF mode, the rest as "set" values (not 0, not 0xFFFFFFFF)
    config = bytearray(struct.pack("<I", 6) + b"\x01\x00\x00\x00" * 255)
    b.uc.mem_write(0xF800, bytes(config))
    b.stub(0xB990, lambda *a: 0)            # one SPI byte
    b.stub(0xB54C, lambda *a: 1)            # flash read
    b.stub(0xC370, lambda *a: 0)            # watchdog feed
    executed = [0]
    per_function = {}
    current = [MAIN]

    def block(uc, address, size, _user):
        executed[0] += size // 2            # Thumb: 2 or 4 bytes; counts 16-bit units
        per_function[address] = per_function.get(address, 0) + size // 2
    b.uc.hook_add(UC_HOOK_BLOCK, block)
    calls = []

    def call_site(uc, address, _size, _user):
        calls.append((address, executed[0]))
    for site in (0xCB5E, 0xCB62, 0xCB66, 0xCB6A, 0xCB6E, 0xCBAC, 0xCBB6, 0xCBC4, 0xCC6A, 0xCC6E):
        b.uc.hook_add(UC_HOOK_CODE, call_site, begin=site, end=site)
    b.uc.reg_write(A.UC_ARM_REG_SP, 0x20003B10)
    b.uc.reg_write(A.UC_ARM_REG_LR, 0x1711)
    try:
        b.uc.emu_start(MAIN | 1, I2C_INIT_CALL, count=400_000_000)
    except Exception as error:              # noqa: BLE001
        print("stopped:", error)
    pc = b.uc.reg_read(A.UC_ARM_REG_PC)
    print(f"stopped at {pc:#x} after about {executed[0]:,} 16-bit instruction units")
    previous = 0
    for site, count in calls:
        print(f"  reached {site:#x} after {count:,} (+{count - previous:,})")
        previous = count
    hot = sorted(per_function.items(), key=lambda kv: -kv[1])[:8]
    print("  hottest blocks:", [(hex(a), n) for a, n in hot])


if __name__ == "__main__":
    main()
