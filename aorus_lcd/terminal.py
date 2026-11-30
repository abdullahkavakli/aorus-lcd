"""A terminal, as far as a full-screen program such as btop needs one: which character, in
which colours, is in each cell after the program has written to it."""
import re

DEFAULT_FG, DEFAULT_BG = (204, 204, 204), (0, 0, 0)
DIM = 0.6                                  # brightness of "dim" text
BASIC_COLOURS = ((0, 0, 0), (205, 0, 0), (0, 205, 0), (205, 205, 0), (0, 0, 238), (205, 0, 205),
                 (0, 205, 205), (229, 229, 229), (127, 127, 127), (255, 0, 0), (0, 255, 0),
                 (255, 255, 0), (92, 92, 255), (255, 0, 255), (0, 255, 255), (255, 255, 255))
BLANK = (" ", DEFAULT_FG, DEFAULT_BG)

TOKEN = re.compile(
    r"\x1b\[(?P<params>[0-9;?<=>]*)(?P<final>[@-~])"          # a control sequence: cursor, colour, erase
    r"|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)"                     # window title and the like: ignored
    r"|\x1bP.*?\x1b\\"                                        # device control string: ignored
    r"|\x1b[()][0-9A-Za-z]"                                   # character set choice: ignored
    r"|\x1b(?P<escape>.)"
    r"|(?P<control>[\x00-\x1f])"
    r"|(?P<text>[^\x00-\x1f]+)",
    re.S)


def xterm_colour(index):
    """One of xterm's 256 colours as (r, g, b); a number past 255 counts as 255."""
    index = min(index, 255)
    if index < 16:
        return BASIC_COLOURS[index]
    if index < 232:
        levels = (0, 95, 135, 175, 215, 255)
        index -= 16
        return levels[index // 36], levels[index // 6 % 6], levels[index % 6]
    grey = 8 + 10 * (index - 232)
    return grey, grey, grey


class Screen:
    """The cells of a terminal of `columns` x `rows`: `cells[row][column]` is a
    (character, foreground, background) triple, the colours as (r, g, b).

    It follows cursor moves, erases and colours. It does not scroll, which btop never asks for.
    """

    def __init__(self, columns, rows):
        self.columns, self.rows = columns, rows
        self.cells = [[BLANK] * columns for _ in range(rows)]
        self.row = self.column = 0
        self.saved = (0, 0)
        self.reset_style()

    def reset_style(self):
        self.fg, self.bg, self.dim = DEFAULT_FG, DEFAULT_BG, False

    def window(self, column, row, columns, rows):
        """A copy of the cells of the `columns` x `rows` window whose top-left cell is (column, row)."""
        return [list(line[column:column + columns]) for line in self.cells[row:row + rows]]

    def feed(self, text):
        for token in TOKEN.finditer(text):
            if token["final"]:
                self.control_sequence(token["params"], token["final"])
            elif token["escape"]:
                self.save_or_restore(token["escape"], save="7", restore="8")
            elif token["control"]:
                self.control_character(token["control"])
            elif token["text"]:
                self.write(token["text"])

    def write(self, text):
        fg = tuple(round(part * DIM) for part in self.fg) if self.dim else self.fg
        for char in text:
            if self.column >= self.columns:
                self.column = 0
                self.row = min(self.row + 1, self.rows - 1)
            self.cells[self.row][self.column] = (char, fg, self.bg)
            self.column += 1

    def control_character(self, char):
        if char == "\r":
            self.column = 0
        elif char == "\n":
            self.row = min(self.row + 1, self.rows - 1)
        elif char == "\b":
            self.column = max(self.column - 1, 0)

    def save_or_restore(self, char, save, restore):
        if char == save:
            self.saved = (self.row, self.column)
        elif char == restore:
            self.row, self.column = self.saved

    def control_sequence(self, params, final):
        if params[:1] in ("?", "<", "=", ">"):                # private settings, such as hiding the cursor
            return
        numbers = [int(number) if number else 0 for number in params.split(";")]
        count = numbers[0] or 1
        if final in "Hf":                                     # go to row;column, both counted from 1
            row = numbers[0] or 1
            column = (numbers[1] if len(numbers) > 1 else 0) or 1
            self.move_to(row - 1, column - 1)
        elif final == "A":
            self.move_to(self.row - count, self.column)
        elif final == "B":
            self.move_to(self.row + count, self.column)
        elif final == "C":
            self.move_to(self.row, self.column + count)
        elif final == "D":
            self.move_to(self.row, self.column - count)
        elif final == "G":
            self.move_to(self.row, count - 1)
        elif final == "d":
            self.move_to(count - 1, self.column)
        elif final == "J":
            self.erase_screen(numbers[0])
        elif final == "K":
            self.erase_line(numbers[0])
        elif final == "m":
            self.set_style(numbers)
        else:
            self.save_or_restore(final, save="s", restore="u")

    def move_to(self, row, column):
        self.row = min(max(row, 0), self.rows - 1)
        self.column = min(max(column, 0), self.columns - 1)

    def blank(self, row, first_column, end_column):
        for column in range(first_column, min(end_column, self.columns)):
            self.cells[row][column] = (" ", self.fg, self.bg)

    def erase_line(self, part):
        """part 0: from the cursor on; 1: up to the cursor; 2: the whole line."""
        first = 0 if part else self.column
        end = self.column + 1 if part == 1 else self.columns
        self.blank(self.row, first, end)

    def erase_screen(self, part):
        """part 0: from the cursor on; 1: up to the cursor; 2 or 3: everything."""
        self.erase_line(min(part, 2))
        rows_below, rows_above = range(self.row + 1, self.rows), range(self.row)
        rows = {0: rows_below, 1: rows_above}.get(part, [*rows_above, *rows_below])
        for row in rows:
            self.blank(row, 0, self.columns)

    def set_style(self, codes):
        codes = iter(codes)
        for code in codes:
            if code == 0:
                self.reset_style()
            elif code == 2:
                self.dim = True
            elif code == 22:
                self.dim = False
            elif code in (38, 48):
                colour = self.extended_colour(codes)
                if code == 38:
                    self.fg = colour
                else:
                    self.bg = colour
            elif code == 39:
                self.fg = DEFAULT_FG
            elif code == 49:
                self.bg = DEFAULT_BG
            elif 30 <= code <= 37 or 90 <= code <= 97:
                self.fg = BASIC_COLOURS[code - 30 if code < 90 else code - 90 + 8]
            elif 40 <= code <= 47 or 100 <= code <= 107:
                self.bg = BASIC_COLOURS[code - 40 if code < 100 else code - 100 + 8]

    @staticmethod
    def extended_colour(codes):
        """The colour after a 38 or 48: `2;r;g;b` or `5;index`, each part at most 255."""
        if next(codes, 5) == 2:
            return tuple(min(next(codes, 0), 255) for _ in range(3))
        return xterm_colour(next(codes, 0))
