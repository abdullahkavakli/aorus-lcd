# AORUS LCD Edge View panel firmware F1.5: static analysis

> Written by the F1.5 analysis agent (Opus, 2026-11-22). The harness refused the agent's own
> write, so the main session saved it with the user's approval; the text is unchanged except
> for Appendix B. The main session re-checked these points independently through rea:
> * the upload worker's idle-timeout abort and rollback at 0xcfd4–0xd014, the 0x77 handler
>   setting 0x2000001D at 0x8296, and the BFTM ISR decrementing 0x200000FE at 0x1830
>   (`ev_007f7a223dc4a7c1d8e4406de93bdbfa3bb31c4da2bb37fe7ca53634b659f444`);
> * command mode: after a full 256-byte frame, dispatch compares byte 0 with 0xF1 directly,
>   with no magic check first (0x7e9e–0x7eb8,
>   `ev_22931e1f1e5e0cdb3237883de1ec22e3c7718d4ca8445517e15d6630ef8fc399`);
> * `.data` defaults: 0x20000308 = 30000 and 0x20000114 = 50 (from `rwdata_init.bin`).
>
> **Corrections after the cross-check with `../f14/REPORT.md`:**
> * The I2C inactivity limit is 50 ms only until the config page loads. The factory
>   defaults (0xbbf6) store 1000 at config +0xE8, and 0x39b0 loads that into 0x20000114.
>   In normal operation the limit is therefore **1000 ms**, and the 45–60 ms "after a read"
>   pacing warnings in sections 3 and 7 do not apply.
> * In the failed 2.36 MB upload, the first 0x77 (DEMO) chunks are **95 and 756**, before
>   the 1260, 1931, 2662, 2755 listed in section 4 (payload rebuilt with
>   `aorus_lcd.content`).
> * Byte 17 = 0 meaning "no erase" is confirmed (0x7fca–0x7fd4). Also confirmed: the GIF
>   frame index 0x20000021 is 8-bit (0x9880–0x9886), so a GIF can use at most 256 frames.

Target: `lcd_f15.bin`, 58,328 bytes, sha256 `9b2f1f86…72dc2`, raw Cortex-M Thumb image
linked at 0x1000 (file offset 0 = address 0x1000). Compared against `../f14/lcd_f14.bin`
(sha256 `dfdbb0bf…6fb9c`). All addresses below are absolute (offset + 0x1000).

Method: Rizin 0.9.1 through `rea execute-rizin-command` (arm / 16 / cortexm, base 0x1000).
Every REA call is saved in `evidence/<name>.json` (full envelope) and `evidence/<name>.txt`
(stdout). `evidence/INDEX.txt` lists name → evidence id. Short names such as
**[ev_upload_worker]** below refer to that index. Nothing in this report came from running
code on, or talking to, the hardware.

Legend: **verified** = read directly from the code at the cited address, with the cited
evidence. **inferred** = a reasoned conclusion that depends on datasheet conventions, on
timing estimates, or on the hardware log rather than on code alone.

## 0. Summary

* F1.5 changes three 16-bit countdown preloads from **300 to 2000** and the version byte
  from **0x14 to 0x15**. All three countdowns share one RAM variable (0x200000FE),
  decremented only by the 1 kHz BFTM0 timer ISR. The countdowns bound
  (a) the SPI-flash status (WIP) poll used after every erase and page program, and
  (b) two waits in the SPI-flash DMA read path used by the display. In real time this is
  **0.3 s → 2.0 s**. **verified**
* **F1.5 does not fix the long-upload failures.** These failures come from an **upload
  idle timeout of 30,000 ticks (30 s)** that starts when the firmware finishes erasing.
  If the first data chunk arrives more than 30 s after the last sector erase, the firmware
  silently leaves upload mode. It then **parses every following 256-byte data chunk as a
  command, keyed only on byte 0**: the dispatcher does not check the CB 55 AC 38 magic.
  Neither the timeout nor the dispatcher changed in F1.5. **verified** for the mechanism;
  **inferred (high confidence)** that it caused the observed failures.
* The host waits 0.1 s per 4 KB sector, but a real sector erase takes about 45 ms. The
  idle gap therefore grows by about 55 ms per sector and passes 30 s near 540–570 sectors
  (about 2.2–2.3 MB). The 2.36 MB file needs 578 sectors. **inferred**
* The "stuck state" after the failed uploads (mode stepping 02 → 03 → 07 and parking,
  overlay read-back `df 3f 02`, set commands ignored, cleared by a reboot) is exactly the
  firmware's built-in **DEMO mode**. Opcode **0x77** switches it on, nothing in the
  firmware ever clears it, and it occurs several times in the user's GIF payload when that
  payload is read as commands. **verified** (code) + **verified offline replay**.
* F1.5 is a real fix for another path: the 64 KB block erase (F1 byte 17 = 2) that
  Gigabyte's software uses. On F1.4 that path gave up after 300 ms and forced "success",
  which left blocks unerased. Its 2 s budget now covers the 64 KB erase time. **inferred**
  (timing), **verified** (code).
* F1.5 adds no new stuck state. The longer waits can stall the main loop for up to 2 s per
  operation if the SPI flash really fails. The DMA wait loops do not feed the ~2 s
  watchdog, so a hard DMA stall now probably ends in a watchdog reset instead of a 0.3 s
  skip. **inferred (low impact)**. The only change the host can see is the D6 reply,
  `D6 15 01 02` instead of `D6 14 01 02`. **verified**

## 1. MCU identification and memory map

