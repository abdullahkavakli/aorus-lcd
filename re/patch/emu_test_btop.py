"""Emulator checks for f15-btop (build_btop.py, btop.s). The image's own code runs in
Unicorn through emulated_panel.EmulatedPanel: start-up, main init, the main loop, the
timer and I2C interrupts, with only the flash chips, delays and the LCD replaced.
Nothing here talks to the hardware.

  python3 -I emu_test_btop.py

1.  Boot: start-up and main init give the same RAM, screen and mode as f15-gif16, also
    when the RAM above the stack held garbage; that garbage is cleared.
2.  Every display mode the emulator can run (no built-in art: modes 1-3 and the carousel
    need flash chip 1) draws exactly what f15-gif16 draws, overlay on.
3.  Long GIFs play through the real main loop past frame 255 and wrap to frame 1.
4.  B0 frames with records of every shape draw exactly the expected pixels, and leave the
    LCD with the whole screen selected and RAMWR sent.
5.  Malformed B0 frames are rejected and draw nothing, and the new code reads nothing past
    the received frame while it checks them.
6.  The reply's status, sequence number and rejected-frame count.
7.  Mode 9 is quiet: no LCD write in hundreds of ticks with the stats overlay and every
    effect step switched on.
8.  Leaving mode 9 with E5 drops a frame that was not drawn yet.
9.  Keep-alive: the fallback mode comes after the keep-alive time and not before, with
    the same RAM stores a real E5 makes; keep-alive 0 never falls back.
10. 0x77 no longer latches the demo mode.
11. Time and bus writes of the I2C interrupt for the largest frame and of the tick that
    draws it.
12. Stack: the deepest use of the new code; the depth of an interrupt and of a draw, added
    for the case of the one arriving at the deepest point of the other.
13. A saved mode 9 after a restart: the boot mode first, mode 9 only after the first E3,
    and E5 brings the GIF back.
14. The patched call sites keep every register the code after them may read: r1-r12 and
    sp around receive_frame (0x8296), r4-r11 and sp around host_drawing_tick (0xcee2).
15. Stale RAM in mode 9: when mode 9 was saved and the first E3 comes before the boot step
    ends, the hook's first call is in mode 9 with whatever the patch's RAM held before the
    restart; a valid frame there is drawn, a malformed one is not and harms nothing, and a
    stale keep-alive falls back only to a mode E5 could select.

Ends with ALL CHECKS PASSED.
"""
import random
import struct
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent.parent))
sys.path.insert(0, str(HERE))

import build_btop                                                       # noqa: E402
from unicorn import UC_HOOK_CODE, UC_HOOK_MEM_READ, arm_const           # noqa: E402
import emulated_panel as E                                              # noqa: E402
from aorus_lcd import protocol as P                                     # noqa: E402

MAGIC = bytes.fromhex("cb55ac38")
OP_DRAW = 0xB0
HOST_DRAWING_MODE, GIF_MODE, BOOT_MODE = 9, 6, 11          # raw modes, as E5 byte 5
STATUS_ACCEPTED, STATUS_BUSY, STATUS_NOT_DRAWING, STATUS_MALFORMED = 0, 1, 2, 3
BOOT_TICKS = 5                     # the boot step is over after the first tick (boot animation absent)
WIDTH, HEIGHT = 320, 170

# btop.s's RAM
PATCH_STATE, SLOT = build_btop.constant("PATCH_STATE"), build_btop.constant("SLOT")
PENDING, HEARD, FALLBACK_MODE, KEEPALIVE_SECONDS, REJECTED, SILENT_TICKS = (
    build_btop.constant(name) for name in ("PENDING", "HEARD", "FALLBACK_MODE", "KEEPALIVE_SECONDS",
                                           "REJECTED", "SILENT_TICKS"))
POWER_ON_GARBAGE = (SLOT, PATCH_STATE + SILENT_TICKS + 4)        # the patch's RAM, from the slot to the state's end
RX_FRAME = build_btop.constant("RX_FRAME")                  # where the I2C interrupt assembles a frame

# firmware RAM that selects and holds the effect steps after the mode dispatch (README.md, f15-btop)
EFFECT_STEPS = (0x20000033, 0x20000034, 0x20000035)        # 3 runs an effect step (0xcf3a-0xcf5a)
EFFECT_STATE = (0x20000011, 0x20000015)                     # the bytes the step at 0xa204 counts in
RAM_COMPARED = (0x20000000, 0x20002B10)                     # .data and .bss, not the stack
ANIMATION_FRAME_REQUEST = 0x20000021                        # E5 and F2 END write 1: restart the GIF there
GIF16_FRAME_NUMBER = 0x20003C10                             # f15-gif16's own 16-bit frame number
NO_REQUEST = 0xFF


