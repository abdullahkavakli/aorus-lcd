# AORUS LCD Edge View panel firmware F1.4: static analysis

> Written by the F1.4 analysis agent (Opus, 2026-11-22). The harness refused the agent's own
> write, so the main session saved it with the user's approval; the agent's text follows
> unchanged.
>
> **Cross-check by the main session against `../f15/REPORT.md`:**
>
> | Point where the two reports disagree | Checked in code | Result |
> |---|---|---|
> | Second F1 of the two-pass upload: byte 17 = 0 or 3? | 0x7fba–0x7fd4: job := 1 and arm := 2, then `cbz r0` (r0 = byte 17) sets arm := 1 and job := 0 (`ev_40856bdccdeb…`, `ev_d63b3fa69d03…`) | **Byte 17 = 0 means no erase at all.** This report's "anything else = 4 KB" holds only for the erase-unit calculation. Byte 17 = 3, as proposed below, also works; it re-erases the first, already empty, sector. |
> | Default I2C frame-watchdog limit: 50 ms or 1000 ms? | `.data` sets 0x20000114 = 50. Factory defaults at 0xbbf6 store 0x3E8 at config +0xE8. 0x39b0 loads config +0xE8 into 0x20000114. | **1000 ms once the config is loaded.** This report is right; the F1.5 report's 50 ms pacing advice does not apply in normal operation. |
> | First 0x77 (demo latch) in the failed 2.36 MB upload | Payload rebuilt with `aorus_lcd.content` (2,363,444 B, 9,233 data chunks) | Data chunks **95, 756, 1260, 1931, 2662, 2755, 8648, 8780**. This report is right; the F1.5 replay missed 95 and 756. |
> | GIF frame index is 8-bit (at most 256 frames) | 0x9880–0x9886: `ldrb`, `adds 1`, `uxtb`, `strb` on 0x20000021, compared with the u16 frame count | **Confirmed.** The delay is an `ldrb` too (at most 255 ms). |

## Summary

1. **[verified] There is no 60 s limit; uploads die from a 30 s idle rollback.**
   - In upload ("data") mode the 1 ms timer ISR counts at 0x200000A8.
   - Every erase step, page program and data chunk resets that counter.
   - When the main loop is idle and the counter reaches [0x20000308], the firmware silently abandons the upload. It leaves data mode, restores the previous GIF's frame count and delay, and saves config.
   - The threshold is 30000 ms from power-up. Only an F1 with byte 17 = 2 changes it, to erase_count×3000+3, and that value stays until reset.
   - Code: gate 0xCFE0–0xD03A, counter 0x1884–0x18DA, threshold write 0x7FDA, initial value 30000 decoded from `.data`.
   - The window opens when the erase finishes, so a 58.1 s or 116.2 s pause leaves more than 30 s idle.
2. **[inferred, high for case 2, medium for case 1] Cause of both failures.**
   - The host's 0.1 s-per-sector wait overshoots the real erase time (~25–50 ms per sector). Past roughly 420–600 sectors (≈1.7–2.4 MB), the leftover idle time after the erase exceeds 30 s.
   - Every successful upload in the log had idle gaps well under 30 s.
3. **[verified] After the rollback, data chunks run as commands.**
   - In command mode the dispatcher matches byte 0 only and never checks the CB 55 AC 38 magic (except opcodes 0x40 and FA).
   - I rebuilt the failing upload offline; it matches the log byte for byte. Its frame table puts 0xAA (SAVE, an internal-flash write) at chunks 3, 8, 13 … 33.
   - In case 2, chunk 95 starts with 0x77, which latches a factory demo mode (0x2000001D, cleared only by reset). That branch forces widgets 0x45–0x4A on and the interval to 2 s, which reads back as `DF 3F 02`. The timer ISR then steps the raw mode 1→2→3→7 every 4 s and waits at 7.
   - This matches the case-2 after-state and the reported stuck state exactly.
4. **[verified] Why the restart came back on defaults.** While demo-latched, every E5, E6 or F2-BEGIN writes factory defaults to the config flash (0xCD9C → 0xBB94 → 0xC908). That gives mode 1, all 8 widgets, 4 s after reboot.
5. **[verified steps, inferred chain, medium] The NACK.**
   - A config save stalls the CPU for at least ~9 ms. The I2C ISR then sees RX-buffer-full and discards a byte (0x7D66), so frame alignment is lost.
   - The firmware's 1 s I2C frame watchdog (0xCD1A, limit from config offset 0xE8, default 1000 ms) then resets I2C1. A write in flight at that moment fails mid-frame, which fits the 3–6 ms failures.
   - Case 1 fits: NACK 1.25 s after streaming began. The exact chunk in case 2 cannot be predicted statically.
