# Getting Gigabyte's AORUS RTX 5090 STEALTH ICE LCD firmware

No Gigabyte firmware is in this repository, and `.gitignore` keeps it out. To change the
side screen's firmware you need Gigabyte's two LCD firmware updaters for the **AORUS
GeForce RTX 5090 STEALTH ICE 32G** (model `GV-N5090AORUSST-ICE-32GD`). Nothing on this page
touches the card: it only prepares files.

## 0. Download the two updaters

1. Open the card's support page in a normal web browser:
   `https://www.gigabyte.com/Graphics-Card/GV-N5090AORUSST-ICE-32GD/support`
   If that address has moved, search gigabyte.com for `GV-N5090AORUSST-ICE-32GD`.
2. Under **Downloads**, open the **Firmware** tab. In November 2026 it listed two LCD
   firmware updates: **F1.4** (11.36 MB) and **F1.5** (5.65 MB).
3. Download both. Each is a Windows program (`.exe`); you do not run it. The scripts below
   only read the firmware out of it.
4. Put both files in this `firmware/` folder.

Gigabyte's site blocked automated downloads in this work ("Access Denied"), so use a
browser, not `curl` or a script. The page's note to power the PC off and on before an
update is for Gigabyte's own Windows updater; the Linux path below did not need it.

Check that you have the same files this work used:

```
sha256sum firmware/*.exe
```

| File | Size | SHA-256 |
|---|---|---|
| `GV-N5090AORUSST_ICE-32GD_LCD_F1.4.exe` | 11,911,264 bytes | `5f0edaadfd1519c086bca9de1c4fdcd50ec5775f981019ab30383ae07faa0e3a` |
| `GV-N5090AORUSSTICE-32GD_LCD_F1.5.exe` | 5,922,344 bytes | `d76ad9024b4a73fd84219f4476ef68b42544beda571922407b382e17b5e5812e` |

If Gigabyte has replaced them with newer files, the hashes in step 3 still decide: every
script accepts a firmware image only by its SHA-256, and stops on any other.

## 1. Take the images out of the updaters

Nothing is run from the updaters; `fw_inspect.py` only reads their resources. It needs
`dnfile` (see `tools/README.md`).

```
cd local
python3 -I fw_inspect.py ../firmware/GV-N5090AORUSST_ICE-32GD_LCD_F1.4.exe ../firmware/extracted_f14
python3 -I fw_inspect.py ../firmware/GV-N5090AORUSSTICE-32GD_LCD_F1.5.exe ../firmware/extracted_f15
cd ..
```

That writes `extracted_f14/AP` (the F1.4 image; `AP1` there is the same file), `config.db`
and `GvLcdFwUpdate.dll`, and `extracted_f15/AP1` (the F1.5 image) and `config.db`.

## 2. Put the two official images where the patch builder reads them

```
cp firmware/extracted_f14/AP  re/f14/lcd_f14.bin
cp firmware/extracted_f15/AP1 re/f15/lcd_f15.bin
```

## 3. Build the patched images and the erase test image

```
cd re/patch
python3 -I build_patch.py          # out/lcd_f14_gif16.bin and out/lcd_f15_gif16.bin
python3 -I build_erase_test.py     # out/lcd_f14_erase_test.bin
python3 -I build_btop.py           # out/lcd_f15_btop.bin, for btop on the side screen
python3 -I emu_test.py             # about 5 minutes; must end with ALL CHECKS PASSED
python3 -I emu_test_btop.py        # about 1 minute; must end with ALL CHECKS PASSED
cd ../..
```

`build_btop.py` builds on `f15-gif16`, and `emu_test.py` checks all three images with the
long-GIF patch, so keep this order. Build `f15-btop` even if you do not want it: the
checks and the tests use it. You need to write it to the panel only for
[btop on the side screen](../docs/btop-on-the-side-screen.md).

The builders stop if an input or an output has another hash than the one they pin, so what
you get is byte for byte what was written to the panel in this work:

| Image | Name in `local/lcd_recover.py` | Reports | SHA-256 |
|---|---|---|---|
| `firmware/extracted_f14/AP` | `f14` | 1.4 | `dfdbb0bfce3885c0d6438b6d9e07d06afd62b156dedf6b72fea92762f6d6fb9c` |
| `firmware/extracted_f15/AP1` | `f15` | 1.5 | `9b2f1f86193f5e2b48628f420137d06e51de6ff22f0b7a74b11aea9833772dc2` |
| `re/patch/out/lcd_f14_gif16.bin` | `f14-gif16` | 1.4 | `105d8d13846daef9c98b26445441f46932f6e65406cdb541f42b720ae0e2290d` |
| `re/patch/out/lcd_f15_gif16.bin` | `f15-gif16` | 1.5 | `9434b0cb92c3d1377332f661c6b8765f37af809a73fedd329cb70d87d74874e3` |
| `re/patch/out/lcd_f14_erase_test.bin` | `f14-erase-test` | 1.6 | `5186c6687bc6cb3c2006b3e935f15fe1b50490208d1ed97de816725fd3eaeabd` |
| `re/patch/out/lcd_f15_btop.bin` | `f15-btop` | 1.5 with the drawing command | `90ddac4c9dae5d0a0f8ce09188d589d8fe6f12b36d73a169f2c6a530dd65678d` |

## 4. Check

```
PYTHONPATH=tools python3 -m pytest -q tests      # 168 passed, 1 skipped, once the images are here
```

Without the images the 24 tests that need them are skipped and say so. With the images
but without btop installed, one more is skipped: 167 passed, 2 skipped.
