# tools/: local installs

Everything this work needed beyond Python and Pillow was installed into this folder, not
system-wide, and `.gitignore` keeps it out of the repository. The scripts under `local/` and
`re/` add `tools/` to their import path themselves; pytest gets it through `PYTHONPATH`.

| What | Version used | How to install |
|---|---|---|
| pytest | 9.2.0 | `pip install --target tools pytest` |
| unicorn, keystone-engine | 2.1.4, 0.9.2 | `pip install --target tools keystone-engine unicorn` |
| capstone | 5.0.9 | `pip install --target tools capstone` |
| dnfile | 0.18.0 | `pip install --target tools dnfile` |
| imageio-ffmpeg | 0.8.1; it carries ffmpeg 9.0.2 as `imageio_ffmpeg/binaries/ffmpeg-linux-x86_64-v9.0.2` | `pip install --no-deps --target tools imageio-ffmpeg` |
| Node.js | 24.22.3 | `node-v24.22.3-linux-x64.tar.xz` from `https://nodejs.org/dist/v24.22.3/`, unpacked here |
| Rizin | 0.9.1, static | `rizin-v0.9.1-static-x86_64.tar.xz` from the releases of `github.com/rizinorg/rizin`, unpacked into `rizin-v0.9.1/` |
| rea | `rea-agents` 6.10.1 | `npm install --prefix tools/rea --omit=optional --no-fund --no-audit rea-agents@6.10.1`, with the Node.js above |

Python was 3.12.3 with the system's Pillow 10.2.0, on Ubuntu 24.04.

What needs what:

- The tests need pytest: `PYTHONPATH=tools python3 -m pytest -q tests`.
- Building and checking the firmware patch (`re/patch/`) needs keystone, unicorn and
  capstone. So do the reviewers' scripts in `re/review/`.
- Taking a firmware image out of Gigabyte's updater (`local/fw_inspect.py`) needs dnfile.
- Turning a video into raw frames (`media/README.md`) needs ffmpeg; a system ffmpeg will do.
- Node.js, Rizin and rea were only used for the reverse engineering in `re/f14/` and
  `re/f15/` (`. tools/rea-env.sh` puts them on `PATH`). You do not need them to build the
  patch, flash or upload.
