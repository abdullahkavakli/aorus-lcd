#!/bin/bash
# usage: rz.sh <tag> '<rizin commands>' [timeout_ms]
# Runs one REA one-shot Rizin command on the F1.4 image, saves the evidence JSON
# to ../evidence/<tag>.json, prints the evidence id, status and stdout.
set -e
. /home/user/aorus-lcd/tools/rea-env.sh
D=/home/user/aorus-lcd/re/f14
TAG="$1"; CMD="$2"; TO="${3:-600000}"
OUT="$D/evidence/$TAG.json"
cd "$D"
rea execute-rizin-command "$D/lcd_f14.bin" "$CMD" --asm-arch arm --asm-bits 16 --asm-cpu cortexm \
    --base-address 0x1000 --command-timeout-ms "$TO" --json > "$OUT" 2>"$D/evidence/$TAG.rea.err" || true
python3 -I - "$OUT" <<'PY'
import json, sys
p = sys.argv[1]
try:
    d = json.load(open(p))
except Exception as e:
    print("REA output not JSON:", e); print(open(p).read()[:2000]); sys.exit(1)
n = d.get("normalized_result") or d.get("raw_result") or {}
print("# evidence_id:", d.get("evidence_id"), "status:", n.get("completion_status"), "truncated:", n.get("output_truncated"))
if n.get("stderr"): print("# STDERR:", n["stderr"][:2000])
open(p[:-5] + ".txt", "w").write(n.get("stdout", ""))
PY
