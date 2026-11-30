"""A fake panel with the B0 drawing command, for the tests of `aorus-lcd btop`. It
implements the command from its description at the top of re/patch/btop.s,
independently of the host encoder in aorus_lcd/drawing.py."""
import struct

from aorus_lcd import protocol as P
from aorus_lcd.transport import Transport, TransportError

HOST_DRAWING_RAW = 9
STOCK_MARK = 0x02
SELECTABLE_RAW_MODES = (1, 2, 3, 4, 5, 6, 7, 10)


class FakeDrawingLcd(Transport):
    """The patched firmware as far as drawing goes: D6 with the drawing mark, DE, E5, and B0
    decoded and drawn into `screen` (RGB565 values) as btop.s describes it.

    mark            D6 reply byte 3 (0xB0 for f15-btop, 0x02 for older firmware)
    busy_frames     the B0 frames with records that find the previous one not drawn yet,
                    counted from 1
    leaves_mode_at  after this many B0 frames the panel is no longer in mode 9 (a restart)
    fail_at_write   raise a bus error on this write (1 = the first)
    """

    def __init__(self, raw_mode=6, mark=P.DRAWING_FIRMWARE_MARK, busy_frames=(), leaves_mode_at=None,
                 fail_at_write=None):
        self.raw_mode, self.mark = raw_mode, mark
        self.busy_frames, self.leaves_mode_at, self.fail_at_write = set(busy_frames), leaves_mode_at, fail_at_write
        self.screen = [[0] * P.W for _ in range(P.H)]
        self.operations = []          # ("write", opcode) and ("read",), in order
        self.draw_frames, self.frames_with_records, self.rejected, self.writes = 0, 0, 0, 0
        self.received = []            # every B0 frame, as sent
        self.reply = None             # what a read would return; None: nothing queued
        self.keepalive = self.fallback = None

    def write(self, address, data):
        self.check(address, len(data))
        assert len(data) == 256
        self.writes += 1
        if self.writes == self.fail_at_write:
            raise TransportError("NACK")
        self.operations.append(("write", data[0]))
        opcode = data[0]
        if opcode == P.OP_GET_FW:
            self.reply = bytes([P.OP_GET_FW, 0x15, 1, self.mark])
        elif opcode == P.OP_GET_MODE:
            self.reply = bytes([P.OP_GET_MODE, self.raw_mode, 1, 0])
        elif opcode == P.OP_SET_MODE:
            self.raw_mode = data[5] & 0x0F if data[5] < 0x10 else data[5] >> 4
        elif opcode == P.OP_DRAW and self.mark == P.DRAWING_FIRMWARE_MARK:
            self.reply = self.receive(data)

    def receive(self, frame):
        self.received.append(bytes(frame))
        self.draw_frames += 1
        self.frames_with_records += frame[8] > 0
        if self.draw_frames == self.leaves_mode_at:
            self.raw_mode = 11
        status = self.check_frame(frame)
        if status == P.DRAW_ACCEPTED and self.raw_mode != HOST_DRAWING_RAW:
            status = P.DRAW_NOT_DRAWING
        if status == P.DRAW_ACCEPTED and frame[8] and self.frames_with_records in self.busy_frames:
            status = P.DRAW_BUSY
        if status == P.DRAW_ACCEPTED:
            self.fallback, self.keepalive = frame[6], frame[7]
            self.draw(frame)
        else:
            self.rejected = (self.rejected + 1) & 0xFF
        return bytes([P.OP_DRAW, status, frame[5], self.rejected])

    @staticmethod
    def records(frame):
        """(x, y, width, height, ink, paper, bitmap) of each record, or None if malformed."""
        found, offset = [], 9
        for _ in range(frame[8]):
            if offset + 9 > 254:
                return None
            x, y, width, height, ink, paper = struct.unpack_from("<HBBBHH", frame, offset)
            size = (width * height + 7) // 8
            if not (width and height and x + width <= P.W and y + height <= P.H and offset + 9 + size <= 254):
                return None
            found.append((x, y, width, height, ink, paper, frame[offset + 9:offset + 9 + size]))
            offset += 9 + size
        return found

    def check_frame(self, frame):
        well_formed = (frame[1:5] == P.MAGIC and sum(frame[:254]) & 0xFFFF == struct.unpack_from("<H", frame, 254)[0]
                       and frame[6] in SELECTABLE_RAW_MODES and self.records(frame) is not None)
        return P.DRAW_ACCEPTED if well_formed else P.DRAW_MALFORMED

    def draw(self, frame):
        for x, y, width, height, ink, paper, bitmap in self.records(frame):
            for n in range(width * height):
                bit = bitmap[n // 8] >> (7 - n % 8) & 1
                self.screen[y + n // width][x + n % width] = ink if bit else paper

    def read(self, address, length):
        self.check(address, length, write=False)
        self.operations.append(("read",))
        if self.reply is None:
            raise TransportError("clock stretched: nothing to send")
        reply, self.reply = self.reply, None
        return reply

    def ping(self, address):
        return True
