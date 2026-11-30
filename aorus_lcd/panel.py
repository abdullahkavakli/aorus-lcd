"""High-level LCD operations on top of a Transport."""
import contextlib
import socket
import threading
import time

from . import protocol as P
from .transport import LCD_ADDRESS, TransportError

# LCD firmware versions that get the two-pass upload. Both upload paths were
# analysed (re/); it was run on hardware with 1.4 only (RTX 5090 STEALTH ICE).
# 1.5 differs from 1.4 in the version byte and three flash wait limits.
TWO_PASS_FIRMWARE = ("1.4", "1.5")

# What a two-pass upload that fails after its first F1 can leave behind.
# F2 BEGIN starts the "Loading" screen. A panel that still expects data rolls
# the upload back and ends that screen itself; it stays when the panel took
# every chunk (or ran them as commands) and F2 END never came. The first F1
# gives the GIF on screen the new GIF's frame count and delay; the firmware
# keeps one rollback copy of the old values, and the second F1 overwrites it.
# Neither is certain: a panel that missed the first F1 keeps the old values,
# and one that missed only the last query plays the new GIF.
FAILED_TWO_PASS_NOTE = ('the panel may be left on its "Loading" screen (selecting the mode again ends it), '
                        "and the previous GIF with the new one's frame count and delay, so that it stops "
                        "after one pass if the new GIF has more frames; a successful upload repairs both")


class StillInUploadMode(TransportError):
    """The panel never left upload mode after the first F1. It rolls the upload
    back by itself and restores the previous GIF's frame count and delay."""


class BusLock:
    """Cross-process lock (daemon vs CLI) as an abstract Unix socket: works across
    users and private /tmp, and the kernel drops it if the holder dies. Also
    re-entrant and thread-safe within a process (web server + stats loop)."""

    def __init__(self, name="aorus-lcd", timeout=30.0):
        self.name, self.timeout = name, timeout
        self._sock = None
        self._depth = 0
        self._thread_lock = threading.RLock()

    def __enter__(self):
        if not self._thread_lock.acquire(timeout=self.timeout):
            raise TransportError("the bus is busy")
        try:
            if self._depth == 0:
                self._bind()
        except BaseException:
            self._thread_lock.release()
            raise
        self._depth += 1
        return self

    def _bind(self):
        deadline = time.monotonic() + self.timeout
        while True:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                sock.bind("\0" + self.name)
                self._sock = sock
                return
            except OSError:
                sock.close()
                if time.monotonic() > deadline:
                    raise TransportError("another aorus-lcd process holds the bus") from None
                time.sleep(0.05)

    def __exit__(self, *exc):
        self._depth -= 1
        if self._depth == 0:
            self._sock.close()
            self._sock = None
        self._thread_lock.release()


