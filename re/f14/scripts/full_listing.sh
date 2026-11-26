#!/bin/bash
# Produce the full linear Rizin listing in 0x800-byte slices through REA.
# Each slice is one REA evidence record; evidence/listing_index.txt maps slices to evidence ids.
cd /home/user/aorus-lcd/re/f14
: > evidence/listing_index.txt
: > f14_linear.lst
for ((a=0x1000; a<0xf3d8; a+=0x800)); do
  n=$((0xf3d8 - a)); (( n > 0x800 )) && n=$((0x800))
  tag=$(printf 'slice_%05x' $a)
  out=$(scripts/rz.sh $tag "e asm.lines=false; e asm.bytes=true; pD $n @ $a" 120000)
  printf '%s %s\n' "$tag" "$(echo "$out" | head -1)" >> evidence/listing_index.txt
  cat evidence/$tag.txt >> f14_linear.lst
done
