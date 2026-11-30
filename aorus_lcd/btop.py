"""Live btop on the side screen: btop runs in a pseudo-terminal, a terminal emulator follows
its output, and every repaint is drawn on the panel with the B0 command of the patched
firmware f15-btop (drawing.py).

btop runs with a throwaway config (XDG_CONFIG_HOME in a temporary directory), so the
user's own btop settings are neither read nor changed. It shows the CPU box only, with
`show_coretemp = False`: without it btop draws no core list at all at this size.

By default btop runs in a 66x23 terminal and the panel shows its inner 64x21 cells: the
CPU box without its outer frame and the labels on that frame ("¹cpu", "menu", "preset",
"- 1000ms +", the clock). At that size the box's contents fill the window with no empty
rows.
"""
import codecs
import contextlib
import fcntl
import math
import os
import pty
import select
import shutil
import signal
import socket
import struct
import tempfile
import termios
import time
from dataclasses import dataclass
from pathlib import Path

from .cells import COLUMNS, ROWS, Glyphs
from .drawing import HostDrawing
from .terminal import Screen

END_OF_REPAINT = "\x1b[?2026l"     # btop ends every repaint with this ("synchronised output" off)
BASE_SETTINGS = {"shown_boxes": '"cpu"', "show_coretemp": "False"}
DEFAULT_INTERVAL_MS = 1000         # a full repaint is about 31 frames, about 0.3 s (btop_preview.py --measure)
MIN_INTERVAL_MS = 100              # btop's own lower limit for update_ms
KEEPALIVE_INTERVALS = 5            # the panel falls back after this many missed updates, at least 10 s
EXIT_WAIT = 2.0                    # seconds btop gets to end after SIGTERM
SINGLE_INSTANCE_NAME = "aorus-lcd-btop"
MIN_KEEPALIVE_SECONDS = 10


@dataclass(frozen=True)
class Layout:
    """btop's terminal size, and the top-left cell of the 64x21 window the panel shows."""
    columns: int
    rows: int
    window_column: int = 0
    window_row: int = 0

    def __post_init__(self):
        if self.window_column + COLUMNS > self.columns or self.window_row + ROWS > self.rows:
            raise ValueError(f"a {COLUMNS}x{ROWS} window at ({self.window_column}, {self.window_row}) does not fit "
                             f"a {self.columns}x{self.rows} terminal")

    def window(self, screen):
        return screen.window(self.window_column, self.window_row, COLUMNS, ROWS)


CROPPED = Layout(66, 23, 1, 1)     # the CPU box without its outer frame (the default)
WHOLE = Layout(64, 21)             # the whole terminal, frame and labels included
LAYOUTS = {"cropped": CROPPED, "whole": WHOLE}


def parse_settings(settings):
    """btop.conf lines given as NAME=VALUE, as a dict."""
    parsed = {}
    for setting in settings:
        name, equals, value = setting.partition("=")
        if not equals or not name.strip():
            raise ValueError(f"a btop setting must look like NAME=VALUE, not {setting!r}")
        parsed[name.strip()] = value.strip()
    return parsed


def keepalive_seconds(interval_ms):
    """How long the panel waits for frames before it falls back to the earlier mode."""
    return min(255, max(MIN_KEEPALIVE_SECONDS, math.ceil(KEEPALIVE_INTERVALS * interval_ms / 1000)))


