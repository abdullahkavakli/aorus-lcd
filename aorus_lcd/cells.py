"""Terminal cells as pixels on the 320x170 screen: 64x21 characters of 5x8 pixels.

5 pixels is the widest a character can be: btop's CPU box needs 60 columns. The grid is
320x168 pixels, with one spare row above it and one below. Letters come from the X11 5x8
font; braille graph dots, frame lines, bars, squares and triangles are drawn here, so that
they join up from cell to cell.
"""
import gzip
import io

from .protocol import H, W

CELL_WIDTH, CELL_HEIGHT = 5, 8
COLUMNS, ROWS = W // CELL_WIDTH, H // CELL_HEIGHT          # 64 x 21
GRID_LEFT = (W - COLUMNS * CELL_WIDTH) // 2                # 0
GRID_TOP = (H - ROWS * CELL_HEIGHT) // 2                   # 1
FONT_FILE = "/usr/share/fonts/X11/misc/5x8-ISO8859-1.pcf.gz"
BACKGROUND = (0, 0, 0)                                     # the spare rows, and the terminal's default

MIDDLE_X, MIDDLE_Y = CELL_WIDTH // 2, CELL_HEIGHT // 2 - 1
BOX_ARMS = {"─": "lr", "│": "ud", "┌": "dr", "╭": "dr", "┐": "dl", "╮": "dl", "└": "ur", "╰": "ur",
            "┘": "ul", "╯": "ul", "├": "udr", "┤": "udl", "┬": "dlr", "┴": "ulr", "┼": "udlr"}
ARM_PIXELS = {"l": [(x, MIDDLE_Y) for x in range(MIDDLE_X + 1)],
              "r": [(x, MIDDLE_Y) for x in range(MIDDLE_X, CELL_WIDTH)],
              "u": [(MIDDLE_X, y) for y in range(MIDDLE_Y + 1)],
              "d": [(MIDDLE_X, y) for y in range(MIDDLE_Y, CELL_HEIGHT)]}
# Braille dots 1..8 as (column, row) in the 2x4 grid of a cell; dot n is bit n-1 of the character.
BRAILLE_DOTS = ((0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (0, 3), (1, 3))
BRAILLE_DOT_X = (0, CELL_WIDTH - 2)        # each dot is 2x2 pixels; a 1-pixel gap between the columns
SUPERSCRIPTS = dict(zip("⁰⁴⁵⁶⁷⁸⁹", "0456789"))                 # ¹ ² ³ are in the font already
FILLED_SQUARE = "■"
TRIANGLE_ROWS = ((2, 3), (1, 4), (0, 5))   # the x range of each row of a triangle, from its tip down
TRIANGLE_TOP = 2
TRIANGLES = {"▲": TRIANGLE_ROWS, "▼": TRIANGLE_ROWS[::-1]}


class Glyphs:
    """The lit pixels of each character: `bits(char)` is a tuple of CELL_WIDTH x CELL_HEIGHT
    zeros and ones, row after row. Characters the font lacks are drawn as '?' and listed
    in `unknown`."""

    def __init__(self, font_file=FONT_FILE):
        from PIL import PcfFontFile
        with gzip.open(font_file) as packed:
            self.font = PcfFontFile.PcfFontFile(io.BytesIO(packed.read()), charset_encoding="iso8859-1")
        self._bits = {}
        self.unknown = set()

    def bits(self, char):
        if char not in self._bits:
            self._bits[char] = self._draw(char)
        return self._bits[char]

    def _draw(self, char):
        code = ord(char)
        if 0x2800 <= code <= 0x28FF:
            return from_pixels(braille_pixels(code - 0x2800))
        if char in BOX_ARMS:
            return from_pixels(pixel for arm in BOX_ARMS[char] for pixel in ARM_PIXELS[arm])
        if 0x2581 <= code <= 0x2588:                          # a bar filled from the bottom, 1/8 to 8/8
            top = CELL_HEIGHT - (code - 0x2580) * CELL_HEIGHT // 8
            return from_pixels((x, y) for x in range(CELL_WIDTH) for y in range(top, CELL_HEIGHT))
        if char == FILLED_SQUARE:
            return from_pixels((x, y) for x in range(CELL_WIDTH - 1) for y in range(2, 6))
        if char in TRIANGLES:
            return from_pixels((x, TRIANGLE_TOP + row) for row, (first, end) in enumerate(TRIANGLES[char])
                               for x in range(first, end))
        return self._letter(SUPERSCRIPTS.get(char, char))

    def _letter(self, char):
        from PIL import Image
        glyph = self.font.glyph[ord(char)] if ord(char) < 256 else None
        if glyph is None:
            self.unknown.add(char)
            glyph = self.font.glyph[ord("?")]
        _, (left, top, _, bottom), _, bitmap = glyph
        mask = Image.new("1", (CELL_WIDTH, CELL_HEIGHT), 0)
        mask.paste(bitmap, (left, CELL_HEIGHT - bottom + top))    # `bottom` is the descent below the baseline
        return tuple(1 if mask.getpixel((x, y)) else 0 for y in range(CELL_HEIGHT) for x in range(CELL_WIDTH))


def braille_pixels(dots):
    for bit, (dot_column, dot_row) in enumerate(BRAILLE_DOTS):
        if dots >> bit & 1:
            x, y = BRAILLE_DOT_X[dot_column], dot_row * CELL_HEIGHT // 4
            yield from ((x + dx, y + dy) for dx in range(2) for dy in range(2))


def from_pixels(pixels):
    bits = [0] * (CELL_WIDTH * CELL_HEIGHT)
    for x, y in pixels:
        bits[y * CELL_WIDTH + x] = 1
    return tuple(bits)


def cell_origin(column, row):
    """The screen pixel of a cell's top-left corner."""
    return GRID_LEFT + column * CELL_WIDTH, GRID_TOP + row * CELL_HEIGHT


def picture(cells, glyphs):
    """The 64x21 `cells` as a 320x170 RGB image, the way the panel is meant to show them."""
    from PIL import Image
    image = Image.new("RGB", (W, H), BACKGROUND)
    pixels = image.load()
    for row, line in enumerate(cells):
        for column, (char, fg, bg) in enumerate(line):
            left, top = cell_origin(column, row)
            for n, bit in enumerate(glyphs.bits(char)):
                pixels[left + n % CELL_WIDTH, top + n // CELL_WIDTH] = fg if bit else bg
    return image