| Item | Finding | Status |
|---|---|---|
| Core | ARM Cortex-M3. Thumb-2 instructions (`mov.w`, `ubfx`, `udiv`, `tbb`, `dsb`). The vector table has MemManage, BusFault and UsageFault entries. | verified [vectors, pdr_all] |
| Vendor / family | **Holtek HT32F1xxxx**. Peripheral bases: FMC 0x40080000, CKCU 0x40088000, RSTCU 0x40088100, WDT 0x40068000, PWRCU 0x4006A000 (BAKTEST == 0x27 loop at 0xc294), BFTM0 0x40076000, I2C0/I2C1 0x40048000/0x40049000, SPI1 0x40044000, PDMA 0x40090000, EBI 0x40098000, AFIO 0x40022000, GPIOA–D 0x400B0000–0x400B6000 (table at 0xd200). The reset handler calls Holtek's CMSIS `BootProcess` (0x1160: FMC custom-ID words at 0x40080310–1C, chip revision at 0x4008018C, AIRCR reset with the 0x05FA0004 marker at 0x20000000). | verified [vectors2, init_bftm_wdt, cs_table] |
| Part | Probably HT32F12365/12366 (Cortex-M3, 96 MHz class). The clock tree reaches 96 MHz, above the 72 MHz limit of the HT32F165x parts. | inferred |
| Clock | `CKCU_GetClocksFrequency` constants: HSE = 12,000,000 (0x00B71B00 at 0x1bc4), HSI = 8,000,000 (0x1bc8). SystemInit 0xc260 starts the HSE, sets PLLCFGR = 0x04000000 (PFBD = 8, POTD = 0), switches SW = PLL and sets flash wait CFCR = 4. The PLL formula at 0x1bcc gives f = HSE / 2^POTD × PFBD = **96 MHz**. AHB prescaler 1. | verified [init_bftm_wdt, clockcalc, pllcalc] |
| Peripheral clock | No write to CKCU APBPCSR (0x40088038/3C) anywhere, so PCLK = HCLK = 96 MHz at the reset default. | verified absence of writes / reset default inferred |
| Flash (internal) | App 0x1000–0xF3D7 (VTOR = 0x1000 set at 0xacc4 from main 0xcb5e). IAP bootloader 0x0000–0x0FFF (not in the image). **Config page at 0xF800** (FMC page erase cmd 8 / word program cmd 4, 0x36e0/0x36f0, called from save 0xbcd8 → 0xc908). | verified [ev_cfg_save, ev_main_init] |
| RAM | `.data` 0x20000010–0x2000033B (812 B, LZ-compressed at 0xF2C0), `.bss` 0x2000033C–0x20003B0F, stack top 0x20003B10 (scatter table 0xF2A0). 0x20000000 holds a boot marker word (0x05FA0004 from BootProcess, 0xFAB2 = "stay in bootloader" written at 0x1d66). | verified [scatter, ev_rwdata_raw]; decompressor emulated in `scripts/rwdata.py`, which consumes exactly 0xF2C0..0xF3D8 |
| External flash | Two SPI NOR chips on SPI1 (pins PC10–12 AF5). CS1 = PC9, CS2 = PD1. At boot each chip gets 0xB7 (enter 4-byte address mode) (0xcb7c–0xcba2). Every command sends 4 address bytes. Addresses ≥ 0x4000000 are refused, so the address space is 64 MB. Chip select comes from RAM byte 0x20000020 (1 = PC9, 2 = PD1). | verified [ev_main_init, ev_flash_ops] |
| LCD | 8080-style parallel through the EBI, data window at 0x60000000 (`mov.w rX, 0x60000000` at 0x6c90, 0x7128, 0x9d34 …). | verified (address) / panel controller inferred |

## 2. Boot, structure, interrupts, timers, watchdog

**Boot** (verified [vectors2, init_bftm_wdt, mainfn, ev_main_init]):
Reset 0x1154 → `BootProcess` 0x1160 → `SystemInit` 0xc260 (WDT, backup domain, HSI → HSE + PLL)
→ `__main` 0x11fc (SP = 0x20003B10, scatter-load: decompress `.data`, zero `.bss`)
→ `main` 0xcb54.

`main` initialisation, in order: VTOR = 0x1000, GPIO (0x375c), LCD/EBI (0x9c14), backlight
and LCD setup (0x9a44), SPI1 and both flash CS lines (0xb5d8), 0xB7 to both flash chips,
display start-up (0x6928, inferred), config read from 0xF800 (0xb45c) with defaults if
blank (0xbb94), config apply (0x38ac), field sanity clamps, BFTM0 1 ms tick (0x17d4), I2C1
slave (0x91e8), the RX/TX ring buffers (0x1ac4), and a watchdog-reset check (RSTCU GRSR
bit 2 at 0xcc9e: if the GIF is not marked valid, GIF playback stays disabled). Then
`srand(12345)` and the main loop.

**Main loop** at 0xcd06 (verified [mainfn, ev_main_i2c_watchdog, ev_display_paths, ev_upload_worker]):
1. feed the WDT (0xc370);
2. I2C inactivity watchdog (section 3);
3. 8-byte bootloader request check (0x1cf0);
4. command processor 0x7db8 (the same routine the I2C ISR calls);
5. redraw flag 0x2000004D → 0x9d88; save flag 0x2000004F → config save 0xbcd8;
6. FA test mode or DEMO mode branches, which **skip everything below**;
7. once per 1 ms tick: display work (the mode handler table at 0xceec plus per-tick
   effects; the boot splash at 0xce90);
8. the **upload worker** at 0xcfd4 (one erase or one page program per iteration, plus the
   upload idle timeout).

**Vectors:**

| Vector | Handler | Role |
|---|---|---|
| Reset | 0x1155 | see above |
| NMI, MemManage, BusFault, UsageFault, SVC, DebugMon, PendSV, **SysTick** | 0x11c8–0x11d8 | `b .` (SysTick is not used) |
| HardFault | 0x7c61 | `NVIC_SystemReset`, so a fault reboots through the bootloader |
| IRQ41 (BFTM0) | 0x181d | 1 kHz system tick |
| IRQ44 (I2C1) | 0x7c81 | I2C slave 0x61 |
| every other IRQ | 0x11db | `b .` |

Only NVIC ISER1 bits 9 (IRQ41, 0x180a) and 12 (IRQ44, 0x924a) are enabled. The firmware
never writes an NVIC priority, so **both ISRs share priority 0 and never pre-empt each
other**. There is no `cpsid` / `cpsie` anywhere. **verified**