class Btop:
    """btop running in a pseudo-terminal of the layout's size.

      with Btop(layout, update_ms) as btop:
          for cells in btop.repaints():     # the layout's window after each complete repaint
              ...
    """

    def __init__(self, layout, update_ms, settings=None):
        self.layout = layout
        self.settings = {**BASE_SETTINGS, "update_ms": update_ms, **(settings or {})}
        self.screen = Screen(layout.columns, layout.rows)
        self.pid = self.terminal = self.config_home = None
        self.decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
        self.pending = ""            # output after the last complete repaint
        self.repaints_fed = 0        # complete repaints the screen has been fed

    def __enter__(self):
        if shutil.which("btop") is None:
            raise RuntimeError("btop is not installed")
        self.config_home = tempfile.TemporaryDirectory(prefix="aorus-lcd-btop-")
        os.mkdir(os.path.join(self.config_home.name, "btop"))
        with open(os.path.join(self.config_home.name, "btop", "btop.conf"), "w") as conf:
            conf.writelines(f"{name} = {value}\n" for name, value in self.settings.items())
        self.pid, self.terminal = pty.fork()
        if self.pid == 0:
            self._become_btop()
        return self

    def _become_btop(self):
        """In the child: size its terminal, point btop at the throwaway config, run it."""
        try:
            fcntl.ioctl(0, termios.TIOCSWINSZ, struct.pack("HHHH", self.layout.rows, self.layout.columns, 0, 0))
            os.environ.update(XDG_CONFIG_HOME=self.config_home.name, TERM="xterm-256color", COLORTERM="truecolor")
            os.execvp("btop", ["btop"])
        finally:
            os._exit(127)                          # execvp returns only by raising

    def __exit__(self, *exc):
        self._end_btop()
        os.close(self.terminal)
        self.config_home.cleanup()

    def _end_btop(self):
        """SIGTERM, and SIGKILL if btop has not gone within EXIT_WAIT seconds."""
        try:
            os.kill(self.pid, signal.SIGTERM)
            deadline = time.monotonic() + EXIT_WAIT
            while os.waitpid(self.pid, os.WNOHANG) == (0, 0):
                if time.monotonic() > deadline:
                    os.kill(self.pid, signal.SIGKILL)
                    os.waitpid(self.pid, 0)
                    return
                time.sleep(0.05)
        except (ChildProcessError, ProcessLookupError):     # it had exited already
            pass

    def _read(self, timeout):
        """Feed the screen what btop wrote within `timeout` seconds, up to its last complete
        repaint. False once btop has exited."""
        if not select.select([self.terminal], [], [], timeout)[0]:
            return True
        try:
            chunk = os.read(self.terminal, 65536)
        except OSError:                             # btop has exited: the terminal is closed
            return False
        if not chunk:
            return False
        self.pending += self.decoder.decode(chunk)
        end = self.pending.rfind(END_OF_REPAINT)
        if end >= 0:
            end += len(END_OF_REPAINT)
            self.screen.feed(self.pending[:end])
            self.pending = self.pending[end:]
            self.repaints_fed += 1
        return True

    def repaints(self, stop_requested=lambda: False):
        """The window after each complete repaint; when several are waiting, only the latest.
        Ends when btop exits or `stop_requested()` is true, which is asked at least once a
        second and never while the caller handles a repaint."""
        while not stop_requested():
            fed = self.repaints_fed
            if not self._read(timeout=1.0):
                return
            if self.repaints_fed == fed:
                continue
            while select.select([self.terminal], [], [], 0)[0]:     # more output already waiting
                if not self._read(timeout=0):
                    return
            yield self.layout.window(self.screen)

    def output_for(self, seconds):
        """Follow btop for `seconds`; the window as its last complete repaint left it."""
        deadline = time.monotonic() + seconds
        while time.monotonic() < deadline:
            if not self._read(timeout=min(0.2, max(0.0, deadline - time.monotonic()))):
                break
        return self.layout.window(self.screen)


def show_on_panel(panel, layout=CROPPED, interval_ms=DEFAULT_INTERVAL_MS, settings=None, log=None,
                  stop_requested=lambda: False, log_updates=False):
    """Run btop and draw it on `panel` until btop exits or `stop_requested()` is true (it
    is asked between updates, so that no update is cut short); then put back the mode
    that was on screen before. With `log_updates`, every update is logged with its
    frames and time."""
    log = log or (lambda line: None)
    drawing = HostDrawing(panel, Glyphs(), keepalive_seconds(interval_ms), log)
    with Btop(layout, interval_ms, settings) as btop:
        try:
            drawing.start()
            log(f"drawing btop every {interval_ms} ms; the panel falls back to mode {drawing.mode_before} "
                f"if the frames stop for {drawing.keepalive_seconds} s")
            for cells in btop.repaints(stop_requested):
                drawing.show(cells)
                if log_updates and drawing.last_update:
                    log(str(drawing.last_update))
        finally:
            drawing.stop()          # also after a start() that failed once it had changed the mode


@contextlib.contextmanager
def only_one_running(name=SINGLE_INSTANCE_NAME):
    """Held for the whole run: a second `aorus-lcd btop` stops at once instead of fighting
    the first over the panel. An abstract Unix socket, which the kernel frees when its
    holder ends in any way (the same kind of lock as panel.BusLock)."""
    holder = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        holder.bind("\0" + name)
    except OSError:
        holder.close()
        raise RuntimeError("aorus-lcd btop is already running") from None
    try:
        yield
    finally:
        holder.close()


@contextlib.contextmanager
def pid_file(path):
    """Write this process's id to `path` for the run (None: no file), and remove it after."""
    if path is None:
        yield
        return
    path = Path(path)
    path.write_text(f"{os.getpid()}\n")
    try:
        yield
    finally:
        path.unlink(missing_ok=True)
