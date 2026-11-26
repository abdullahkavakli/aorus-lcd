"""local/upload_twopass.py against the fake firmware-1.4 panel of test_panel_daemon.

The tests call upload_and_report() with a fake transport; the script's own
main(), which opens the real bus, is never run here.
"""
import importlib.util
import time
from pathlib import Path

import pytest

from aorus_lcd import protocol as P
from aorus_lcd.panel import BusLock, Panel
from test_panel_daemon import FakeLcd14

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def script(monkeypatch):
    spec = importlib.util.spec_from_file_location("upload_twopass", ROOT / "local/upload_twopass.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(time, "sleep", lambda seconds: None)
    return module


def run(script, lcd, upload):
    """Returns (exit code, the lines the script logged)."""
    lines = []
    panel = Panel(lcd, lock=BusLock("aorus-lcd-test"), sleep=lambda seconds: None)
    return script.upload_and_report(panel, upload, lines.append), lines


def four_chunk_gif():
    return P.Upload("gif", P.FB_GIF, P.MODE_GIF, bytes(1000), flag=2, nframes=3, delay_ms=100)


def test_a_good_upload_is_logged_step_by_step_and_confirmed(script):
    lcd = FakeLcd14()
    code, lines = run(script, lcd, four_chunk_gif())
    assert code == 0 and lines[-1] == "RESULT: ok"
    assert lcd.data == P.chunks(four_chunk_gif().payload) and lcd.bank == 2
    for step in ("GIF bank query before the upload: d8 01 01 02", "quiet exit sent", "F1 without erase sent",
                 "GIF bank query after the last chunk: d8 01 01 01", "F2 END sent",
                 "GIF bank query after F2 END: d8 02 02 01"):
        assert step in lines


def test_the_reason_of_a_failed_upload_is_the_verdict(script):
    lcd = FakeLcd14(restarts_in_erase=True)
    code, lines = run(script, lcd, four_chunk_gif())
    assert code == 1 and lines[-1].startswith("RESULT: failed, the panel restarted during the erase")
    assert lcd.data == []


def test_a_busy_flash_job_is_refused(script):
    lcd = FakeLcd14(erase_polls=5)
    lcd.erase_started = True                       # an erase from an earlier upload is still running
    code, lines = run(script, lcd, four_chunk_gif())
    assert code == 2 and lines[-1] == "RESULT: refused, the panel's flash job is not idle"
    assert 0xF2 not in lcd.opcodes()


def test_another_firmware_is_refused(script):
    class Firmware13(FakeLcd14):
        def read(self, address, length):
            reply = super().read(address, length)
            return bytes([reply[0], 0x13, 1, 2]) if reply[0] == P.OP_GET_FW else reply

    lcd = Firmware13()
    code, lines = run(script, lcd, four_chunk_gif())
    assert code == 2 and lines[-1] == "RESULT: refused, firmware 1.3 was not analysed"
    assert 0xF2 not in lcd.opcodes()


def test_settings_that_changed_during_the_upload_are_not_confirmed(script):
    class DataRanAsCommands(FakeLcd14):
        """After the upload the overlay reads as in the firmware's demo mode."""

        def read(self, address, length):
            if self.writes[-1][0] == P.OP_GET_DISPLAY and self.data:
                return bytes([P.OP_GET_DISPLAY, 0x3F, 2, 1])
            return super().read(address, length)

    code, lines = run(script, DataRanAsCommands(), four_chunk_gif())
    assert code == 1
    assert lines[-1] == ("RESULT: NOT CONFIRMED, its interval, widgets changed during the upload, "
                         "as when data runs as commands")