# ---- frames ------------------------------------------------------------------------------

def command(opcode, tail=b""):
    return bytes([opcode]) + MAGIC + bytes(tail) + bytes(251 - len(tail))


def record(x, y, width, height, ink, paper, bits):
    """A B0 record; `bits` is a sequence of 0/1, one per pixel, row by row."""
    bitmap = bytearray((len(bits) + 7) // 8)
    for n, bit in enumerate(bits):
        if bit:
            bitmap[n // 8] |= 0x80 >> (n % 8)
    return struct.pack("<HBBBHH", x, y, width, height, ink, paper) + bytes(bitmap)


def draw_command(records, sequence=0, fallback=GIF_MODE, keepalive=0, count=None):
    """A B0 frame. `count` overrides the record count (for malformed frames)."""
    body = bytes([OP_DRAW]) + MAGIC + bytes([sequence, fallback, keepalive,
                                              len(records) if count is None else count])
    body += b"".join(records)
    assert len(body) <= 254, f"{len(body)} bytes of records do not fit"
    body += bytes(254 - len(body))
    return body + struct.pack("<H", sum(body) & 0xFFFF)


def with_checksum(frame):
    return frame[:254] + struct.pack("<H", sum(frame[:254]) & 0xFFFF)


def paint(picture, x, y, width, height, ink, paper, bits):
    """What the firmware should draw for one record."""
    for n, bit in enumerate(bits):
        picture[y + n // width][x + n % width] = ink if bit else paper


# ---- panels ------------------------------------------------------------------------------

def images():
    gif16, btop = build_btop.build()
    assert build_btop.OUTPUT.read_bytes() == btop, f"{build_btop.OUTPUT} is stale: run build_btop.py"
    return gif16, btop


def solid_gif(frame_count):
    """A GIF whose frame n is one colour, n; the payload as the host would upload it."""
    frames = [struct.pack("<H", n) * P.FRAME_PIXELS for n in range(frame_count)]
    return P.gif_upload(frames, 1).payload


def booted(image, gif_frames=None, ram_garbage=None, config_page=None):
    flash = {E.GIF_CHIP: bytearray(solid_gif(gif_frames))} if gif_frames else {}
    panel = E.EmulatedPanel(image, flash=flash, config_page=config_page, ram_before_boot=ram_garbage)
    panel.run(BOOT_TICKS)
    if gif_frames:                 # what an upload of that GIF into bank 1 leaves in RAM
        panel.w8(E.GIF_BANK, 1)
        panel.w16(E.FRAME_COUNT, gif_frames)
        panel.w8(E.FRAME_DELAY, 1)
        panel.w8(E.GIF_VALID, 1)
        panel.w8(E.GIF_LATCH, 0)
    return panel


def select(panel, raw_mode, ticks=3):
    panel.write(command(0xE5, [raw_mode]))
    panel.run(ticks)


def send(panel, frame):
    """Write a frame and read its reply."""
    panel.write(frame)
    return panel.read(4)


def drawing_panel(image):
    panel = booted(image)
    select(panel, HOST_DRAWING_MODE)
    assert panel.r8(E.RAW_MODE) == HOST_DRAWING_MODE
    return panel


def state(panel, field, size=1):
    data = panel.uc.mem_read(PATCH_STATE + field, size)
    return int.from_bytes(data, "little")


def ram(panel, area=RAM_COMPARED):
    return bytes(panel.uc.mem_read(area[0], area[1] - area[0]))


def lcd_state(panel):
    return panel.lcd.bus_writes, panel.lcd.picture()


# ---- 1. boot ---------------------------------------------------------------------------------

def check_boot(gif16, btop):
    reference = booted(gif16)
    first, end = POWER_ON_GARBAGE
    garbage = bytes(random.Random(1).randrange(256) for _ in range(end - first))
    for panel in (booted(btop), booted(btop, ram_garbage=(first, garbage))):
        assert panel.r8(E.RAW_MODE) == reference.r8(E.RAW_MODE) == BOOT_MODE
        assert lcd_state(panel) == lcd_state(reference), "the boot drew something else"
        assert ram(panel) == ram(reference), "start-up or main init left other RAM"
        assert [state(panel, f) for f in (PENDING, HEARD, KEEPALIVE_SECONDS)] == [0, 0, 0]
        assert state(panel, SILENT_TICKS, 4) == 0
    print(f"1. boot: same RAM, screen ({reference.lcd.bus_writes} LCD writes) and boot mode {BOOT_MODE} as "
          "f15-gif16; garbage left above the stack is cleared by the first ticks")


# ---- 2. the other modes ---------------------------------------------------------------------

MODES_THE_EMULATOR_RUNS = (0, 4, 5, GIF_MODE, 7, 8, BOOT_MODE)
OVERLAY_ON = command(0xE1, [1, 1, 1, 1, 1, 1, 1, 1, 2])                # every widget, 2 s
SENSORS = command(0xE3, bytes([55, 0x07, 0xD0, 40, 0x05, 0xDC, 0x27, 0x10, 60, 0, 120, 0x01, 0x90]))


def check_other_modes_unchanged(gif16, btop):
    for raw_mode in MODES_THE_EMULATOR_RUNS:
        panels = [booted(image, gif_frames=300) for image in (gif16, btop)]
        for panel in panels:
            panel.write(OVERLAY_ON)
            panel.write(SENSORS)
            select(panel, raw_mode, ticks=12)
        reference, patched = panels
        assert patched.r8(E.RAW_MODE) == raw_mode
        assert lcd_state(patched) == lcd_state(reference), f"mode {raw_mode} draws differently"
        assert ram(patched) == ram(reference), f"mode {raw_mode} leaves other RAM"
    print(f"2. modes {', '.join(map(str, MODES_THE_EMULATOR_RUNS))} with the overlay on: same screen and RAM "
          "as f15-gif16 over 12 ticks each")


# ---- 3. long GIFs -----------------------------------------------------------------------------

def gif_frames_shown(panel, ticks):
    shown = []
    for _ in range(ticks):
        panel.run(1)
        shown.append(panel.lcd.picture()[HEIGHT // 2][WIDTH // 2])
    return shown


def check_long_gif(btop):
    panel = booted(btop, gif_frames=300)
    select(panel, GIF_MODE, ticks=1)
    panel.w8(ANIMATION_FRAME_REQUEST, 250)      # a request to go on from frame 250
    assert gif_frames_shown(panel, 12) == list(range(250, 262))
    panel.w16(GIF16_FRAME_NUMBER, 297)          # frame numbers above 255 live only here
    panel.w8(ANIMATION_FRAME_REQUEST, NO_REQUEST)
    assert gif_frames_shown(panel, 5) == [297, 298, 299, 1, 2]
    print("3. a 300-frame GIF through the main loop: frames 250-261 in order, then 297, 298, 299, 1, 2")


# ---- 4. good frames ------------------------------------------------------------------------------

def random_record(rnd, room):
    """A record of random shape and position, with at most `room` bytes."""
    while True:
        width = rnd.choice([1, 2, 5, 10, 64, 255, rnd.randint(1, 255)])
        height = rnd.choice([1, 8, 16, 170, rnd.randint(1, 170)])
        if 9 + (width * height + 7) // 8 <= room:
            break
    x = rnd.choice([0, WIDTH - width, rnd.randint(0, WIDTH - width)])
    y = rnd.choice([0, HEIGHT - height, rnd.randint(0, HEIGHT - height)])
    bits = [rnd.randint(0, 1) for _ in range(width * height)]
    return (x, y, width, height, rnd.randrange(0x10000), rnd.randrange(0x10000), bits)


def check_good_frames(btop):
    rnd = random.Random(20261129)
    panel = drawing_panel(btop)
    expected = panel.lcd.picture()
    frames = 0
    for sequence in range(60):
        records, room = [], 245
        while room >= 10 and len(records) < rnd.choice([1, 3, 30]):
            fields = random_record(rnd, room)
            records.append(fields)
            room -= len(record(*fields))
        reply = send(panel, draw_command([record(*fields) for fields in records], sequence))
        assert reply == bytes([OP_DRAW, STATUS_ACCEPTED, sequence, 0]), reply.hex(" ")
        writes = panel.lcd.bus_writes
        panel.run(1)
        for fields in records:
            paint(expected, *fields)
        assert panel.lcd.picture() == expected, f"frame {sequence} drew wrong pixels"
        pixels = sum(width * height for _, _, width, height, *_ in records)
        # MADCTL and its parameter; per record RASET, CASET (each with 4 parameters) and RAMWR;
        # two bytes per pixel; then the whole-screen window and RAMWR again
        assert panel.lcd.bus_writes - writes == 2 + 11 * len(records) + 2 * pixels + 11
        assert (panel.lcd.columns, panel.lcd.rows, panel.lcd.command) == ((0, 319), (35, 204), 0x2C)
        frames += 1
    filling = (0, 0, 236, 8, 0x07E0, 0xF81F, [rnd.randint(0, 1) for _ in range(236 * 8)])  # 245 bytes
    assert send(panel, draw_command([record(*filling)], 99))[1] == STATUS_ACCEPTED
    panel.run(1)
    paint(expected, *filling)
    assert panel.lcd.picture() == expected, "a record filling the whole record area"
    frames += 1
    print(f"4. {frames} frames of random records (1 to 30 each, up to 255x170 pixels, at the screen's edges): "
          "every pixel as expected, LCD left on the whole screen with RAMWR")


# ---- 5. malformed frames ------------------------------------------------------------------------

def frame_with_record_area(area, count):
    """A B0 frame whose record area (bytes 9-253) is `area`, cut or padded to 245 bytes."""
    body = bytes([OP_DRAW]) + MAGIC + bytes([0, GIF_MODE, 0, count]) + area[:245].ljust(245, b"\0")
    return with_checksum(body + b"\0\0")


def malformed_frames():
    good_record = record(10, 10, 5, 8, 0xFFFF, 0, [1] * 40)
    good = draw_command([good_record])
    yield "bad magic, byte 1", with_checksum(good[:1] + b"\xcc" + good[2:])
    yield "bad magic, byte 4", with_checksum(good[:4] + b"\x39" + good[5:])
    yield "checksum off by one", good[:254] + struct.pack("<H", (sum(good[:254]) + 1) & 0xFFFF)
    yield "a data byte changed after the checksum", good[:20] + bytes([good[20] ^ 1]) + good[21:]
    for fallback in (0, 8, HOST_DRAWING_MODE, BOOT_MODE, 255):
        yield f"fallback mode {fallback}", draw_command([good_record], fallback=fallback)
    yield "more records counted than sent", draw_command([good_record], count=2)
    yield "record count 255", draw_command([good_record], count=255)
    yield "x + width = 321", draw_command([record(316, 0, 5, 8, 1, 2, [0] * 40)])
    yield "x = 320", draw_command([record(320, 0, 1, 1, 1, 2, [0])])
    yield "y + height = 171", draw_command([record(0, 163, 5, 8, 1, 2, [0] * 40)])
    yield "width 0", draw_command([record(0, 0, 0, 8, 1, 2, [])])
    yield "height 0", draw_command([record(0, 0, 5, 0, 1, 2, [])])
    header_of_a_large_record = struct.pack("<HBBBHH", 0, 0, 240, 8, 1, 2)        # needs 240 bitmap bytes
    yield "a bitmap one byte past byte 253", frame_with_record_area(header_of_a_large_record, count=1)
    filling = record(0, 0, 236, 8, 1, 2, [1] * (236 * 8))                       # exactly 245 bytes
    yield "a second record with no room left", frame_with_record_area(filling, count=2)
    nearly_filling = record(0, 0, 232, 8, 1, 2, [1] * (232 * 8))                # 241 bytes: 4 left
    yield "a second header cut by the checksum", frame_with_record_area(nearly_filling, count=2)


def reads_past_the_frame(panel):
    """A list that collects the addresses the new code reads just past the received frame."""
    reads = []
    new_code = range(build_btop.DEMO_START, build_btop.DEMO_END)

    def collect(uc, _access, address, _size, _value, _user):
        if uc.reg_read(arm_const.UC_ARM_REG_PC) in new_code:
            reads.append(address)
    panel.uc.hook_add(UC_HOOK_MEM_READ, collect, begin=RX_FRAME + 256, end=RX_FRAME + 256 + 64)
    return reads


def check_malformed_frames(btop):
    panel = drawing_panel(btop)
    stray_reads = reads_past_the_frame(panel)
    kinds = 0
    for rejected, (description, frame) in enumerate(malformed_frames(), start=1):
        assert len(frame) == 256, description
        screen = lcd_state(panel)
        reply = send(panel, frame)
        assert reply == bytes([OP_DRAW, STATUS_MALFORMED, frame[5], rejected]), f"{description}: {reply.hex(' ')}"
        assert not stray_reads, f"{description}: read past the frame at {[hex(a) for a in stray_reads]}"
        panel.run(3)
        assert lcd_state(panel) == screen, f"{description}: something was drawn"
        assert state(panel, PENDING) == 0
        kinds += 1
    print(f"5. {kinds} kinds of malformed frame: each rejected as malformed and counted, nothing drawn, "
          "nothing read past the frame")


# ---- 6. status codes ----------------------------------------------------------------------------

def check_status_codes(btop):
    cell = record(0, 0, 5, 8, 0xFFFF, 0, [1] * 40)
    panel = booted(btop, gif_frames=4)
    select(panel, GIF_MODE)
    assert send(panel, draw_command([cell], sequence=7)) == bytes([OP_DRAW, STATUS_NOT_DRAWING, 7, 1])
    assert send(panel, draw_command([], sequence=8)) == bytes([OP_DRAW, STATUS_NOT_DRAWING, 8, 2])
    select(panel, HOST_DRAWING_MODE)
    assert send(panel, draw_command([cell], sequence=9)) == bytes([OP_DRAW, STATUS_ACCEPTED, 9, 2])
    assert send(panel, draw_command([cell], sequence=10)) == bytes([OP_DRAW, STATUS_BUSY, 10, 3])
    assert send(panel, draw_command([], sequence=11)) == bytes([OP_DRAW, STATUS_ACCEPTED, 11, 3])
    panel.run(1)
    assert send(panel, draw_command([cell], sequence=12)) == bytes([OP_DRAW, STATUS_ACCEPTED, 12, 3])
    try:
        panel.read(4)
        raise AssertionError("a second read of one reply must find nothing queued")
    except E.BusTimeout:
        pass
    print("6. replies: not in mode 9 -> 2, a frame before the last one was drawn -> 1, an empty frame -> 0 "
          "even then; the sequence number is echoed and every rejection counted; nothing is queued twice")


# ---- 7. quiet mode ------------------------------------------------------------------------------------

def check_quiet_mode(btop):
    panel = booted(btop)
    panel.write(OVERLAY_ON)
    panel.write(SENSORS)
    for address in EFFECT_STEPS:
        panel.w8(address, 3)
    select(panel, HOST_DRAWING_MODE, ticks=3)                     # E5 itself repaints once (0x6b58)
    writes, effects_before = panel.lcd.bus_writes, ram(panel, EFFECT_STATE)
    panel.run(500)
    assert panel.lcd.bus_writes == writes, "mode 9 drew"
    assert ram(panel, EFFECT_STATE) != effects_before, "the effect steps after the dispatch must still run"
    print("7. mode 9: no LCD write in 500 ticks with every overlay widget and effect step on; "
          "the effect steps still run (they touch RAM only)")


# ---- 8. leaving mode 9 ------------------------------------------------------------------------------

def check_leaving_drops_a_pending_frame(btop):
    panel = drawing_panel(btop)
    marker = record(0, 0, 8, 8, 0x1234, 0x1234, [1] * 64)
    assert send(panel, draw_command([marker]))[1] == STATUS_ACCEPTED
    panel.write(command(0xE5, [BOOT_MODE]))
    panel.run(1)
    assert state(panel, PENDING) == 0
    select(panel, HOST_DRAWING_MODE)
    assert panel.lcd.picture()[0][0] != 0x1234, "a frame from before the mode change was drawn"
    print("8. a frame still waiting when E5 leaves mode 9 is dropped, not drawn after a later return")


# ---- 9. keep-alive ------------------------------------------------------------------------------------

E5_WRITES = (0x2000001F, 0x20000021, 0x20000038, 0x20000039, 0x2000003A, 0x2000003B, 0x2000003C,
             0x2000003D, 0x20000042, 0x20000043, 0x2000004D, 0x2000004E, 0x200000FC)   # 0x8398-0x83ea


def changed_ram(before, after):
    return {RAM_COMPARED[0] + n: after[n] for n in range(len(before)) if before[n] != after[n]}


def check_fallback_stores_equal_e5(btop, raw_mode):
    """Twin panels in mode 9: one about to fall back to `raw_mode`, one given E5."""
    fallback, by_e5 = drawing_panel(btop), drawing_panel(btop)
    fallback.uc.mem_write(PATCH_STATE + KEEPALIVE_SECONDS, bytes([1]))
    fallback.uc.mem_write(PATCH_STATE + FALLBACK_MODE, bytes([raw_mode]))
    fallback.uc.mem_write(PATCH_STATE + SILENT_TICKS, struct.pack("<I", 999))
    before = ram(fallback)
    fallback.call(build_btop.HOST_DRAWING_TICK)
    by_fallback = changed_ram(before, ram(fallback))
    before = ram(by_e5)
    by_e5.write(command(0xE5, [raw_mode]))
    by_command = changed_ram(before, ram(by_e5))
    assert fallback.r8(E.RAW_MODE) == raw_mode
    assert set(by_fallback) <= set(E5_WRITES), f"the fallback wrote {sorted(map(hex, set(by_fallback) - set(E5_WRITES)))}"
    assert by_fallback == {a: v for a, v in by_command.items() if a in E5_WRITES}, (by_fallback, by_command)


def check_keep_alive(btop):
    panel = drawing_panel(btop)
    assert send(panel, draw_command([], keepalive=1, fallback=GIF_MODE))[1] == STATUS_ACCEPTED
    panel.run(1 + 999)
    assert panel.r8(E.RAW_MODE) == HOST_DRAWING_MODE, "fell back too early"
    panel.run(1)
    assert panel.r8(E.RAW_MODE) == GIF_MODE, "did not fall back after 1000 silent ticks"
    for raw_mode in (1, 4, 5, GIF_MODE, 7, 10):
        check_fallback_stores_equal_e5(btop, raw_mode)

    alive = drawing_panel(btop)
    for _ in range(4):
        assert send(alive, draw_command([], keepalive=1))[1] == STATUS_ACCEPTED
        alive.run(900)
    never = drawing_panel(btop)
    send(never, draw_command([], keepalive=0))
    never.run(3000)
    assert alive.r8(E.RAW_MODE) == never.r8(E.RAW_MODE) == HOST_DRAWING_MODE
    print("9. keep-alive 1 s: still mode 9 after 999 silent ticks, the fallback mode at the 1000th; for "
          "modes 1, 4, 5, 6, 7, 10 the fallback makes exactly E5's RAM stores; frames every 900 ticks "
          "keep mode 9; keep-alive 0 never falls back")


# ---- 10. no demo latch ------------------------------------------------------------------------------------

def check_no_demo_latch(gif16, btop):
    """The parser sets the latch as the frame arrives (0x8296). The demo itself cannot run
    here: it draws built-in art from flash chip 1, which the emulator does not have."""
    stock, patched = booted(gif16), booted(btop)
    for panel in (stock, patched):
        panel.write(command(0x77))
    assert stock.r8(E.DEMO_LATCH) == 1 and patched.r8(E.DEMO_LATCH) == 0
    patched.run(5)
    assert patched.r8(E.DEMO_LATCH) == 0 and patched.r8(E.RAW_MODE) == BOOT_MODE
    print("10. 0x77: latches the demo mode on f15-gif16, does nothing on f15-btop")


# ---- 11. time -----------------------------------------------------------------------------------------

CYCLES_PER_INSTRUCTION = 1.5       # Cortex-M3 with flash wait states [I]
CYCLES_PER_BUS_WRITE = 19          # EBI address 3+5, write 3+3+5 cycles (0x9c14) [I]
CPU_HZ = 96_000_000


def microseconds(instructions, bus_writes=0):
    return (instructions * CYCLES_PER_INSTRUCTION + bus_writes * CYCLES_PER_BUS_WRITE) / CPU_HZ * 1e6


def most_pixels_frame():
    """One record filling the frame: 236 x 8 = 1,888 pixels, the most a frame can carry."""
    return draw_command([record(0, 0, 236, 8, 0xFFFF, 0, [1, 0] * 944)])


def most_records_frame():
    """24 one-pixel records of 10 bytes: the most records a frame can carry."""
    return draw_command([record(n, 0, 1, 1, 0xFFFF, 0, [1]) for n in range(24)])


def last_byte_interrupt(panel, frame):
    """Instructions of the I2C interrupt for the frame's last byte, which runs the parser."""
    panel.write(frame[:255])
    panel.w32(E.I2C_STATUS, E.I2C_BYTE_RECEIVED)
    panel.w32(E.I2C_DATA, frame[255])
    _, instructions = panel.call(E.I2C_INTERRUPT, count_instructions=True)
    return instructions


def drawing_tick(panel):
    """Instructions and LCD writes of the hook drawing the frame in the slot."""
    writes = panel.lcd.bus_writes
    _, instructions = panel.call(build_btop.HOST_DRAWING_TICK, count_instructions=True)
    return instructions, panel.lcd.bus_writes - writes


def gif_tick_instructions(btop):
    """Instructions of one main-loop tick that draws a GIF frame: what the stock firmware
    already spends in one pass, many times a second."""
    panel = booted(btop, gif_frames=4)
    select(panel, GIF_MODE, ticks=1)
    executed = [0]
    hook = panel.uc.hook_add(UC_HOOK_CODE, lambda *_: executed.__setitem__(0, executed[0] + 1))
    panel.run(1)
    panel.uc.hook_del(hook)
    return executed[0]


def check_time(btop):
    gif_tick = gif_tick_instructions(btop)
    d6 = last_byte_interrupt(drawing_panel(btop), command(0xD6))
    print(f"11. time [I: {CYCLES_PER_INSTRUCTION} cycles per instruction, {CYCLES_PER_BUS_WRITE} per LCD write, "
          f"96 MHz]; for comparison: the interrupt for a D6 query {d6} instructions, a tick that draws a GIF "
          f"frame {gif_tick} instructions")
    for name, frame in (("1,888 pixels in one record", most_pixels_frame()),
                        ("24 one-pixel records", most_records_frame())):
        panel = drawing_panel(btop)
        receive = last_byte_interrupt(panel, frame)
        assert panel.read(4)[1] == STATUS_ACCEPTED
        tick, bus = drawing_tick(panel)
        print(f"   {name}: the interrupt {receive} instructions, about {microseconds(receive):.0f} us; "
              f"the tick that draws it {tick} instructions and {bus} LCD writes, about "
              f"{microseconds(tick, bus):.0f} us")
        assert microseconds(receive) < 100, "the interrupt must stay short"
        assert tick < gif_tick / 10, "drawing a frame must cost far less than a GIF tick"


# ---- 12. stack ----------------------------------------------------------------------------------------

STACK_PAINT = 0x5C


def stack_used(panel, action):
    """Bytes of stack below the main loop's stack pointer that `action` touched."""
    sp = panel.uc.reg_read(arm_const.UC_ARM_REG_SP)
    bottom = 0x20002B10
    panel.uc.mem_write(bottom, bytes([STACK_PAINT]) * (sp - bottom))
    action()
    painted = bytes(panel.uc.mem_read(bottom, sp - bottom))
    return sp - bottom - next(n for n, byte in enumerate(painted) if byte != STACK_PAINT)


def check_stack(btop):
    panel = drawing_panel(btop)
    frame = most_pixels_frame()
    receive = stack_used(panel, lambda: panel.write(frame))
    draw = stack_used(panel, lambda: panel.run(1))
    gif = booted(btop, gif_frames=4)
    select(gif, GIF_MODE, ticks=1)
    gif_tick = stack_used(gif, lambda: gif.run(1))
    worst = draw + receive
    print(f"12. stack below the main loop: receiving a frame {receive} bytes, a tick that draws one {draw}, "
          f"the two added (an interrupt at the deepest point of a draw) {worst}; a GIF tick {gif_tick}; "
          "the stack has 4096")
    assert worst < 1024


# ---- 13. a saved mode 9 -------------------------------------------------------------------------------

def check_saved_mode_9(btop):
    panel = booted(btop, gif_frames=4)
    select(panel, HOST_DRAWING_MODE)
    panel.write(command(0xAA))                    # save the config (F1 and F2 END save it too)
    panel.run(2)
    saved = panel.saved_configs[-1]
    assert saved[0] == HOST_DRAWING_MODE
    restarted = booted(btop, gif_frames=4, config_page=saved)
    assert restarted.r8(E.RAW_MODE) == BOOT_MODE
    restarted.write(SENSORS)                      # the first E3 re-applies the saved config
    restarted.run(3)
    assert restarted.r8(E.RAW_MODE) == HOST_DRAWING_MODE
    writes = restarted.lcd.bus_writes
    restarted.run(50)
    assert restarted.lcd.bus_writes == writes
    select(restarted, GIF_MODE)
    assert restarted.r8(E.RAW_MODE) == GIF_MODE and restarted.lcd.bus_writes > writes
    print("13. mode 9 saved by AA, then a restart: boot mode 11 first; the first E3 selects mode 9, which "
          "stays quiet; E5 06 brings the GIF back")


# ---- 14. registers at the patched sites ----------------------------------------------------------

def registers(uc, names):
    return [uc.reg_read(getattr(arm_const, f"UC_ARM_REG_{name}")) for name in names]


AFTER_RECEIVE_FRAME = ("R1", "R2", "R3", "R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "R12", "SP")
AFTER_THE_HOOK = ("R4", "R5", "R6", "R7", "R8", "R9", "R10", "R11", "SP")
SITES_AND_RETURNS = {0x8296: (0x829A, AFTER_RECEIVE_FRAME), 0xCEE2: (0xCEE6, AFTER_THE_HOOK)}


def watch_call_sites(panel):
    """Compare the registers before each patched call and after it returns. Returns
    (calls seen per site, mismatches)."""
    seen, mismatches, before = {site: 0 for site in SITES_AND_RETURNS}, [], {}
    for site, (after, names) in SITES_AND_RETURNS.items():
        def at_site(uc, _address, _size, _user, site=site, names=names):
            before[site] = registers(uc, names)

        def after_return(uc, _address, _size, _user, site=site, names=names):
            seen[site] += 1
            if registers(uc, names) != before[site]:
                mismatches.append((hex(site), dict(zip(names, map(hex, before[site]))),
                                   dict(zip(names, map(hex, registers(uc, names))))))
        panel.uc.hook_add(UC_HOOK_CODE, at_site, begin=site, end=site)
        panel.uc.hook_add(UC_HOOK_CODE, after_return, begin=after, end=after)
    return seen, mismatches


def check_registers_kept_at_the_sites(btop):
    panel = booted(btop, gif_frames=4)
    seen, mismatches = watch_call_sites(panel)
    select(panel, GIF_MODE)                                       # the hook in another mode
    send(panel, draw_command([]))                                 # not drawing: rejected
    select(panel, HOST_DRAWING_MODE)
    send(panel, draw_command([record(1, 2, 5, 8, 0xFFFF, 0, [1, 0] * 20)], keepalive=1))
    send(panel, draw_command([], count=1))                        # malformed
    panel.run(1)                                                  # draws the frame
    panel.run(1001)                                               # silent: falls back to the GIF
    assert panel.r8(E.RAW_MODE) == GIF_MODE
    assert not mismatches, mismatches
    assert all(seen.values()), seen
    print(f"14. registers kept at 0x8296 ({seen[0x8296]} calls) and 0xcee2 ({seen[0xCEE2]} calls), through "
          "accepted, rejected and malformed frames, a draw, the fallback and another mode")


# ---- 15. stale RAM in mode 9 ------------------------------------------------------------------------

def stale_state(pending=0, fallback=GIF_MODE, keepalive=0, silent_ticks=0):
    """The patch's state bytes as a session before a restart could have left them."""
    return bytes([pending, 0, fallback, keepalive, 0, 0, 0, 0]) + struct.pack("<I", silent_ticks)


def restarted_in_mode_9(btop, saved_config, slot, state_bytes):
    """A restart with mode 9 saved and the first E3 before the first tick. Returns the panel
    after a few ticks and the raw mode of the hook's first call."""
    ram = slot.ljust(PATCH_STATE - SLOT, b"\0") + state_bytes
    panel = E.EmulatedPanel(btop, config_page=saved_config, ram_before_boot=(SLOT, ram))
    panel.write(SENSORS)
    first_call = []
    hook = panel.uc.hook_add(UC_HOOK_CODE, lambda *_: first_call or first_call.append(panel.r8(E.RAW_MODE)),
                             begin=build_btop.HOST_DRAWING_TICK, end=build_btop.HOST_DRAWING_TICK)
    panel.run(3)
    panel.uc.hook_del(hook)
    return panel, first_call[0]


def check_stale_ram_in_mode_9(btop):
    saver = booted(btop, gif_frames=4)
    select(saver, HOST_DRAWING_MODE)
    saver.write(command(0xAA))
    saver.run(2)
    saved = saver.saved_configs[-1]

    marker = draw_command([record(0, 0, 8, 8, 0x1234, 0x1234, [1] * 64)])
    panel, first_mode = restarted_in_mode_9(btop, saved, marker, stale_state(pending=1))
    assert first_mode == HOST_DRAWING_MODE, "the scenario must reach the hook in mode 9"
    assert panel.lcd.picture()[0][0] == 0x1234 and state(panel, PENDING) == 0

    width_0 = with_checksum(draw_command([])[:8] + b"\x01" + struct.pack("<HBBBHH", 0, 0, 0, 8, 1, 2)
                            + bytes(254 - 18) + b"\0\0")
    panel, _ = restarted_in_mode_9(btop, saved, width_0, stale_state(pending=1))
    writes = panel.lcd.bus_writes
    panel.run(5)
    assert panel.lcd.bus_writes == writes and state(panel, PENDING) == 0
    assert panel.r8(E.RAW_MODE) == HOST_DRAWING_MODE

    panel, _ = restarted_in_mode_9(btop, saved, b"", stale_state(keepalive=1, silent_ticks=5000))
    assert panel.r8(E.RAW_MODE) == GIF_MODE
    for invalid in (0, HOST_DRAWING_MODE, BOOT_MODE, 0xEE):
        panel, _ = restarted_in_mode_9(btop, saved, b"", stale_state(fallback=invalid, keepalive=1,
                                                                     silent_ticks=5000))
        assert panel.r8(E.RAW_MODE) == HOST_DRAWING_MODE, f"fell back to raw mode {invalid}"
    print("15. a restart into a saved mode 9 with the first E3 before the boot step: the hook's first "
          "call is in mode 9; a stale valid frame is drawn, a stale width-0 record is not and harms "
          "nothing; a stale keep-alive falls back to mode 6, never to 0, 9, 11 or 0xEE")


def main():
    gif16, btop = images()
    print(f"--- f15-btop ({build_btop.OUTPUT.name}) against f15-gif16")
    check_boot(gif16, btop)
    check_other_modes_unchanged(gif16, btop)
    check_long_gif(btop)
    check_good_frames(btop)
    check_malformed_frames(btop)
    check_status_codes(btop)
    check_quiet_mode(btop)
    check_leaving_drops_a_pending_frame(btop)
    check_keep_alive(btop)
    check_no_demo_latch(gif16, btop)
    check_time(btop)
    check_stack(btop)
    check_saved_mode_9(btop)
    check_registers_kept_at_the_sites(btop)
    check_stale_ram_in_mode_9(btop)
    print("ALL CHECKS PASSED")


if __name__ == "__main__":
    main()
