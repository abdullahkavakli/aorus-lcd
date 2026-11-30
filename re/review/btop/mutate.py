"""Mutation run: build f15-btop with one change to btop.s (or to a site), then run the
checks of emu_test_btop.py and tests/test_btop_end_to_end.py against it, stopping at the
first check that fails. A mutant that every check passes "survives".

  cd re/review/btop && python3 -I -B mutate.py [NAME ...]

Scratch only: nothing is written outside re/review/btop/, nothing talks to hardware."""
import sys
import time
import traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent.parent
for p in (ROOT / "tools", ROOT, ROOT / "re/patch", ROOT / "tests"):
    sys.path.insert(0, str(p))

import build_btop                       # noqa: E402
import build_patch                      # noqa: E402
import emu_test_btop as T               # noqa: E402
import emulated_panel as E              # noqa: E402

SOURCE = (ROOT / "re/patch/btop.s").read_text()
_, GIF16 = build_patch.build("f15")


def build(source=SOURCE, sites=None):
    image = bytearray(GIF16)
    for site in (sites or build_btop.SITES):
        off = site.address - build_patch.BASE
        assert bytes(image[off:off + len(site.original)]) == site.original
        new = build_btop.assemble(site.new, site.address)
        assert len(new) == len(site.original)
        image[off:off + len(new)] = new
    code = build_btop.assemble(source, build_btop.DEMO_START)
    assert build_btop.DEMO_START + len(code) <= build_btop.DEMO_END
    image[build_btop.DEMO_START - 0x1000:build_btop.DEMO_START - 0x1000 + len(code)] = code
    return bytes(image)


def edit(*pairs):
    s = SOURCE
    for old, new in pairs:
        assert s.count(old) == 1, f"not unique: {old!r} ({s.count(old)})"
        s = s.replace(old, new)
    return s


def site(address, new):
    return [s._replace(new=new) if s.address == address else s for s in build_btop.SITES]


