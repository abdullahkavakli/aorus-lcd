"""The btop side of `aorus-lcd btop`: the terminal emulator, the glyphs, the layouts and the
pseudo-terminal that runs btop (here a stand-in script, so nothing depends on the real
btop or on this machine's load)."""
import os
import stat

import pytest

from aorus_lcd import btop as B
from aorus_lcd import cli
from aorus_lcd import protocol as P
from aorus_lcd.cells import CELL_HEIGHT, CELL_WIDTH, COLUMNS, ROWS, Glyphs, cell_origin, picture
from aorus_lcd.panel import BusLock, Panel
from aorus_lcd.terminal import DEFAULT_BG, DEFAULT_FG, Screen, xterm_colour
from drawing_fakes import HOST_DRAWING_RAW, FakeDrawingLcd


# ---- the terminal -------------------------------------------------------------------------

def test_the_screen_follows_cursor_moves_colours_and_erases():
    screen = Screen(10, 4)
    screen.feed("\x1b[2;3Hab\x1b[38;2;10;20;30mc\x1b[48;5;196md\x1b[0m\r\ne\x1b[1;1H\x1b[2Kz")
    assert screen.cells[1][2:4] == [("a", DEFAULT_FG, DEFAULT_BG), ("b", DEFAULT_FG, DEFAULT_BG)]
    assert screen.cells[1][4] == ("c", (10, 20, 30), DEFAULT_BG)
    assert screen.cells[1][5] == ("d", (10, 20, 30), xterm_colour(196))
    assert screen.cells[2][0][0] == "e"
    assert [cell[0] for cell in screen.cells[0]] == ["z"] + [" "] * 9


def test_dim_text_and_bright_colours():
    screen = Screen(4, 1)
    screen.feed("\x1b[2;91mx\x1b[22mY")
    assert screen.cells[0][0] == ("x", (153, 0, 0), DEFAULT_BG)
    assert screen.cells[0][1] == ("Y", (255, 0, 0), DEFAULT_BG)


def test_colour_numbers_out_of_range_are_clamped():
    screen = Screen(2, 1)
    screen.feed("\x1b[38;5;300mx\x1b[38;2;999;0;300my")
    assert screen.cells[0][0][1] == xterm_colour(255)
    assert screen.cells[0][1][1] == (255, 0, 255)


def test_a_window_is_a_copy_of_part_of_the_screen():
    screen = Screen(6, 3)
    screen.feed("\x1b[2;2Hxy")
    window = screen.window(1, 1, 3, 2)
    assert [[cell[0] for cell in row] for row in window] == [["x", "y", " "], [" ", " ", " "]]
    window[0][0] = ("!", DEFAULT_FG, DEFAULT_BG)
    assert screen.cells[1][1][0] == "x"


# ---- glyphs and the grid ----------------------------------------------------------------------

@pytest.fixture(scope="module")
def glyphs():
    return Glyphs()


