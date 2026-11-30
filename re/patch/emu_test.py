"""Run the original and the patched GIF handler in a Cortex-M3 emulator
(Unicorn) and compare what they do. Nothing here talks to the hardware.

  python3 -I emu_test.py

Five checks, run for each image with the patched GIF handler: f14-gif16, f15-gif16 and
f15-btop (build_btop.py; its other changes are tested by emu_test_btop.py):

1. Same behaviour for short GIFs. For GIFs of up to 255 frames the patched
   handler must make the same calls with the same arguments and leave the same
   state as the original, tick by tick, through restarts, bank changes, the
   latch and invalid frames. The shared frame byte itself is left out of the
   comparison: the patch keeps 0xFF there on purpose.
2. Long GIFs. The patched handler must show frames 1..count-1 and return to 1
   for any count up to 65535. The original must show the 8-bit limit.
3. The routines the handler calls. For frame numbers above 255, the firmware's
   own "is this frame valid" routine and frame-table loader must ask the flash
   chip for the right address.
4. Start-up. The firmware's own start-up code must leave the shared frame byte
   at 1, so the handler's first call always takes a restart request and never
   uses what happens to be in its private counter.
5. A restart request that arrives in the middle of a handler call, as one
   written by the I2C interrupt would.

Not covered: the display, the SPI flash, the rest of the draw path below the
two routines of check 3, and whether RAM exists at the private counter's
address (the emulator maps all of it). The flash routines are replaced by
stubs, so the wait limits that F1.5 changes never run here.
"""
import random
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent / "tools"))
sys.path.insert(0, str(HERE))

from unicorn import Uc, UC_ARCH_ARM, UC_HOOK_CODE, UC_MODE_MCLASS, UC_MODE_THUMB      # noqa: E402
from unicorn import arm_const as reg                                                  # noqa: E402

import build_btop                                                                     # noqa: E402
import build_patch                                                                    # noqa: E402

# ---- firmware addresses (the same in F1.4 and F1.5) ------------------------------------
S = 0x20000010                  # base of the display state block
FLASH_CHIP = S + 0x10
SHARED_FRAME = S + 0x11         # the 8-bit frame byte every display mode shares
LOOP_DONE = S + 0x12            # set to 1 when the GIF wraps; the carousel reads it
FRAME_DELAY = S + 0x18
GIF_BANK = S + 0x19
GIF_LATCH = S + 0x47            # 1 = GIF switched off
FRAME_TIMER = S + 0x64
FRAME_COUNT = S + 0x66
BANK_BASE = S + 0x1A0           # flash address of the GIF bank in use
PRIVATE_FRAME = 0x20003C10      # the patch's own 16-bit frame number
HEAP_FREE_LIST, HEAP_READY = 0x20000334, 0x20000338
DECODER_STATE = 0x20000489

GIF_HANDLER = 0x982C
VALIDATE_FRAME = 0x1C78         # r0 = frame; returns 1 if its table entry says 320x170
LOAD_FRAME_ENTRY = 0x68C4       # r0 = frame, r1 = decoder state; reads 20 table bytes
STACK_TOP = 0x20003B10
RETURN_TRAP = 0x0000FF00        # the emulated call "returns" here

START_UP, MAIN = 0x11FC, 0xCB54 # __main (scatter-load) and the C main it jumps to

HANDLER_CALLEES = {0x9B90: "lcd_orientation", 0x2CC0: "overlay", VALIDATE_FRAME: "validate", 0x9BF6: "draw"}
FLASH_LEAVES = {0xB49C: "chip_select", 0xB54C: "flash_read", 0x6B8C: "free_decoder_buffer"}

CALLEE_SAVED = (reg.UC_ARM_REG_R4, reg.UC_ARM_REG_R5, reg.UC_ARM_REG_R6, reg.UC_ARM_REG_R7)
CALLEE_SAVED_MARKERS = [0x44440000, 0x55550000, 0x66660000, 0x77770000]