6. **[verified] Other defects found.**
   - A flash-poll timeout (300 ms) leaves chip select asserted, so the next command's write-enable is swallowed and the next erase silently does not happen. This affects the 64 KB path.
   - A 4 KB erase timeout makes `main()` return, which almost certainly ends in a HardFault and reset.
   - Data sent before the erase ends abandons the rest of the erase (silent corruption).
   - Any query sent during upload kills the upload.
   - The GIF frame index is 8-bit (frames 0..255 only) and wraps to 1, and the frame delay is capped at 255 ms.
   - F1.5's 8-byte change only raises the poll budget 300 → 2000 ms, so the rollback, the byte-0 dispatch and the demo latch are all still there.
7. **[verified ids, inferred identity] MCU.** Holtek HT32F1xxxx Cortex-M3, most likely HT32F12345 at 96 MHz (inferred). It uses a 1 ms BFTM0 tick on IRQ41, I2C1 slave 0x61 on IRQ44, a WDT of about 2 s, two SPI-NOR chips (CS on PC9 and PD1, 4-byte addressing) and an EBI 8080 LCD bus.
8. **[inferred, untested on hardware] Host workaround on F1.4.**
   - F2 01, then F1 with full size and erase mode 1, then immediately `11 CB 55 AC 38 AB CD EF`. This leaves data mode while the erase keeps running.
   - Poll D7 until byte 1 is 0 (erase finished).
   - Send F1 again with byte 17 = 3 (a single 4 KB erase), wait about 0.3 s, stream with no pauses, then F2 02.
   - Also: never pause 30 s or more in data mode, send no queries during an upload, cap GIFs at 256 frames, and never use erase mode 2.

---

Target: `lcd_f14.bin` (58,328 bytes, sha256 `dfdbb0bf…6fb9c`), the application image running on the RTX 5090 STEALTH ICE (1458:41b5). It is linked at 0x1000, and every address below is a CPU address (file offset + 0x1000). The work was static only; no hardware was touched.

**Method.**
- The primary tool was Rizin 0.9.1 driven through REA (`rea execute-rizin-command`, arm/16/cortexm, base 0x1000).
- A full linear listing (`f14_linear.lst`, 29 REA slices) and 23 focused listings are recorded as REA evidence.
- A capstone sweep (`cs_linear.lst`, `scripts/litxref.py`) served only as an index and cross-check.
- Python helpers rebuilt the initial `.data` image and, offline, the exact byte stream the host sent in the failing uploads.

**Labels.** **[V]** is verified in code and cites addresses plus a short evidence id (`ev_` and the first 12 hex digits; Appendix A has the full ids). **[I]** is inferred.

## 0. Summary of the upload failure
1. **The upload ends because of a 30 s inactivity rollback, not a 60 s limit.**
   - After F1 the panel is in data mode (0x20000321 = 1).
   - The 1 kHz BFTM ISR counts milliseconds in 0x200000A8, but only while data mode is on.
   - The counter is cleared by every erase step (0xD048), at the end of the erase and after every page program (0xD0E2), and by every data chunk (0x914C).
   - When the worker is idle and `[0x200000A8] ≥ [0x20000308]`, the firmware leaves data mode, restores the previous frame count and delay, resumes the display and saves config.
   - The threshold is 30000 ms from power-up (initial `.data`). An F1 with byte 17 = 2 sets it to `erase_count*3000+3`, and it stays at that value until reset.
   - Evidence: [V] gate 0xCFE0–0xD03A (ev_5d7c8718ae6d); counter 0x1884–0x18DA (ev_b528f17ce163); threshold write 0x7FDA–0x7FE8 (ev_b79f2972d7c2); initial value 30000 at 0x20000308 (`init_ram.txt`, decompressed from 0xF2C0 by 0x1718; ev_b7eaec4443db, ev_2f159f740ca0).
   - Because erase steps clear the counter, the 30 s clock starts when the erase finishes.
2. **The host's post-F1 pause crosses that line.**
   - The pause is 0.3 s + 0.1 s per 4 KB erase. A real erase is about 25–50 ms per sector, so each sector adds idle time.
   - With 578 sectors and a 58.1 s pause, the idle gap is about 29–44 s. With a 116.2 s pause the rollback is certain.
   - [I] The flash chip's erase speed is not in the code.
   - Every successful upload in the log had idle gaps well under 30 s.
3. **After the rollback, chunks are executed as commands.**
   - [V] In command mode the opcode is selected by byte 0 only, with no magic check except 0x40 and FA (0x7EB4, 0x8006–0x8EF6; ev_2ddafa5687f5, ev_20ee043db259, ev_bfcb47c38e37, ev_ecf44c8b06a2).
   - The GIF frame table puts 0xAA (SAVE) at chunks 3, 8 … 33.
   - In case 2, chunk 95 = 0x77 is the demo latch [V 0x8296]. The main loop then runs only its demo branch (0xCD90–0xCDD0, ev_be6a69102f56).
   - That branch forces widget flags 0x20000045–4A on, 4B–4C off and the interval to 2000 ms, which reads back as `DF 3F 02`.
   - The ISR steps the raw mode 1→2→3→7 every 4 s and waits at 7 (0x18A0–0x1904).
   - This is exactly the case-2 after-state and the reported stuck state.
