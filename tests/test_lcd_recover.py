"""local/lcd_recover.py against a fake panel.

No test here can reach the real bus: the `tool` fixture replaces the GPU
lookup and the bus lock, and run() replaces the transport.
"""
import argparse
import importlib.util
import re
import time
from pathlib import Path

import pytest

from aorus_lcd import firmware
from aorus_lcd.transport import Gpu, TransportError

ROOT = Path(__file__).resolve().parent.parent
APP, BOOTLOADER = 0x61, 0x22
REBOOT_FRAME = bytes.fromhex("0181fe7e0400f1ca")
STATUS_REQUEST = bytes(4)
READY = bytes.fromhex("015afea5")
START = firmware.short_command(firmware.CMD_TO_APP)
WRITES_BEFORE_START = 7297          # bus writes of a 58,328-byte image, without the start command


class FakePanel:
    """The firmware at 0x61 until it has acknowledged the reboot frame, then the
    bootloader at 0x22 until it is told to start the firmware.

    state              "app", "bootloader" or "silent" (nothing answers)
    version            what the firmware reports once it runs
    fail_write, error  raise `error` on that bootloader write (1 = the first)
    never_ready_after  after that many writes the status stays "busy"
    starts             whether the start command brings the firmware back
    replies_to_start   whether the bootloader still answers the status request
                       that follows the start command
    ping_error         raise this on every ping, as a bus that times out would
    drawing            whether the firmware reports the drawing command (f15-btop)
    """

    def __init__(self, state="app", version="1.4", fail_write=None, error=None, never_ready_after=None,
                 starts=True, replies_to_start=True, ping_error=None, drawing=False):
        self.state, self.version, self.ping_error, self.drawing = state, version, ping_error, drawing
        self.fail_write, self.error, self.never_ready_after = fail_write, error, never_ready_after
        self.starts, self.replies_to_start = starts, replies_to_start
        self.app_writes = []            # frames written to the firmware
        self.received = []              # frames written to the bootloader, without status requests
        self.idle_reads = 0             # bootloader reads that no status request preceded
        self.reboot_requested = self.status_requested = False

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass

    def answers(self, address):
        return (self.state, address) in (("app", APP), ("bootloader", BOOTLOADER))

    def ping(self, address):
        if self.ping_error:
            raise self.ping_error
        return self.answers(address)

    def write(self, address, data):
        data = bytes(data)
        if not self.answers(address):
            raise TransportError(f"NACK writing to {address:#04x}")
        if self.state == "app":
            self.app_writes.append(data)
            self.reboot_requested = data == REBOOT_FRAME
        elif data == STATUS_REQUEST:
            self.status_requested = True
        else:
            self.received.append(data)
            if len(self.received) == self.fail_write:
                raise self.error
            if data == START and self.starts and not self.replies_to_start:
                self.state = "app"

    def read(self, address, length):
        if not self.answers(address):
            raise TransportError(f"NACK reading from {address:#04x}")
        if self.state == "app":
            if self.reboot_requested:
                self.reboot_requested, self.state = False, "bootloader"
                return READY
            return bytes(length)
        if not self.status_requested:
            self.idle_reads += 1
        self.status_requested = False
        if self.never_ready_after is not None and len(self.received) >= self.never_ready_after:
            return bytes(4)
        if self.received and self.received[-1] == START and self.starts:
            self.state = "app"
        return READY


class FakeLock:
    def __init__(self, *args, **kwargs):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        pass