MUTANTS = {
    # check_frame
    "width bound off by one (bhs)": edit(("cmp     r0, #SCREEN_WIDTH\n        bhi     malformed",
                                          "cmp     r0, #SCREEN_WIDTH\n        bhs     malformed")),
    "no width bound": edit(("cmp     r0, #SCREEN_WIDTH\n        bhi     malformed\n", "")),
    "no height bound": edit(("cmp     r0, #SCREEN_HEIGHT\n        bhi     malformed\n", "")),
    "no bitmap-end check": edit(("adds    r6, #RECORD_HEADER\n        cmp     r6, r4\n        bhi     malformed\n",
                                 "adds    r6, #RECORD_HEADER\n")),
    "no header-room check": edit(("add.w   r0, r6, #RECORD_HEADER\n        cmp     r0, r4\n        bhi     malformed\n", "")),
    "width 0 allowed": edit(("cbz     r1, malformed\n", "")),
    "height 0 allowed": edit(("cbz     r2, malformed\n", "")),
    "no checksum compare": edit(("ldrh    r1, [r4, #CHECKSUM]\n        cmp     r0, r1\n        bne     malformed\n", "")),
    "no magic compare": edit(("ldr     r1, =MAGIC\n        cmp     r0, r1\n        bne     malformed\n", "")),
    "no fallback check in check_frame": edit(("ldrb    r0, [r4, #FALLBACK]\n        bl      is_selectable_mode\n"
                                              "        cbz     r0, malformed\n", "")),
    "is_selectable accepts 0-7": edit(("subs    r1, r0, #1\n        cmp     r1, #7\n        blo     selectable",
                                       "cmp     r0, #8\n        blo     selectable")),
    # receive_frame
    "no busy check": edit(("ldrb    r0, [r5, #PENDING]\n        cbnz    r0, count_rejection\n", "")),
    "no mode check": edit(("cmp     r0, #HOST_DRAWING_MODE\n        bne     count_rejection\n        ldrb    r0, [r4, #RECORD_COUNT]",
                           "ldrb    r0, [r4, #RECORD_COUNT]")),
    "r1 not preserved": edit(("push    {r1, r2, r3, r4, r5, r6, r7, lr}", "push    {r2, r3, r4, r5, r6, r7, lr}"),
                             ("pop     {r1, r2, r3, r4, r5, r6, r7, pc}", "pop     {r2, r3, r4, r5, r6, r7, pc}")),
    "r5 not preserved": edit(("push    {r1, r2, r3, r4, r5, r6, r7, lr}", "push    {r1, r2, r3, r4, r6, r7, lr}"),
                             ("pop     {r1, r2, r3, r4, r5, r6, r7, pc}", "pop     {r1, r2, r3, r4, r6, r7, pc}")),
    "r6 not preserved": edit(("push    {r1, r2, r3, r4, r5, r6, r7, lr}", "push    {r1, r2, r3, r4, r5, r7, lr}"),
                             ("pop     {r1, r2, r3, r4, r5, r6, r7, pc}", "pop     {r1, r2, r3, r4, r5, r7, pc}")),
    "rejections not counted": edit(("ldrb    r0, [r5, #REJECTED]\n        adds    r0, #1\n        strb    r0, [r5, #REJECTED]\n", "")),
    "reply flag not cleared": edit(("movs    r4, #0\n        strh    r4, [r3]\n", "movs    r4, #0\n")),
    "TX interrupt not enabled": edit(("bl      I2C_INTERRUPTS\n", "")),
    "TX interrupt disabled instead": edit(("movs    r2, #1\n        bl      I2C_INTERRUPTS", "movs    r2, #0\n        bl      I2C_INTERRUPTS")),
    "reply write index 3": edit(("movs    r2, #4\n        strd", "movs    r2, #3\n        strd")),
    # host_drawing_tick
    "no watchdog feed in the hook": edit(("push    {r4, lr}\n        bl      FEED_WATCHDOG\n", "push    {r4, lr}\n")),
    "slot not re-checked before drawing": edit(("ldr     r0, =SLOT\n        bl      check_frame                 @ again: the slot may hold power-on RAM\n"
                                                "        cbnz    r0, slot_done\n", "")),
    "PENDING not reset outside mode 9": edit(("movs    r0, #0\n        strb    r0, [r4, #PENDING]\n        strb    r0, [r4, #HEARD]",
                                              "movs    r0, #0\n        strb    r0, [r4, #HEARD]")),
    "KEEPALIVE not reset outside mode 9": edit(("strb    r0, [r4, #KEEPALIVE_SECONDS]\n        str     r0, [r4, #SILENT_TICKS]\n        pop     {r4, pc}\ndraw_pending_frame",
                                                "str     r0, [r4, #SILENT_TICKS]\n        pop     {r4, pc}\ndraw_pending_frame")),
    "fallback one tick late (bls)": edit(("cmp     r0, r1\n        blo     tick_done", "cmp     r0, r1\n        bls     tick_done")),
    "fallback mode not re-checked": edit(("ldrb    r0, [r4, #FALLBACK_MODE]\n        bl      is_selectable_mode\n        cbz     r0, tick_done\n", "")),
    "HEARD never cleared": edit(("movs    r0, #0\n        strb    r0, [r4, #HEARD]\n        str     r0, [r4, #SILENT_TICKS]\n        pop     {r4, pc}\ncount_silence",
                                 "movs    r0, #0\n        str     r0, [r4, #SILENT_TICKS]\n        pop     {r4, pc}\ncount_silence")),
    # select_mode
    "fallback forgets REDRAW": edit(("strb    r3, [r1, #REDRAW]\n", "")),
    "fallback forgets LOADING_SCREEN": edit(("strb    r2, [r1, #LOADING_SCREEN]\n", "")),
    "fallback effect state 0 not 1": edit(("add.w   r1, r1, #TEXT_EFFECT_STATE\n        strb    r3, [r1]",
                                           "add.w   r1, r1, #TEXT_EFFECT_STATE\n        strb    r2, [r1]")),
    # drawing
    "window not restored after a frame": edit(("records_drawn:\n        movs    r0, #0\n        movs    r1, #VISIBLE_TOP\n"
                                               "        mov.w   r2, #SCREEN_WIDTH\n        movs    r3, #SCREEN_HEIGHT\n"
                                               "        bl      LCD_WINDOW\n        bl      LCD_START_WRITE\n",
                                               "records_drawn:\n")),
    "landscape not set": edit(("mov     r4, r0\n        bl      LCD_LANDSCAPE\n", "mov     r4, r0\n")),
    "low byte first": edit(("lsr.w   ip, r7, #8\n        strh    ip, [r4, #2]                @ high byte\n        uxtb    r7, r7\n        strh    r7, [r4, #2]",
                            "lsr.w   ip, r7, #8\n        strh    r7, [r4, #2]                @ high byte\n        uxtb    r7, r7\n        strh    ip, [r4, #2]")),
    "ink and paper swapped": edit(("mov     r7, r3                      @ paper", "mov     r7, r2                      @ paper"),
                                  ("movne   r7, r2                      @ ink", "movne   r7, r3                      @ ink")),
    # sites
    "0x8296 skips the r0 reload": None,   # filled below
}
MUTANTS["0x8296 skips the r0 reload"] = ("sites", site(0x8296, f"bl {build_btop.RECEIVE_FRAME:#x}\nb 0x82ca"))

