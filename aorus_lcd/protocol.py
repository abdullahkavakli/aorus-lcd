"""The LCD's "legacy 0x61" protocol as pure byte builders (no I/O).

Recovered from Gigabyte Control Center traffic and ucVga.dll by
albancreton/aorus-master-linux and CodeTorchAI/AorusLcd. Every command is a
frame [opcode, CB 55 AC 38, params...] zero-padded to 256 bytes. Content
uploads are F2(BEGIN) -> F1 header -> 256-byte chunks -> F2(END), where the
payload is a frame table followed by the pixel blobs.
"""
from dataclasses import dataclass

W, H = 320, 170
FRAME_PIXELS = W * H
FRAME_BYTES = FRAME_PIXELS * 2              # little-endian RGB565
FRAME_SIZE = 256
MAGIC = bytes([0xCB, 0x55, 0xAC, 0x38])

# Opcodes (GvLcdApi)
OP_OPEN_LCD = 0xE7        # [5] 1 = on, 2 = off
OP_SET_MODE = 0xE5        # [5] mode + 1
OP_SET_DISPLAY = 0xE1     # overlay widget flags [5..12] + rotation interval [13]
OP_SENSOR_FEED = 0xE3     # live values for the overlay widgets
OP_SET_TEMPLATE = 0xEA    # overlay colour and positions
OP_SAVE = 0xAA            # persist config to panel NVRAM (also the text effect)
OP_SET_LOOP = 0xF3        # carousel
OP_UPLOAD_MARK = 0xF2     # [5] 1 = BEGIN, 2 = END
OP_UPLOAD_HEADER = 0xF1
OP_GET_FW = 0xD6          # read 4
OP_GET_FLASH_JOB = 0xD7   # read 4: [1] = 0 idle, 1 erasing, 2 page pending (firmware 1.4/1.5)
FLASH_JOB_IDLE, FLASH_JOB_ERASING = 0, 1
OP_GET_GIF_BANK = 0xD8    # read 4: [1] = the GIF bank on screen (1 or 2), [2] and [3] = one flag per
GIF_BANK_FILLED = 1       # bank: 1 from the end of an upload's erase unless it is rolled back, else 2
OP_UPLOAD_EXIT = 0x11     # upload mode only: leave it; a running erase carries on
OP_GET_MODE = 0xDE        # read 4
OP_GET_DISPLAY = 0xDF     # read 4
OP_GET_TEMPLATE = 0xEB    # [5] type, read 4 (EB 03 doubles as presence probe)
OP_GET_TEMPLATE2 = 0xED   # read 4

# Display modes (E5 / DE)
MODE_FAITH1, MODE_FAITH2, MODE_FAITH3 = 0, 1, 2
MODE_IMAGE, MODE_TEXT, MODE_GIF, MODE_CHIBI = 3, 4, 5, 6
MODE_CAROUSEL = 7         # raw mode 10, as GCC sends it
MODE_HOST_DRAWING = 8     # raw mode 9: no handler, so nothing but B0 frames draws (re/patch/btop.s)

# Upload framebuffer targets (F1 header)
FB_IMAGE = 0x01300000
FB_TEXT = 0x01320000
FB_GIF = 0x00000000       # the firmware writes the GIF bank that is not on screen
GIF_BANK_BYTES = 0x1000000  # firmware 1.4: the two banks start 16 MB apart and nothing checks the size
STOCK_FRAME_LIMIT = 256   # stock firmware 1.4 and 1.5 count GIF frames in 8 bits (re/f14/REPORT.md)
BOOTLOADER_ENTRY = bytes.fromhex("0181fe7e")   # start of the frame that reboots into the bootloader
CHANGE_THE_CONTENT = "change the content slightly and try again"

# Frame-table pixel formats
FMT_RAW = 1               # uncompressed LE RGB565 (what GCC uses for image/text)
FMT_RLE = 3               # Compress_RLE (what GCC uses for gif frames)

