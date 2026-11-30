"""Host-side mutants: each applied to a scratch copy of aorus_lcd (hostcopy/), then the
drawing and btop tests are run. Scratch only."""
import shutil
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
COPY = HERE / "hostcopy"
TOOLS = HERE.parent.parent.parent / "tools"
MUTANTS = [
    ("checksum over 253 bytes", "aorus_lcd/protocol.py", "return body + (sum(body) & 0xFFFF)", "return body + (sum(body[:253]) & 0xFFFF)"),
    ("bits packed LSB first", "aorus_lcd/drawing.py", "packed[n // 8] |= 0x80 >> (n % 8)", "packed[n // 8] |= 1 << (n % 8)"),
    ("no trailing empty frame", "aorus_lcd/drawing.py", "            self._write(self._frame([]))\n", ""),
    ("no pause after a bus error", "aorus_lcd/drawing.py", "            self.panel.sleep(self.RESYNC)\n", ""),
    ("rejected count ignored", "aorus_lcd/drawing.py", "if reply.status != P.DRAW_ACCEPTED or reply.rejected != self.rejected:",
     "if reply.status != P.DRAW_ACCEPTED:"),
    ("run may reach 48 cells", "aorus_lcd/drawing.py", "len(self.bits) < MAX_RUN", "len(self.bits) <= MAX_RUN"),
    ("spare rows never painted", "aorus_lcd/drawing.py", "borders = spare_rows() if self.shown is None else ()", "borders = ()"),
    ("fallback sent as host mode", "aorus_lcd/protocol.py", "raw_mode(fallback_mode),", "fallback_mode,"),
]
TESTS = ["tests/test_drawing.py", "tests/test_btop.py", "tests/test_btop_end_to_end.py"]

for name, path, old, new in MUTANTS:
    target = COPY / path
    original = target.read_text()
    assert original.count(old) == 1, (name, original.count(old))
    target.write_text(original.replace(old, new))
    try:
        result = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", *TESTS],
                                cwd=COPY, env={"PYTHONPATH": f"{TOOLS}:{COPY}:{COPY / 'tests'}", "PATH": "/usr/bin:/bin"},
                                capture_output=True, text=True, timeout=600)
        last = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else result.stderr[-200:]
        print(f"{name:32s} {'KILLED' if result.returncode else 'SURVIVED'}: {last}", flush=True)
    finally:
        target.write_text(original)
