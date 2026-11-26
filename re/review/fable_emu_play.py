"""Fable review: play frames of the real payload (media/badapple_full_2level.gif)
with the patched GIF handler of the planned image and the firmware's own draw
path (frame table, RLE decoder). Only the SPI flash leaves are stubbed.
Nothing here talks to hardware.

  python3 -I -B fable_emu_play.py
"""
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

from unicorn import UC_HOOK_MEM_WRITE               # noqa: E402

from aorus_lcd import config as C                   # noqa: E402
from aorus_lcd import content                       # noqa: E402
from aorus_lcd import protocol as P                 # noqa: E402
from emu_drawpath import Board, boot_ram            # noqa: E402

IMAGE = (ROOT / "re/patch/out/lcd_f15_gif16.bin").read_bytes()
GIF = ROOT / "media/badapple_full_2level.gif"
S, PRIVATE = 0x20000010, 0x20003C10


def frame_blobs(payload):
    count = int.from_bytes(payload[:2], "little")
    ends = [int.from_bytes(payload[2 + 10 * n:6 + 10 * n], "little") for n in range(count)]
    starts = [2 + 10 * count] + [end + 1 for end in ends[:-1]]
    return [payload[start:end + 1] for start, end in zip(starts, ends)]


def play(boot, payload, bank, frame, count, shared=0xFF):
    b = Board(IMAGE)
    b.uc.mem_write(0x20000000, boot)
    base = 0 if bank == 1 else 0x1000000
    reads = []

    def flash(address, length):
        offset = address - base
        reads.append((offset, length))
        data = payload[offset:offset + length] if 0 <= offset < len(payload) else b""
        return data + b"\xff" * (length - len(data))

    b.stub(0xB49C, lambda *a: 1)
    b.stub(0xB54C, lambda buf, addr, length, _r3: b.uc.mem_write(buf, flash(addr, length)) or 1)
    b.stub(0xB760, lambda addr, buf, length, _r3: b.uc.mem_write(buf, flash(addr, length)) or 1)
    b.stub(0xB9C4, lambda *a: 1)
    b.stub(0xB6A0, lambda *a: 1)
    pixels = []
    b.uc.hook_add(UC_HOOK_MEM_WRITE, lambda uc, access, address, size, value, user: pixels.append(value & 0xFFFF),
                  begin=0x60000002, end=0x60000003)
    b.w(S + 0x47, 1, 0)
    b.w(S + 0x19, 1, bank)
    b.w(S + 0x66, 2, count)
    b.w(S + 0x18, 1, 102)
    b.w(S + 0x64, 2, 200)                 # frame delay is over: the handler advances
    b.w(S + 0x11, 1, shared)
    b.w(PRIVATE, 2, frame)
    b.call(0x982C, sp=0x20003AE8)
    return pixels, b.r(PRIVATE, 2), b.r(S + 0x47, 1), b.r(S + 0x12, 1), b.r(S + 0x11, 1), reads


def drawn_pixels(lcd_writes):
    """The 320x170 pixels of one draw: the LCD gets each as two byte writes, high byte first."""
    body = lcd_writes[-2 * P.FRAME_PIXELS:]
    return [(body[i] << 8) | body[i + 1] for i in range(0, len(body), 2)]


def main():
    upload = content.build(C.ContentConfig(type="gif", source=str(GIF)))
    payload, count = upload.payload, upload.nframes
    blobs = frame_blobs(payload)
    assert len(blobs) == count == 2137
    sizes = [len(blob) for blob in blobs]
    print(f"{count} frames; RLE blob sizes {min(sizes)}..{max(sizes)} B; table {2 + 10 * count} B")
    for blob in blobs:
        P.rle_decode_frame(blob)          # raises unless it decodes to exactly 320x170 pixels
    boot = boot_ram(IMAGE)
    # With the RAM that start-up leaves (no saved config applied) the firmware
    # also composites a small overlay into every frame. An all-black frame
    # shows which pixels it covers; they are left out of the comparison.
    black = next(n for n in range(count - 1, 0, -1) if not any(P.rle_decode_frame(blobs[n])))
    overlay = {i for i, pixel in enumerate(drawn_pixels(play(boot, payload, 1, black, count)[0])) if pixel}
    rows = sorted({i // 320 for i in overlay})
    print(f"overlay drawn by the firmware itself: {len(overlay)} pixels in rows {rows[0]}..{rows[-1]} "
          f"(found with the all-black frame {black})")
    frames = (1, 2, 254, 255, 256, 257, 1000, max(range(count), key=lambda n: sizes[n]), count - 2, count - 1)
    for bank in (1, 2):
        for frame in frames:
            pixels, following, latch, loop_done, shared, reads = play(boot, payload, bank, frame, count)
            expected = P.rle_decode_frame(blobs[frame])
            want = [int.from_bytes(expected[i:i + 2], "little") for i in range(0, len(expected), 2)]
            drawn = drawn_pixels(pixels)
            wrong = [i for i in range(len(want)) if drawn[i] != want[i] and i not in overlay]
            assert not wrong, f"bank {bank} frame {frame}: {len(wrong)} pixels differ, first at {wrong[0]}"
            assert latch == 0 and shared == 0xFF
            assert following == (frame + 1 if frame + 1 < count else 1), following
            assert loop_done == (1 if frame == count - 1 else 0)
            assert max(offset + length for offset, length in reads) <= len(payload) + 0x280
        print(f"bank {bank}: frames {frames} drawn pixel for pixel as the host decodes them "
              f"(outside the overlay); frame {count - 1} is followed by frame 1 with the loop flag set")
    # a frame number past the end, as when the frame count is larger than the GIF in the bank
    _, following, latch, _, _, _ = play(boot, payload, 1, count, count + 50)
    print(f"frame {count} with a frame count of {count + 50}: latch {latch} (1 = GIF switched off)")


if __name__ == "__main__":
    main()
