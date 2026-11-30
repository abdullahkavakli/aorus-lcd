"""Drawing from the computer (B0, patched firmware f15-btop): frames, the packing of cells
into records, and the HostDrawing session, against the fake panel of drawing_fakes.py."""
import random
import struct

import pytest

from aorus_lcd import btop as B
from aorus_lcd import drawing as D
from aorus_lcd import protocol as P
from aorus_lcd.cells import COLUMNS, ROWS, Glyphs, picture
from aorus_lcd.drawing import MAX_RUN, HostDrawing, changed_runs, frame_records, spare_rows
from aorus_lcd.panel import BusLock, Panel
from aorus_lcd.terminal import BLANK
from aorus_lcd.transport import TransportError
from drawing_fakes import HOST_DRAWING_RAW, STOCK_MARK, FakeDrawingLcd

KEEPALIVE = 10

@pytest.fixture(scope="module")
def glyphs():
    return Glyphs()


def panel_on(lcd, sleeps=None):
    return Panel(lcd, lock=BusLock("aorus-lcd-test"), sleep=(sleeps.append if sleeps is not None else lambda s: None))


def random_cells(rnd, chars="ab ?│─┼╭╯⣿⣀⡇▁▅█■▲▼%°"):
    colours = [(0, 0, 0), (255, 255, 255), (204, 204, 204), (230, 60, 60), (80, 200, 120)]
    return [[(rnd.choice(chars), rnd.choice(colours), rnd.choice(colours[:2])) for _ in range(COLUMNS)]
            for _ in range(ROWS)]


def as_rgb565(image):
    return [[P.rgb565(image.getpixel((x, y))) for x in range(P.W)] for y in range(P.H)]


# ---- the frame ----------------------------------------------------------------------------

def test_a_draw_frame_has_the_layout_the_firmware_checks():
    record = P.bitmap_record(10, 20, 5, 8, 0xF800, 0x001F, bytes([0xAA, 0x55, 0xFF, 0x00, 0x0F]))
    frame = P.draw_frame(7, [record], P.MODE_GIF, 12)
    assert len(frame) == 256
    assert frame[:9] == bytes([0xB0, 0xCB, 0x55, 0xAC, 0x38, 7, P.raw_mode(P.MODE_GIF), 12, 1])
    assert frame[9:23] == bytes.fromhex("0a0014050800f81f00aa55ff000f")
    assert frame[23:254] == bytes(231)
    assert struct.unpack_from("<H", frame, 254)[0] == sum(frame[:254]) & 0xFFFF


def test_the_checksum_covers_a_completely_full_record_area():
    record = P.bitmap_record(0, 0, 236, 8, 0xFFFF, 0, bytes([0x5A]) * 236)        # 245 bytes: the whole area
    frame = P.draw_frame(0x20, [record], P.MODE_GIF, 0)
    assert frame[253] == 0x5A
    assert struct.unpack_from("<H", frame, 254)[0] == sum(frame[:254]) & 0xFFFF
    lcd = FakeDrawingLcd(raw_mode=HOST_DRAWING_RAW)
    lcd.write(0x61, frame)
    assert lcd.read(0x61, 4)[1] == P.DRAW_ACCEPTED


def test_records_and_frames_refuse_what_the_firmware_would_reject():
    with pytest.raises(ValueError, match="not inside"):
        P.bitmap_record(316, 0, 5, 8, 0, 0, bytes(5))
    with pytest.raises(ValueError, match="not inside"):
        P.bitmap_record(0, 0, 0, 8, 0, 0, b"")
    with pytest.raises(ValueError, match="bitmap bytes"):
        P.bitmap_record(0, 0, 5, 8, 0, 0, bytes(4))
    with pytest.raises(ValueError, match="do not fit"):
        P.draw_frame(0, [P.bitmap_record(0, 0, 255, 8, 0, 0, bytes(255))], P.MODE_GIF, 0)
    with pytest.raises(ValueError, match="fallback"):
        P.draw_frame(0, [], P.MODE_HOST_DRAWING, 0)