# Pacing observed in GCC captures (seconds)
PACE_BEGIN, PACE_HEADER, PACE_CHUNK = 0.5, 1.0, 0.01

# F1 header byte 17 picks how the panel erases its flash before writing
# (EKYavsil's firmware analysis): 1 = 4 KB sectors, 2 = 64 KB blocks. GCC uses
# 2 for anything >= 20480 bytes, and the firmware's 64 KB path gives up on
# the erase too early: the tail of the upload is lost (half-drawn images, GIFs
# stuck on "Loading"). GIF uploads here always use 4 KB sectors; only the raw
# text-wave upload still uses 64 KB blocks, as GCC does.
ERASE_SECTOR, ERASE_BLOCK = 1, 2
ERASE_UNIT = {ERASE_SECTOR: 0x1000, ERASE_BLOCK: 0x10000}
ERASE_SECONDS = {ERASE_SECTOR: 0.1, ERASE_BLOCK: 0.6}     # generous per-erase budget

# Two-pass uploads (firmware 1.4/1.5, see re/f14/REPORT.md). After its last
# erase the firmware waits 30 s for data, then silently leaves upload mode and
# runs every later chunk as a command. Instead of guessing the erase time, the
# host leaves upload mode right after F1 (the erase carries on), polls D7 until
# the flash job is idle, and sends F1 again with byte 17 = 0: no erase.
ERASE_NONE = 0            # only ever passed to Upload.header(); never an Upload's own erase_mode
PACE_EXIT = 0.5           # F1 -> quiet exit: lets the panel finish saving its config
PACE_QUERY = 0.3          # between erase polls, and from a read to the next write
PACE_SETTLE = 0.5         # after the erase ends and after F2 END: the panel saves its config
ERASE_POLL_SECONDS = 0.5  # per-sector budget before giving up on the erase (measured: ~0.03)
MAX_CHUNK_GAP = 20.0      # give up if two data chunks are further apart: at 30 s the panel has left

# Overlay widgets (E1 flag order == bit order used by DF read-back)
WIDGETS = ("temp", "clock", "usage", "fan", "vram_clock", "vram", "fps", "power")
TEMPLATE_GIF, TEMPLATE_IMAGE, TEMPLATE_PET = 1, 2, 3


def cmd_frame(opcode, tail=b""):
    """[opcode, CB 55 AC 38, tail...] zero-padded to 256 bytes."""
    if len(tail) > FRAME_SIZE - 5:
        raise ValueError("command tail too long")
    return bytes([opcode]) + MAGIC + bytes(tail) + bytes(FRAME_SIZE - 5 - len(tail))


def upload_marker(begin):
    return cmd_frame(OP_UPLOAD_MARK, bytes([1 if begin else 2]))


def upload_quiet_exit():
    """`11 CB 55 AC 38 AB CD EF`: in upload mode the firmware only clears its
    upload flag (0x8f72 in firmware 1.4); in command mode it ignores the frame."""
    return cmd_frame(OP_UPLOAD_EXIT, bytes([0xAB, 0xCD, 0xEF]))


def gcc_erase_mode(payload_len):
    """What Gigabyte Control Center sends in F1 byte 17."""
    return ERASE_BLOCK if payload_len >= 20480 else ERASE_SECTOR


def erase_count(payload_len, erase_mode):
    """How many erases the firmware performs before it accepts data."""
    return (chunk_count(payload_len) * FRAME_SIZE) // ERASE_UNIT[erase_mode] + 1


def header_pause(payload_len, erase_mode):
    """Seconds to wait after F1 so every erase finishes before data arrives
    (GCC always waits 1.0 s, too short for big uploads)."""
    return max(PACE_HEADER, 0.3 + erase_count(payload_len, erase_mode) * ERASE_SECONDS[erase_mode])