class Panel:
    def __init__(self, transport, lock=None, sleep=time.sleep, clock=time.monotonic):
        self.t = transport
        self.lock = lock or BusLock()
        self.sleep, self.clock = sleep, clock

    def close(self):
        self.t.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    # -- primitives ------------------------------------------------------------
    def send(self, frame):
        with self.lock:
            self.t.write(LCD_ADDRESS, frame)

    def query(self, opcode, tail=b"", length=4):
        """Write a query frame and read the reply. Replies are 4 bytes; reading
        more than the firmware prepared makes it stretch the clock (timeout)."""
        with self.lock:
            self.t.write(LCD_ADDRESS, P.query(opcode, tail))
            return self.t.read(LCD_ADDRESS, length)

    def probe(self):
        """EB 03, the presence poll Gigabyte's software uses. Raises if silent."""
        return self.query(P.OP_GET_TEMPLATE, b"\x03")

    def wait_ready(self, timeout=60.0, interval=1.0):
        """Right after boot the controller can take a while to answer."""
        deadline = time.monotonic() + timeout
        while True:
            try:
                return self.probe()
            except TransportError:
                if time.monotonic() > deadline:
                    raise
                self.sleep(interval)

    def status(self):
        firmware = self.query(P.OP_GET_FW)
        mode, on = P.parse_mode(self.query(P.OP_GET_MODE))
        widgets, interval = P.parse_display(self.query(P.OP_GET_DISPLAY))
        return {"firmware": P.parse_firmware(firmware), "mode": mode, "on": on, "widgets": widgets,
                "interval": interval, "drawing": P.supports_drawing(firmware)}

    # -- display state ------------------------------------------------------------
    def power(self, on):
        self.send(P.open_lcd(on))

    def set_mode(self, mode):
        self.send(P.set_mode(mode))

    def carousel(self, modes, interval=0):
        self.send(P.set_loop(modes, interval))

    def overlay(self, widgets, interval_s=3):
        self.send(P.set_display(widgets, interval_s))

    def template(self, color, image_pos=(0, 0), data_pos=(0, 0), enabled=True, kind=P.TEMPLATE_IMAGE):
        self.send(P.set_template(color, image_pos, data_pos, enabled, kind))

    def feed(self, sample):
        self.send(P.sensor_feed(sample))

    def save(self):
        self.send(P.save())

    # -- content ------------------------------------------------------------------
    def current_mode(self):
        return P.parse_mode(self.query(P.OP_GET_MODE))[0]

    def mode_to_return_to(self, fallback):
        """The mode on screen if E5 can select it again, else `fallback`. Right
        after a reset the panel reports a boot mode that E5 cannot select."""
        reply = self.query(P.OP_GET_MODE)
        raw_mode = reply[1]
        selectable = 1 <= raw_mode <= 7 or raw_mode == 10      # modes 0-6 and the built-in carousel
        if reply[0] == P.OP_GET_MODE and selectable:
            return P.parse_mode(reply)[0]
        return fallback

    def firmware(self):
        reply = self.query(P.OP_GET_FW)
        if reply[0] != P.OP_GET_FW:
            raise TransportError(f"unexpected reply {reply.hex(' ')} to the firmware version query")
        return P.parse_firmware(reply)

    def upload(self, upload, chunk_delay=P.PACE_CHUNK, show=True, progress=None, two_pass=None, log=None):
        """Stream an Upload and (optionally) switch to it. The whole upload holds
        the bus lock so nothing interleaves.

        `two_pass` None uses the two-pass method for GIF uploads on the firmware
        versions in TWO_PASS_FIRMWARE and GCC's single pass everywhere else.
        `log`, if given, is called with a line of text for each step of a
        two-pass upload. Raises ValueError, before anything is sent, for an
        upload the panel would mishandle."""
        problem = P.upload_problem(upload)
        if problem:
            raise ValueError(problem)
        fits_two_pass = upload.kind == "gif" and upload.erase_mode == P.ERASE_SECTOR
        if two_pass and not fits_two_pass:
            raise ValueError("the two-pass method is only for GIF uploads with 4 KB erases")

        with self.lock:
            if two_pass is None:
                two_pass = fits_two_pass and self.firmware() in TWO_PASS_FIRMWARE
            mode_before = self.mode_to_return_to(upload.mode) if two_pass else None
            if show and upload.mode_first:
                self.set_mode(upload.mode)
                self.sleep(0.2)
            if two_pass:
                job = TwoPassUpload(self, upload, chunk_delay, progress, log)
                try:
                    job.run(mode_before)
                except StillInUploadMode:
                    raise                      # the panel's own rollback leaves the old GIF intact
                except TransportError as error:
                    if not job.first_header_sent:
                        raise                  # nothing has changed on the panel
                    raise TransportError(f"{error}; {FAILED_TWO_PASS_NOTE}") from error
            else:
                self._stream_single_pass(upload, chunk_delay, progress)
            if show and not upload.mode_first:
                self.show(upload.mode)

    def _stream_single_pass(self, upload, chunk_delay, progress):
        """GCC's sequence: F2 BEGIN, F1, a pause sized for the erase, the data, F2 END."""
        frames = upload.frames
        pauses = [P.PACE_BEGIN, upload.header_pause] + [chunk_delay] * (len(frames) - 3) + [P.PACE_SETTLE]
        for number, (frame, pause) in enumerate(zip(frames, pauses), start=1):
            self.t.write(LCD_ADDRESS, frame)
            self.sleep(pause)
            if progress:
                progress(number, len(frames))

    def end_loading_screen(self, mode):
        """After giving up before any data was sent, send E5 for `mode`.
        In command mode the panel selects that mode, which also ends the
        "Loading" screen F2 BEGIN started. If it is still in upload mode it does
        not run the E5: it rolls the upload back instead (once the erase has
        finished and its 30 s idle time has passed), restores the old GIF's
        frame count and delay, and stays in GIF mode."""
        self.sleep(1.5)
        with contextlib.suppress(TransportError):
            self.set_mode(mode)

    def show(self, mode):
        """Switch to `mode` so it repaints. Re-selecting the current mode does not
        repaint a freshly uploaded framebuffer, so nudge through another mode."""
        with self.lock:
            if self.current_mode() == mode:
                self.set_mode(P.MODE_CHIBI if mode != P.MODE_CHIBI else P.MODE_IMAGE)
                self.sleep(0.3)
            self.set_mode(mode)