@pytest.fixture
def tool(tmp_path, monkeypatch):
    spec = importlib.util.spec_from_file_location("lcd_recover", ROOT / "local/lcd_recover.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "LOG_PATH", tmp_path / "lcd_recover.log")
    monkeypatch.setattr(module, "APP_START_TIMEOUT", 0.3)
    monkeypatch.setattr(module, "find_gpu", lambda: Gpu("0000:01:00.0", 0, *module.CARD, "fake card"))
    monkeypatch.setattr(module, "BusLock", FakeLock)
    monkeypatch.setattr(module, "panel_status", lambda panel, lock: {"firmware": panel.version,
                                                                      "drawing": panel.drawing})
    monkeypatch.setattr(time, "sleep", lambda seconds: None)     # the tool's own pauses
    return module


@pytest.fixture
def firmware_images(tool):
    """Skip the test unless every image the tool can flash is in place.
    Gigabyte's firmware is not part of the repository; firmware/README.md says
    how to get it and how to build the patched images from it."""
    missing = sorted(name for name, image in tool.IMAGES.items() if not image.path.exists())
    if missing:
        pytest.skip(f"needs the firmware images of firmware/README.md (missing: {', '.join(missing)})")


needs_firmware_images = pytest.mark.usefixtures("firmware_images")


def run(tool, command, panel=None, **options):
    """Run one command against `panel` (None: the bus must stay closed).
    Returns (exit code, log text)."""
    def open_transport(kind, gpu, speed_khz):
        assert panel is not None, "this command must not open the bus"
        return panel

    tool.open_transport = open_transport
    try:
        getattr(tool, f"cmd_{command}")(argparse.Namespace(**options))
        code = 0
    except SystemExit as finished:
        code = finished.code
    return code, tool.LOG_PATH.read_text() if tool.LOG_PATH.exists() else ""


def plan_writes(tool, name):
    data, problem = tool.read_image(name)
    assert problem is None
    return [step[1] for step in firmware.plan_flash(data) if step[0] == "write"]


@needs_firmware_images
def test_flash_sends_exactly_the_updater_plan(tool):
    panel = FakePanel()
    code, log = run(tool, "flash", panel, image="f14-gif16", yes=True)
    assert code == 0
    assert f"bootloader status replies: 01 5a fe a5 x {WRITES_BEFORE_START}" in log
    assert "the panel reports version 1.4, as F1.4 + long-GIF patch should" in log
    assert panel.app_writes == [REBOOT_FRAME] == [tool.update.FRAME]
    assert panel.received == plan_writes(tool, "f14-gif16")
    assert len(panel.received) == WRITES_BEFORE_START + 1
    assert panel.idle_reads == 0 and panel.state == "app"
    assert f"all {WRITES_BEFORE_START} writes done" in log and "firmware is running" in log


@needs_firmware_images
def test_the_patched_images_differ_from_their_official_base_only_in_the_gif_handler(tool):
    for official, patched in (("f14", "f14-gif16"), ("f15", "f15-gif16")):
        before, _ = tool.read_image(official)
        after, problem = tool.read_image(patched)
        assert problem is None
        changed = [firmware.APP_BASE + i for i in range(len(before)) if before[i] != after[i]]
        assert len(before) == len(after) and 0x982C <= changed[0] and changed[-1] < 0x98A8


@needs_firmware_images
def test_a_panel_that_reports_another_version_than_the_image_is_an_error(tool):
    panel = FakePanel(version="1.4")           # as when the erase did nothing
    code, log = run(tool, "flash", panel, image="f15-gif16", yes=True)
    assert code == 1
    assert "the panel reports version 1.4, but F1.5 + long-GIF patch reports version 1.5: the write did not take" in log


@needs_firmware_images
def test_the_erase_test_image_changes_nothing_unless_the_erase_works(tool):
    official, _ = tool.read_image("f14")
    test_image, problem = tool.read_image("f14-erase-test")
    assert problem is None and tool.IMAGES["f14-erase-test"].version == "1.6"
    changed = [i for i in range(len(official)) if official[i] != test_image[i]]
    assert [firmware.APP_BASE + i for i in changed] == [0x803E, 0x804E, 0x805C, 0x8062]
    # Without an erase a write can only clear bits: old AND new must be the old byte everywhere.
    assert all(official[i] & test_image[i] == official[i] for i in changed)
    assert firmware.app_header(test_image) == firmware.app_header(official)
    version_byte = 0x803E - firmware.APP_BASE                    # of the D6 reply
    assert test_image[version_byte] == 0x16
    # A patched F1.5 written over it without an erase would not read 1.5 either.
    patched_f15, _ = tool.read_image("f15-gif16")
    assert test_image[version_byte] & patched_f15[version_byte] == 0x14


@needs_firmware_images
def test_an_unreadable_version_after_a_write_is_reported_as_such(tool):
    tool.panel_status = lambda panel, lock: "no status (NACK)"
    code, log = run(tool, "flash", FakePanel(), image="f14", yes=True)
    assert code == 1 and "its version could not be read" in log and "did not take" not in log


@needs_firmware_images
def test_flash_f15_btop_checks_the_drawing_command_too(tool):
    panel = FakePanel(version="1.5", drawing=True)
    code, log = run(tool, "flash", panel, image="f15-btop", yes=True)
    assert code == 0 and panel.received == plan_writes(tool, "f15-btop")
    assert "the panel reports version 1.5 with the drawing command, as F1.5 + long-GIF patch + drawing " \
           "command should" in log


@needs_firmware_images
@pytest.mark.parametrize("image, panel_has_it", [("f15-btop", False), ("f15-gif16", True)])
def test_a_panel_whose_drawing_command_does_not_match_the_image_is_an_error(tool, image, panel_has_it):
    """The same version either way: only the D6 mark shows whether the write took."""
    code, log = run(tool, "flash", FakePanel(version="1.5", drawing=panel_has_it), image=image, yes=True)
    assert code == 1 and "the write did not take" in log


@needs_firmware_images
def test_f15_btop_changes_only_what_the_bootloader_erases_and_needs_the_erase_to_show(tool):
    gif16, _ = tool.read_image("f15-gif16")
    btop, problem = tool.read_image("f15-btop")
    assert problem is None and len(btop) == len(gif16)
    changed = [firmware.APP_BASE + i for i in range(len(gif16)) if gif16[i] != btop[i]]
    assert firmware.APP_BASE <= changed[0] and changed[-1] <= firmware.ERASE_END
    mark = 0x8048 - firmware.APP_BASE                         # D6 reply byte 3: movs r1, #mark
    assert (gif16[mark], btop[mark]) == (0x02, 0xB0)
    assert gif16[mark] & btop[mark] != btop[mark]             # without an erase the mark cannot appear


def test_the_btop_hash_matches_the_one_its_builder_pins(tool):
    spec = importlib.util.spec_from_file_location("build_btop", ROOT / "re/patch/build_btop.py")
    build_btop = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_btop)
    image = tool.IMAGES["f15-btop"]
    assert (image.sha256, image.path, image.version, image.drawing) == (build_btop.OUTPUT_SHA256,
                                                                       build_btop.OUTPUT, "1.5", True)


