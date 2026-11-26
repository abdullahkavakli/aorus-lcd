#!/bin/bash
# rl.sh <start_hex> <end_hex> : print the Rizin (REA) linear listing between two addresses, compact
python3 -I - "$1" "$2" <<'PY'
import sys, re
s, e = int(sys.argv[1], 16), int(sys.argv[2], 16)
for line in open("/home/user/aorus-lcd/re/f14/f14_linear.lst"):
    m = re.match(r"\s*(?:;-- .*)?0x([0-9a-f]{8})\s+(\S+)\s+(.*)", line)
    if not m: continue
    a = int(m.group(1), 16)
    if s <= a <= e:
        txt = re.sub(r"\s+", " ", m.group(3)).strip()
        print("%05x %s" % (a, txt))
PY