**Tick timer (BFTM0)**: CMP = 0x17700 = 96,000 at PCLK 96 MHz, so the period is
**1.000 ms** (0x17e4–0x1802). **verified** (constant) / PCLK divider default **inferred**.
The ISR at 0x181c [timer_isr] does the following each tick:
* sets the tick flag 0x200000D4 bit 0;
* **`if (*(u16*)0x200000FE) (*(u16*)0x200000FE)--`**, the flash and DMA countdown that
  F1.5 changed;
* increments the animation and GIF-delay counters (0x20000070, 0x200000A0, and 0x20000074
  capped at 2000);
* runs the I2C inactivity counter 0x20000108;
* **while upload mode 0x20000321 == 1, increments the upload idle counter 0x200000A8** and
  a twin 0x200000F8 that nothing reads (otherwise it clears both);
* every 4000 ticks, if DEMO 0x2000001D is set, steps the mode 1→2→3→7 (7 parks), and 5→1;
* runs the FA-test counters 0x2000010C and 0x20000110.

**Watchdog**: enabled in SystemInit 0xc26c–0xc28a. MR0 = 0x1A7D0 (WDTEN, reset enable,
WDTV = 2000), MR1 prescaler 1/32 (0x5000), reload key 0x5FA00001. With the 32 kHz LSI
this is **≈ 2.0 s** (verified register values; clock source and timeout inferred from HT32
conventions). `fcn.0000c370` feeds it from these places: the main-loop top (0xcd06), the
DEMO branch (0xcd94) and DEMO draw routine (0x2072), the boot splash loop (0xcea0), the
per-tick display step (0xcee2), FA test (0x996e/0x998c/0x99ac), **every iteration of the
SPI status poll (0xba6c)**, and the **default branch of the I2C ISR (0x7cd0)**. It is
**not** fed inside the DMA read waits (0xb760, 0xb9c4), the FMC write loops, the
bootloader-request busy-wait (0x1d46), or the E3 trap (0x832a). **verified**

## 3. I2C slave path

**Initialisation** 0x91e8 [ev_i2c_init]: I2C1 clock enable, AFIO port A pins 0/1 AF7,
own address **0x61** (`movs r0,0x61` at 0x921a, written to I2C1+0x08 at 0x92b2),
interrupt enable 0x30604 (ADRS, RXNACK, BUSERR, RXDNE, TXDE), NVIC IRQ44. **verified**

**ISR** 0x7c80 [ev_i2c_isr] reads I2C1 SR (offset 0x0C) and switches on whole-register
values. The event names follow the HT32 FWLib convention (inferred); the values and the
actions are verified.

| SR value | Meaning | Action |
|---|---|---|
| 0x00080004 | slave receiver address match | 0x20000106 = 0 (byte counter) |
| 0x00090000 | RX byte | 0x20000106++, read DR, append to frame buffer 0x2000250C[`*(u16*)0x20000324`++] and to the 9-byte ring 0x20000480, then **call the command processor 0x7db8 from inside the ISR** |
| 0x000D0000 | RX with buffer full (2 bytes pending) | **reads DR and discards the byte** (0x7d66) |
| 0x002A0004 / 0x002A0000 | transmitter address / TX empty | send the next byte from TX ring 0x20000460. When the ring is empty, disable the TXDE interrupt, so reading past the reply stretches SCL |
| 0x00000202 | NACK + STOP after a read | set 0x20000098 = 1 (used by the bootloader request) |
| 0x00080400 / 0x00000400 | bus error | reset I2C1 via RSTCU (0x9260), flag 0x20000104 = 0xFF, re-init in the main loop |
| 0x00080000 | busy only | 0x20000104 = 0xFF, re-init in the main loop |
| anything else | – | **feed the watchdog** and return |

**Frame assembly** (verified [pdr_all 0x7db8]): one linear 256-byte buffer at 0x2000250C
with a u16 count at 0x20000324. The count is **not** reset by START, STOP or an address
match. It is reset only when a full 256-byte frame is consumed, when an 8-byte `0x40`
frame is consumed, or by the inactivity watchdog below.

**I2C inactivity watchdog** (verified [timer_isr 0x1860–0x1882, ev_main_i2c_watchdog]):
each tick, counter 0x20000108 increments while "frame pending" 0x20000105 ≠ 0 or the byte
counter 0x20000106 ≠ 0xFF. Otherwise it resets. The main loop sets 0x20000105 from
`count != 0` once per iteration, and at 0xcd1a, if `counter ≥ limit` (u32 at 0x20000114),
it drops the partial frame, resets I2C1 through RSTCU and re-initialises it.
* The limit defaults to **50** (from the `.data` initialiser). It is set by **opcode E8
  (byte 5)**, **saved in the config page** (0xbcd8 → +0xE8) and restored at boot (0x39b0)
  with no sanity check.
* 0x20000106 is set to 0xFF only when a full frame completes. After any I2C read it stays
  0, so the main loop resets the peripheral about 50 ms after every query. That is harmless
  when the bus is idle, but **a host write that is in flight 45–60 ms after a read can be
  cut off (NACK)**. **inferred** (timing), mechanism verified.
* A main-loop iteration longer than about 50 ms that sampled "frame pending" = 1 also
  triggers a reset when the loop comes back, which can land inside the next host write.
  **inferred**

**Bootloader request** 0x1cf0 [ev_bootcmd]: if exactly 8 bytes sit in the 9-byte ring and
they start `01 81 FE 7E` (u16 sum 0xFFFF), the firmware replies `01 5A FE A5`, waits for
the read, disables I2C, writes 0xFAB2 to 0x20000000 and issues `NVIC_SystemReset`
(used by `local/lcd_recover.py`). **verified**

**Command processor 0x7db8.** In command mode (0x20000321 == 0) it dispatches on
**byte 0 only**. The CB 55 AC 38 magic is checked only for opcode 0x40 (8-byte frame),
opcode FA, and the upload-mode control frames. **verified** [pdr_all 0x7e9e onward].
Replies are queued in the TX ring (buffer 0x2000033C) with `{rd = 0, wr = 4}` (or
`wr = 8` for EB/EC/ED/F4). Bytes that a handler does not write are stale leftovers.

