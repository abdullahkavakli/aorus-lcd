"""Panel sequencing, config parsing and the daemon's decisions, on a fake bus."""
import pytest

from aorus_lcd import config as C
from aorus_lcd import controller as CTL
from aorus_lcd import protocol as P
from aorus_lcd.panel import BusLock, Panel
from aorus_lcd.transport import Transport, TransportError


class FakeLcd(Transport):
    """Answers queries like the firmware: 4-byte replies, mode tracking."""

    def __init__(self):
        self.writes, self.mode = [], P.MODE_TEXT
        self.fail_from_write = None            # set to a write number to make the bus fail there

    def write(self, address, data):
        self.check(address, len(data))
        assert len(data) == 256, "the firmware only parses full 256-byte frames"
        if self.fail_from_write is not None and len(self.writes) >= self.fail_from_write:
            raise TransportError("NACK")
        self.writes.append(bytes(data))
        if data[0] == P.OP_SET_MODE:
            self.mode = data[5] - 1

    def read(self, address, length):
        assert length == 4
        op = self.writes[-1][0]
        return bytes([op, self.mode + 1, 1, 1]) if op == P.OP_GET_MODE else bytes([op, 0, 0, 1])

    def ping(self, address):
        return True

    def opcodes(self):
        return [w[0] for w in self.writes]


def _panel(lcd):
    return Panel(lcd, lock=BusLock("aorus-lcd-test"), sleep=lambda s: None)


def test_rgb_controller_is_write_only():
    Transport.check(0x75, 64)                      # writes are how it is driven
    with pytest.raises(ValueError, match="write-only"):
        Transport.check(0x75, 4, write=False)      # a read wedges the bus
    with pytest.raises(ValueError):
        Transport.check(0x50, 1)                   # nothing else on the port


def test_still_upload_then_mode():
    lcd = FakeLcd()
    _panel(lcd).upload(P.still_upload(bytes(P.FRAME_BYTES)))
    ops = lcd.opcodes()
    assert ops[:2] == [0xF2, 0xF1] and ops[ops.index(0xF2, 1)] == 0xF2
    assert lcd.mode == P.MODE_IMAGE


def test_reselecting_the_same_mode_nudges_through_another():
    lcd = FakeLcd()
    lcd.mode = P.MODE_IMAGE
    _panel(lcd).show(P.MODE_IMAGE)
    modes = [w[5] - 1 for w in lcd.writes if w[0] == P.OP_SET_MODE]
    assert modes == [P.MODE_CHIBI, P.MODE_IMAGE]


def test_gif_sets_mode_before_streaming():
    lcd = FakeLcd()
    _panel(lcd).upload(P.gif_upload([bytes(P.FRAME_BYTES)] * 2, 100))
    ops = [op for op in lcd.opcodes() if op != P.OP_GET_FW]      # the firmware check comes first
    assert ops[0] == P.OP_SET_MODE and ops[1] == 0xF2
    assert P.OP_UPLOAD_EXIT not in ops                           # unknown firmware: single pass


