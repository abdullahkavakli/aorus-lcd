"""End to end: the frames `aorus-lcd btop` sends, through the f15-btop firmware running in
the emulator (re/patch/emulated_panel.py: its own I2C interrupt, parser, main loop and an
emulated LCD), must leave the screen showing exactly what cells.picture() draws.

Skipped where the image or Unicorn is missing. Nothing here talks to the hardware.
"""
import random
import shutil
import sys
from pathlib import Path

import pytest

from aorus_lcd import btop as B
from aorus_lcd import protocol as P
from aorus_lcd.cells import COLUMNS, ROWS, Glyphs, picture
from aorus_lcd.drawing import HostDrawing
from aorus_lcd.panel import BusLock, Panel
from aorus_lcd.transport import Transport, TransportError

ROOT = Path(__file__).resolve().parent.parent
IMAGE = ROOT / "re/patch/out/lcd_f15_btop.bin"
pytestmark = pytest.mark.skipif(not IMAGE.exists(), reason="the f15-btop image is not in this copy")
pytest.importorskip("unicorn")
sys.path.insert(0, str(ROOT / "re/patch"))
import emulated_panel as E                                  # noqa: E402

BOOT_TICKS = 5
TICKS_PER_FRAME = 1        # a frame takes about 6 ms on the real bus; 1 tick is the hardest case
MOST_TICKS_PER_SLEEP = 1000


class EmulatedBus(Transport):
    """The emulated panel at 0x61: each write is one frame through the firmware's I2C
    interrupt, followed by TICKS_PER_FRAME milliseconds of its main loop."""

    def __init__(self, panel):
        self.panel = panel

    def write(self, address, data):
        self.check(address, len(data))
        self.panel.write(data)
        self.panel.run(TICKS_PER_FRAME)

    def read(self, address, length):
        self.check(address, length, write=False)
        try:
            return self.panel.read(length)
        except E.BusTimeout as error:
            raise TransportError(str(error)) from error

    def ping(self, address):
        return True

    def sleep(self, seconds):
        """Time passing on the computer is time passing on the panel."""
        self.panel.run(max(1, min(MOST_TICKS_PER_SLEEP, round(seconds * 1000))))


@pytest.fixture(scope="module")
def glyphs():
    return Glyphs()


@pytest.fixture
def emulated():
    panel = E.EmulatedPanel(IMAGE.read_bytes())
    panel.run(BOOT_TICKS)
    return panel


def session(emulated, glyphs, keepalive_seconds=10):
    bus = EmulatedBus(emulated)
    panel = Panel(bus, lock=BusLock("aorus-lcd-test"), sleep=bus.sleep)
    return HostDrawing(panel, glyphs, keepalive_seconds)


def screen_as_rgb565(cells, glyphs):
    image = picture(cells, glyphs)
    return [[P.rgb565(image.getpixel((x, y))) for x in range(P.W)] for y in range(P.H)]


def random_cells(rnd):
    chars = "abcXYZ019%°?: │─┼├┤╭╮╰╯⣿⣀⡇⢸⠉▁▂▃▄▅▆▇█■▲▼"
    colours = [(0, 0, 0), (255, 255, 255), (204, 204, 204), (230, 60, 60), (80, 200, 120), (92, 92, 255)]
    return [[(rnd.choice(chars), rnd.choice(colours), rnd.choice(colours[:3])) for _ in range(COLUMNS)]
            for _ in range(ROWS)]


def test_host_frames_through_the_firmware_draw_exactly_the_picture(emulated, glyphs):
    rnd = random.Random(29)
    drawing = session(emulated, glyphs)
    drawing.start()
    assert emulated.r8(E.RAW_MODE) == P.raw_mode(P.MODE_HOST_DRAWING)
    cells = random_cells(rnd)
    drawing.show(cells)
    assert drawing.shown is cells, "the panel rejected a frame"
    assert emulated.lcd.picture() == screen_as_rgb565(cells, glyphs)
    for _ in range(3):                                      # updates that change some cells
        cells = [list(row) for row in cells]
        for _ in range(rnd.choice([1, 40, 300])):
            cells[rnd.randrange(ROWS)][rnd.randrange(COLUMNS)] = random_cells(rnd)[0][0]
        drawing.show(cells)
        assert drawing.shown is cells
        assert emulated.lcd.picture() == screen_as_rgb565(cells, glyphs)
    drawing.stop()
    assert emulated.r8(E.RAW_MODE) == P.raw_mode(P.MODE_GIF)  # the boot mode cannot be selected again


@pytest.mark.skipif(shutil.which("btop") is None, reason="btop is not installed")
def test_real_btop_repaints_through_the_firmware(emulated, glyphs):
    drawing = session(emulated, glyphs)
    drawing.start()
    with B.Btop(B.CROPPED, 200) as btop:
        for shown, cells in enumerate(btop.repaints()):
            drawing.show(cells)
            assert drawing.shown is cells
            assert emulated.lcd.picture() == screen_as_rgb565(cells, glyphs)
            if shown == 3:
                break
    drawing.stop()


def test_the_panel_falls_back_by_itself_when_the_frames_stop(emulated, glyphs):
    drawing = session(emulated, glyphs, keepalive_seconds=1)
    drawing.start()
    drawing.show(random_cells(random.Random(1)))
    emulated.run(990)
    assert emulated.r8(E.RAW_MODE) == P.raw_mode(P.MODE_HOST_DRAWING)
    emulated.run(20)
    assert emulated.r8(E.RAW_MODE) == P.raw_mode(drawing.mode_before) == P.raw_mode(P.MODE_GIF)