| Op | Handler | Effect / reply (verified at the cited address) | protocol.py |
|---|---|---|---|
| 0x40 + magic (8-byte frame) | 0x7e02 | colour from bytes 5–7 (RGB565) into 0x20001E30/0x20001854/0x20001278, effect bytes 0x33–0x35 = 1 | unused |
| 0x01 | 0x800a | 0x2000004E = 1 (image redraw request) | unused |
| 0x02 | 0x8014 | 0x200000FC = 1, **mode := 5** (text) | unused |
| 0x77 | 0x8296 | **DEMO mode on** (0x2000001D = 1, effect 7, sizes 14, colour bytes 0xFF). Never cleared | unused |
| 0xAA | 0x8024 | 0x2000004F = 1 → config save to internal flash 0xF800 | SAVE |
| 0xD6 | 0x8030 | reply `D6 15 01 02` (F1.4: `D6 14 01 02`) | GET_FW |
| 0xD7 | 0x8080 | reply `D7, flash-job state 0x20000307` (0 idle, 1 erasing, 2 page pending) | unused (useful, see 7) |
| 0xD8 | 0x80ac | reply `D8, GIF bank 0x20000029, bank flags 0x2A, 0x2B` | unused |
| 0xDE | 0x80e4 | reply `DE, raw mode 0x2000001F, LCD on 0x20000037` | GET_MODE |
| 0xDF | 0x8118 | reply `DF, widget bits, interval s (0x20000072/1000)` | GET_DISPLAY |
| 0xE1 | 0x82ca | widget flags bytes 5–12 → 0x45,46,47,4A,48,49,4B,4C; interval byte 13 × 1000 ms | SET_DISPLAY |
| 0xE3 | 0x831a | sensor values as in protocol.py. **If 0x20000110 ≥ 5000, it spins forever (0x832a)**, which only happens in FA test mode. The first E3 after boot re-applies the saved config | SENSOR_FEED |
| 0xE5 | 0x8394 | mode = byte5 (low nibble, or high nibble if ≥ 0x10). Clears the upload display pause 0x20000042. Leaves FA test mode | SET_MODE |
| 0xE6 | 0x8408 | text/lighting effect: mode, colours, brightness table at 0xF23A | unused |
| 0xE7 | 0x898a | LCD on/off 0x20000037 = byte5 (1 on, 2 off) | OPEN_LCD |
| 0xE8 | 0x899c | **I2C inactivity limit = byte5 ms** (persisted by a save) | unused, and dangerous |
| 0xE9 | 0x89ac | 0x20000321 = 0 (has no effect in command mode) | unused |
| 0xEA | 0x89c2 | template kind byte5 (1/2/3): colour 6–8, image pos 9–12, data pos 13–16, enable 17 | SET_TEMPLATE |
| 0xEB / 0xEC / 0xED | 0x8b16 / 0x8c62 / 0x8cd6 | read template colour+enable / image pos / data pos for kind byte5 | GET_TEMPLATE(2) (EC unused) |
| 0xF1 | 0x7eb6 | upload header (section 4) | UPLOAD_HEADER |
| 0xF2 | 0x8d48 | byte5 1 = BEGIN, 2 = END (section 4) | UPLOAD_MARK |
| 0xF3 | 0x8de6 | carousel: interval byte5, list bytes 6–20 | SET_LOOP |
| 0xF4 | 0x8e1c | read carousel interval and the 3-entry group byte5 | unused |
| 0xF9 | 0x8ea2 | 0x20000057 = 1 (stop GIF playback) | unused |
| 0xFA + magic | 0x8eac | FA test mode (0x20000059 = 1): splash, main loop short-circuited, E3 liveness check | unused |
| 0xFB | 0x8ed2 | clears 0x200002F4/F6/F8 | unused |

In **upload mode** the same routine handles each full frame differently (section 4).

## 4. Upload path

**RAM state** (verified [ev_f1_parse, ev_upload_worker, ev_upload_mode_frames]):

| Address | Meaning |
|---|---|
| 0x20000320 | target: 1 GIF, 2 text, 3 image |
| 0x20000321 | **upload mode** (1 = full frames are data) |
| 0x20000322 | mode saved by F2 BEGIN |
| 0x20000307 | flash job: 0 idle, **1 erase phase**, **2 page pending** |
| 0x2000030C | base address (F1 bytes 5–8, BE) |
| 0x20000310 | running erase/program offset |
| 0x20000314 | erase mode (F1 byte 17) |
| 0x20000316 | erases left (u16) |
| 0x20000318 | chunks left |
| 0x20000308 | **idle timeout in ticks** (init 30000) |
| 0x200000A8 | idle counter (BFTM) |
| 0x2000003E | timeout arm (1/2) |
| 0x20000020 | flash chip select |
| 0x2000240C | 256-byte staging buffer |

**F2 BEGIN** (command mode, 0x8d4c): pause display / show "Loading" (0x20000042 = 0x20000043 = 1),
save mode. **F2 END** (0x8d6a): un-pause, restore mode. If the mode is GIF (raw 6), it
**toggles the GIF bank** 0x20000029 (1 ↔ 2), marks the bank, sets the target's "content
valid" flag (0x55/0x53/0x54) and **saves the config**. **verified** [ev_f2_cmdmode]

**F1 parse** 0x7eb2–0x8004 (verified [ev_f1_parse]):
* address = bytes 5–8 BE. 0 → target 1 (GIF), 0x01320000 → target 2, 0x01300000 →
  target 3. Any other address keeps the previous target and is used raw.
* **GIF double-buffering:** if address == 0 and bank 0x20000029 == 1, the address becomes
  **0x01000000** (0x7ff0). The display always plays the other bank.
* byte 9 ("flag"): 2 → **chip select 2** (0x20000020 = 2), and the frame count (bytes
  14–15) and delay (byte 16, ms) are taken. The old values are saved to 0x2000007A/0x78
  so a later rollback can restore them. Any other value → chip 1.
* chunks = bytes 10–13 BE. Byte 17 picks the erase unit (table below).
  `erases = (chunks·256)/unit + 1` (u16), or 1 for mode 3.
* byte 18 == 1 → mode := 10 (0x7faa). protocol.py sends 0.
* sets save-config (0x7f60), offset = 0, job = 1 (erase), arm = 2, and **upload mode = 1**
  (0x8002).