class FakeLcd14(FakeLcd):
    """Firmware 1.4/1.5 as analysed in re/: upload mode with D6 as the answer
    to every command frame, the D7 flash-job query (which sets only the first
    two bytes of the reply buffer), and the D8 query for the GIF bank on screen
    with one "filled" flag per bank.

    erase_polls        how many D7 queries after an erasing F1 still find the erase running
    exit_works         whether the quiet exit leaves upload mode
    restarts_in_erase  the panel restarts during the erase: same mode, flash job idle, reply buffer zeroed
    loses_chunk        the number of a data chunk the panel receives but never programs
    rolls_back_after   after this many data chunks the panel leaves upload mode by itself
    ignores_end        F2 END does not switch banks
    """

    def __init__(self, erase_polls=2, exit_works=True, restarts_in_erase=False, loses_chunk=None,
                 rolls_back_after=None, ignores_end=False):
        super().__init__()
        self.erase_polls, self.exit_works, self.restarts_in_erase = erase_polls, exit_works, restarts_in_erase
        self.loses_chunk, self.rolls_back_after, self.ignores_end = loses_chunk, rolls_back_after, ignores_end
        self.upload_mode, self.erase_started, self.data, self.chunks_left = False, False, [], 0
        self.bank, self.filled = 1, {1: True, 2: False}
        self.reply = bytearray(4)

    def write(self, address, data):
        mode_on_screen = self.mode
        super().write(address, data)
        has_magic = data[1:5] == P.MAGIC
        is_end = has_magic and data[0] == P.OP_UPLOAD_MARK and data[5] == 2
        if not self.upload_mode:
            if data[0] == P.OP_UPLOAD_HEADER:
                self.take_header(data)
            elif is_end:
                self.switch_banks()
            return
        self.mode = mode_on_screen                 # in upload mode the firmware runs no command
        if has_magic and data[0] == P.OP_UPLOAD_EXIT:
            self.upload_mode = not self.exit_works
        elif is_end:
            self.upload_mode = False
            self.switch_banks()
        elif not has_magic:
            self.take_chunk(data)

    def take_header(self, header):
        self.upload_mode = True
        self.erase_started |= header[17] != P.ERASE_NONE
        self.chunks_left = int.from_bytes(header[10:14], "big")
        self.filled[3 - self.bank] = True

    def take_chunk(self, chunk):
        number = len(self.data)
        self.data.append(bytes(chunk))
        if number != self.loses_chunk:
            self.chunks_left -= 1
        if self.chunks_left == 0:
            self.upload_mode = False               # every chunk programmed: the firmware leaves upload mode
        elif len(self.data) == self.rolls_back_after:
            self.upload_mode = False
            self.filled[3 - self.bank] = False

    def switch_banks(self):
        """F2 END switches to the other bank whether or not its data arrived."""
        if not self.ignores_end:
            self.filled[self.bank] = False
            self.bank = 3 - self.bank

    def flash_job(self):
        self.erase_polls -= self.erase_started
        if self.erase_started and self.erase_polls >= 0:
            return P.FLASH_JOB_ERASING
        if self.erase_started and self.restarts_in_erase:
            self.reply[:] = bytes(4)
        return P.FLASH_JOB_IDLE

    def read(self, address, length):
        opcode = self.writes[-1][0]
        if self.upload_mode or opcode == P.OP_GET_FW:
            self.reply[:] = [P.OP_GET_FW, 0x14, 1, 2]
        elif opcode == P.OP_GET_GIF_BANK:
            self.reply[:] = [opcode, self.bank] + [P.GIF_BANK_FILLED if self.filled[bank] else 2 for bank in (1, 2)]
        elif opcode == P.OP_GET_FLASH_JOB:
            job = self.flash_job()
            self.reply[:2] = [opcode, job]         # like the firmware: the last two bytes stay
        else:
            self.reply[:] = super().read(address, length)
        return bytes(self.reply)


def _upload_recording_pauses(lcd, upload, clock=None, **options):
    pauses = []
    panel = Panel(lcd, lock=BusLock("aorus-lcd-test"), sleep=pauses.append)
    if clock:
        panel.clock = clock
    panel.upload(upload, **options)
    return pauses


def _small_gif(frames=2):
    return P.gif_upload([bytes(P.FRAME_BYTES)] * frames, 100)


def _gif_with_payload(payload):
    return P.Upload("gif", P.FB_GIF, P.MODE_GIF, payload, flag=2, nframes=3, delay_ms=100)


def _four_chunk_gif():
    return _gif_with_payload(bytes(1000))


def _end_markers_sent(lcd):
    return sum(frame[:6] == P.upload_marker(False)[:6] for frame in lcd.writes)