4. **The NACK** [I, medium].
   - Each AA chunk triggers a config save (0xBCD8 → 0xC908). That erases and programs internal flash and stalls the CPU for at least ~9 ms.
   - The I2C ISR then sees SR = 0xD0000 (RX buffer full) and reads and discards one byte [V 0x7D66, ev_97ee5337417d]. Framing is now shifted.
   - The frame watchdog (0xCD1A–0xCD50) resets I2C1 once a frame has stayed incomplete for [0x20000114] ms, which is 1000 by default.
   - A write in flight at that moment is NACKed mid-frame. Case 1 failed 1.25 s after streaming began.
5. **Why a restart was needed and why it came back on defaults.**
   - Only a reset clears 0x2000001D.
   - While latched, every E5, E6 or F2-BEGIN writes factory defaults to the config flash [V 0xCD9C–0xCDAE → 0xBB94, which ends in `b.w 0xC908`; ev_02ab10e2b275]. Hence mode 1, 8 widgets, 4 s after the restart.
6. **A workaround is possible on F1.4** (section 6). The firmware has no limit on total upload duration. The hard limits are 256 addressable frames, a frame delay of at most 255 ms and 16 MB per GIF slot [I].

## 1. MCU identification
- **Core** [V]: Cortex-M3 (Thumb-2 code; vector table with 16 + 69 entries; ev_2f159f740ca0).
- **Vendor** [V addresses, I identity]: Holtek HT32F1xxxx. Peripheral bases:

| Peripheral | Base |
|---|---|
| I2C0 / I2C1 | 0x40048000 / 0x40049000 |
| SPI1 | 0x40044000 |
| WDT | 0x40068000 |
| RTC/PWRCU | 0x4006A000 |
| BFTM0 | 0x40076000 |
| FMC | 0x40080000 |
| CKCU / RSTCU | 0x40088000 / 0x40088100 |
| PDMA | 0x40090000 |
| EBI | 0x40098000 |
| GPIOA–D | 0x400B0000–0x400B6000 |
| AFIO | 0x40022000 |

  BFTM0 is IRQ41 and I2C1 is IRQ44, as in Holtek's CMSIS header (keil.com ht32f175x_275x.h). The memory map matches the HT32F12365/66 datasheet.
- **Part** [I]: most likely HT32F12345 (M3, 96 MHz, 64 KB flash, 16 KB SRAM, EBI); the HT32F12365/66 is also possible. Supporting points:
  - the BFTM compare value 96000 gives a 1 ms tick at 96 MHz;
  - the initial SP is 0x20003B10;
  - the config page sits at 0xF800;
  - the RLE decoder requires FMC CIDR[31:16] = 0x0376 (0xCA2E), an anti-clone check.
- **Clock** [V registers, ev_714e4f2bbde8; I frequency]: 0xC260 configures HSE → PLL (PLLCFGR 0x04000000, ×8) with FMC wait-state field 4. This implies HCLK 96 MHz from a 12 MHz HSE.
- **Memory map**:
  - flash: bootloader 0x0–0xFFF; app 0x1000–0xF3D7; config page 0xF800–0xFBFF (erased at 0xF800 and 0xFA00, then 256 words programmed).
  - SRAM: `.data` 0x20000010–0x2000033B, `.bss` and stack up to 0x20003B10. 0x20000000 is a mailbox (0xFAB2 = stay in bootloader).
- **External flash** [V; ev_98eba061e3f5, ev_4b21ea20cc31]: two SPI-NOR chips on SPI1, chip selects PC9 and PD1. Both get 0xB7 (4-byte address mode) at boot, every address is 4 bytes, and addresses ≥ 0x04000000 are rejected.
  - 0x20000020 selects the chip: 2 = PD1 (GIF chip, F1 byte 9 = 2), anything else = PC9 (image/text slots, fonts, built-in animations at 0x01400000).
- **LCD**: 8080 bus through EBI at 0x60000000 (command) and 0x60000002 (data), orientation set with MADCTL 0x36 [V]. ST7789-class controller [I].

## 2. Boot and structure
**Vectors** [V]:

| Vector | Address | Behaviour |
|---|---|---|
| Reset | 0x1155 | SystemInit 0x1160 → clock/WDT init 0xC260 → `__main` 0x11FC |
| HardFault | 0x7C61 | SYSRESETREQ (ev_50377c1b56ac) |
| IRQ41 (BFTM0) | 0x181D | 1 ms tick |
| IRQ44 (I2C1) | 0x7C81 | I2C slave |
| All others | – | `b .` |

SysTick is unused, no NVIC priorities are set and there is no `cpsid`, so the two ISRs never nest.

**Start-up** [V]: `__main` runs the scatter-load (`.data` LZ copy at 0x1718, `.bss` zeroing at 0xC96C), then jumps to `main` 0xCB54 with LR = 0x1711, which points into a literal pool.