| Byte 17 | Erase | SPI cmd | Idle timeout 0x20000308 |
|---|---|---|---|
| 0 | none (job = 0, arm = 1) | – | unchanged (30000 from boot) |
| 1 (host tool) | N × 4 KB | 0x20 | unchanged → **30,000 ms** |
| 2 (Gigabyte software ≥ 20 KB) | N × 64 KB | 0xD8 | **3000·N + 3 ms**, and it stays at that value in RAM until reboot |
| 3 | one 4 KB | 0x20 | unchanged |
| other | N × 4 KB | 0x20 | unchanged |

**Worker** 0xcfd4 (main loop, one step per iteration; verified [ev_upload_worker]):
* job 1: if erases are left, decrement, **reset the idle counter**, bound-check
  targets 2/3 (offset < 0x1A901), erase at base + offset (4 KB through 0xb910 or 64 KB
  through 0xb4d0), offset += unit. When none are left: job = 0, offset = 0, idle counter = 0
  (GIF mode also marks both banks and saves).
* job 2: page-program 256 B from 0x2000240C at base + offset (0xb6cc), offset += 256,
  chunks −1. When chunks reach 0, **upload mode = 0**. Then job = 0 and the idle counter
  is reset.
* job 0 **and** upload mode 1 **and** idle counter ≥ 0x20000308 → **abort** (0xd004):
  upload mode = 0, restore the *old* frame count and delay, un-pause the display
  (0x20000042 = 0), redraw, bank flag. Earlier notes called this a "finalisation gate";
  it is a rollback.
* **If an erase or program helper returns 0, `main()` returns** (0xd15a `pop {…,pc}`,
  reached from 0xd0a0, 0xd0c2 and 0xd13e).

**Frames in upload mode** (0x7dd4, 0x8efa–0x91a4; verified [ev_upload_mode_frames]):
1. `66 CB 55 AC 38 AB CD EF` → abort: upload off, job 0, old GIF params restored, display
   un-paused, save.
2. `11 CB 55 AC 38 AB CD EF` → quiet exit: **only** upload mode = 0. The erase job keeps
   running and the display pause is kept.
3. `F2 CB 55 AC 38 02` → END (same effects as in command mode).
4. Any other frame with `CB 55 AC 38` at bytes 1–4, **including F1 and every query**:
   replies `D6 15 01 02`, consumes the frame, and sets the idle counter to **60000**.
   Once the erase phase is over, the next worker pass therefore **aborts the upload**.
   During the erase phase the next erase step resets the counter, so nothing happens.
5. Anything else is **data**: copy 256 B to staging, **job := 2 unconditionally**, idle
   counter := 0. Two consequences:
   * A chunk that arrives while the erase phase is still running replaces job 1 with
     job 2. That chunk is programmed at the current *erase* offset, and the remaining
     erases are abandoned.
   * A chunk that arrives before the previous one is programmed overwrites it.

   There is no busy signal, no NACK for flow control, and no status the host can query
   during upload mode.

**SPI flash access** (verified [ev_flash_ops, ev_dma_read]): SPI1 (SCK prescaler 2,
**inferred** 48 MHz). Write enable 0x06 (0xbab4), sector erase 0x20 (0xb910), block erase
0xD8 (0xb4d0), page program 0x02 (0xb6cc), status poll 0x05 (0xba44), and the display
reads `0x3B` + 4-byte address + dummy through PDMA ch4/ch5 (0xb760/0xb9c4). All
operations use 4-byte addresses and refuse ≥ 0x4000000.
* **Status poll 0xba44:** preload countdown 0x200000FE, CS low, send 0x05, then loop:
  feed WDT, read status. If the countdown ≤ 0, **return 0 with CS still low**. If WIP is
  clear, CS high and return 1.
* **4 KB erase propagates the poll result** (0xb974): a 4 KB erase slower than the budget
  makes `main()` return.
* **64 KB erase (0xb534) and page program (0xb74e) discard it** (`movs r0,1`), as
  EKYavsil reported.
* After a timeout, CS stays asserted. The next WREN is absorbed into the still-open RDSR,
  so the next erase or program is silently ignored. This is how a short 64 KB budget
  leaves every other block unerased. **inferred** (SPI NOR protocol).

**Flash regions** (inferred from the F1 constants and the display code): chip 2 (flag 2)
holds GIF bank A at 0x0000000 and bank B at 0x1000000. Chip 1 holds image 0x1300000,
text 0x1320000 (one frame, bound 0x1A901), and built-in art (for example the 0x1400000
splash).

**Timeouts and waits** (verified constants; "ms" assumes the 1 kHz BFTM tick):

| What | Where | F1.4 | F1.5 |
|---|---|---|---|
| SPI status poll per erase/program | 0xba4a → 0x200000FE | 300 ms | **2000 ms** |
| DMA read: SPI idle waits | 0xb780 → 0x200000FE | 300 ms | **2000 ms** |
| DMA read: transfer-complete wait | 0xb9c8 → 0x200000FE | 300 ms | **2000 ms** |
| Upload idle timeout (4 KB / modes 0, 3) | init 0x20000308 | 30,000 ms | 30,000 ms |
| Upload idle timeout (64 KB) | 0x7fda | 3000·N + 3 ms | same |
| I2C inactivity reset | 0x20000114 | 50 ms (E8) | same |
| Forced timeout from a query in upload mode | 0x915c | 60000 | same |
| FMC (internal flash) busy loops | 0x3728 | 0xFFFFF iterations | same |
| Watchdog | 0xc26c | ≈ 2 s | same |

There are no retries anywhere in the upload path.

**What makes the firmware stop ACKing mid-transfer.** It never NACKs on purpose.
* I2C1 is reset by the main loop: inactivity counter ≥ limit (section 3), or a bus-error
  or busy status → the master sees a NACK or abort on the next byte. **verified**
  mechanism.
* MCU reset: HardFault → SYSRESETREQ; the WDT if nothing feeds it for about 2 s;
  `main()` returning after a failed 4 KB erase (more than 0.3 s on F1.4, more than 2 s on
  F1.5) or after an erase/program at an address ≥ 64 MB; the bootloader request.
  **verified** paths. That `main()` returning ends in a HardFault reset is **inferred**:
  execution falls into the scatter-load decompressor at 0x1710 with garbage registers.