def test_two_pass_upload_matches_the_sequence_tested_on_hardware():
    lcd = FakeLcd14(erase_polls=2)
    upload = _small_gif(frames=3)
    chunks = P.chunks(upload.payload)
    pauses = _upload_recording_pauses(lcd, upload)

    # The upload frames are the sequence tested on hardware; the D8 queries around them are checks.
    assert lcd.opcodes()[:12] == [P.OP_GET_FW, P.OP_GET_MODE, P.OP_SET_MODE, P.OP_GET_GIF_BANK,
                                  0xF2, 0xF1, 0x11, 0xD7, 0xD7, 0xD7, 0xF2, 0xF1]
    erase_header, data_header = lcd.writes[5], lcd.writes[11]
    assert erase_header[17] == P.ERASE_SECTOR and data_header[17] == P.ERASE_NONE
    assert erase_header[:17] == data_header[:17] and erase_header[18:] == data_header[18:]
    assert lcd.writes[6][:8] == bytes.fromhex("11cb55ac38abcdef")
    assert lcd.data == chunks
    assert lcd.opcodes()[-3:] == [P.OP_GET_GIF_BANK, 0xF2, P.OP_GET_GIF_BANK]
    assert lcd.writes[-2][:6] == bytes.fromhex("f2cb55ac3802")
    assert lcd.bank == 2 and not lcd.upload_mode
    # mode, bank query, BEGIN, F1, exit, two "erasing" polls, settle, BEGIN, F1, the chunks,
    # the bank query before END, END
    assert pauses == ([0.2, 0.3, 0.5, 0.5, 0.3, 0.3, 0.3, 0.5, 0.5, 1.0]
                      + [0.01] * len(chunks) + [0.3, 0.3, 0.5])


def test_two_pass_is_only_automatic_on_analysed_firmware():
    unknown_firmware = FakeLcd()
    _upload_recording_pauses(unknown_firmware, _small_gif())
    assert 0x11 not in unknown_firmware.opcodes() and 0xD7 not in unknown_firmware.opcodes()

    single_pass_requested = FakeLcd14()
    _upload_recording_pauses(single_pass_requested, _small_gif(), two_pass=False)
    assert 0x11 not in single_pass_requested.opcodes()

    raw_image = FakeLcd14()
    _upload_recording_pauses(raw_image, P.still_upload(bytes(P.FRAME_BYTES)))
    assert 0x11 not in raw_image.opcodes() and raw_image.opcodes()[0] == 0xF2


def test_two_pass_cannot_be_forced_on_a_raw_upload():
    lcd = FakeLcd14()
    with pytest.raises(ValueError, match="only for GIF uploads"):
        _upload_recording_pauses(lcd, P.still_upload(bytes(P.FRAME_BYTES)), two_pass=True)
    assert lcd.writes == []


def test_two_pass_sends_no_data_if_the_panel_stays_in_upload_mode():
    lcd = FakeLcd14(exit_works=False)
    with pytest.raises(OSError, match="did not leave upload mode") as failure:
        _upload_recording_pauses(lcd, _small_gif())
    assert "the new one's frame count" not in str(failure.value)       # the panel restores the old values
    assert lcd.data == [] and lcd.opcodes().count(0xF1) == 1
    # The E5 sent on abort makes a panel in upload mode roll back; it stays in GIF mode.
    assert lcd.opcodes()[-1] == P.OP_SET_MODE and lcd.mode == P.MODE_GIF


def test_two_pass_refuses_a_big_erase_that_was_never_seen_running():
    lcd = FakeLcd14(erase_polls=0)
    with pytest.raises(OSError, match="no erase in progress.*the new one's frame count"):
        _upload_recording_pauses(lcd, _gif_with_payload(bytes(60 * 4096)))
    assert lcd.data == []
    assert lcd.mode == P.MODE_TEXT             # command mode: back to what was on screen


def test_two_pass_wants_to_see_even_a_short_erase_if_the_new_bank_was_already_flagged():
    """An upload that stopped between its erase and F2 END leaves both banks
    flagged, and then the check before F2 END cannot show a missed erase."""
    missed_erase = FakeLcd14(erase_polls=0)
    missed_erase.filled = {1: True, 2: True}
    with pytest.raises(OSError, match="no erase in progress"):
        _upload_recording_pauses(missed_erase, _small_gif())
    assert missed_erase.data == []

    erase_seen = FakeLcd14(erase_polls=2)
    erase_seen.filled = {1: True, 2: True}
    _upload_recording_pauses(erase_seen, _small_gif())
    assert erase_seen.bank == 2


def test_two_pass_refuses_a_bank_reply_that_could_not_show_a_restart():
    class NoBankFlagged(FakeLcd14):
        def read(self, address, length):
            reply = super().read(address, length)
            return bytes([P.OP_GET_GIF_BANK, 1, 0, 0]) if reply[0] == P.OP_GET_GIF_BANK else reply

    lcd = NoBankFlagged()
    with pytest.raises(OSError, match="unexpected reply d8 01 00 00"):
        _upload_recording_pauses(lcd, _small_gif())
    assert 0xF2 not in lcd.opcodes()


