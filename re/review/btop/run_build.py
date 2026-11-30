"""build_btop.build() without writing out/lcd_f15_btop.bin: compare with the file and print
what main() would print."""
import sys
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent.parent.parent
sys.path[:0] = [str(ROOT / "re/patch"), str(ROOT / "tools"), str(ROOT)]
import build_btop as B                                    # noqa: E402
from aorus_lcd.firmware import app_header, crc16          # noqa: E402
base, image = B.build()
print("build equals out/lcd_f15_btop.bin:", image == B.OUTPUT.read_bytes())
print(f"{len(image)} bytes, {sum(a != b for a, b in zip(base, image))} bytes changed; new code {len(B.new_code())} bytes")
for s in B.SITES:
    o = s.address - B.BASE
    print(f"  {s.address:#07x} {s.original.hex()} -> {image[o:o + len(s.original)].hex()}  {s.why}")
print(f"  sha256 f15-btop: {B.sha256(image)}; header {app_header(image).hex()} crc16 {crc16(image[0x28:]):#06x}")