def test_the_hashes_match_the_ones_the_patch_builder_pins(tool):
    spec = importlib.util.spec_from_file_location("build_patch", ROOT / "re/patch/build_patch.py")
    build_patch = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build_patch)
    for name, base in build_patch.BASES.items():
        assert tool.IMAGES[name].sha256 == base.official_sha256
        assert tool.IMAGES[f"{name}-gif16"].sha256 == base.patched_sha256
        assert tool.IMAGES[f"{name}-gif16"].path == base.patched
        assert tool.IMAGES[name].version == tool.IMAGES[f"{name}-gif16"].version == base.label[1:]


@needs_firmware_images
def test_flash_needs_yes(tool):
    code, log = run(tool, "flash", image="f14-gif16", yes=False)
    assert code == 1
    assert "stopped: this rewrites the panel firmware; re-run with --yes" in log


@needs_firmware_images
def test_a_modified_image_is_refused(tool, tmp_path):
    original = tool.IMAGES["f14-gif16"]
    data = bytearray(original.path.read_bytes())
    data[0x882C] ^= 1
    changed = tmp_path / "changed.bin"
    changed.write_bytes(data)
    tool.IMAGES["f14-gif16"] = original._replace(path=changed)
    code, log = run(tool, "flash", image="f14-gif16", yes=True)
    assert code == 1 and "is not the expected F1.4 + long-GIF patch image" in log


def test_another_card_is_refused(tool):
    tool.find_gpu = lambda: Gpu("0000:01:00.0", 0, 0x1458, 0x416E, "another card")
    code, log = run(tool, "flash", image="f14", yes=True)
    assert code == 1 and "not 1458:41b5" in log


@needs_firmware_images
def test_a_silent_panel_is_left_alone(tool):
    panel = FakePanel(state="silent")
    code, log = run(tool, "flash", panel, image="f14", yes=True)
    assert code == 1 and "nothing answers at 0x61, 0x22 or 0x23; nothing was sent" in log
    assert panel.app_writes == [] and panel.received == []


@needs_firmware_images
@pytest.mark.parametrize("failure, written", [
    (dict(fail_write=3000, error=TransportError("NACK")), 2999),
    (dict(fail_write=3000, error=KeyboardInterrupt()), 2999),
    (dict(never_ready_after=3000), 3000),
])
def test_a_stopped_write_is_logged_with_the_next_step(tool, failure, written):
    panel = FakePanel(**failure)
    code, log = run(tool, "flash", panel, image="f14-gif16", yes=True)
    assert code == 1
    assert f"WRITE STOPPED after {written} of {WRITES_BEFORE_START} bus writes" in log
    assert tool.AFTER_A_STOPPED_WRITE in log
    assert "stopped: the write did not finish; now the bootloader answers at 0x22" in log
    assert START not in panel.received and panel.idle_reads == 0 and panel.state == "bootloader"


