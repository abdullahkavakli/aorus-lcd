"""Drawing 64x21 terminal cells on the panel from the computer, with the B0 command of
the patched firmware f15-btop (the command is described at the top of re/patch/btop.s).

Cells that changed are sent as runs: neighbouring cells of one row with the same ink and
paper become one two-colour record (9 bytes of header, 5 bytes per cell).

No frame may contain the bytes 01 81 FE 7E: the panel copies every byte it receives into a
small ring and reboots into its bootloader when that ring starts with them (0x7cf8, 0x1cf0;
protocol.upload_problem keeps them out of uploads for the same reason). A record whose
frame would contain them is sent in a disguise that draws the same picture with other
bytes (Record.encode), or on its own, or split into cells.
"""
from dataclasses import dataclass

from . import protocol as P
from .cells import CELL_HEIGHT, CELL_WIDTH, BACKGROUND, cell_origin
from .transport import LCD_ADDRESS, TransportError

CELL_BYTES = CELL_WIDTH * CELL_HEIGHT // 8                                # 5
MAX_RUN = (P.DRAW_RECORD_AREA - P.DRAW_RECORD_HEADER) // CELL_BYTES       # 47 cells: a run fits one frame
# Sequence numbers come from a range in which no byte is an opcode: should a frame ever be
# read five bytes late (bytes lost on the bus), its sequence number becomes byte 0, which
# the panel dispatches on.
SEQUENCE_NUMBERS = range(0x12, 0x40)
INVERTED, BLUE_NUDGED = 1, 2                                              # Record.encode disguises
DISGUISES = (0, INVERTED, BLUE_NUDGED, INVERTED | BLUE_NUDGED)


@dataclass(frozen=True)
class Record:
    """A two-colour rectangle of the screen: `pixels` are 0/1 values, row after row; 1 shows
    `ink`, 0 shows `paper` (colours as (r, g, b))."""
    x: int
    y: int
    width: int
    height: int
    ink: tuple
    paper: tuple
    pixels: tuple

    @property
    def size(self):
        """Bytes in a frame, the same in every disguise."""
        return P.DRAW_RECORD_HEADER + (self.width * self.height + 7) // 8

    def encode(self, disguise=0):
        """The record's bytes. INVERTED swaps ink and paper and inverts the pixels: the same
        picture with every bitmap byte complemented. BLUE_NUDGED flips the lowest bit of blue
        in both colours, one step in 32 that no eye sees."""
        ink, paper, pixels = self.ink, self.paper, self.pixels
        if disguise & INVERTED:
            ink, paper, pixels = paper, ink, tuple(1 - pixel for pixel in pixels)
        ink, paper = P.rgb565(ink), P.rgb565(paper)
        if disguise & BLUE_NUDGED:
            ink, paper = ink ^ 1, paper ^ 1
        return P.bitmap_record(self.x, self.y, self.width, self.height, ink, paper, pack_bits(pixels))

    def cells(self):
        """The record cut into records CELL_WIDTH pixels wide (the last may be narrower)."""
        pieces = []
        for left in range(0, self.width, CELL_WIDTH):
            width = min(CELL_WIDTH, self.width - left)
            pixels = tuple(self.pixels[row * self.width + left + x] for row in range(self.height) for x in range(width))
            pieces.append(Record(self.x + left, self.y, width, self.height, self.ink, self.paper, pixels))
        return pieces


@dataclass
class Run:
    """Neighbouring cells of one row that can share one record. A colour of None is not
    decided yet: a blank cell takes any ink, a full one any paper."""
    row: int
    column: int
    bits: list                    # one CELL_WIDTH x CELL_HEIGHT tuple per cell
    ink: tuple = None
    paper: tuple = None

    def takes(self, column, ink, paper):
        """Whether the cell at `column` with these colours can join this run."""
        next_to_it = column == self.column + len(self.bits) and len(self.bits) < MAX_RUN
        return next_to_it and agree(ink, self.ink) and agree(paper, self.paper)

    def add(self, bits, ink, paper):
        self.bits.append(bits)
        self.ink = self.ink if self.ink is not None else ink
        self.paper = self.paper if self.paper is not None else paper

    def record(self, first, count):
        """The record for `count` of the run's cells, starting with its cell number `first`."""
        cells = self.bits[first:first + count]
        # the record's rows run across all its cells: row y of the first cell, of the second, ...
        pixels = tuple(cell[y * CELL_WIDTH + x] for y in range(CELL_HEIGHT) for cell in cells for x in range(CELL_WIDTH))
        x, y = cell_origin(self.column + first, self.row)
        ink = self.ink if self.ink is not None else self.paper         # a run of blank cells: any ink
        paper = self.paper if self.paper is not None else self.ink     # a run of full cells: any paper
        return Record(x, y, count * CELL_WIDTH, CELL_HEIGHT, ink, paper, pixels)