def test_replies_firmware_mark_and_modes():
    assert P.parse_draw_reply(bytes([0xB0, 1, 9, 3])) == P.DrawReply(status=P.DRAW_BUSY, sequence=9, rejected=3)
    assert P.parse_draw_reply(bytes([0xD6, 0x15, 1, 2])) is None
    assert P.supports_drawing(bytes([0xD6, 0x15, 1, 0xB0]))
    assert not P.supports_drawing(bytes([0xD6, 0x15, 1, 0x02]))
    assert P.set_mode(P.MODE_HOST_DRAWING)[5] == HOST_DRAWING_RAW and P.set_mode(P.MODE_CAROUSEL)[5] == 10
    assert P.parse_mode(bytes([0xDE, HOST_DRAWING_RAW, 1, 0]))[0] == P.MODE_HOST_DRAWING
    assert P.rgb565((255, 255, 255)) == 0xFFFF and P.rgb565((255, 0, 0)) == 0xF800 and P.rgb565((0, 0, 255)) == 0x001F


# ---- cells into records ----------------------------------------------------------------------

def test_neighbouring_cells_with_the_same_colours_share_a_record(glyphs):
    white, red, black = (255, 255, 255), (255, 0, 0), (0, 0, 0)
    line = [("a", white, black), ("b", white, black), (" ", red, black), ("█", white, red), ("c", red, black)]
    cells = [line + [BLANK] * (COLUMNS - len(line))] + [[BLANK] * COLUMNS for _ in range(ROWS - 1)]
    shown = [list(row) for row in cells]
    shown[0][:5] = [BLANK] * 5
    runs = changed_runs(shown, cells, glyphs)
    # a and b are white on black; the blank shows only paper (black) and the full block only
    # ink (white), so both join them; c's red ink starts a new run.
    assert [(run.column, len(run.bits)) for run in runs] == [(0, 4), (4, 1)]
    assert (runs[0].ink, runs[0].paper) == (white, black)