**Watchdog** [V]:
- Unlock key 0x35CA, prescaler field WPSC = 5, MR0 = 0x1A7D0 (reload 2000, reset enabled). That is about 2 s [I].
- Fed at 0xC370 from:
  - the main-loop top and the demo branch;
  - the animation frames;
  - every iteration of the SPI status poll (0xBA6C);
  - the ISR's "other status" path.
- Deliberate dead loops end in a WDT reset: the E3-after-power-off loop (0x832A) and an internal-flash error (0xC948).
- After a WDT reset, the custom GIF is latched off unless 0x20000055 is set (0xCC9C).

**BFTM ISR** at 0x181C [V]:
- sets the tick flag 0x200000D4 and decrements the poll countdown 0x200000FE (u16);
- runs counters 0x20000070, 0x200000A0 (carousel), 0x20000074 (GIF frame timer, saturates at 2000) and 0x20000094 (4 s demo stepper);
- updates the frame-watchdog counter 0x20000108;
- updates the upload counters 0x200000F8 (dead, never read) and 0x200000A8;
- runs the demo stepper when 0x2000001D is set: 1→2→3→7, 5→1, and 7→5 only when 0x2000001E ≥ 14;
- runs the power-off counters.

**Main loop** [V; ev_98eba061e3f5, ev_be6a69102f56, ev_5d7c8718ae6d]:
- Init:
  - VTOR = 0x1000;
  - LCD, SPI and both flash chips;
  - config loaded from 0xF800 into 0x2000260C; if invalid, defaults are written (0xBB94);
  - BFTM, I2C and queues.
- Each pass:
  1. Feed the WDT and set 0x20000105 = (rx index ≠ 0).
  2. Frame watchdog: if [0x20000108] ≥ [0x20000114], reset I2C1 (0x9260 + 0x91E8) and drop the partial frame.
  3. Re-initialise I2C1 if the ISR flagged a bus error.
  4. Check for the bootloader-entry command (0x1CF0).
  5. Poll the parser.
  6. S+0x3D → redraw; S+0x3F → save config to internal flash.
  7. Power-off animation if requested by FA.
  8. If the demo latch is set → demo branch, then back to the top.
  9. Once per tick: boot animation, the "loading" screen while an upload is active (S+0x32), or the mode renderer, then overlays.
  10. Upload worker (0xCFD4).

## 3. I2C slave path
**Init** at 0x91E8 [V, ev_84586d5ac11d]: AA = 1, slave address 0x61, IER = 0x30604, NVIC IRQ44 enabled.

**ISR** at 0x7C80 [V, ev_97ee5337417d]. It compares the whole SR word; bit names are inferred from Holtek's library.

| SR | Meaning | Action |
|---|---|---|
| 0x80004 | Addressed as receiver | 0x20000106 = 0 |
| 0x90000 | Byte received | Store in 0x2000250C[idx++] (no bounds check in the ISR); copy into the 9-byte ring 0x20000480; **call the parser 0x7DB8 for every byte** |
| 0xD0000 | RX buffer full | Read DR and **discard** the byte |
| 0x2A0004 / 0x2A0000 | Addressed as transmitter / TX empty | Send from TX queue 0x20000460; when empty, disable TXDE, so an over-long read stretches SCL |
| 0x202 | NACK + stop | Done flag 0x20000098 |
| 0x80400 / 0x400 | Bus error | I2C deinit and flag 0xFF; the main loop re-initialises |
| 0x80000 | Bus busy only | Flag 0xFF |
| Anything else | – | Feed the WDT |

**Framing** [V, ev_b79f2972d7c2]:
- Frames are fixed at 256 bytes and are handled inside the ISR as soon as the index exceeds 0xFF; the handler then sets 0x20000106 = 0xFF and the index to 0.
- 0x40 + magic is consumed after only 8 bytes, so sending it as a 256-byte frame desynchronises framing.
- **Frame watchdog**: counts from the start of a frame, or from any read, until a full write frame is processed. The limit comes from config offset 0xE8: 1000 ms by default, 50 ms before the config loads, and opcode E8 can set it to 0–255 ms.
- **Bootloader entry**: frame `01 81 FE 7E …` (0x1CF0, main loop, ev_1900d08cdde0). It replies `01 5A FE A5`, waits for the host to read it without feeding the WDT, writes 0xFAB2 to the mailbox and resets.
- **Replies**: D6/D7/D8/DE/DF queue 4 bytes; EB/EC/ED/F4 queue 8 bytes.

**Opcodes** (command mode, matched on byte 0 only, no magic unless noted):

