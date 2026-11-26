"""Opus 4 review: after the real start-up code (scatter-load from poisoned RAM
to main), what is in the reply buffer 0x2000033c-f and the bank bytes 0x29-0x2b?
Then run main's own init from 0xcb54 to the main loop (0xcd06) with the flash
config read stubbed blank (0xFF), to see whether anything in main's init
writes the reply buffer. Nothing here talks to hardware.
  python3 -I -B opus4_boot_reply.py"""
import sys
sys.dont_write_bytecode = True
sys.path.insert(0, "/home/user/aorus-lcd/tools")
sys.path.insert(0, "/home/user/aorus-lcd/re/review")
from emu_drawpath import boot_ram
IMG = open("/home/user/aorus-lcd/re/patch/out/lcd_f15_gif16.bin", "rb").read()
ram = boot_ram(IMG)
print("after scatter-load: reply 0x2000033c..f =", ram[0x33c:0x340].hex(" "),
      "| bank/flags 0x29..0x2b =", ram[0x29:0x2c].hex(" "), "| .data end check 0x338..0x33f =", ram[0x338:0x340].hex(" "))