class Machine:
    """A Cortex-M3 with the firmware image loaded. The routines named in
    `stubs` are not executed: `on_stub(name, r0, r1, r2)` supplies their result."""

    def __init__(self, image, stubs):
        self.uc = Uc(UC_ARCH_ARM, UC_MODE_THUMB | UC_MODE_MCLASS)
        self.uc.ctl_set_cpu_model(reg.UC_CPU_ARM_CORTEX_M3)
        self.uc.mem_map(0x00000000, 0x10000)                  # internal flash
        self.uc.mem_map(0x20000000, 0x10000)                  # RAM
        self.uc.mem_map(0x40000000, 0x100000)                 # peripherals (plain memory here)
        self.uc.mem_write(0x1000, image)
        self.uc.mem_write(RETURN_TRAP, b"\xfe\xe7")           # b .
        self.stubs = stubs
        self.on_stub = lambda name, r0, r1, r2: 0
        self.uc.hook_add(UC_HOOK_CODE, self._intercept_stub)

    def _intercept_stub(self, uc, address, _size, _user):
        if address not in self.stubs:
            return
        args = [uc.reg_read(r) for r in (reg.UC_ARM_REG_R0, reg.UC_ARM_REG_R1, reg.UC_ARM_REG_R2)]
        result = self.on_stub(self.stubs[address], *args)
        uc.reg_write(reg.UC_ARM_REG_R0, result & 0xFFFFFFFF)
        uc.reg_write(reg.UC_ARM_REG_PC, uc.reg_read(reg.UC_ARM_REG_LR) | 1)

    def read(self, address, size):
        return int.from_bytes(self.uc.mem_read(address, size), "little")

    def write(self, address, size, value):
        self.uc.mem_write(address, (value & ((1 << (8 * size)) - 1)).to_bytes(size, "little"))

    def call(self, function, *args, max_instructions=20000):
        """Call a firmware function and check it returns cleanly: the stack
        pointer and r4-r7 must come back unchanged."""
        uc = self.uc
        for register, marker in zip(CALLEE_SAVED, CALLEE_SAVED_MARKERS):
            uc.reg_write(register, marker)
        for register, value in zip((reg.UC_ARM_REG_R0, reg.UC_ARM_REG_R1, reg.UC_ARM_REG_R2), args):
            uc.reg_write(register, value)
        uc.reg_write(reg.UC_ARM_REG_SP, STACK_TOP)
        uc.reg_write(reg.UC_ARM_REG_LR, RETURN_TRAP | 1)
        uc.emu_start(function | 1, RETURN_TRAP, count=max_instructions)

        pc = uc.reg_read(reg.UC_ARM_REG_PC)
        assert pc == RETURN_TRAP, f"{function:#x} did not return (stopped at {pc:#x})"
        assert uc.reg_read(reg.UC_ARM_REG_SP) == STACK_TOP, "stack pointer not restored"
        assert [uc.reg_read(r) for r in CALLEE_SAVED] == CALLEE_SAVED_MARKERS, "r4-r7 not preserved"
        return uc.reg_read(reg.UC_ARM_REG_R0)


