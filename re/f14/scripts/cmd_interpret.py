"""What F1.4 does with upload data chunks once it has left upload ("data") mode.

After the 30 s upload-inactivity rollback (main loop 0xCFE0..0xD03A) the
parser treats every 256-byte write as a command and matches on byte 0 only
(0x7EB4, 0x8006..0x8EF6). This lists, for the rebuilt host writes of an
upload, which data chunks would be executed as commands and with what
effect, assuming frame alignment is preserved (a lost byte shifts it).

usage: python3 -I cmd_interpret.py <writes.bin> [first_chunk last_chunk]
Static/offline only.
"""
import sys

EFFECT = {
    0x01: "sets 0x2000004E (text-mode refresh flag)",
    0x02: "mode := raw 5 (host mode 4), sets 0x200000FC",
    0x77: "DEMO LATCH: 0x2000001D=1 (main loop diverted to demo routine 0x2034 until reset)",
    0xAA: "SAVE: config written to internal flash 0xF800 (CPU stall >= ~10 ms)",
    0xD6: "query: reply D6 14 01 02 queued",
    0xD7: "query: reply D7 <phase> queued",
    0xD8: "query: reply D8 <slot> <rdy> <rdy> queued",
    0xDE: "query: reply DE <mode> <lcd> queued",
    0xDF: "query: reply DF <widgets> <interval> queued",
    0xE1: "overlay widgets := bytes 5..12, interval := byte13 s",
    0xE3: "sensor feed (first after boot also re-applies RAM config)",
    0xE5: "mode := f(byte5); also sets 0x20000043 (=> factory defaults + flash write if demo latched)",
    0xE6: "text/effect mode + colours (sets mode, 0x20000043)",
    0xE7: "LCD on/off byte := byte5",
    0xE8: "I2C frame-watchdog limit 0x20000114 := byte5 ms",
    0xE9: "clears upload flag 0x20000321 (no-op in command mode)",
    0xEA: "overlay template positions/colours",
    0xEB: "query (8-byte reply)", 0xEC: "query (8-byte reply)", 0xED: "query (8-byte reply)",
    0xF1: "NEW UPLOAD: data mode on, erase at byte5..8 address, byte17 mode (destructive)",
    0xF2: "BEGIN/END marker if byte5 is 1/2 (END => config save)",
    0xF3: "carousel list/interval := bytes 5..",
    0xF4: "query (8-byte reply)",
    0xF9: "GIF playback latch 0x20000057 := 1 (custom GIF stops)",
    0xFB: "clears 0x200002F4/6/8",
}


def main():
    raw = open(sys.argv[1], "rb").read()
    writes = [raw[i:i + 256] for i in range(0, len(raw), 256)]
    data = writes[2:-1]
    lo = int(sys.argv[2]) if len(sys.argv) > 2 else 0
    hi = int(sys.argv[3]) if len(sys.argv) > 3 else len(data) - 1
    counts = {}
    for i in range(lo, min(hi, len(data) - 1) + 1):
        op = data[i][0]
        if op == 0xF2 and data[i][5] not in (1, 2):
            continue
        if op in EFFECT:
            counts[op] = counts.get(op, 0) + 1
            print("chunk %5d (write #%5d): %02X  %-40s  %s" % (i, i + 2, op, data[i][:12].hex(" "), EFFECT[op]))
    print("summary:", ", ".join("%02X x%d" % (k, v) for k, v in sorted(counts.items())))


if __name__ == "__main__":
    main()