def agree(colour, decided):
    return colour is None or decided is None or colour == decided


def cell_colours(bits, fg, bg):
    """(ink, paper) a cell needs: None for a colour none of its pixels shows."""
    if not any(bits):
        return None, bg
    if all(bits):
        return fg, None
    return fg, bg


def changed_runs(shown, cells, glyphs):
    """The runs of `cells` that differ from `shown` (all of them if `shown` is None)."""
    runs = []
    for row, line in enumerate(cells):
        run = None
        for column, (char, fg, bg) in enumerate(line):
            if shown is not None and shown[row][column] == line[column]:
                run = None
                continue
            bits = glyphs.bits(char)
            ink, paper = cell_colours(bits, fg, bg)
            if run is None or not run.takes(column, ink, paper):
                run = Run(row, column, [])
                runs.append(run)
            run.add(bits, ink, paper)
    return runs


def pack_bits(pixels):
    """0/1 values, the first in the top bit of the first byte."""
    packed = bytearray((len(pixels) + 7) // 8)
    for n, bit in enumerate(pixels):
        if bit:
            packed[n // 8] |= 0x80 >> (n % 8)
    return bytes(packed)


def spare_rows():
    """Records that paint the pixel rows above and below the grid (0 and 169) background."""
    records = []
    for y in (0, P.H - 1):
        for x in range(0, P.W, P.DRAW_MAX_WIDTH):
            width = min(P.DRAW_MAX_WIDTH, P.W - x)
            records.append(Record(x, y, width, 1, BACKGROUND, BACKGROUND, (0,) * width))
    return records


def frame_records(runs, extra_records=()):
    """The records of `runs` grouped into frames: lists that each fit one B0 frame. A run
    that does not fit the space left in a frame is split."""
    frames, space = [], 0

    def add(record):
        nonlocal space
        if record.size > space:
            frames.append([])
            space = P.DRAW_RECORD_AREA
        frames[-1].append(record)
        space -= record.size

    for record in extra_records:
        add(record)
    for run in runs:
        first = 0
        while first < len(run.bits):
            fits = (space - P.DRAW_RECORD_HEADER) // CELL_BYTES
            count = min(len(run.bits) - first, fits if fits > 0 else MAX_RUN)
            add(run.record(first, count))
            first += count
    return frames


@dataclass(frozen=True)
class Update:
    """One update that worked: the frames sent before the read of the reply (one empty
    frame if nothing changed), and the seconds the exchange took: those frames, the read
    and the closing empty frame."""
    frames: int
    seconds: float
    full_repaint: bool

    def __str__(self):
        kind = "full repaint" if self.full_repaint else "update"
        return (f"{kind}: {self.frames} frames in {self.seconds:.3f} s, "
                f"{1000 * self.seconds / (self.frames + 1):.1f} ms per frame with the closing one")


class HostDrawing:
    """Draws 64x21 cells on the panel.

      start()       check the firmware, remember the mode on screen, select the drawing mode
      show(cells)   send the cells that changed since the last call: all of them the first
                    time and after any sign of trouble
      stop()        select the mode that was on screen before

    Every exchange ends with reading the reply to its last frame and then one empty frame,
    because the panel resets its bus about a second after a read that no complete write
    followed (re/f14/REPORT.md, section 3), and the next update can come a second later.
    The panel falls back to the earlier mode by itself if the frames stop for
    `keepalive_seconds`.

    A panel that restarts is deaf for a moment, then plays its boot animation for a few
    seconds and ends in its boot mode; show() rides that out, selecting the drawing mode
    again, and gives up only when nothing but failures has come for GIVE_UP_AFTER seconds.
    """
    SETTLE = 0.3             # after E5: the firmware fills the screen once (0x6b58, about 25 ms)
    FRAME_PAUSE = 0.002      # between frames; the panel draws one frame per 1 ms tick
    RESYNC = 1.5             # after a bus error: the panel drops a broken frame after 1 s
    GIVE_UP_AFTER = 30.0     # seconds of failed updates; a restart of the panel takes about 5

    def __init__(self, panel, glyphs, keepalive_seconds, log=None):
        self.panel, self.glyphs = panel, glyphs
        self.keepalive_seconds = keepalive_seconds
        self.log = log or (lambda line: None)
        self.sequence = 0
        self.mode_before = None
        self.shown = None             # the cells on the panel; None: not known, repaint all
        self.rejected = None          # the panel's rejected-frame count at the last reply
        self.in_drawing_mode = False
        self.failing_since = None     # panel.clock() at the first of the failed updates in a row
        self.last_update = None

    # -- the session ------------------------------------------------------------------------
    def start(self):
        reply = self.panel.query(P.OP_GET_FW)
        if not P.supports_drawing(reply):
            raise TransportError(f"the panel's firmware cannot draw from the computer (D6 reply "
                                 f"{reply.hex(' ')}); it needs the f15-btop image")
        self.mode_before = self.panel.mode_to_return_to(P.MODE_GIF)
        self._enter_drawing_mode()

    def stop(self):
        """Select the mode that was on screen before start(), if start() got as far as
        reading it."""
        if self.mode_before is None:
            return
        try:
            self.panel.set_mode(self.mode_before)
        except TransportError as error:
            self.log(f"could not put mode {self.mode_before} back ({error}); "
                     f"`aorus-lcd mode {self.mode_before}` does it")
            raise

    def show(self, cells):
        """Send what changed. Afterwards `last_update` says how many frames went and how
        long their exchange took (None if the update failed)."""
        self.last_update = None
        try:
            if not self.in_drawing_mode:
                self._enter_drawing_mode()
            full_repaint = self.shown is None
            frames = self._frames(cells)
            started = self.panel.clock()
            reply = self._exchange(frames)
            self.last_update = Update(len(frames) or 1, self.panel.clock() - started, full_repaint)
        except TransportError as error:            # often a restart: select the mode again
            self.in_drawing_mode = False
            self._failed(f"{error}; trying again after {self.RESYNC} s")
            self.panel.sleep(self.RESYNC)
            return
        if reply.status == P.DRAW_NOT_DRAWING:
            self.in_drawing_mode = False
            self._failed("the panel left the drawing mode; selecting it again")
            return
        if reply.status != P.DRAW_ACCEPTED or reply.rejected != self.rejected:
            self.rejected = reply.rejected
            self._failed(f"the panel rejected a frame ({reply}); repainting")
            return
        self.shown, self.failing_since = cells, None

    # -- steps --------------------------------------------------------------------------------
    def _enter_drawing_mode(self):
        self.panel.set_mode(P.MODE_HOST_DRAWING)
        self.panel.sleep(self.SETTLE)
        reply = self._exchange([])
        if reply.status != P.DRAW_ACCEPTED:
            raise TransportError(f"the panel does not take drawing frames ({reply})")
        self.shown, self.rejected, self.in_drawing_mode = None, reply.rejected, True

    def _failed(self, why):
        self.log(why)
        self.shown = None
        now = self.panel.clock()
        if self.failing_since is None:
            self.failing_since = now
        elif now - self.failing_since > self.GIVE_UP_AFTER:
            raise TransportError(f"no update has worked for {now - self.failing_since:.0f} s; the last "
                                 f"problem: {why}")

    def _frames(self, cells):
        runs = changed_runs(self.shown, cells, self.glyphs)
        borders = spare_rows() if self.shown is None else ()
        return [frame for records in frame_records(runs, borders) for frame in self._frames_for(records)]

    def _frames_for(self, records):
        """B0 frames that draw `records` without the bootloader-entry bytes: one frame in the
        first disguise that keeps them out, else a frame per record, else per cell. A single
        cell always has a clean disguise: its 5 bitmap bytes cannot hold 01 81 FE 7E both
        plain and inverted (inverted they read FE 7E 01 81), and the colour bytes change
        with the blue nudge."""
        for disguise in DISGUISES:
            frame = self._frame([record.encode(disguise) for record in records])
            if P.BOOTLOADER_ENTRY not in frame:
                return [frame]
        if len(records) > 1:
            return [frame for record in records for frame in self._frames_for([record])]
        cells = records[0].cells()
        if len(cells) > 1:
            return [frame for cell in cells for frame in self._frames_for([cell])]
        raise ValueError(f"no disguise keeps the bootloader-entry bytes out of {records[0]}")

    def _frame(self, encoded_records):
        self.sequence += 1
        sequence = SEQUENCE_NUMBERS[self.sequence % len(SEQUENCE_NUMBERS)]
        return P.draw_frame(sequence, encoded_records, self.mode_before, self.keepalive_seconds)

    def _exchange(self, frames):
        """Send `frames` (an empty one if there are none), read the reply to the last, then
        send one empty frame. The bus lock is held throughout."""
        frames = frames or [self._frame([])]
        with self.panel.lock:
            for frame in frames:
                self._write(frame)
            raw_reply = self.panel.t.read(LCD_ADDRESS, 4)
            self._write(self._frame([]))
        reply = P.parse_draw_reply(raw_reply)
        if reply is None or reply.sequence != frames[-1][5]:
            raise TransportError(f"unexpected reply {raw_reply.hex(' ')} to drawing frame {frames[-1][5]}")
        return reply

    def _write(self, frame):
        self.panel.t.write(LCD_ADDRESS, frame)
        self.panel.sleep(self.FRAME_PAUSE)