class GifPlayer:
    """The GIF handler with its four callees replaced by recorders."""

    def __init__(self, image, frame_is_valid=lambda frame: True):
        self.machine = Machine(image, HANDLER_CALLEES)
        self.machine.on_stub = self._callee
        self.frame_is_valid = frame_is_valid
        self.during_draw = lambda: None     # runs inside the draw call, like an interrupt would
        self.calls = []

    def _callee(self, name, r0, r1, r2):
        if name == "validate":
            self.calls.append(("validate", r0))
            return 1 if self.frame_is_valid(r0) else 0
        if name == "draw":
            self.calls.append(("draw", r0, r1, r2))
            self.during_draw()
            return 1
        self.calls.append((name,))
        return 0x5A5A5A5A                # the handler must not depend on this value

    def reset(self, *, frame_count, frame_delay, shared_frame, bank=1, latch=0, private_frame=0xBEEF):
        m = self.machine
        m.write(FRAME_COUNT, 2, frame_count)
        m.write(FRAME_DELAY, 1, frame_delay)
        m.write(SHARED_FRAME, 1, shared_frame)
        m.write(GIF_BANK, 1, bank)
        m.write(GIF_LATCH, 1, latch)
        m.write(FRAME_TIMER, 2, 0)
        m.write(LOOP_DONE, 1, 0)
        m.write(FLASH_CHIP, 1, 1)
        m.write(BANK_BASE, 4, 0x12345678)
        m.write(PRIVATE_FRAME, 2, private_frame)       # whatever was in RAM at power-on

    def tick(self):
        """One millisecond: the timer interrupt bumps the frame timer (it stops
        at 2000), then the main loop calls the handler."""
        m = self.machine
        m.write(FRAME_TIMER, 2, min(2000, m.read(FRAME_TIMER, 2) + 1))
        self.calls = []
        m.call(GIF_HANDLER)

    def frames_drawn(self):
        return [call[1] for call in self.calls if call[0] == "draw"]

    def visible_state(self):
        """Everything the rest of the firmware can observe, except the shared
        frame byte (the patch deliberately keeps 0xFF there)."""
        m = self.machine
        return {"calls": tuple(self.calls),
                "loop_done": m.read(LOOP_DONE, 1),
                "flash_chip": m.read(FLASH_CHIP, 1),
                "latch": m.read(GIF_LATCH, 1),
                "frame_timer": m.read(FRAME_TIMER, 2),
                "bank_base": m.read(BANK_BASE, 4),
                "frame_count": m.read(FRAME_COUNT, 2),
                "frame_delay": m.read(FRAME_DELAY, 1),
                "bank": m.read(GIF_BANK, 1)}


# ---- check 1: same behaviour for up to 255 frames ----------------------------------------

def outside_event(player, kind, tick_number):
    """Things other firmware code does to the GIF state between two ticks."""
    m = player.machine
    if kind == "restart at frame 1":            # mode change, F2 END, carousel
        m.write(SHARED_FRAME, 1, 1)
    elif kind == "restart at frame 0":          # demo stepper
        m.write(SHARED_FRAME, 1, 0)
    elif kind == "jump to another frame":       # any other value below 0xFF
        m.write(SHARED_FRAME, 1, tick_number % 255)
    elif kind == "switch bank":
        m.write(GIF_BANK, 1, tick_number % 3 + 1)
    elif kind == "clear latch":                 # F2 END
        m.write(GIF_LATCH, 1, 0)
    elif kind == "set latch":                   # F9
        m.write(GIF_LATCH, 1, 1)
    elif kind == "clear loop flag":             # the carousel consumed it
        m.write(LOOP_DONE, 1, 0)


EVENT_KINDS = ["restart at frame 1"] * 4 + ["restart at frame 0", "jump to another frame", "switch bank",
                                            "clear latch", "set latch", "clear loop flag"]
EVENT_CHANCE_PER_TICK = 0.01


def compare_scenario(original, patched, rnd, *, frame_count, ticks=3000):
    frame_delay = rnd.choice([1, 1, 2, 3, 7, 100, 255])
    first_frame = rnd.choice([0, 1, 1, 1, rnd.randint(0, 254)])
    bank = rnd.choice([0, 1, 2, 3])
    broken_frame = rnd.choice([None, None, None, rnd.randint(0, 255)])

    def frame_is_valid(frame):
        return frame != broken_frame and frame < max(frame_count, 1)

    players = [GifPlayer(original, frame_is_valid), GifPlayer(patched, frame_is_valid)]
    for player in players:
        player.reset(frame_count=frame_count, frame_delay=frame_delay, shared_frame=first_frame,
                     bank=bank, private_frame=rnd.randint(0, 0xFFFF))

    for tick_number in range(ticks):
        if rnd.random() < EVENT_CHANCE_PER_TICK:
            kind = rnd.choice(EVENT_KINDS)
            for player in players:
                outside_event(player, kind, tick_number)
        for player in players:
            player.tick()
        original_state, patched_state = (player.visible_state() for player in players)
        assert original_state == patched_state, (f"{frame_count} frames, tick {tick_number}: "
                                                 f"original {original_state} != patched {patched_state}")