* Clock stretching longer than the master tolerates: ISR latency during internal-flash
  config writes (code runs from flash), or reading more bytes than were queued.
  **inferred**

**How this fits the hardware log.** With N 4 KB erases the host waits W = 0.3 + 0.1·N s
after F1. The firmware erases for about N·t, then starts the 30 s idle clock. The upload
survives only if the first chunk lands within 30 s of the last erase:
`W − N·t < 30 s`.

| Upload | N | W (s) | Gap if t = 45 ms | Gap if t = 48.6 ms | Result |
|---|---|---|---|---|---|
| 259 KB | 64 | 6.7 | 3.8 | 3.6 | ok |
| 607 KB (58.05 s total) | 149 | 15.2 | 8.5 | 8.0 | ok |
| 555 / 558 KB | 136/137 | 13.9/14.0 | 7.8 | 7.3 | ok |
| 2.36 MB, wait 58.1 s | 578 | 58.1 | **32.1** | 30.0 | **failed** after 69 chunks |
| 2.36 MB, wait 116.2 s | 578 | 116.2 | **90.2** | 88.1 | **failed** after 3535 chunks |
| 9.57 MB | ≈ 2337 | ≈ 234 | ≈ 129 | – | failed, stuck state |

* **Failure 2** times out for any average t < 149 ms per sector. That certainly happened,
  because any single erase above 300 ms on F1.4 would have crashed the firmware instead.
  Its after-state, widgets 0x3F with interval 2 and the mode cycling, is the DEMO
  signature (section 5). **inferred, high confidence**
* **Failure 1** fits if t < 48.6 ms per 4 KB erase (W25Q-class typical is about 45 ms).
  The firmware then left upload mode about 0.4 s before the first chunk. **inferred,
  medium-high confidence**
* The "~58 s" boundary was a coincidence: the largest files that happened to pass took
  58 s in total. With today's pacing the real limit is the idle gap, reached at about
  540–570 sectors.

`scripts/replay_upload.py` rebuilds the exact frames that `upload_logged.py` sent (payload
2,363,444 B and 9,236 writes, matching the log) and lists which data chunks hit a
handler:
* **failure 1, chunks 0–70:** seven **AA** (config saves) at chunks 3–33 from the frame
  table (byte 0 of the "height" field 0x00AA), plus D7 and FB. No mode or widget change,
  which matches the unchanged after-status. File: `replay_failure1_chunks0-70.txt`.
* **failure 2:** **0x77 (DEMO) at chunks 1260, 1931, 2662, 2755 …**, 0x02 (mode := 5) 34×,
  E5, E7, E8 (limit 128) and others. File: `replay_failure2_chunks34-3536.txt`.

The replay assumes frame alignment is kept. AA-triggered flash writes can stall the ISR,
and the 0xD0000 path drops a byte, so later chunk boundaries may have shifted. The exact
command that caused each NACK is therefore **not identified**. The two most likely
triggers are the I2C inactivity reset during long main-loop iterations (GIF playback had
resumed and config saves were running), or a reset. Either way it is a consequence of the
silent exit from upload mode, not its cause.

## 5. Display

* **Modes:** raw = host + 1, from E5 byte 5. The handler table is at 0xceec: 1 → 0x9354,
  2 → 0x9658, 3 → 0x96a8 (built-in stat screens, chip 1), 4 → 0x97a4 (image 0x1300000),
  5 → 0x97e8 (text), **6 → 0x982c (GIF, chip 2)**, 7 → 0x98a8 (chibi), 8 → 0x9a14,
  10 → 0x93a4 (built-in carousel, host "7"), 11 → 0x9598 (FA test). Each handler
  **sets the flash chip select 0x20000020** (1, or 2 for GIF). Handlers do not run while
  an upload pauses the display (0x20000042 = 1), so a GIF upload keeps chip 2.
  **verified** [ev_display_paths]
* **GIF playback** 0x982c: returns if 0x20000057 (stopped). Otherwise it takes the base
  from the bank (bank 1 → 0, bank 2 → 0x1000000), sets chip 2, overlays (0x2cc0),
  validates and draws frame index 0x20000021 (0x1c78/0x9bf6), and advances when the tick
  counter 0x20000074 ≥ the delay byte (ms). It wraps to frame 1 at the frame count
  0x20000076. Frames are RLE as in protocol.py (decoder at 0x3c70–0x7c3c, not traced in
  detail). **verified** control flow / **inferred** decoder details
* **Overlay:** E1 sets the widget bits and the interval (ms), E3 the values, EA the
  colours and positions per template kind. DF read-back bit order equals E1 byte order.
  **verified**
* **DEMO mode (0x77):** sets 0x2000001D. Afterwards the main loop runs only
  0xcd94–0xcdd0 each pass: it forces LCD on, widgets 0x45–0x49 = 1 and 0x4B/0x4C = 0
  (**DF bits 0x3F**), interval 2000 ms (**DF interval 2**), and draws 0x2034. **The
  normal display and the upload worker never run.** The BFTM ISR steps the mode every
  4 s: 1→2→3→7, and 7 parks because 0x2000001E is never incremented in DEMO. The flag is
  written only by the 0x77 handler, so only a reboot clears it. This is exactly the
  observed stuck state, and it also means the 20:20 upload on the stuck panel was ACKed
  but never written to flash. **verified** [ev_demo] + log correlation (inferred)
* **AA / save:** sets 0x2000004F. The main loop calls 0xbcd8, which packs about 115
  words into 0x2000260C and erases/programs internal flash page 0xF800: mode, overlay
  interval, GIF delay and frame count, effect, colours, positions, widget flags, LCD
  on/off, **I2C inactivity limit**, GIF bank and flags, template data. F1, F2 END, abort,
  timeout and the GIF erase end also set the save flag, so **every upload rewrites the
  config page about 3 times** (flash endurance cost **inferred**). The page is loaded at
  boot (0xcbb6) and re-applied by the first E3. **verified** [ev_cfg_save, pdr_all]