| Opcode | Handler | Effect / reply | Used by host? |
|---|---|---|---|
| 01 | 0x8006 | Sets 0x2000004E | unused |
| 02 | 0x8012 | Raw mode := 5 | unused |
| 40 + magic | 0x7E06 | RGB565 colours from bytes 5–7 | unused |
| **77** | 0x8296 | **Demo latch** | unused |
| AA | 0x8022 | Save config | save |
| D6 | 0x802C | Reply `D6 14 01 02` | GET_FW |
| D7 | 0x807C | Reply `D7 <phase 0x20000307>` | unused |
| D8 | 0x80A8 | Reply `D8 <slot sel 0x20000029> <ready> <ready>` | unused |
| DE | 0x80E4 | Reply `DE <raw mode 0x2000001F> <LCD 0x20000037>` | GET_MODE |
| DF | 0x8118 | Reply `DF <bits from 0x20000045,46,47,4A,48,49,4B,4C> <interval s>` | GET_DISPLAY |
| E1 | 0x82C8 | Widget flags from bytes 5–12; interval = byte 13 × 1000 ms | set_display |
| E3 | 0x8316 | Sensor values (protocol.py layout); first E3 after boot re-applies config; deliberate hang if 0x20000110 ≥ 5000 after FA | sensor_feed |
| E5 | 0x8390 | Mode := byte 5 (low or high nibble); frame index = 1; S+0x32 = 0; S+0x33 = 1 | set_mode |
| E6 | 0x8404 | Mode plus text effects and colours | unused |
| E7 | 0x8986 | LCD on/off | open_lcd |
| **E8** | 0x899A | **Frame-watchdog limit := byte 5 ms** | unused |
| E9 | 0x89AA | Clears 0x20000321 | unused |
| EA | 0x89B4 | Template type 1–3: RGB from bytes 6–8, positions from 9–16, enable byte 17 | set_template |
| EB, EC, ED | 0x8B0C, 0x8C60, 0x8CD4 | Template / position read-back | EB 03 probe, ED |
| F1 | 0x7EB4 | Upload header | upload |
| F2 | 0x8D46 | Byte 5 = 1 BEGIN; byte 5 = 2 END | upload |
| F3 | 0x8DE0 | Carousel setup | set_loop |
| F4 | 0x8E1A | Carousel read-back | unused |
| F9 | 0x8EA0 | **GIF latch 0x20000057 = 1** | unused |
| FA + magic | 0x8EAA | Power-off mode | unused |
| FB | 0x8ED0 | Clears 0x200002F4/6/8 | unused |

**Data mode** (0x8EFA–0x91A6, ev_abd5dcafdaef) recognises only:
- `66 CB 55 AC 38 AB CD EF`: abort with rollback;
- `11 CB 55 AC 38 AB CD EF`: leave data mode only; a running erase continues;
- `F2 CB 55 AC 38 02`: END;
- any frame with bytes 1–4 = `CB 55 AC 38`: replies `D6 14 01 02` and sets 0x200000A8 = 0x200000F8 = 60000, which **forces the rollback** on the next idle pass;
- anything else is treated as a data chunk.

## 4. Upload path
**State**:
- 0x20000320 slot: 1 = GIF, 2 = text, 3 = image
- **0x20000321 data mode**
- 0x20000307 phase: 1 = erase, 2 = program
- 0x20000308 threshold
- 0x2000030C base address
- 0x20000310 offset
- 0x20000314 F1 byte 17
- 0x20000316 erases left
- 0x20000318 chunks left
- 0x2000240C staging page
- 0x200000A8 idle counter
- 0x20000029 GIF slot / display selector
- 0x20000076 / 0x2000007A frame count, live / saved
- 0x20000028 / 0x20000078 delay, live / saved

**Sequence** [V]:
1. **F2 01 (BEGIN)**: S+0x32 = 1 (shows the "loading" image), S+0x33 = 1, saves the current mode.
2. **F1** (0x7EB4–0x8002). Fields:
   - bytes 5–8: destination, big-endian;
   - byte 9: chip flag (2 = PD1);
   - bytes 10–13: chunk count, BE;
   - bytes 14–15: frame count, BE;
   - byte 16: delay;
   - byte 17: erase mode: 2 = 64 KB; 3 = unit 1 with erase count forced to 1; anything else = 4 KB;
   - byte 18: if 1, raw mode := 10.

   What F1 then does:
   - erase count = (chunks << 8) / unit + 1, stored as u16;
   - destination 0 becomes 0x01000000 when selector 0x20000029 == 1 (double buffering);
   - for flag 2, saves the old frame count and delay and sets the new ones;
   - erase mode 2 only: threshold = erase_count × 3000 + 3;
   - phase = 1, S+0x2E = 2, data mode = 1;
   - S+0x3F = 1, so **every F1 rewrites the MCU's config flash**.
3. **Erase steps** (0xD03C–0xD0E6): one per main-loop pass, clearing the idle counter each time. 0xB910 handles 4 KB, 0xB4D0 handles 64 KB. Slots 2 and 3 are capped at 0x1A900 bytes.
4. **Data chunk** (in the ISR, 0x913A): copy to staging, clear the idle counter, phase = 2. **This overwrites phase 1**, so data that arrives during the erase abandons the rest of it.
5. **Program** (0xD0E8–0xD158): 0xB6CC, offset += 256, chunks left −1; at 0, data mode is turned off.
6. **END** (0x8FD0 in data mode, 0x8D66 in command mode):
   - leaves data mode;
   - for a GIF, clears the latch and resets the frame index to 1;
   - toggles the slot selector (0x20000029 = 3 − x);
   - sets ready flags and saves config.
   - It does not verify the flash.