def check_same_behaviour_up_to_255_frames(original, patched):
    rnd = random.Random(20261122)
    frame_counts = [0, 1, 2, 3, 239, 254, 255] + [rnd.randint(0, 255) for _ in range(400)]
    for frame_count in frame_counts:
        compare_scenario(original, patched, rnd, frame_count=frame_count)
    print(f"1. {len(frame_counts)} scenarios of 3000 ticks, 0 to 255 frames, with random restarts, bank "
          "changes, latch changes and invalid frames: original and patched behave identically")


# ---- check 2: long GIFs ------------------------------------------------------------------

def play(image, frame_count, ticks, first_frame=1):
    """Play with a 1 ms frame delay. Returns (frames drawn, loops finished, player)."""
    player = GifPlayer(image)
    player.reset(frame_count=frame_count, frame_delay=1, shared_frame=first_frame)
    drawn, loops = [], 0
    for _ in range(ticks):
        player.tick()
        drawn += player.frames_drawn()
        if player.machine.read(LOOP_DONE, 1):
            loops += 1
            player.machine.write(LOOP_DONE, 1, 0)
    return drawn, loops, player


def expected_frames(frame_count, ticks):
    frames, frame = [], 1
    for _ in range(ticks):
        frames.append(frame)
        frame = frame + 1 if frame + 1 < frame_count else 1
    return frames


def check_long_gifs(original, patched):
    frame_counts = (2, 3, 239, 255, 256, 257, 300, 2190, 65535)
    for frame_count in frame_counts:
        ticks = min(2 * frame_count + 10, 140000)
        drawn, loops, player = play(patched, frame_count, ticks)
        assert drawn == expected_frames(frame_count, ticks), f"{frame_count} frames: wrong order"
        assert max(drawn) == frame_count - 1
        assert loops == ticks // (frame_count - 1), f"{frame_count} frames: {loops} loops"
        assert player.machine.read(SHARED_FRAME, 1) == 0xFF
    print(f"2. patched: frames 1..count-1, then back to 1, loop flag once per loop, for "
          f"{', '.join(map(str, frame_counts))} frames")

    drawn, loops, _ = play(original, 2190, 1000)
    assert max(drawn) == 255 and loops == 0
    print("   original with 2190 frames: never gets past frame 255 and never reports a finished loop")

    drawn, _, _ = play(patched, 2190, 3, first_frame=0)
    assert drawn == [0, 1, 2], "a restart at frame 0 must be honoured"
    for power_on_value in (0, 5, 0xFFFF):
        player = GifPlayer(patched)
        player.reset(frame_count=300, frame_delay=1, shared_frame=1, private_frame=power_on_value)
        player.tick()
        assert player.frames_drawn() == [1]
    print("   a restart at frame 0 works; the private counter's power-on content is never used")


# ---- check 3: the routines the handler calls ----------------------------------------------

def flash_reads_for_frame(image, frame, bank_base):
    """Run the firmware's own validate and frame-table loader for `frame` with
    only the flash leaf routines stubbed. Returns the (address, length) each one
    asked the flash chip for."""
    machine = Machine(image, FLASH_LEAVES)
    reads = []

    def flash_leaf(name, r0, r1, r2):
        if name == "flash_read":                    # r0 = buffer, r1 = flash address, r2 = length
            reads.append((r1, r2))
            if r2 == 4:                             # width and height of a frame table entry
                machine.uc.mem_write(r0, struct.pack("<HH", 320, 170))
        return 1

    machine.on_stub = flash_leaf
    machine.write(BANK_BASE, 4, bank_base)
    machine.write(HEAP_FREE_LIST, 4, 0)
    machine.write(HEAP_READY, 4, 0)

    assert machine.call(VALIDATE_FRAME, frame) == 1
    validate_read = reads[-1]
    reads.clear()
    assert machine.call(LOAD_FRAME_ENTRY, frame, DECODER_STATE) == 1
    return validate_read, reads[-1]