def test_abort_after_a_reset_falls_back_to_gif_mode():
    lcd = FakeLcd14(erase_polls=0)
    lcd.mode = 10                              # raw mode 11: the boot mode, which E5 cannot select
    with pytest.raises(OSError, match="no erase in progress"):
        _upload_recording_pauses(lcd, _gif_with_payload(bytes(60 * 4096)))
    assert lcd.opcodes()[-1] == P.OP_SET_MODE and lcd.mode == P.MODE_GIF


def test_two_pass_sends_no_data_if_the_panel_restarted_during_the_erase():
    lcd = FakeLcd14(restarts_in_erase=True)
    with pytest.raises(OSError, match="restarted during the erase .its reply d7 00 00 00"):
        _upload_recording_pauses(lcd, _small_gif())
    assert lcd.data == [] and lcd.opcodes().count(0xF1) == 1


class _UnansweredEraseQueries(FakeLcd14):
    """The first `unanswered` D7 queries after the upload began get no reply."""

    def __init__(self, unanswered):
        super().__init__(erase_polls=3)
        self.unanswered = unanswered

    def read(self, address, length):
        if self.writes[-1][0] == P.OP_GET_FLASH_JOB and self.unanswered:
            self.unanswered -= 1
            raise TransportError("NACK")
        return super().read(address, length)


def test_two_pass_repeats_an_erase_query_that_got_no_answer():
    lcd = _UnansweredEraseQueries(unanswered=1)
    upload = _small_gif()
    pauses = _upload_recording_pauses(lcd, upload)
    assert 1.5 in pauses and lcd.data == P.chunks(upload.payload) and lcd.bank == 2


def test_two_pass_gives_up_when_erase_queries_stay_unanswered():
    lcd = _UnansweredEraseQueries(unanswered=5)
    with pytest.raises(OSError, match="does not answer the erase query"):
        _upload_recording_pauses(lcd, _small_gif())
    assert lcd.data == []


def test_two_pass_stops_after_a_chunk_that_took_too_long():
    seconds = [0.0]

    class SecondChunkTakesHalfAMinute(FakeLcd14):
        def take_chunk(self, chunk):
            super().take_chunk(chunk)
            if len(self.data) == 2:
                seconds[0] += 30

    lcd = SecondChunkTakesHalfAMinute()
    with pytest.raises(OSError, match="data chunk 1 took more than 20 s"):
        _upload_recording_pauses(lcd, _four_chunk_gif(), clock=lambda: seconds[0])
    assert len(lcd.data) == 2 and _end_markers_sent(lcd) == 0


def test_two_pass_counts_a_slow_log_line_as_part_of_the_chunk():
    seconds = [0.0]

    def slow_log(line):
        if line.startswith("data chunk 0 of"):
            seconds[0] += 30

    lcd = FakeLcd14()
    with pytest.raises(OSError, match="data chunk 0 took more than 20 s"):
        _upload_recording_pauses(lcd, _four_chunk_gif(), clock=lambda: seconds[0], log=slow_log)
    assert len(lcd.data) == 1 and _end_markers_sent(lcd) == 0


def test_two_pass_does_not_end_an_upload_that_lost_a_chunk():
    lcd = FakeLcd14(loses_chunk=1)
    with pytest.raises(OSError, match="still expected data after the last chunk"):
        _upload_recording_pauses(lcd, _four_chunk_gif())
    assert len(lcd.data) == 4 and _end_markers_sent(lcd) == 0 and lcd.bank == 1


def test_two_pass_does_not_end_an_upload_the_panel_rolled_back():
    lcd = FakeLcd14(rolls_back_after=2)
    with pytest.raises(OSError, match="rolled the upload back"):
        _upload_recording_pauses(lcd, _four_chunk_gif())
    assert _end_markers_sent(lcd) == 0 and lcd.bank == 1


class _UnansweredBankQuery(FakeLcd14):
    """One GIF bank query gets no reply: 1 is the query before the upload,
    2 the one after the last chunk, 3 the one after F2 END."""

    def __init__(self, unanswered):
        super().__init__()
        self.unanswered, self.bank_queries = unanswered, 0

    def read(self, address, length):
        if self.writes[-1][0] == P.OP_GET_GIF_BANK:
            self.bank_queries += 1
            if self.bank_queries == self.unanswered:
                raise TransportError("NACK")
        return super().read(address, length)