class TwoPassUpload:
    """One GIF upload in two passes, for the firmware in TWO_PASS_FIRMWARE
    (protocol.py explains why two passes).

      pass 1   F2 BEGIN, F1, the quiet exit; then poll D7 until the erase is done
      pass 2   F2 BEGIN, F1 without erase, the data, F2 END

    The pauses keep frames away from the moments the panel saves its own
    config: after each F1, when the erase ends and after F2 END. A frame that
    arrives during a save can lose a byte.

    A write that does not fail proves little, so the panel is asked three
    times: during the erase, whether it restarted (wait_until_erased); after
    the last chunk, whether it took every chunk (check_every_chunk_was_taken);
    after F2 END, whether it plays the new GIF (check_new_gif_plays).

    Two things no query shows, only a look at the panel. A wrong byte inside a
    chunk: the protocol has no checksum. And a panel that missed only the
    second F1: it never enters upload mode for the data, answers the query
    after the last chunk like a panel that took every chunk, and at F2 END
    switches to the erased bank.
    """
    UNANSWERED_POLLS_ALLOWED = 4
    UNANSWERED_QUERY_PAUSE = 1.5       # seconds; the panel's frame watchdog drops a broken frame after about 1 s
    ERASE_SURELY_SEEN_ABOVE = 50       # sectors; a shorter erase can be over before the first poll

    def __init__(self, panel, upload, chunk_delay=P.PACE_CHUNK, progress=None, log=None):
        self.panel, self.upload, self.chunk_delay = panel, upload, chunk_delay
        self.progress, self.log = progress, log or (lambda line: None)
        self.chunks = P.chunks(upload.payload)
        self.sectors = P.erase_count(len(upload.payload), upload.erase_mode)
        self.frames_to_send = len(self.chunks) + 6     # BEGIN, F1, exit, BEGIN, F1, the chunks, END
        self.frames_sent, self.first_header_sent = 0, False
        self.bank_before = None                        # the reply to the bank query before the upload
        self.new_bank = None                           # 1 or 2: the bank this upload goes into

    def run(self, mode_before):
        """`mode_before` is the mode to select again if the upload is given up
        before any data is sent."""
        reply = self.gif_bank_reply("before the upload")
        bank_is_known = reply[0] == P.OP_GET_GIF_BANK and reply[1] in (1, 2)
        flags_can_show_a_restart = any(reply[2:])      # a restart zeroes them (wait_until_erased)
        if not (bank_is_known and flags_can_show_a_restart):
            raise TransportError(f"unexpected reply {reply.hex(' ')} to the GIF bank query")
        self.bank_before, self.new_bank = reply, 3 - reply[1]
        self.panel.sleep(P.PACE_QUERY)
        try:
            self.erase_pass()
        except TransportError:
            self.panel.end_loading_screen(mode_before)
            raise
        self.panel.sleep(P.PACE_SETTLE)
        self.data_pass()

    def write(self, frame, pause, name=None):
        self.panel.t.write(LCD_ADDRESS, frame)
        self.frames_sent += 1
        if name:
            self.log(f"{name} sent")
        self.panel.sleep(pause)
        if self.progress:
            self.progress(self.frames_sent, self.frames_to_send)

    def gif_bank_reply(self, when):
        reply = self.panel.query(P.OP_GET_GIF_BANK)
        self.log(f"GIF bank query {when}: {reply.hex(' ')}")
        return reply

    # -- pass 1 ---------------------------------------------------------------------
    def erase_pass(self):
        self.write(P.upload_marker(True), P.PACE_BEGIN, "F2 BEGIN")
        self.first_header_sent = True
        started = self.panel.clock()
        self.write(self.upload.header(), P.PACE_EXIT, f"F1 with {self.sectors} sector erases")
        self.write(P.upload_quiet_exit(), P.PACE_QUERY, "quiet exit")
        self.wait_until_erased()
        seconds = self.panel.clock() - started
        self.log(f"erase finished: {self.sectors} sectors in at most {seconds:.1f} s "
                 f"({1000 * seconds / self.sectors:.0f} ms each)")

    def wait_until_erased(self):
        """Poll D7 until the flash job is idle. The limit is a number of polls,
        not a clock, so tests can run without waiting.

        A restart shows in the reply. The D7 handler sets only the first two
        reply bytes, so the last two still hold what the bank query before the
        upload left there (flags, never zero), while a panel that restarted has
        zeroed them. Its flash job would read idle with the erase unfinished.

        A query without a proper answer is repeated: the panel can miss a frame
        while it saves its config, as it does when the erase ends."""
        left_by_bank_query = self.bank_before[2:]
        polls_allowed = int(max(20.0, self.sectors * P.ERASE_POLL_SECONDS) / P.PACE_QUERY)
        saw_erasing, unanswered = False, 0
        for poll in range(1, polls_allowed + 1):
            reply = self.flash_job_reply()
            if reply is None:
                unanswered += 1
                if unanswered > self.UNANSWERED_POLLS_ALLOWED:
                    raise TransportError("the panel does not answer the erase query (D7)")
                self.panel.sleep(self.UNANSWERED_QUERY_PAUSE)
                continue
            if reply[0] == P.OP_GET_FW:
                # In upload mode the firmware answers every command frame as D6.
                raise StillInUploadMode("the panel did not leave upload mode; it rolls the upload back "
                                        "by itself and keeps the previous GIF")
            if reply[2:] != left_by_bank_query:
                raise TransportError(f"the panel restarted during the erase (its reply {reply.hex(' ')} no "
                                     f"longer ends in {left_by_bank_query.hex(' ')}), so the erase may be incomplete")
            job = reply[1]
            if poll <= 3 or poll % 10 == 0 or job != P.FLASH_JOB_ERASING:
                self.log(f"erase query {poll}: {reply.hex(' ')}")
            if job == P.FLASH_JOB_IDLE:
                if not saw_erasing and self.erase_must_be_seen():
                    raise TransportError("the panel reports no erase in progress")
                return
            if job != P.FLASH_JOB_ERASING:
                raise TransportError(f"unexpected flash job state {job}")
            saw_erasing = True
            self.panel.sleep(P.PACE_QUERY)
        raise TransportError("the panel is still erasing; gave up waiting")

    def erase_must_be_seen(self):
        """Whether a flash job that was never seen erasing means the panel
        missed the F1. A long erase is still running at the first poll. A short
        one can be over by then, and the check before F2 END covers it: the
        end of the erase is what flags the new bank as filled. That check says
        nothing if the bank was flagged before the upload, as an earlier upload
        that stopped between its erase and F2 END leaves it. Then a short erase
        fails here if it was over too soon; an upload with a longer erase gets
        through.

        Known problem (re/review/ROUND2_FIXES_REVIEW.md, finding 1): the failed
        attempt's own erase flags the bank again, so a short upload keeps
        failing here until an upload with a longer erase has succeeded."""
        return self.sectors > self.ERASE_SURELY_SEEN_ABOVE or self.new_bank_is_filled(self.bank_before)

    def flash_job_reply(self):
        """The reply to D7, or None if the query failed or got something else."""
        try:
            reply = self.panel.query(P.OP_GET_FLASH_JOB)
        except TransportError as error:
            self.log(f"erase query failed: {error}")
            return None
        if reply[0] not in (P.OP_GET_FLASH_JOB, P.OP_GET_FW):
            self.log(f"unexpected reply to the erase query: {reply.hex(' ')}")
            return None
        return reply

    # -- pass 2 ---------------------------------------------------------------------
    def data_pass(self):
        self.write(P.upload_marker(True), P.PACE_BEGIN, "F2 BEGIN")
        self.write(self.upload.header(P.ERASE_NONE), P.PACE_HEADER, "F1 without erase")
        self.send_chunks()
        self.panel.sleep(P.PACE_QUERY)
        self.check_every_chunk_was_taken()
        self.panel.sleep(P.PACE_QUERY)
        self.write(P.upload_marker(False), P.PACE_SETTLE, "F2 END")
        self.check_new_gif_plays()

    def send_chunks(self):
        """Stops if a chunk and its pause take too long: after 30 s without data
        the panel leaves upload mode and would run the rest as commands."""
        clock = self.panel.clock
        started = previous_done = clock()
        for number, chunk in enumerate(self.chunks):
            self.write(chunk, self.chunk_delay)
            if number % 500 == 0:
                self.log(f"data chunk {number} of {len(self.chunks)} sent")
            done = clock()             # after the log line: a slow log also delays the next chunk
            if done - previous_done > P.MAX_CHUNK_GAP:
                raise TransportError(f"data chunk {number} took more than {P.MAX_CHUNK_GAP:.0f} s; the panel "
                                     "may have left upload mode, so the rest was not sent")
            previous_done = done
        self.log(f"all {len(self.chunks)} data chunks sent in {clock() - started:.1f} s")

    def new_bank_is_filled(self, reply):
        """Whether a D8 reply flags the bank this upload goes into as filled."""
        return reply[1 + self.new_bank] == P.GIF_BANK_FILLED

    def check_every_chunk_was_taken(self):
        """Ask for the GIF bank before F2 END, which would switch to a broken
        GIF if the data is incomplete. A panel that has programmed every chunk
        has left upload mode: it answers, and flags the new bank as filled. One
        that still waits for data has lost a chunk: it answers D6 and rolls the
        upload back because of the query. One that rolled back earlier answers
        with the new bank not filled.

        The query is sent once, and no answer is a failure. Do not repeat it: a
        panel that lost one byte of a chunk takes the first byte of this query
        as the end of its last chunk and gives no answer, but it would answer a
        second query as if all were well, with every page after the lost byte
        shifted."""
        reply = self.gif_bank_reply("after the last chunk")
        if reply[0] == P.OP_GET_FW:
            raise TransportError("the panel still expected data after the last chunk, so it lost one; "
                                 "it rolls the upload back")
        if reply[0] != P.OP_GET_GIF_BANK:
            raise TransportError(f"unexpected reply {reply.hex(' ')} to the GIF bank query")
        if not self.new_bank_is_filled(reply):
            raise TransportError("the panel left upload mode during the data and rolled the upload back")

    def check_new_gif_plays(self):
        """After F2 END the panel must play the other bank and flag it as filled.
        (F2 END alone switches banks even after a rollback, but then the new
        bank is not flagged.) Nothing is sent after this query, so unlike the
        one before F2 END it is asked a second time if it gets no answer."""
        try:
            reply = self.gif_bank_reply("after F2 END")
        except TransportError as error:
            self.log(f"GIF bank query after F2 END failed: {error}")
            self.panel.sleep(self.UNANSWERED_QUERY_PAUSE)
            reply = self.gif_bank_reply("after F2 END, asked again")
        if reply[0] != P.OP_GET_GIF_BANK or reply[1] != self.new_bank or not self.new_bank_is_filled(reply):
            raise TransportError(f"the panel does not report the new GIF as playing (GIF bank query: "
                                 f"{reply.hex(' ')})")


@contextlib.contextmanager
def open_panel(kind="nvrm", gpu=None, speed_khz=400):
    from .transport import open_transport
    with open_transport(kind, gpu, speed_khz) as t:
        yield Panel(t)
