"""Offline replay of a logged upload against the LCD firmware's command parser.

Static analysis helper: no I/O to any device. It rebuilds the exact frames the
host tool sends for a GIF (aorus_lcd.content.build, the same call that
local/upload_logged.py makes) and asks: if the panel had already left upload
mode before the first data chunk, what would each 256-byte data chunk do when
the firmware's command dispatcher (fcn.00007db8, F1.4/F1.5) parses it?

The dispatcher keys only on byte 0 (no CB 55 AC 38 check for 256-byte frames,
see REPORT.md section 3), so each data chunk is an arbitrary command.

usage: python3 -I -B replay_upload.py GIF [first_chunk last_chunk]
"""
import sys

sys.path.insert(0, "/home/user/aorus-lcd")
from aorus_lcd import config as C      # noqa: E402  (pure data classes)
from aorus_lcd import content          # noqa: E402  (PIL rendering only)

MAGIC = bytes([0xCB, 0x55, 0xAC, 0x38])

# Opcodes handled by fcn.00007db8 in command mode (F1.5 addresses).
EFFECT = {
    0x01: "flag 0x2000004e=1 (0x800a)",
    0x02: "flag 0x200000fc=1, mode:=5 (TEXT) (0x8014)",
    0x77: "DEMO/auto-cycle on: 0x2000001d=1 (0x8296) -> BFTM steps mode 1->2->3->7->5 every 4 s",
    0xAA: "save config to internal flash (0x8024 -> 0x2000004f)",
    0xD6: "query reply queued", 0xD7: "query reply queued", 0xD8: "query reply queued",
    0xDE: "query reply queued", 0xDF: "query reply queued",
    0xE1: "overlay widgets/interval set from data (0x82ca)",
    0xE3: "sensor feed (0x831a)",
    0xE5: "mode set from data (0x8394)",
    0xE6: "lighting/text effect set from data (0x8408)",
    0xE7: "LCD on/off from data (0x898a)",
    0xE8: "I2C inactivity limit 0x20000114 := byte5 ms (0x899c)",
    0xE9: "clear 0x20000321 (0x89ac)",
    0xEA: "template colour/positions from data (0x89c2)",
    0xEB: "query reply queued", 0xEC: "query reply queued", 0xED: "query reply queued",
    0xF1: "UPLOAD HEADER from data: re-enters upload mode (0x7eb6)",
    0xF2: "upload BEGIN/END marker (0x8d48)",
    0xF3: "carousel set from data (0x8de6)",
    0xF4: "query reply queued",
    0xF9: "GIF playback stop flag 0x20000057=1 (0x8ea2)",
    0xFB: "clears 0x200002f4/6/8 (0x8ed2)",
}


def describe(i, c):
    op = c[0]
    if op == 0x40 and c[1:5] == MAGIC:
        return "0x40 short command (needs magic)"
    if op == 0xFA:
        return "FA test mode" if c[1:5] == MAGIC else None
    if op not in EFFECT:
        return None
    s = EFFECT[op]
    if op == 0xE8:
        s += f"  -> limit = {c[5]} ms"
    if op == 0xE5:
        m = c[5] & 0xF if c[5] < 0x10 else c[5] >> 4
        s += f"  -> raw mode {m}"
    if op == 0xE1:
        flags = sum(1 << k for k in range(8) if c[5 + k] & 1)
        s += f"  -> DF would read flags {flags:#04x}, interval byte {c[13]}"
    if op == 0xF1:
        addr = int.from_bytes(c[5:9], "big")
        n = int.from_bytes(c[10:14], "big")
        s += f"  -> addr {addr:#010x} flag {c[9]} chunks {n} erase mode {c[17]}"
    if op == 0xF2:
        s += f"  -> byte5 {c[5]} ({'BEGIN' if c[5] == 1 else 'END' if c[5] == 2 else 'ignored'})"
    return s


def main():
    path = sys.argv[1]
    up = content.build(C.ContentConfig(type="gif", source=path))
    frames = up.frames
    data = frames[2:-1]
    print(f"payload {len(up.payload)} B, {len(frames)} writes, {len(data)} data chunks, "
          f"nframes {up.nframes}, delay {up.delay_ms} ms")
    lo, hi = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (0, len(data) - 1)
    hist = {}
    for i in range(lo, hi + 1):
        c = data[i]
        d = describe(i, c)
        if d:
            hist[c[0]] = hist.get(c[0], 0) + 1
            print(f"data chunk {i:5d} (write #{i + 2:5d}) op {c[0]:#04x}: {d}   head {c[:20].hex(' ')}")
    print("opcode hit counts:", {f"{k:#04x}": v for k, v in sorted(hist.items())})


if __name__ == "__main__":
    main()