def upload_header(fb_addr, payload_len, flag=1, nframes=0, delay_ms=0, erase_mode=None):
    """F1 header. `erase_mode` None means what GCC would send."""
    if erase_mode is None:
        erase_mode = gcc_erase_mode(payload_len)
    tail = (fb_addr.to_bytes(4, "big") + bytes([flag])
            + chunk_count(payload_len).to_bytes(4, "big") + nframes.to_bytes(2, "big")
            + bytes([min(255, max(0, delay_ms)), erase_mode, 0]))
    return cmd_frame(OP_UPLOAD_HEADER, tail)


def chunk_count(payload_len):
    """GCC sends len//256 + 1 chunks: an exact multiple still gets a pad chunk."""
    return payload_len // FRAME_SIZE + 1


def chunks(payload):
    padded = payload + bytes(chunk_count(len(payload)) * FRAME_SIZE - len(payload))
    return [padded[i:i + FRAME_SIZE] for i in range(0, len(padded), FRAME_SIZE)]


def frame_table(sizes, fmt, w=W, h=H):
    """[count u16][per frame: inclusive end offset u32, w u16, h u16, fmt u16], LE.
    For one raw frame this is GCC's constant image/text descriptor."""
    out = bytearray(len(sizes).to_bytes(2, "little"))
    end = 2 + 10 * len(sizes)
    for size in sizes:
        end += size
        out += ((end - 1).to_bytes(4, "little") + w.to_bytes(2, "little")
                + h.to_bytes(2, "little") + fmt.to_bytes(2, "little"))
    return bytes(out)


def rle_encode_frame(px):
    """RLE-encode one LE-RGB565 frame byte-identically to GCC's Compress_RLE.

    Token head = u16 LE: bit 15 = run flag, low 15 bits = pixel count.
      run:     <count|0x8000> <pixel>        (only for >= 3 equal pixels)
      literal: <count> <count pixels>
    The scan works in windows of <= 0x7FFF pixels; within a window the
    literal extends to the first >= 3-pixel repeat and the run never crosses
    the window end; a window with no repeat, or fewer than 4 pixels left, is
    one literal. The firmware decoder mirrors these quirks, so keep them.
    (Validated 60/60 frames against GCC's animation.bin by albancreton.)"""
    mv = memoryview(px).cast("H")
    n = len(mv)
    if n < 3:
        raise ValueError("frame too small for Compress_RLE semantics")
    out = bytearray()
    i = 0
    while i < n:
        wend = i + min(0x7FFF, n - i)
        wlen = wend - i
        if wlen < 4:
            diff, same = wlen, 0
        else:
            j = i
            while True:
                if j + 2 == wend:
                    diff, same = wlen, 0
                    break
                if mv[j] == mv[j + 1] == mv[j + 2]:
                    start = j
                    j += 2
                    while j < wend - 1 and mv[j] == mv[j + 1]:
                        j += 1
                    diff, same = start - i, j + 1 - start
                    break
                j += 1
        if diff:
            out += diff.to_bytes(2, "little") + px[2 * i:2 * (i + diff)]
        if same:
            out += (same | 0x8000).to_bytes(2, "little") + px[2 * (i + diff):2 * (i + diff) + 2]
        i += diff + same
    return bytes(out)


def rle_decode_frame(blob, pixels=FRAME_PIXELS):
    """Inverse of rle_encode_frame (for tests and sanity checks)."""
    out = bytearray()
    i = 0
    while i < len(blob):
        head = int.from_bytes(blob[i:i + 2], "little")
        count = head & 0x7FFF
        if head & 0x8000:
            out += blob[i + 2:i + 4] * count
            i += 4
        else:
            out += blob[i + 2:i + 2 + 2 * count]
            i += 2 + 2 * count
    if len(out) != 2 * pixels:
        raise ValueError(f"decoded {len(out) // 2} pixels, expected {pixels}")
    return bytes(out)


