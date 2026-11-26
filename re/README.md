# re/: the reverse engineering, the patch and the reviews

| Folder | What is in it |
|---|---|
| `f14/`, `f15/` | Static analysis of the panel's LCD firmware F1.4 and F1.5: `REPORT.md` in each, and the scripts that produced the evidence. |
| `patch/` | The patch that lets a GIF have more than 256 frames: `gif16.s`, the builders, an emulator test and a `README.md` that says what it changes, what is proven and how the flashing went. |
| `review/` | The reports of the independent reviews of the patch, the flashing script and the upload code, with the reviewers' check scripts. `opus4/` holds those of the last review. |

## What is left out, and what that means for the files here

These files are records of the work, kept as they were written. Three things in them point
outside this repository:

- **Gigabyte's firmware.** The images (`f14/lcd_f14.bin`, `f15/lcd_f15.bin`), full
  disassembly listings and the per-function evidence dumps are not here, because they are
  Gigabyte's code. `firmware/README.md` says how to get the two images; with them in place
  the patch builders, the emulator test and most review scripts run. The reports cite
  listings and an `evidence/` folder that you would have to produce again with the scripts
  in `f14/scripts/` and `f15/scripts/`.
- **A working note called `handoff.md`.** The reviews cite its sections and line numbers. It
  was the running to-do list of the work and is not included; what it said that still
  matters is in `docs/long-gifs-on-stealth-ice.md`.
- **Absolute paths.** Many record scripts name the checkout as `/home/user/aorus-lcd`, and a
  few name scratch folders under `/tmp`. Clone to that path, or make it a symlink, if you
  want to run them unchanged. The tool itself, the tests and the scripts under `local/` and
  `re/patch/` find their files relative to themselves.

Other people's notes that the reports refer to as `ref/ekyavsil` are
[EKYavsil/aorus-lcd-panel-reverse-engineering](https://github.com/EKYavsil/aorus-lcd-panel-reverse-engineering).
