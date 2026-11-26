"""Run local/upload_twopass.py --dry-run for the planned GIF under an audit hook
that refuses any GPU or I2C device, ioctl or socket bind, and report how many
data chunks start with an opcode and the timing budget. Never touches hardware.

  python3 -I f15check_dryrun.py GIF LOG
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def guard(event, args):
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        path = os.fsdecode(args[0])
        if path.startswith(("/dev/nvidia", "/dev/i2c")):
            raise PermissionError(f"f15check guard: {path}")
    if event in ("fcntl.ioctl", "socket.bind"):
        raise PermissionError(f"f15check guard: {event}")


sys.addaudithook(guard)
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "local"))

import upload_twopass as U                       # noqa: E402
from aorus_lcd import protocol as P              # noqa: E402

gif, log = sys.argv[1], sys.argv[2]
sys.argv = ["upload_twopass.py", log, "--gif", gif, "--dry-run"]
code = U.main()
upload, _ = U.build_upload(type("A", (), {"gif": gif, "text": None})())
chunks = P.chunks(upload.payload)
counts = {}
for chunk in chunks:
    if chunk[0] in U.COMMAND_BYTES:
        counts[U.COMMAND_BYTES[chunk[0]]] = counts.get(U.COMMAND_BYTES[chunk[0]], 0) + 1
print(f"dry run exit {code}; payload {len(upload.payload)} B; chunks {len(chunks)}; "
      f"sectors {P.erase_count(len(upload.payload), P.ERASE_SECTOR)}; nframes {upload.nframes}; "
      f"delay {upload.delay_ms}; erase mode {upload.erase_mode}")
print("chunks per command opcode (run as commands only if upload mode is lost):",
      dict(sorted(counts.items(), key=lambda kv: -kv[1])))
print(f"erase deadline {max(20.0, P.erase_count(len(upload.payload), P.ERASE_SECTOR) * P.ERASE_POLL_SECONDS):.0f} s; "
      f"data pass at the 555 KB upload's 17.7 ms/chunk: {len(chunks) * 0.0177 / 60:.1f} min")