## 6. F1.4 → F1.5 changes in depth

Byte diff: `diff_f14_f15.txt` (also `rzdiff_bytes.txt`). Decoding: [f14_diffsites]
(`ev_785ac3fb…`) and [f15_diffsites_bytes] (`ev_5e1ae72a…`). The `.data` initialiser is
identical in both versions (checked with `scripts/rwdata.py`), so 30000, 50 and the other
defaults are unchanged.

| Address | F1.4 | F1.5 | Instruction | Feeds |
|---|---|---|---|---|
| 0x803E | `14 21` | `15 21` | `movs r1,#0x14` → `#0x15` | byte 1 of the **D6 reply** (command mode, 0x8030) |
| 0x916C | `14 21` | `15 21` | same | byte 1 of the reply to any **magic frame in upload mode** (0x9158) |
| 0xB780 (bytes 0xB782–3) | `4F F4 96 7A` | `4F F4 FA 6A` | `mov.w sl,#300` → `#2000`, then `strh sl,[r7]` (r7 = 0x200000FE) at 0xb784 and again at 0xb7f2 | `fcn.0000b760`, DMA flash-read setup: bounds the waits for SPI1 FIFO/idle (0xb792–0xb838) before and after sending `3B addr4 00` |
| 0xB9C8 (bytes 0xB9CA–B) | `4F F4 96 70` | `4F F4 FA 60` | `mov.w r0,#300` → `#2000`, `strh r0,[0x200000FE]` | `fcn.0000b9c4`, DMA transfer-complete wait (PDMA ch4 TC, 0xb9d8–0xb9ea) |
| 0xBA4A (bytes 0xBA4C–D) | `4F F4 96 70` | `4F F4 FA 60` | `mov.w r0,#300` → `#2000`, `strh r0,[0x200000FE]` | `fcn.0000ba44`, SPI status/WIP poll after **every 4 KB erase, 64 KB erase and page program** |

**The variable.** 0x200000FE is a signed 16-bit countdown. Writers: the three preloads
above (0xb770 also zeroes it). Readers: the loop tests at 0xb792, 0xb802, 0xb81e
(`ldrsh … ble`), 0xb9d8 and 0xba76 (`ldrsh … bgt`). Decrementer: **only** the BFTM0 ISR at
0x1830–0x183a, one step per tick, stopping at 0. No struct-relative alias exists.
**verified** [xref_countdown, timer_isr]. Tick = 96,000 PCLK cycles = **1.000 ms**, so
**300 ms → 2000 ms** for each wait (verified constants, inferred PCLK divider). These
waits do not set the erase speed: the poll returns as soon as WIP clears, so a sector
erases in the same time on both versions.

**Effect of each change.**
* **0xBA4A, status poll:**
  * *64 KB erase* (0xD8, used by Gigabyte's software when byte 17 = 2): typical 64 KB
    erase time is 150–500 ms (W25Q-class maximum about 2 s), above F1.4's 300 ms. On a
    timeout F1.4 forced success and left CS low, so the next block's WREN and erase were
    lost and every other block stayed unerased: the half-drawn images and stuck GIFs that
    EKYavsil documented. F1.5's 2 s budget covers the 64 KB erase time. The forced success
    is still there, but it now only matters above 2 s. **This looks like the purpose of
    F1.5.** **inferred** (erase timing), **verified** (code).
  * *4 KB erase* (host tool): F1.4 crashes (`main()` returns) if any single sector erase
    exceeds 300 ms; F1.5 only above 2 s. That is rare for a healthy chip (typical about
    45 ms, maximum about 400 ms).
  * *Page program* (about 0.7 ms): no change in practice.
* **0xB780 and 0xB9C8, DMA reads for the display:** on F1.4 a read that does not finish
  in 300 ms is skipped (callers check the result, for example 0x6bdc/0x6be4 and
  0x4052/0x405a). F1.5 waits up to 2 s. In normal operation DMA finishes in
  microseconds to milliseconds, so there is no visible change.

**Verdict.**
* **Would F1.5 let uploads longer than ~60 s succeed? No.** Confidence **high**.
  * The failing quantity is the gap between the end of the firmware's erase phase and
    the first data chunk, limited by the unchanged **30,000-tick idle timeout**
    (`.data` 0x20000308, checked at 0xcfea–0xd004).
  * After the timeout the unchanged dispatcher (0x7e9e: byte-0 dispatch, no magic)
    executes the payload as commands.
  * F1.5's three constants neither bound nor reset that timer, and do not change the
    erase speed.
  * The only F1.4 failure F1.5 could remove is a *single* 4 KB erase taking 0.3–2 s. That
    would have crashed and rebooted the panel. Failure 2's after-state (DEMO signature,
    not a reboot) and the timing arithmetic show that this is not what happened. Failure 1
    is consistent with the idle timeout. A crash cannot be fully excluded there, because
    its after-status equals the state saved by the AA chunks, but it would need an unusually
    slow sector.
* **New risks with F1.5.** Confidence **medium**.
  1. The DMA waits (0xb760, 0xb9c4) do not feed the watchdog. A wait can now last about
     2.0 s, roughly the watchdog period (2000 LSI/32 ticks, LSI ±10 % or more). A real
     SPI/DMA stall that F1.4 skipped after 0.3 s may now reset the MCU. Normal operation
     is unaffected.
  2. A failing or absent SPI flash makes every operation hang 2 s instead of 0.3 s. Page
     programs then stall the main loop for 2 s per chunk, so staging overwrites and I2C
     inactivity resets follow (lost chunks and NACKs).
  3. The status poll feeds the watchdog, so long erases cannot trip it.
  4. No new stuck state: the parser, the DEMO handling, the timeouts and the forced
     success in 0xb4d0/0xb6cc are unchanged. The same failed upload produces the same
     DEMO or garbage-command state on F1.5.
* **Host-visible differences.** D6 returns `D6 15 01 02` (protocol.parse_firmware →
  "1.5"), and so does every magic frame sent while the panel is in upload mode. Nothing
  else on the bus changes. **verified**

## 7. Practical conclusions for the host tool