def test_two_pass_never_repeats_the_bank_query_before_f2_end():
    """A panel that lost a byte of the data does not answer that query, and
    would answer a second one as if the upload were complete."""
    lcd = _UnansweredBankQuery(unanswered=2)
    with pytest.raises(OSError, match="NACK"):
        _upload_recording_pauses(lcd, _four_chunk_gif())
    assert lcd.bank_queries == 2 and _end_markers_sent(lcd) == 0 and lcd.bank == 1


def test_two_pass_asks_again_after_f2_end_if_the_bank_query_got_no_answer():
    lcd = _UnansweredBankQuery(unanswered=3)
    lines = []
    pauses = _upload_recording_pauses(lcd, _four_chunk_gif(), log=lines.append)
    assert lcd.bank_queries == 4 and pauses[-1] == 1.5
    assert lines[-1] == "GIF bank query after F2 END, asked again: d8 02 02 01"


def test_two_pass_fails_if_the_panel_does_not_play_the_new_gif():
    lcd = FakeLcd14(ignores_end=True)
    with pytest.raises(OSError, match="does not report the new GIF as playing"):
        _upload_recording_pauses(lcd, _small_gif())


def test_two_pass_reports_each_step_to_a_log():
    lines = []
    _upload_recording_pauses(FakeLcd14(), _small_gif(), log=lines.append)
    assert lines[0] == "GIF bank query before the upload: d8 01 01 02"
    assert "quiet exit sent" in lines and "F2 END sent" in lines
    assert lines[-1] == "GIF bank query after F2 END: d8 02 02 01"


def test_single_pass_also_waits_after_f2_end():
    pauses = _upload_recording_pauses(FakeLcd(), _small_gif(), two_pass=False)
    assert pauses[-1] == P.PACE_SETTLE


def test_a_garbled_firmware_reply_does_not_silently_pick_single_pass():
    class GarbledVersion(FakeLcd14):
        def read(self, address, length):
            return bytes([0xDE, 0x14, 1, 2])

    lcd = GarbledVersion()
    with pytest.raises(OSError, match="firmware version query"):
        _upload_recording_pauses(lcd, _small_gif())
    assert 0xF1 not in lcd.opcodes()


def test_upload_refuses_a_chunk_the_panel_would_read_as_a_command():
    upload = _gif_with_payload(bytes(256) + b"\x00" + P.MAGIC + bytes(100))   # magic at bytes 1-4 of chunk 1
    for lcd, options in ((FakeLcd14(), {}), (FakeLcd(), {"two_pass": False})):
        with pytest.raises(ValueError, match="data chunk 1 has CB 55 AC 38"):
            _upload_recording_pauses(lcd, upload, **options)
        assert lcd.writes == []


def test_upload_refuses_data_that_looks_like_the_bootloader_command():
    across_two_chunks = bytes(254) + P.BOOTLOADER_ENTRY + bytes(300)
    assert "01 81 FE 7E (at byte 254)" in P.upload_problem(_gif_with_payload(across_two_chunks))
    lcd = FakeLcd14()
    with pytest.raises(ValueError, match="bootloader-entry"):
        _upload_recording_pauses(lcd, _gif_with_payload(across_two_chunks))
    assert lcd.writes == []


def test_a_gif_must_fit_in_one_flash_bank_including_its_erase():
    largest = 0xFFFEFF                         # erased as 4096 sectors: exactly one 16 MB bank
    assert P.upload_problem(_gif_with_payload(bytes(largest))) is None
    assert "does not fit" in P.upload_problem(_gif_with_payload(bytes(largest + 1)))
    lcd = FakeLcd14()
    with pytest.raises(ValueError, match="does not fit"):
        _upload_recording_pauses(lcd, _gif_with_payload(bytes(largest + 1)))
    assert lcd.writes == []


def test_frame_limit_warning_only_above_256_frames():
    assert P.frame_limit_warning(P.Upload("gif", P.FB_GIF, P.MODE_GIF, b"x", nframes=256)) is None
    assert "It plays the first 256" in P.frame_limit_warning(P.Upload("gif", P.FB_GIF, P.MODE_GIF, b"x", nframes=257))


