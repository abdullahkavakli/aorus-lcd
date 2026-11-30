"""If start() fails after it has sent E5 09 (here: a bus error on the first B0 frame), does
show_on_panel put the earlier mode back, or does the panel stay in raw mode 9 with no
keep-alive (so it never falls back by itself)? Fake panel only."""
import sys
from pathlib import Path
HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
sys.path[:0] = [str(ROOT), str(ROOT / "tests")]
from aorus_lcd import btop as B                      # noqa: E402
from aorus_lcd import protocol as P                  # noqa: E402
from aorus_lcd.panel import BusLock, Panel           # noqa: E402
from aorus_lcd.transport import TransportError       # noqa: E402
from drawing_fakes import FakeDrawingLcd             # noqa: E402

lcd = FakeDrawingLcd(raw_mode=P.raw_mode(P.MODE_GIF), fail_at_write=4)   # D6, DE, E5 09, then the first B0
panel = Panel(lcd, lock=BusLock("aorus-lcd-review"), sleep=lambda s: None)
B.Btop.__enter__ = lambda self: self                 # no btop process needed for this
B.Btop.__exit__ = lambda self, *exc: None
try:
    B.show_on_panel(panel, B.CROPPED, 1000)
except TransportError as error:
    print(f"show_on_panel raised: {error}")
print(f"panel raw mode afterwards: {lcd.raw_mode} (9 = drawing mode); keep-alive the panel got: {lcd.keepalive}")