**Flash access** [V, ev_4b21ea20cc31]:
- Commands: WREN 06, erase 20 / D8, page program 02, RDSR 05, reads (one path through PDMA).
- The poll at 0xBA44 has a budget of 300 ms (countdown 0x200000FE).
- **On timeout it returns 0 with chip select still asserted**, so the next WREN is swallowed and the next erase or program is lost [V code; I chip behaviour].
- 4 KB erase returns the poll result. 64 KB erase and page program always return 1 (0xB534, 0xB74E).
- A 0 result makes the worker `pop {…, pc}` out of `main` (0xD15A).
- No retry and no read-back verify anywhere.

**Timeouts**:

| Item | Value | Where |
|---|---|---|
| SPI poll / DMA wait | 300 ms (F1.5: 2000) | 0xBA4A, 0xB9C8, 0xB782 |
| Upload idle rollback | 30000 ms, or 3000n+3 after any mode-2 F1 (sticky) | 0xCFEA, 0x7FDA |
| Frame watchdog | 1000 ms default | 0xCD1A |
| Watchdog | ~2 s | 0xC260 |

**Gate** [V, ev_5d7c8718ae6d]:
```
if data_mode==1 && idle>=threshold && S+0x2E in {1,2}:
   data_mode=0; frame count/delay restored; S+0x2E=2; S+0x32=0; refresh; SAVE; slot flag=2
```
ekyavsil's "commit" is really a **rollback**. Its rule: abandon the upload after T ms with no erase, program or chunk while in data mode. Nothing else limits upload time.

**After the rollback** [V dispatch; payload rebuilt offline by `scripts/rebuild_payload.py`, matching the log: 2,363,444 B, 9,236 writes, 58.1 s pause]:
- Chunks 0–69 contain 7× AA, one D7 and one FB.
- Chunks 0–3535 contain:
  - 8× AA;
  - 6× 77 (the first at chunk 95);
  - 34× 02 and 27× 01;
  - one each of E5, E3, E7 and E8 (E8 sets the limit to 128 ms);
  - 3× E9.

  Results are in `payloads/case*_as_commands.txt`.
- Every GIF frame table makes every 5th early chunk an AA, so every lost-data-mode GIF upload rewrites config flash several times.
- A chunk starting with F1 would start erasing at a random address, and on the PC9 chip that holds the built-in assets.

**NACK sources**: frame-watchdog reset, bus error, the 8101 reboot, WDT/HardFault resets, or a long stall. The proposed chain (steps verified, combination inferred):
1. An AA save stalls the CPU (HT32 datasheet: page erase ≥ 2 ms, word program ≥ 20 µs, so ≥ 9 ms).
2. 0x7D66 discards one byte; framing shifts.
3. The frame-watchdog counter never clears.
4. After about 1 s plus lost ticks, I2C1 is reset; a write in flight (~37% chance) fails mid-frame.

**Case 1**: F1 at +0.52 s; erase ends at about 15–29 s [I]; the rollback fires before the first chunk at +58.62 s; the AA chunks desynchronise framing; the frame watchdog causes the NACK at write #71 (+59.87 s). The after-state (mode 5, no widgets) is consistent because chunks 0–69 contain nothing that changes those settings.

**Case 2**: the rollback is certain; the first watchdog reset at about +117.8 s fell in a gap and re-aligned framing; chunk 95 = 77 latched demo mode, which gives exactly the after-state (raw 2, `DF 3F 02`); a later reset NACKed at #3537 [I].

**Stuck state** = demo latch [V]:
- The demo branch skips the display, upload worker and gate.
- E5, E6 and BEGIN write defaults to flash (raw mode 2), after which the stepper goes 2→3→7 and parks.
- 8101 is handled in the main loop, so the restart worked, and the defaults explain the post-restart state.
- The 20:20 upload while latched programmed nothing; its after-state of raw 3 is the stepper.
- Why the demo never leaves 7 was not traced [I].

**Other failure modes**:
- A 4 KB erase timeout makes `main` return. LR → literal pool 0x1710 → decompressor 0x1718 → stray pop, almost certainly HardFault → reset [I].
- In 64 KB mode, a block erase longer than 300 ms makes the **next** block's erase be dropped (ekyavsil's half-stale image).
- Any query during data mode kills the upload.
- While latched, uploads are silently dropped.

## 5. Display
**Mode table** 0xCEEC, indexed by raw mode = host mode + 1 [V, ev_e62771f77181]:

