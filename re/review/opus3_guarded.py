"""Run the test suite, or upload_twopass.py --dry-run, under an audit hook that
refuses GPU and I2C devices, ioctl, any open of a log in local/, and socket
binds other than abstract Unix names (the bus lock). Never touches hardware.

  python3 -I opus3_guarded.py pytest [PYTEST ARGS...]
  python3 -I opus3_guarded.py dryrun GIF LOG
"""
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
LOCAL = str(ROOT / "local")
BLOCKED = []


def guard(event, args):
    if event == "open" and args and isinstance(args[0], (str, bytes, os.PathLike)):
        path = os.path.abspath(os.fsdecode(args[0]))
        if path.startswith(("/dev/nvidia", "/dev/i2c")) or (path.startswith(LOCAL) and path.endswith((".log", ".out"))):
            BLOCKED.append(path)
            raise PermissionError(f"opus3 guard: {path}")
    if event == "fcntl.ioctl":
        BLOCKED.append(event)
        raise PermissionError("opus3 guard: ioctl")
    if event == "socket.bind":
        address = args[1] if len(args) > 1 else None
        if not (isinstance(address, (str, bytes)) and address[:1] in ("\0", b"\0")):
            BLOCKED.append(f"bind {address!r}")
            raise PermissionError("opus3 guard: bind")


sys.addaudithook(guard)
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "tools"))
sys.path.insert(0, str(ROOT))

if sys.argv[1] == "pytest":
    os.chdir(ROOT)
    import pytest
    code = pytest.main(["-q", "-p", "no:cacheprovider", *sys.argv[2:]])
    print(f"pytest exit {code}; blocked: {BLOCKED or 'nothing'}")
else:
    sys.path.insert(0, LOCAL)
    import upload_twopass
    gif, log = sys.argv[2], sys.argv[3]
    sys.argv = ["upload_twopass.py", log, "--gif", gif, "--dry-run"]
    print(f"dry run exit {upload_twopass.main()}; blocked: {BLOCKED or 'nothing'}")