@dataclass(frozen=True)
class Upload:
    """A content upload: which framebuffer, which mode shows it, the payload."""
    kind: str             # "image", "text" or "gif"
    fb_addr: int
    mode: int
    payload: bytes
    flag: int = 1
    nframes: int = 0
    delay_ms: int = 0
    erase_mode: int = ERASE_SECTOR

    def header(self, erase_mode=None):
        """The F1 frame; `erase_mode` overrides this upload's own (ERASE_NONE = no erase)."""
        return upload_header(self.fb_addr, len(self.payload), self.flag, self.nframes, self.delay_ms,
                             self.erase_mode if erase_mode is None else erase_mode)

    @property
    def frames(self):
        return [upload_marker(True), self.header()] + chunks(self.payload) + [upload_marker(False)]

    @property
    def header_pause(self):
        return header_pause(len(self.payload), self.erase_mode or gcc_erase_mode(len(self.payload)))

    def estimate_seconds(self, chunk_delay=PACE_CHUNK, write_seconds=0.0065):
        """Rough wall time: pacing plus ~6.5 ms per 256-byte write at 400 kHz."""
        n = chunk_count(len(self.payload))
        return PACE_BEGIN + self.header_pause + n * (chunk_delay + write_seconds) + 0.8

    @property
    def mode_first(self):
        """GIF mode must be selected before the upload: F2 END only switches to
        the freshly written bank if the mode saved at F2 BEGIN is GIF."""
        return self.kind == "gif"


def upload_problem(upload):
    """Why this upload must not be sent to the panel, or None if it is fine.
    Three things in firmware 1.4 make a payload unsafe:

    * The erase covers whole 4 KB sectors, one more than the data needs
      (0x7f14). A GIF whose erase reaches past its 16 MB bank wipes the start of
      the bank that is on screen.
    * In upload mode a 256-byte frame with CB 55 AC 38 at bytes 1-4 is a
      command, not data: the firmware answers D6 and abandons the upload, and
      every later chunk then runs as a command (0x8fc6 -> 0x9158).
    * Every received byte also goes into a small ring that the main loop checks
      for the bootloader-entry command (0x7cf8, 0x1cf0). Where the ring starts
      depends on timing, so the bytes 01 81 FE 7E must not appear anywhere in
      the data: the firmware would stop programming and wait for a read."""
    if upload.kind == "gif":
        erased = erase_count(len(upload.payload), ERASE_SECTOR) * ERASE_UNIT[ERASE_SECTOR]
        if erased > GIF_BANK_BYTES:
            return (f"the GIF payload is {len(upload.payload)} bytes; with its erase it does not fit "
                    f"in one {GIF_BANK_BYTES >> 20} MB flash bank")
    data = chunks(upload.payload)
    for number, chunk in enumerate(data):
        if chunk[1:5] == MAGIC:
            return (f"data chunk {number} has CB 55 AC 38 at bytes 1-4, which the panel would read as "
                    f"a command and end the upload; {CHANGE_THE_CONTENT}")
    position = b"".join(data).find(BOOTLOADER_ENTRY)
    if position >= 0:
        return (f"the data contains 01 81 FE 7E (at byte {position}), which the panel can take for "
                f"its bootloader-entry command; {CHANGE_THE_CONTENT}")
    return None


def frame_limit_warning(upload):
    """A warning for GIFs that stock firmware cannot play to the end, or None.
    The patched firmware (re/patch/) can, but reports the same version."""
    if upload.nframes <= STOCK_FRAME_LIMIT:
        return None
    return (f"{upload.nframes} frames: stock LCD firmware counts frames in 8 bits. It plays the first "
            f"{STOCK_FRAME_LIMIT}; what it draws after them is not known")


def still_upload(pixels, kind="image"):
    """GCC's image (mode 3) / text (mode 4) framebuffer upload, uncompressed.
    Kept for reference: on LCD firmware 1.3 these uploads can complete without
    drawing anything, and they do not decode RLE, so content.still() sends
    stills as two-frame GIFs instead."""
    if len(pixels) != FRAME_BYTES:
        raise ValueError(f"expected {FRAME_BYTES} bytes of pixels")
    fb, mode = (FB_TEXT, MODE_TEXT) if kind == "text" else (FB_IMAGE, MODE_IMAGE)
    return Upload(kind, fb, mode, frame_table([len(pixels)], FMT_RAW) + pixels)