These apply to F1.4 and F1.5 alike unless marked. Items 1–3 follow directly from verified
code. The two-pass recipe in item 4 is **inferred** and must be tested on hardware,
starting with a small GIF.

1. **Never let the panel sit in upload mode idle for 30 s.** The 30 s window starts when
   the erase phase ends and restarts with every accepted chunk. The current
   `header_pause = 0.3 + 0.1·N` overshoots the real 4 KB erase time (about 45 ms). Above
   about 540 sectors (about 2.2 MB) the panel times out before the data arrives.
2. **Never send a frame with `CB 55 AC 38` at bytes 1–4 while an upload is running**
   (status queries, probes, a retried F1 or F2 BEGIN). In upload mode it is not executed:
   it returns `D6 1x 01 02` and aborts the upload once erasing is done. Every later chunk
   is then executed as a command.
3. **Never send data before the erase phase is over.** The first early chunk is written
   at the erase cursor and the remaining erases are dropped.
4. **Recommended two-pass upload** (removes all guessing about erase time):
   1. `F2 BEGIN`
   2. `F1` (erase mode 1)
   3. about 0.1 s later, the 256-byte frame `11 CB 55 AC 38 AB CD EF` (quiet exit from
      upload mode; erasing continues; harmless no-op if the timeout already fired)
   4. poll `D7` (write + read 4) every ≥ 200 ms until **reply[1] == 0** (erase finished;
      queries are safe in command mode)
   5. `F2 BEGIN` again (re-pauses the display if a timeout had un-paused it)
   6. the **same F1 with byte 17 = 0** (no erase, upload mode, offset 0, same bank,
      because the bank toggles only at F2 END)
   7. stream the chunks without pauses
   8. `F2 END`

   Read `D8` first if you want to know which bank will be written.
5. **On F1.5 only**, byte 17 = 2 (64 KB) becomes usable. The firmware then sets the idle
   timeout to 3000·N₆₄ + 3 ms (at least 3 s per block, longer than a worst-case 64 KB
   erase). With a post-F1 wait of about 1.0–2.0 s per block, the window is safe on both
   sides. Do not use mode 2 on F1.4.
6. **Pacing details:**
   * Leave ≥ 60–100 ms after a NACK before retrying: a partial frame is discarded only by
     the 50 ms inactivity reset, and retrying sooner misaligns frames.
   * Avoid starting a write 40–60 ms after a read, which collides with the post-read
     I2C reset. Either chain queries quickly or space them by ≥ 100 ms.
   * Read exactly 4 bytes.
7. **After any failed upload, assume garbage commands may have run:**
   * Check DE/DF. If DF reads `3F 02` and the mode is stepping, the panel is in DEMO and
     only a reboot (bootloader round-trip) clears it.
   * AA, F1 and F2 END inside the payload may have **saved** garbage settings. That
     includes **E8 (I2C inactivity limit)**: a saved limit below about 10 ms would block
     all 256-byte frames after a reboot. Re-apply the full config (and consider sending
     `E8 32` + `AA`) once the panel answers.
   * Don't send F2 END after a failure that has already been detected: on a timed-out
     upload it still flips the GIF bank to the half-written one and saves that choice.
8. **Daemon hygiene:** every upload rewrites internal flash page 0xF800 about 3 times.
   Avoid automatic re-uploads in loops.

**Still uncertain:**
* the exact SPI-NOR part and its per-sector erase time (the upload arithmetic assumes
  about 45 ms);
* the HT32 part number, the LSI accuracy and therefore the exact WDT period;
* the exact trigger of each NACK (see the end of section 4);
* whether `main()` returning always ends in a HardFault reboot;
* the RLE decoder and frame-table checks in 0x1c78/0x3c70 (not traced in detail);
* whether Gigabyte's own software waits long enough in mode 2;
* the two-pass recipe has not been run on hardware.

## Appendix A: prior notes (`ref/ekyavsil`), checked against the code

| Claim | Status |
|---|---|
| F1 byte 17 selects 0x1000 / 0x10000 / 1 (mode 3), with erase count `(chunks<<8)/unit + 1` | **confirmed** 0x7ee0–0x7f24 |
| 0x20000308 = erase_count·3000 + 3 only in mode 2 | **confirmed** 0x7fda. They did not note that the default for other modes is the `.data` value **30000** |
| The 0x20000308 gate "finalises/commits" the upload | **refuted**: 0xd004 aborts the upload and **restores the old** frame count and delay |
| 0xba44 poll budget 300 (F1.4), decremented by a ms-class interrupt | **confirmed**: BFTM0 at 1.000 ms; F1.5 uses 2000 |
| 0xb4d0 (64 KB) and 0xb6cc (page) force success | **confirmed** 0xb534, 0xb74e (unchanged in F1.5) |
| 0xb910 (4 KB) | not covered by them. It **does propagate** failure, and the main loop then **returns from `main()`** |
| Parser at 0x7db8, targets 0x1300000 → 3 and 0x1320000 → 2 | **confirmed** (0 → 1 GIF, with bank redirect to 0x1000000) |

## Appendix B: files in `/home/user/aorus-lcd/re/f15/`

* `REPORT.md`: this report (saved by the main session after the harness blocked the
  agent's own write).
* `diff_f14_f15.txt`, `rzdiff_bytes.txt`: byte differences.
* `listing_f15_functions.txt`: full `pdr @@F` listing after `aaa; aac` (208 functions).
  Evidence `pdr_all` = `ev_c0803596…`.
* `evidence/`: every REA call (`*.json` envelope, `*.txt` stdout) and `INDEX.txt`
  (34 records).
* `scripts/r.sh`: REA wrapper. `scripts/analyze_nohn.rz`, `scripts/analyze.rz`: Rizin
  analysis prologue.
* `scripts/litfind.py`: literal-pool search. `scripts/rwdata.py`: `.data` decompressor
  (Keil LZ, same algorithm as 0x1718). `rwdata_init.bin`: the decoded `.data` image
  0x20000010–0x2000033B.
* `scripts/replay_upload.py`: offline rebuild of the logged upload and the command-mode
  replay (no device I/O). Outputs: `replay_failure1_chunks0-70.txt`,
  `replay_failure2_chunks34-3536.txt`.