def test_bus_lock_is_exclusive_and_reentrant():
    a, b = BusLock("aorus-lcd-test-lock", timeout=0.1), BusLock("aorus-lcd-test-lock", timeout=0.1)
    with a, a:
        with pytest.raises(OSError):
            b.__enter__()
    with b:
        pass


def test_config_parses_and_rejects_typos(tmp_path):
    cfg = C.parse({"content": {"type": "logo", "source": "x.svg", "color": "#f00"},
                   "overlay": {"enabled": True, "widgets": ["temp", "power"]}})
    assert cfg.content.scale == 0.8 and cfg.overlay.widgets == ["temp", "power"]
    with pytest.raises(ValueError, match="unknown keys"):
        C.parse({"overlay": {"widget": ["temp"]}})
    with pytest.raises(ValueError, match="needs content.source"):
        C.parse({"content": {"type": "logo"}})
    with pytest.raises(ValueError, match="unknown"):
        C.parse({"overlay": {"widgets": ["gpu_fps"]}})


def test_example_config_is_valid():
    import pathlib
    C.load(pathlib.Path(__file__).parent.parent / "examples" / "config.toml")


def test_feeder_deadband_and_refresh():
    now = [0.0]
    f = CTL.Feeder({"temp": 2, "power": 5}, refresh_seconds=30, clock=lambda: now[0])
    s = P.Sample(temp=40, power=100)
    assert f.should_send(s)
    f.sent(s)
    assert not f.should_send(P.Sample(temp=41, power=103))
    assert f.should_send(P.Sample(temp=42, power=100))
    now[0] = 31
    assert f.should_send(s)


def _ctl(tmp_path, data):
    ctl = CTL.Controller(C.parse(data), tmp_path)
    lcd = FakeLcd()
    ctl.attach(_panel(lcd))
    return ctl, lcd


def test_apply_content_skips_unchanged(tmp_path):
    ctl, lcd = _ctl(tmp_path, {"content": {"type": "text", "text": "hi"}})
    assert ctl._apply_content()
    uploads = lcd.opcodes().count(0xF1)
    assert not ctl._apply_content()
    assert lcd.opcodes().count(0xF1) == uploads
    assert ctl._apply_content(force=True)


def test_a_failed_upload_is_not_remembered_as_applied(tmp_path):
    ctl, lcd = _ctl(tmp_path, {"content": {"type": "text", "text": "hi"}})
    assert ctl._apply_content()
    assert "content" in ctl.state
    lcd.fail_from_write = len(lcd.writes) + 5            # the next upload dies a few frames in
    with pytest.raises(OSError):
        ctl._apply_content(force=True)
    assert "content" not in ctl.state
    lcd.fail_from_write = None
    assert ctl._apply_content()                          # so the same content is uploaded again


def test_refused_content_does_not_stop_the_service(tmp_path, monkeypatch):
    ctl, lcd = _ctl(tmp_path, {"content": {"type": "text", "text": "hi"},
                               "overlay": {"enabled": True, "widgets": ["temp"]}})
    monkeypatch.setattr(CTL.CT, "build", lambda content: _gif_with_payload(bytes(10) + P.BOOTLOADER_ENTRY))
    ctl.apply_all()                                      # logs the problem instead of raising
    assert 0xF1 not in lcd.opcodes() and 0xF3 not in lcd.opcodes()
    assert P.OP_SET_DISPLAY in lcd.opcodes()             # the overlay is still applied


def test_apply_overlay_sends_template_then_widgets():
    lcd = FakeLcd()
    cfg = C.parse({"overlay": {"enabled": True, "widgets": ["temp"], "color": "#ff0000"}})
    CTL.apply_overlay(_panel(lcd), cfg)
    assert lcd.opcodes() == [P.OP_SET_TEMPLATE, P.OP_SET_TEMPLATE, P.OP_SET_DISPLAY]
    assert {w[5] for w in lcd.writes[:2]} == {P.TEMPLATE_IMAGE, P.TEMPLATE_GIF}
    assert list(lcd.writes[0][6:9]) == [255, 0, 0]