| Raw | Handler | Content |
|---|---|---|
| 1 | 0x9354 | built-in |
| 2 | 0x9658 | built-in |
| 3 | 0x96A8 | built-in |
| 4 | 0x97A4 | Image slot 0x0130000C–0x0131A90C on PC9, only if 0x20000053 is set |
| 5 | 0x97E8 | Text slot 0x0132000C–0x0133A90C |
| 6 | 0x982C | Custom GIF |
| 7 | 0x98A8 | Chibi |
| 8 | 0x9A14 | – |
| 10 | 0x93A4 | Carousel (protocol.py mode 7) |
| 11 | 0x9598 | After power-off |

**GIF playback** (0x982C, ev_686c84f20f66):
- Exits at once if the latch (0x20000057) is set.
- Slot base is 0 or 0x01000000 on PD1.
- Validates the frame-table entry (0x1C78: [w, h] at base + 10·idx + 6 must be 320×170); on failure it sets the latch.
- Decodes RLE through 0x3EB0 / 0xCA28.
- Delay comparison is in ms against a byte, so 1–255 ms.
- **The frame index is a u8** and wraps to 1:
  - frame 0 is never shown in the loop;
  - a 1-frame GIF latches off;
  - only frames 0–255 are reachable, so the 961-frame test file could never play past frame 255.

**Overlay**: E1 sets the flags and interval, E3 the values, EA the per-template colours and positions; drawn after the renderer (0xA204, 0xC484, 0xADDC, 0x1EB8).

**AA save** (0xBCD8 → 0xC908) [V, ev_94a69b606b3c]:
- writes about 116 fields into a 1 KB block at 0xF800: mode, interval, GIF delay and count, text styles, widget flags, templates, slot flags, LCD state, the frame-watchdog limit, slot selector and carousel;
- also triggered by every F1, every END and every rollback;
- the flash is rated for 10,000 cycles [I].

## 6. Practical conclusions for the host
**Hard rules for F1.4:**
- In data mode, never leave an idle gap of 30 s or more. That covers both the gap after the erase and gaps between chunks. The limit becomes 3000n+3 ms after any mode-2 F1 since power-up, for example after GCC has run.
- Do not send data before the erase has finished.
- Send only data during an upload; no queries.
- Frames: indices 0–255 only, at least 2 frames, delay ≤ 255 ms.
- At most 16 MB per slot [I].
- No erase mode 2.
- Never send 0x40 as a 256-byte frame; never send E8, 77 or F9.
- After a read, send the next write within about 0.9 s or wait more than about 1.2 s (or retry once).

**Why it fails now:** 0.3 + 0.1 s per sector exceeds the real erase time plus 30 s at roughly 420–600 sectors (1.7–2.4 MB). From then on, the remaining payload reconfigures the panel and can latch it.

**Workarounds** [I, untested]:
- **A**:
  1. F2 01.
  2. F1 with the full size and byte 17 = 1.
  3. Immediately send `11 CB 55 AC 38 AB CD EF`. The erase continues because phase 1 does not depend on data mode.
  4. Poll D7 (write, then read 4 bytes) until byte 1 is 0.
  5. F1 again with byte 17 = 3 (single 4 KB erase; same slot because the selector is unchanged).
  6. Wait 0.3–0.5 s, stream continuously, then F2 02.
- **B**: pause 0.5 + 0.06 s per sector, and keep the overshoot below 30 s (safe up to roughly 3.3 MB).
- **Error handling**: on a mid-stream NACK, resend the same chunk once. To abort, send `11 …` or F2 02.
- **Diagnostics**:
  - `DF 3F 02` plus a raw mode cycling 2→3→7 means demo latch; fix with the 8101 reboot and do not send E5 first.
  - D7 shows the upload phase.
  - D8 shows the slot that will be written next.

## 7. Prior work (ekyavsil) checked
| Claim | Verdict |
|---|---|
| F1 decode and RAM map | Confirmed (frame count is at bytes 14–15) |
| 3000n+3 threshold, mode 2 only | Confirmed; they missed the 30000 default and that it is sticky |
| "Commit gate" | **Corrected**: it is an inactivity rollback |
| 64 KB erase and page program force success; 4 KB propagates; poll budget 300 | Confirmed. New: chip select is left asserted on timeout, and a 4 KB failure makes `main` return |
| Countdown runs on a ms interrupt | Confirmed: BFTM 1 kHz |
| Parser catalogue | Confirmed, with the key correction: byte-0 matching only, executed per byte inside the ISR |
| F2 02 does not verify flash | Confirmed |
| GIF latch and wrap to 1 | Confirmed; new: the frame index is 8-bit |
| Target 0 → 0x01000000 | Confirmed, and it is a second flash chip |

F1.5 changes only the poll budgets (0xB782, 0xB9CA, 0xBA4C: 300 → 2000) and the version bytes. The rollback, byte-0 dispatch, demo latch and frame watchdog are all unchanged, so the long-pause failure is expected on F1.5 too.

