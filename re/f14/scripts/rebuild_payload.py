"""Rebuild, offline, the exact frames the host sent for a GIF upload (no I/O to hardware).
usage: python3 -I rebuild_payload.py <gif> <out.bin>
Writes the concatenated 256-byte writes (F2 BEGIN, F1, data chunks..., F2 END).
"""
import sys
sys.path.insert(0, "/home/user/aorus-lcd")
sys.path.append("/home/user/aorus-lcd/tools")
from aorus_lcd import config as C, content  # noqa: E402

up = content.build(C.ContentConfig(type="gif", source=sys.argv[1]))
frames = up.frames
open(sys.argv[2], "wb").write(b"".join(frames))
print(len(up.payload), up.nframes, up.delay_ms, len(frames), up.erase_mode, round(up.header_pause, 2))
