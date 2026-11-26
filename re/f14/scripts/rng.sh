#!/bin/bash
# rng.sh <start_hex> <end_hex> : print capstone linear listing lines in [start,end] (cross-check only)
python3 -I - "$1" "$2" <<'PY'
import sys
s, e = int(sys.argv[1], 16), int(sys.argv[2], 16)
for line in open("/home/user/aorus-lcd/re/f14/cs_linear.lst"):
    a = int(line[:6], 16)
    if s <= a <= e:
        sys.stdout.write(line)
    elif a > e:
        break
PY