## 8. Uncertain
- Exact MCU part and HSE frequency.
- Real erase times of the flash chips, which decide whether case 1's rollback came before chunk 0. If the erase had still been running, there would be no NACK at all.
- The exact trigger of each NACK; the HT32 meaning of SR 0xD0000 comes from library naming.
- What `main`-return does exactly.
- Why the demo stepper parks at 7.
- Flash chip sizes.

## Appendix A: evidence

All evidence is in `/home/user/aorus-lcd/re/f14/evidence/`. The 23 focused runs are indexed in `focused_index.txt`; the 29 slices of `f14_linear.lst` are indexed in `listing_index.txt`.

| Evidence id | Tag | Covers |
|---|---|---|
| ev_2f159f740ca0 | vectors_reset | Vector table, reset, scatter-load |
| ev_b7eaec4443db | scatter_table | Region table 0xF2A0 |
| ev_b528f17ce163 | bftm_init_isr | BFTM init and ISR |
| ev_714e4f2bbde8 | wdt_clock_init | WDT and clocks |
| ev_50377c1b56ac | hardfault | HardFault handler |
| ev_97ee5337417d | i2c_isr | I2C ISR |
| ev_84586d5ac11d | i2c_init_helpers | I2C init and helpers |
| ev_1900d08cdde0 | bootloader_cmd | Bootloader entry |
| ev_b79f2972d7c2 | parser_entry_f1 | Parser entry, F1 |
| ev_2ddafa5687f5 | parser_cmds_a | D6–DF, 0x77 |
| ev_20ee043db259 | parser_cmds_b | E1, E3, E5, E6 |
| ev_bfcb47c38e37 | parser_cmds_c | E7–ED |
| ev_ecf44c8b06a2 | parser_cmds_d | F2–FB |
| ev_abd5dcafdaef | parser_datamode | Data-mode frame handling |
| ev_98eba061e3f5 | main_init | Main init |
| ev_be6a69102f56 | main_loop_top | Loop top, frame watchdog, demo branch |
| ev_5d7c8718ae6d | upload_worker | Erase, program, rollback gate |
| ev_4b21ea20cc31 | flash_helpers | SPI flash helpers |
| ev_02ab10e2b275 | config_default | Factory defaults |
| ev_94a69b606b3c | config_save | Config save, internal flash write |
| ev_b42a4dca024e | config_apply | Config apply |
| ev_190e91a5e901 | poweroff_anim | Power-off animation |
| ev_5e9e957355c2 | demo_entry | Demo routine |
| ev_e62771f77181 | slice_0c800 | Mode table |
| ev_686c84f20f66 | slice_09800 | GIF renderer |

## Appendix B: RAM map (S = 0x20000010)
| Address | Meaning |
|---|---|
| 0x2000001D | Demo latch |
| 0x2000001E | Demo/boot step |
| **0x2000001F** | **Raw mode** |
| 0x20000020 | Flash chip selector |
| 0x20000021 | Frame index (u8) |
| 0x20000028 | GIF delay |
| 0x20000029 | Slot / display selector |
| 0x20000037 | LCD on/off |
| 0x20000045–4C | Widget flags |
| 0x20000042 | Upload active |
| 0x20000043 | Redraw / defaults request |
| 0x2000004D | Refresh |
| 0x2000004F | Save config |
| 0x20000057 | GIF latch |
| 0x20000064–6E | Sensor values |
| 0x20000072 | Overlay interval (ms) |
| 0x20000074 | GIF frame timer |
| 0x20000076 | Frame count |
| 0x200000A0 | Carousel ms |
| 0x200000A8 | Upload idle ms |
| 0x200000FE | SPI poll countdown |
| 0x20000104–114 | I2C bookkeeping and watchdog limit |
| 0x20000300–326 | Upload state |
| 0x2000033C | Reply buffer |
| 0x20000460 / 0x20000470 | TX / RX queues |
| 0x20000480 | Bootloader-command ring |
| 0x2000240C | Staging page |
| 0x2000250C | Frame buffer |
| 0x2000260C | Config image |

Everything is in `/home/user/aorus-lcd/re/f14/`:
- `REPORT.md` (this file)
- `f14_linear.lst`
- `cs_linear.lst`
- `init_ram.txt`
- `evidence/`
- `payloads/`
- `scripts/`: `rz.sh`, `base.rz`, `full_listing.sh`, `evidence_runs.sh`, `rl.sh`, `rng.sh`, `litxref.py`, `initram.py`, `rebuild_payload.py`, `cmd_interpret.py`

Sources:
- [Keil HT32F175x/275x CMSIS header (IRQ numbers, peripheral bases)](https://www.keil.com/dd/docs/arm/holtek/ht32f175x_275x/ht32f175x_275x.h)
- [HT32F12365/12366 datasheet (memory map, flash timing)](https://endrich.com/Datenbl%C3%A4tter/Aktive%20Komponenten/HT32F12365_12366_22366_Datasheetv130.pdf)
- [Keil HT32F12345 device page (M3, 96 MHz)](https://www.keil.arm.com/devices/holtek-ht32f12345/)
