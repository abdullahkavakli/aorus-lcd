#!/bin/bash
# Focused REA/Rizin observations backing the report. Writes evidence/<tag>.json/.txt
# and appends "<tag> <evidence id>" to evidence/focused_index.txt.
cd /home/user/aorus-lcd/re/f14
: > evidence/focused_index.txt
run() { # tag "start:len start:len ..."
  local tag=$1; shift; local cmd="e asm.lines=false; e asm.bytes=true"
  for r in "$@"; do cmd="$cmd; echo SECTION_${r%%:*}; pD ${r##*:} @ ${r%%:*}"; done
  out=$(scripts/rz.sh "$tag" "$cmd" 120000)
  echo "$tag $(echo "$out" | head -1)" >> evidence/focused_index.txt
}
run vectors_reset      0x1000:0x154 0x1154:0x0c 0x1160:0x9c 0x11fc:0x10 0x16f4:0x7c
run scatter_table      0xf2a0:0x20
run bftm_init_isr      0x17d4:0x48 0x181c:0x164 0x1980:0x3e
run wdt_clock_init     0xc260:0x11c
run hardfault          0x7c60:0x20
run i2c_isr            0x7c80:0x138
run i2c_init_helpers   0x91e8:0x16c
run bootloader_cmd     0x1cf0:0xa8
run parser_entry_f1    0x7db8:0x24e
run parser_cmds_a      0x8006:0x2c4
run parser_cmds_b      0x82c8:0x340
run parser_cmds_c      0x8980:0x400
run parser_cmds_d      0x8d40:0x1b0
run parser_datamode    0x8efa:0x2ae
run main_init          0xcb54:0x1b2
run main_loop_top      0xcd06:0x2ce
run upload_worker      0xcfd4:0x1b4
run flash_helpers      0xb4d0:0x7c 0xb6cc:0x94 0xb910:0x1e8
run config_default     0xbb94:0x12c
run config_save        0xbcd8:0x60 0xbf40:0x20 0xc908:0x52 0x36e0:0x70
run config_apply       0x38ac:0x2c4
run poweroff_anim      0x994c:0xb0
run demo_entry         0x2034:0x80
cat evidence/focused_index.txt
