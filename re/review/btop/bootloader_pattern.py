"""How often would the B0 byte stream of real btop contain the bootloader-entry bytes
01 81 FE 7E (protocol.BOOTLOADER_ENTRY), which upload_problem() refuses for uploads? And how
easily can a record header produce them (ink 0x8101 followed by paper 0x7EFE)? Runs btop in
a pseudo-terminal only; no panel."""
import sys
import time
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path.insert(0, str(ROOT))
from aorus_lcd import protocol as P                                   # noqa: E402
from aorus_lcd.btop import CROPPED, Btop                              # noqa: E402
from aorus_lcd.cells import Glyphs                                    # noqa: E402
from aorus_lcd.drawing import changed_runs, frame_records, spare_rows # noqa: E402

glyphs = Glyphs()
stream, frames, shown = bytearray(), 0, None
deadline = time.monotonic() + float(sys.argv[1] if len(sys.argv) > 1 else 20)
with Btop(CROPPED, 200) as btop:
    for cells in btop.repaints():
        runs = changed_runs(shown, cells, glyphs)
        for seq, records in enumerate(frame_records(runs, spare_rows() if shown is None else ())):
            stream += P.draw_frame(seq, records, P.MODE_GIF, 10)
            frames += 1
        shown = cells
        if time.monotonic() > deadline:
            break
print(f"{frames} frames, {len(stream)} bytes; 01 81 FE 7E found {stream.count(P.BOOTLOADER_ENTRY)} times")
record = P.bitmap_record(0, 1, 5, 8, P.rgb565((130, 33, 10)), P.rgb565((122, 221, 242)), bytes(5))
frame = P.draw_frame(1, [record], P.MODE_GIF, 10)
print("a record with ink rgb(130,33,10) on paper rgb(122,221,242): pattern at byte",
      frame.find(P.BOOTLOADER_ENTRY), "- draw_frame accepts it")