@needs_firmware_images
def test_a_failing_log_or_terminal_does_not_stop_a_write(tool, tmp_path, monkeypatch):
    def closed_pipe(*args, **kwargs):
        raise BrokenPipeError

    monkeypatch.setattr(tool, "LOG_PATH", tmp_path / "no such directory" / "log")
    monkeypatch.setattr(tool, "print", closed_pipe, raising=False)
    panel = FakePanel()
    code, _ = run(tool, "flash", panel, image="f14-gif16", yes=True)
    assert code == 0 and panel.state == "app"
    assert panel.received == plan_writes(tool, "f14-gif16")


@needs_firmware_images
def test_flash_can_be_run_again_from_the_bootloader(tool):
    panel = FakePanel(state="bootloader")
    code, log = run(tool, "flash", panel, image="f14", yes=True)
    assert code == 0 and "already in the bootloader at 0x22" in log
    assert panel.app_writes == [] and panel.received == plan_writes(tool, "f14")


@needs_firmware_images
def test_a_firmware_that_starts_without_a_reply_counts_as_started(tool):
    panel = FakePanel(replies_to_start=False)
    code, log = run(tool, "flash", panel, image="f14", yes=True)
    assert code == 0 and "the start command did not complete" in log and "firmware is running" in log


@needs_firmware_images
def test_a_firmware_that_does_not_start_is_reported(tool):
    panel = FakePanel(starts=False)
    code, log = run(tool, "flash", panel, image="f14", yes=True)
    assert code == 1
    assert "the image was written but the firmware did NOT start; the bootloader answers at 0x22" in log
    assert "WRITE STOPPED" not in log


def test_restart_erases_nothing(tool):
    panel = FakePanel()
    code, log = run(tool, "restart", panel, yes=True)
    assert code == 0 and "firmware is running again" in log
    assert panel.received == [START] and panel.idle_reads == 0


@needs_firmware_images
def test_check_reports_an_unusable_image_and_goes_on(tool, tmp_path):
    tool.IMAGES["f15"] = tool.IMAGES["f15"]._replace(path=tmp_path / "absent.bin")
    panel = FakePanel()
    code, log = run(tool, "check", panel)
    assert code == 0
    assert "image f15: NOT USABLE" in log and "image f14-gif16: F1.4 + long-GIF patch" in log
    assert f"flash = {WRITES_BEFORE_START} bus writes" in log
    assert "check only: nothing was written" in log
    assert panel.app_writes == [] and panel.received == []


def test_a_bus_that_times_out_on_pings_counts_as_nothing_answering(tool):
    panel = FakePanel(ping_error=TransportError("ping 0x61: timeout"))
    code, log = run(tool, "check", panel)
    assert code == 0
    assert "the bus gave an error to a ping: ping 0x61: timeout" in log
    assert "nothing answers at 0x61, 0x22 or 0x23" in log


@needs_firmware_images
def test_a_bus_that_times_out_on_pings_gets_nothing_written_to_it(tool):
    panel = FakePanel(ping_error=TransportError("ping 0x61: timeout"))
    code, log = run(tool, "flash", panel, image="f14", yes=True)
    assert code == 1 and "nothing answers at 0x61, 0x22 or 0x23; nothing was sent" in log
    assert panel.app_writes == [] and panel.received == []


def test_an_unexpected_error_is_logged(tool, monkeypatch):
    def no_gpu():
        raise RuntimeError("no NVIDIA GPU found")

    monkeypatch.setattr(tool, "find_gpu", no_gpu)
    monkeypatch.setattr("sys.argv", ["lcd_recover.py", "check"])
    with pytest.raises(RuntimeError):
        tool.main()
    assert "stopped by an unexpected error: RuntimeError('no NVIDIA GPU found')" in tool.LOG_PATH.read_text()


def test_every_log_line_carries_the_date(tool):
    _, log = run(tool, "flash", image="f14", yes=False)
    assert log and all(re.match(r"\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} ", line) for line in log.splitlines())