def check_callees_handle_16_bit_frames(patched):
    """The patch does not change these routines, so one image is enough."""
    bank_base = 0x01000000
    frames = (1, 255, 256, 300, 2189, 40000)
    for frame in frames:
        validate_read, loader_read = flash_reads_for_frame(patched, frame, bank_base)
        # entry n is 10 bytes at 2 + 10n: [end offset u32][width u16][height u16][format u16]
        assert validate_read == (bank_base + 2 + 10 * frame + 4, 4), (frame, validate_read)
        # the loader reads entry n-1 and entry n together
        assert loader_read == (bank_base + 2 + 10 * (frame - 1), 20), (frame, loader_read)
    print(f"3. the firmware's validate and frame-table loader read the right flash address for frames "
          f"{', '.join(map(str, frames))}")


# ---- check 4: start-up -------------------------------------------------------------------

def check_start_up_requests_a_restart(patched):
    """Run the firmware's own start-up (it unpacks .data and clears .bss) on RAM
    filled with a marker byte, up to the first instruction of main."""
    marker = 0xAA
    machine = Machine(patched, stubs={})
    machine.uc.mem_write(0x20000000, bytes([marker]) * 0x10000)
    machine.uc.emu_start(START_UP | 1, MAIN, count=2_000_000)
    assert machine.uc.reg_read(reg.UC_ARM_REG_PC) == MAIN, "start-up did not reach main"

    assert machine.read(SHARED_FRAME, 1) == 1, "the shared frame byte must start at 1"
    assert machine.read(GIF_LATCH, 1) == 0
    assert machine.read(PRIVATE_FRAME, 2) == marker * 0x101, "start-up must not touch the private counter"
    ram = bytes(machine.uc.mem_read(0x20000000, 0x10000))
    last_written = max(offset for offset, byte in enumerate(ram) if byte != marker)
    assert 0x20000000 + last_written < STACK_TOP, "start-up wrote above the stack top"
    print(f"4. after the firmware's start-up code the shared frame byte is 1, and nothing above "
          f"0x{0x20000000 + last_written:08x} was written (the private counter is at 0x{PRIVATE_FRAME:08x})")


# ---- check 5: a restart request in the middle of a call -----------------------------------

def check_restart_request_during_a_call(patched):
    """The I2C interrupt can write a restart request while the handler is
    running. One that arrives while a frame is drawn must be honoured on the
    next tick, also when that tick is the one that advances the frame."""
    player = GifPlayer(patched)
    player.reset(frame_count=300, frame_delay=1, shared_frame=1)
    for _ in range(40):
        player.tick()
    assert player.frames_drawn() == [40]

    player.during_draw = lambda: player.machine.write(SHARED_FRAME, 1, 1)
    player.tick()
    player.during_draw = lambda: None
    assert player.frames_drawn() == [41]            # this frame was already chosen
    player.tick()
    assert player.frames_drawn() == [1], "the restart request was lost"
    print("5. a restart request written while a frame is being drawn restarts the GIF at frame 1 "
          "on the next tick")


def images_under_test():
    """(label, official image, image file that would be flashed) for every image that
    carries the patched GIF handler: f14-gif16, f15-gif16 and f15-btop (build_btop.py),
    which changes nothing the checks below run."""
    for name, base in build_patch.BASES.items():
        original, rebuilt = build_patch.build(name)
        yield f"{base.label} and {base.patched.name}", original, read_current(base.patched, rebuilt)
    official_f15, _ = build_patch.build("f15")
    _, btop = build_btop.build()
    yield f"F1.5 and {build_btop.OUTPUT.name}", official_f15, read_current(build_btop.OUTPUT, btop)


def read_current(file, rebuilt):
    """The image file, which must be what its build script makes now."""
    image = file.read_bytes()
    assert image == rebuilt, f"{file} is stale: run its build script"
    return image


def main():
    for label, original, patched in images_under_test():
        print(f"--- {label}")
        check_same_behaviour_up_to_255_frames(original, patched)
        check_long_gifs(original, patched)
        check_callees_handle_16_bit_frames(patched)
        check_start_up_requests_a_restart(patched)
        check_restart_request_during_a_call(patched)
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