CHECKS = [
    ("6 status", lambda b: T.check_status_codes(b)),
    ("5 malformed", lambda b: T.check_malformed_frames(b)),
    ("4 good frames", lambda b: T.check_good_frames(b)),
    ("8 leaving", lambda b: T.check_leaving_drops_a_pending_frame(b)),
    ("9 keep-alive", lambda b: T.check_keep_alive(b)),
    ("10 demo latch", lambda b: T.check_no_demo_latch(GIF16, b)),
    ("7 quiet", lambda b: T.check_quiet_mode(b)),
    ("12 stack", lambda b: T.check_stack(b)),
    ("13 saved mode 9", lambda b: T.check_saved_mode_9(b)),
    ("1 boot", lambda b: T.check_boot(GIF16, b)),
    ("11 time", lambda b: T.check_time(b)),
    ("3 long gif", lambda b: T.check_long_gif(b)),
    ("2 other modes", lambda b: T.check_other_modes_unchanged(GIF16, b)),
]


def end_to_end_checks():
    import test_btop_end_to_end as X
    from aorus_lcd.cells import Glyphs
    glyphs = Glyphs()

    def run(test):
        def go(image):
            panel = E.EmulatedPanel(image)
            panel.run(X.BOOT_TICKS)
            test(panel, glyphs)
        return go
    return [("e2e picture", run(X.test_host_frames_through_the_firmware_draw_exactly_the_picture)),
            ("e2e fallback", run(X.test_the_panel_falls_back_by_itself_when_the_frames_stop)),
            ("e2e real btop", run(X.test_real_btop_repaints_through_the_firmware))]


def main():
    names = sys.argv[1:] or list(MUTANTS)
    checks = CHECKS + end_to_end_checks()
    import io, contextlib
    for name in names:
        spec = MUTANTS[name]
        image = build(sites=spec[1]) if isinstance(spec, tuple) else build(spec)
        started = time.time()
        killed = None
        for label, check in checks:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    check(image)
            except BaseException as error:          # noqa: BLE001 - any failure kills the mutant
                if isinstance(error, KeyboardInterrupt):
                    raise
                killed = (label, f"{type(error).__name__}: {str(error)[:120]}")
                break
        verdict = f"KILLED by {killed[0]} ({killed[1]})" if killed else "SURVIVED every check"
        print(f"{name:40s} {verdict}   [{time.time() - started:.0f} s]", flush=True)


if __name__ == "__main__":
    main()