def test_long_runs_are_split_and_every_frame_fits(glyphs):
    cells = [[("⣿", (255, 255, 255), (0, 0, 0))] * COLUMNS for _ in range(ROWS)]
    runs = changed_runs(None, cells, glyphs)
    assert all(len(run.bits) <= MAX_RUN for run in runs)
    frames = frame_records(runs, spare_rows())
    assert all(sum(record.size for record in records) <= P.DRAW_RECORD_AREA for records in frames)
    spare_row_bytes = 2 * (-(-255 // 8) + -(-65 // 8))     # two 320-pixel rows, each in records of 255 and 65
    assert sum(record.size - P.DRAW_RECORD_HEADER for records in frames for record in records) == \
        COLUMNS * ROWS * 5 + spare_row_bytes


def test_a_full_repaint_draws_exactly_the_picture(glyphs):
    rnd = random.Random(1)
    lcd = FakeDrawingLcd()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    for _ in range(3):
        cells = random_cells(rnd)
        drawing.show(cells)
        assert lcd.screen == as_rgb565(picture(cells, glyphs))
    assert lcd.rejected == 0


# ---- the session ------------------------------------------------------------------------------

def test_start_refuses_firmware_without_the_drawing_command(glyphs):
    lcd = FakeDrawingLcd(mark=STOCK_MARK)
    with pytest.raises(OSError, match="f15-btop"):
        HostDrawing(panel_on(lcd), glyphs, KEEPALIVE).start()
    assert ("write", P.OP_SET_MODE) not in lcd.operations and lcd.raw_mode == 6


def test_start_selects_the_drawing_mode_and_stop_puts_the_earlier_mode_back(glyphs):
    lcd = FakeDrawingLcd(raw_mode=P.raw_mode(P.MODE_TEXT))
    drawing = HostDrawing(panel_on(lcd), glyphs, 12)
    drawing.start()
    assert lcd.raw_mode == HOST_DRAWING_RAW
    drawing.show(random_cells(random.Random(2)))
    assert (lcd.fallback, lcd.keepalive) == (P.raw_mode(P.MODE_TEXT), 12)
    drawing.stop()
    assert lcd.raw_mode == P.raw_mode(P.MODE_TEXT)


def test_a_panel_left_in_the_drawing_mode_falls_back_to_the_gif(glyphs):
    lcd = FakeDrawingLcd(raw_mode=HOST_DRAWING_RAW)          # an earlier session that did not stop
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    drawing.stop()
    assert lcd.raw_mode == P.raw_mode(P.MODE_GIF)


def test_each_update_reports_its_frames(glyphs):
    lcd = FakeDrawingLcd()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    cells = random_cells(random.Random(10))
    drawing.show(cells)
    full = drawing.last_update
    assert full.full_repaint and full.frames == lcd.frames_with_records
    drawing.show(cells)
    assert drawing.last_update.frames == 1 and not drawing.last_update.full_repaint     # one empty frame
    assert str(full).startswith(f"full repaint: {full.frames} frames in ")


def test_only_changed_cells_are_sent_after_the_first_update(glyphs):
    rnd = random.Random(3)
    lcd = FakeDrawingLcd()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    cells = random_cells(rnd)
    drawing.show(cells)
    first = lcd.draw_frames
    changed = [list(row) for row in cells]
    changed[5][7] = ("x", (255, 255, 255), (0, 0, 0))
    drawing.show(changed)
    assert lcd.draw_frames - first == 2                      # one record, then the closing empty frame
    assert lcd.screen == as_rgb565(picture(changed, glyphs))


def test_every_read_is_followed_at_once_by_a_write(glyphs):
    lcd = FakeDrawingLcd()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    cells = random_cells(random.Random(4))
    for _ in range(3):
        drawing.show(cells)                                  # the last two change nothing
    reads = [n for n, operation in enumerate(lcd.operations) if operation == ("read",)]
    assert len(reads) == 2 + 1 + 3                           # D6, DE, then one per exchange: start() and 3 updates
    for n in reads[2:]:
        assert lcd.operations[n + 1] == ("write", P.OP_DRAW)


def test_a_rejected_frame_makes_the_next_update_repaint_everything(glyphs):
    rnd = random.Random(5)
    lcd = FakeDrawingLcd(busy_frames={2})
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    cells = random_cells(rnd)
    drawing.show(cells)
    assert drawing.shown is None and lcd.rejected == 1
    drawing.show(cells)
    assert drawing.shown == cells and lcd.screen == as_rgb565(picture(cells, glyphs))


def test_a_panel_that_left_the_drawing_mode_is_put_back_in_it(glyphs):
    lcd = FakeDrawingLcd(leaves_mode_at=4)
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    cells = random_cells(random.Random(6))
    drawing.show(cells)
    assert drawing.shown is None and lcd.raw_mode == 11
    drawing.show(cells)
    assert lcd.raw_mode == HOST_DRAWING_RAW and drawing.shown is cells
    assert lcd.screen == as_rgb565(picture(cells, glyphs))


def test_a_bus_error_waits_for_the_panel_to_drop_the_broken_frame_then_repaints(glyphs):
    lcd = FakeDrawingLcd(fail_at_write=6)
    sleeps = []
    drawing = HostDrawing(panel_on(lcd, sleeps), glyphs, KEEPALIVE)
    drawing.start()
    cells = random_cells(random.Random(7))
    drawing.show(cells)
    assert sleeps[-1] == HostDrawing.RESYNC and drawing.shown is None
    drawing.show(cells)
    assert lcd.screen == as_rgb565(picture(cells, glyphs))


def test_a_restarting_panel_is_waited_for(glyphs):
    """Deaf for a moment, then in its boot mode: the session selects the drawing mode again."""
    class Restarts(FakeDrawingLcd):
        deaf_writes = 0

        def write(self, address, data):
            if self.deaf_writes:
                self.deaf_writes -= 1
                raise TransportError("NACK")
            super().write(address, data)

    lcd = Restarts()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    cells = random_cells(random.Random(9))
    drawing.show(cells)
    lcd.raw_mode, lcd.deaf_writes = 11, 3
    for _ in range(4):                     # three updates find it deaf, the fourth selects mode 9 again
        drawing.show(cells)
    assert lcd.raw_mode == HOST_DRAWING_RAW and drawing.shown is cells
    assert lcd.screen == as_rgb565(picture(cells, glyphs))


def test_updates_that_keep_failing_for_half_a_minute_end_the_session(glyphs):
    class AlwaysBusy(FakeDrawingLcd):
        def receive(self, frame):
            reply = super().receive(frame)
            return reply if not frame[8] else bytes([P.OP_DRAW, P.DRAW_BUSY, frame[5], reply[3]])

    seconds = [0.0]
    panel = panel_on(AlwaysBusy())
    panel.clock = lambda: seconds[0]
    drawing = HostDrawing(panel, glyphs, KEEPALIVE)
    drawing.start()
    cells = random_cells(random.Random(8))
    for _ in range(31):
        drawing.show(cells)
        seconds[0] += 1.0
    with pytest.raises(OSError, match="no update has worked for 31 s"):
        drawing.show(cells)


# ---- the bootloader-entry bytes ------------------------------------------------------------

BOOTLOADER_INK, BOOTLOADER_PAPER = (130, 33, 10), (122, 221, 242)     # RGB565 0x8101 and 0x7EFE


class OneGlyph:
    """Glyphs where `char` has the given bits and every other character is blank."""

    def __init__(self, char, bits):
        self.char, self.char_bits = char, bits

    def bits(self, char):
        return self.char_bits if char == self.char else (0,) * 40


def bits_of(data):
    return tuple(byte >> (7 - n) & 1 for byte in data for n in range(8))


def assert_frames_are_clean_and_draw(lcd, cells, glyphs):
    assert lcd.received and all(P.BOOTLOADER_ENTRY not in frame for frame in lcd.received)
    assert lcd.screen == as_rgb565(picture(cells, glyphs))


def test_colours_that_would_spell_the_bootloader_command_are_sent_in_disguise(glyphs):
    record = D.Record(0, 1, 5, 8, BOOTLOADER_INK, BOOTLOADER_PAPER, glyphs.bits("a"))
    assert P.BOOTLOADER_ENTRY in record.encode()              # plain, the record carries the bytes
    cells = [[("a", BOOTLOADER_INK, BOOTLOADER_PAPER)] + [BLANK] * (COLUMNS - 1)] + \
            [[BLANK] * COLUMNS for _ in range(ROWS - 1)]
    lcd = FakeDrawingLcd()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    drawing.show(cells)
    assert_frames_are_clean_and_draw(lcd, cells, glyphs)      # inverted: the same picture exactly


def test_a_glyph_whose_bitmap_spells_the_bootloader_command_is_sent_in_disguise():
    glyphs = OneGlyph("X", bits_of(P.BOOTLOADER_ENTRY + b"\x00"))
    cells = [[("X", (255, 255, 255), (0, 0, 0))] + [BLANK] * (COLUMNS - 1)] + \
            [[BLANK] * COLUMNS for _ in range(ROWS - 1)]
    lcd = FakeDrawingLcd()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    drawing.show(cells)
    assert_frames_are_clean_and_draw(lcd, cells, glyphs)


def test_a_run_that_spells_it_only_as_a_whole_is_split_into_cells(monkeypatch):
    """Two cells whose rows, packed side by side, start with 01 81 FE 7E; alone, neither does.
    With the disguises taken away, only the split can keep the bytes out."""
    left = bits_of(bytes([0x00, 0x39, 0x00, 0x00, 0x00]))     # rows 00000 00000 11100 10000 ...
    right = bits_of(bytes([0x37, 0xFE, 0x00, 0x00, 0x00]))    # rows 00110 11111 11111 00000 ...

    class TwoGlyphs:
        def bits(self, char):
            return {"L": left, "R": right}.get(char, (0,) * 40)

    white, black = (255, 255, 255), (0, 0, 0)
    cells = [[("L", white, black), ("R", white, black)] + [BLANK] * (COLUMNS - 2)] + \
            [[BLANK] * COLUMNS for _ in range(ROWS - 1)]
    glyphs = TwoGlyphs()
    run = changed_runs(None, cells, glyphs)[0]
    assert P.BOOTLOADER_ENTRY in run.record(0, 2).encode()
    monkeypatch.setattr(D, "DISGUISES", (0,))
    lcd = FakeDrawingLcd()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    drawing.show(cells)
    assert_frames_are_clean_and_draw(lcd, cells, glyphs)


def test_sequence_numbers_are_never_an_opcode(glyphs):
    lcd = FakeDrawingLcd()
    drawing = HostDrawing(panel_on(lcd), glyphs, KEEPALIVE)
    drawing.start()
    for seed in range(3):
        drawing.show(random_cells(random.Random(seed)))
    opcodes = {0x01, 0x02, 0x11, 0x40, 0x66, 0x77, 0xAA, 0xB0} | set(range(0xD6, 0x100))
    assert len(lcd.received) > 50 and not {frame[5] for frame in lcd.received} & opcodes


# ---- the whole command ------------------------------------------------------------------------

def test_a_start_that_fails_after_the_mode_change_still_puts_the_earlier_mode_back(monkeypatch):
    lcd = FakeDrawingLcd(raw_mode=P.raw_mode(P.MODE_TEXT), fail_at_write=4)     # D6, DE, E5, then B0 fails
    monkeypatch.setattr(B.Btop, "__enter__", lambda self: self)               # no btop process needed
    monkeypatch.setattr(B.Btop, "__exit__", lambda self, *exc: None)
    with pytest.raises(OSError, match="NACK"):
        B.show_on_panel(panel_on(lcd), B.CROPPED, 1000)
    assert lcd.raw_mode == P.raw_mode(P.MODE_TEXT)