def gif_upload(frames, delay_ms):
    """Animated upload from LE-RGB565 frames (always RLE, like GCC)."""
    blobs = [rle_encode_frame(f) for f in frames]
    payload = frame_table([len(b) for b in blobs], FMT_RLE) + b"".join(blobs)
    return Upload("gif", FB_GIF, MODE_GIF, payload, flag=2, nframes=len(frames),
                  delay_ms=min(255, max(1, int(delay_ms))))


# ---- commands ---------------------------------------------------------------------

def open_lcd(on):
    return cmd_frame(OP_OPEN_LCD, bytes([1 if on else 2]))


def raw_mode(mode):
    """The firmware's own number for a mode (E5 byte 5, DE reply byte 1)."""
    return (9 if mode == MODE_CAROUSEL else mode) + 1


def set_mode(mode):
    """Modes 0..6; 7 (built-in carousel) is sent as raw mode 10, like GCC; 8 is raw mode 9,
    the host-drawing mode of the patched firmware (on other firmware nothing draws in it)."""
    if not 0 <= mode <= MODE_HOST_DRAWING:
        raise ValueError(f"mode must be 0..{MODE_HOST_DRAWING}")
    return cmd_frame(OP_SET_MODE, bytes([raw_mode(mode)]))


def set_loop(modes, interval=0):
    """F3 carousel; an empty list disables it."""
    return cmd_frame(OP_SET_LOOP, bytes([interval & 0xFF] + [m + 1 for m in modes if 0 <= m <= 6]))


def set_display(widgets, interval_s=3):
    """E1: which overlay widgets the firmware rotates through, and how often.
    No widgets turns the overlay off."""
    unknown = set(widgets) - set(WIDGETS)
    if unknown:
        raise ValueError(f"unknown widgets {sorted(unknown)}; choose from {', '.join(WIDGETS)}")
    flags = bytes(1 if w in widgets else 0 for w in WIDGETS)
    interval = max(0, min(255, interval_s)) if widgets else 0
    return cmd_frame(OP_SET_DISPLAY, flags + bytes([interval]))


def set_template(color, image_pos=(0, 0), data_pos=(0, 0), enabled=True, kind=TEMPLATE_IMAGE):
    """EA: overlay colour (r, g, b) and positions, 16-bit big-endian."""
    r, g, b = color
    tail = bytes([kind, r, g, b])
    for v in (*image_pos, *data_pos):
        tail += max(0, min(0xFFFF, int(v))).to_bytes(2, "big")
    return cmd_frame(OP_SET_TEMPLATE, tail + bytes([1 if enabled else 0]))


@dataclass
class Sample:
    """One reading for the E3 feed. Units: °C, MHz, %, RPM (or %), MHz, %, fps, W."""
    temp: int = 0
    clock: int = 0
    usage: int = 0
    fan: int = 0
    vram_clock: int = 0
    vram: int = 0
    fps: int = 0
    power: int = 0


def _u8(v):
    return max(0, min(255, int(round(v))))


def _u16(v):
    return max(0, min(0xFFFF, int(round(v)))).to_bytes(2, "big")


def sensor_feed(s):
    """E3: [temp][clock u16][usage][fan u16][vram clock u16][vram %][fps u16][power u16], BE."""
    tail = (bytes([_u8(s.temp)]) + _u16(s.clock) + bytes([_u8(s.usage)]) + _u16(s.fan)
            + _u16(s.vram_clock) + bytes([_u8(s.vram)]) + _u16(s.fps) + _u16(s.power))
    return cmd_frame(OP_SENSOR_FEED, tail)


def save():
    return cmd_frame(OP_SAVE)


def query(opcode, tail=b""):
    """Query frames are ordinary commands; the reply is read separately (4 bytes)."""
    return cmd_frame(opcode, tail)


def parse_mode(reply):
    """DE reply -> (mode, on)."""
    mode = reply[1] - 1
    return (MODE_CAROUSEL if mode == 9 else mode), reply[2] == 1