def lit(bits):
    return {(n % CELL_WIDTH, n // CELL_WIDTH) for n, bit in enumerate(bits) if bit}


def test_glyphs_that_must_join_from_cell_to_cell(glyphs):
    assert not any(glyphs.bits(" ")) and all(glyphs.bits("█"))
    assert lit(glyphs.bits("─")) == {(x, 3) for x in range(CELL_WIDTH)}          # meets its neighbours
    assert lit(glyphs.bits("│")) == {(2, y) for y in range(CELL_HEIGHT)}
    assert lit(glyphs.bits("⠁")) == {(0, 0), (1, 0), (0, 1), (1, 1)}          # braille dot 1: 2x2 pixels
    assert lit(glyphs.bits("⣿")) == {(x, y) for x in (0, 1, 3, 4) for y in range(CELL_HEIGHT)}
    assert lit(glyphs.bits("▁")) == {(x, 7) for x in range(CELL_WIDTH)}


def test_letters_come_from_the_font_and_unknown_characters_show_as_a_question_mark(glyphs):
    assert any(glyphs.bits("A")) and glyphs.bits("⁵") == glyphs.bits("5")
    assert glyphs.bits("☃") == glyphs.bits("?") and "☃" in glyphs.unknown


def test_the_grid_has_one_spare_pixel_row_above_and_below():
    assert (COLUMNS, ROWS) == (64, 21)
    assert cell_origin(0, 0) == (0, 1) and cell_origin(63, 20) == (315, 161)


# ---- layouts and settings ------------------------------------------------------------------------

def test_the_cropped_layout_shows_the_inside_of_a_66x23_terminal():
    assert (B.CROPPED.columns, B.CROPPED.rows, B.CROPPED.window_column, B.CROPPED.window_row) == (66, 23, 1, 1)
    screen = Screen(66, 23)
    screen.feed("\x1b[1;1H╭" + "─" * 64 + "╮\x1b[2;2Hinside")
    window = B.CROPPED.window(screen)
    assert len(window) == ROWS and len(window[0]) == COLUMNS
    assert "".join(cell[0] for cell in window[0][:6]) == "inside"


def test_a_window_must_fit_its_terminal():
    with pytest.raises(ValueError, match="does not fit"):
        B.Layout(65, 21, 2, 0)


def test_the_keep_alive_is_five_updates_but_at_least_ten_seconds():
    assert B.keepalive_seconds(1000) == 10
    assert B.keepalive_seconds(3000) == 15
    assert B.keepalive_seconds(500) == 10
    assert B.keepalive_seconds(100_000) == 255


def test_settings_are_name_equals_value():
    assert B.parse_settings(['color_theme="TTY"', " update_ms = 500 "]) == {"color_theme": '"TTY"', "update_ms": "500"}
    with pytest.raises(ValueError, match="NAME=VALUE"):
        B.parse_settings(["show_coretemp"])


def test_btop_that_ignores_sigterm_is_killed(tmp_path, monkeypatch):
    script = tmp_path / "btop"
    script.write_text("#!/bin/sh\ntrap '' TERM\nprintf 'x\\033[?2026l'\nwhile true; do sleep 1; done\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(B, "EXIT_WAIT", 0.3)
    with B.Btop(B.WHOLE, 1000) as btop:
        next(btop.repaints())
        pid = btop.pid
    with pytest.raises(ChildProcessError):
        os.waitpid(pid, os.WNOHANG)                            # reaped: it is gone


def test_only_one_btop_runs_at_a_time():
    name = "aorus-lcd-btop-test"
    with B.only_one_running(name):
        with pytest.raises(RuntimeError, match="already running"):
            with B.only_one_running(name):
                pass
    with B.only_one_running(name):                              # free again after the first ended
        pass


def test_the_pid_file_exists_only_while_running(tmp_path):
    path = tmp_path / "btop.pid"
    with B.pid_file(path):
        assert path.read_text() == f"{os.getpid()}\n"
    assert not path.exists()


def test_btop_command_rejects_an_interval_below_btops_minimum(monkeypatch):
    opened = []
    monkeypatch.setattr(cli, "_panel", lambda args: opened.append(args))
    with pytest.raises(SystemExit, match="at least 100 ms"):
        cli.main(["btop", "--interval", "50"])
    assert opened == []


# ---- the pseudo-terminal ---------------------------------------------------------------------------

STAND_IN = """#!/bin/sh
# Stands in for btop: two repaints, then a pause; it shows its terminal size and config.
conf="$XDG_CONFIG_HOME/btop/btop.conf"
printf '\\033[2J\\033[1;1Hfirst\\033[?2026l'
sleep 0.2
printf '\\033[2;2Hsize %s' "$(stty size)"
row=3
while read -r line; do printf '\\033[%d;2H%s' "$row" "$line"; row=$((row + 1)); done < "$conf"
printf '\\033[?2026l'
sleep 30
"""


@pytest.fixture
def stand_in_btop(tmp_path, monkeypatch):
    script = tmp_path / "btop"
    script.write_text(STAND_IN)
    script.chmod(script.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    return script


def window_text(cells):
    return ["".join(cell[0] for cell in row).rstrip() for row in cells]


def test_btop_runs_in_a_terminal_of_the_layout_size_with_a_throwaway_config(stand_in_btop):
    with B.Btop(B.CROPPED, 700, {"color_theme": '"TTY"'}) as btop:
        for cells in btop.repaints():
            text = window_text(cells)
            if text[0].startswith("size"):
                break
        config_home = btop.config_home.name
    assert text[:6] == ["size 23 66", 'shown_boxes = "cpu"', "show_coretemp = False", "update_ms = 700",
                        'color_theme = "TTY"', ""]
    assert not os.path.exists(config_home)


def test_repaints_end_when_btop_exits(tmp_path, monkeypatch):
    script = tmp_path / "btop"
    script.write_text("#!/bin/sh\nprintf 'x\\033[?2026l'\n")
    script.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    with B.Btop(B.WHOLE, 1000) as btop:
        assert len(list(btop.repaints())) <= 1


def test_a_missing_btop_is_reported(tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", str(tmp_path))
    with pytest.raises(RuntimeError, match="btop is not installed"):
        with B.Btop(B.WHOLE, 1000):
            pass


def test_show_on_panel_draws_the_repaints_and_puts_the_earlier_mode_back(stand_in_btop, glyphs):
    lcd = FakeDrawingLcd(raw_mode=P.raw_mode(P.MODE_TEXT))
    panel = Panel(lcd, lock=BusLock("aorus-lcd-test"), sleep=lambda s: None)
    screen = Screen(66, 23)
    screen.feed("\x1b[2;2Hsize 23 66")                        # what the stand-in shows at its second repaint
    expected = picture(B.CROPPED.window(screen), glyphs)
    first_text_line = [[P.rgb565(expected.getpixel((x, y))) for x in range(P.W)] for y in range(1, 9)]
    assert any(any(row) for row in first_text_line)
    modes_while_running = []

    def second_repaint_drawn():
        modes_while_running.append(lcd.raw_mode)
        return lcd.screen[1:9] == first_text_line

    lines = []
    B.show_on_panel(panel, B.CROPPED, 1000, log=lines.append, stop_requested=second_repaint_drawn,
                    log_updates=True)
    assert set(modes_while_running[1:]) == {HOST_DRAWING_RAW}
    assert lcd.raw_mode == P.raw_mode(P.MODE_TEXT)
    assert any(line.startswith("full repaint: ") for line in lines)
