#!/bin/bash
# usage: r.sh <name> '<rizin commands>' [image]   -> runs via rea, saves evidence/<name>.json, prints id/status/stdout
. /home/user/aorus-lcd/tools/rea-env.sh
name="$1"; cmd="$2"; img="${3:-/home/user/aorus-lcd/re/f15/lcd_f15.bin}"
out=/home/user/aorus-lcd/re/f15/evidence/$name.json
rea execute-rizin-command "$img" "$cmd" --asm-arch arm --asm-bits 16 --asm-cpu cortexm --base-address 0x1000 --json --command-timeout-ms 600000 > "$out"
python3 -I - "$out" <<'PY'
import json,sys
d=json.load(open(sys.argv[1]))
r=d['raw_result']
print('EVIDENCE', d['evidence_id'], 'status=',r.get('completion_status'))
if r.get('stderr'): print('STDERR:', r['stderr'][:2000])
open(sys.argv[1][:-5]+'.txt','w').write(r.get('stdout',''))
print(r.get('stdout',''))
PY