def parse_display(reply):
    """DF reply -> (widgets, interval)."""
    return [w for i, w in enumerate(WIDGETS) if reply[1] & (1 << i)], reply[2]


def parse_firmware(reply):
    """D6 reply -> 'major.minor'."""
    return f"{reply[1] >> 4}.{reply[1] & 0xF}"


# ---- drawing from the computer (patched firmware f15-btop, re/patch/btop.s) -------------

OP_DRAW = 0xB0
DRAWING_FIRMWARE_MARK = 0xB0      # D6 reply byte 3 of the firmware that has OP_DRAW (stock: 02)
DRAW_ACCEPTED, DRAW_BUSY, DRAW_NOT_DRAWING, DRAW_MALFORMED = 0, 1, 2, 3
DRAW_RECORD_AREA = 245            # frame bytes 9-253; bytes 254-255 hold the checksum
DRAW_RECORD_HEADER = 9            # x u16, y u8, width u8, height u8, ink u16, paper u16
DRAW_MAX_WIDTH = 255
DRAW_MAX_RECORDS = 255


@dataclass(frozen=True)
class DrawReply:
    """The firmware's answer to a B0 frame."""
    status: int                   # DRAW_ACCEPTED, DRAW_BUSY, DRAW_NOT_DRAWING or DRAW_MALFORMED
    sequence: int                 # the frame's sequence number
    rejected: int                 # frames rejected since the panel started, mod 256


def rgb565(colour):
    """(r, g, b) -> the 16-bit RGB565 value, as GIF pixels hold it."""
    r, g, b = colour
    return ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)


def bitmap_record(x, y, width, height, ink, paper, bitmap):
    """One B0 record: a width x height rectangle at (x, y) whose pixels are `bitmap`, one bit
    each, row after row, the first pixel in the top bit; 1 = ink, 0 = paper (RGB565)."""
    if not (0 < width <= DRAW_MAX_WIDTH and 0 < height <= H and x + width <= W and y + height <= H):
        raise ValueError(f"a {width}x{height} record at ({x}, {y}) is not inside the {W}x{H} screen")
    if len(bitmap) != (width * height + 7) // 8:
        raise ValueError(f"a {width}x{height} record needs {(width * height + 7) // 8} bitmap bytes")
    return (x.to_bytes(2, "little") + bytes([y, width, height]) + ink.to_bytes(2, "little")
            + paper.to_bytes(2, "little") + bytes(bitmap))


def draw_frame(sequence, records, fallback_mode, keepalive_seconds):
    """B0: draw `records`. If no B0 frame arrives for `keepalive_seconds` (0: never), the
    panel selects `fallback_mode` (0-7) by itself."""
    if fallback_mode not in range(MODE_HOST_DRAWING):
        raise ValueError(f"the fallback mode must be 0..{MODE_HOST_DRAWING - 1}")
    area = b"".join(records)
    if len(area) > DRAW_RECORD_AREA or len(records) > DRAW_MAX_RECORDS:
        raise ValueError(f"{len(records)} records of {len(area)} bytes do not fit in one frame")
    body = (bytes([OP_DRAW]) + MAGIC + bytes([sequence & 0xFF, raw_mode(fallback_mode),
                                              min(255, keepalive_seconds), len(records)])
            + area + bytes(DRAW_RECORD_AREA - len(area)))
    return body + (sum(body) & 0xFFFF).to_bytes(2, "little")


def parse_draw_reply(reply):
    """The 4-byte reply to a B0 frame, or None if it is not one."""
    if len(reply) != 4 or reply[0] != OP_DRAW:
        return None
    return DrawReply(status=reply[1], sequence=reply[2], rejected=reply[3])


def supports_drawing(firmware_reply):
    """Whether a D6 reply comes from firmware with the B0 command."""
    return firmware_reply[0] == OP_GET_FW and firmware_reply[3] == DRAWING_FIRMWARE_MARK
