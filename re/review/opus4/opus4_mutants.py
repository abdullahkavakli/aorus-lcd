"""Opus 4 review: do the five new tests of tests/test_panel_daemon.py fail
when the fix they are named for is removed? Builds one scratch copy of the
package per mutant (outside the project), runs the test file against it with
pytest and prints which tests fail. Nothing here talks to hardware.

  python3 -I -B opus4_mutants.py
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path("/home/user/aorus-lcd")
WORK = Path(__file__).resolve().parent / "mutants"
OLD_PANEL = Path("/home/user/panel-before-the-edits.py")     # the reviewed file before the edits; not in the repository
NEW_TESTS = ["test_two_pass_wants_to_see_even_a_short_erase_if_the_new_bank_was_already_flagged",
             "test_two_pass_refuses_a_bank_reply_that_could_not_show_a_restart",
             "test_two_pass_counts_a_slow_log_line_as_part_of_the_chunk",
             "test_two_pass_never_repeats_the_bank_query_before_f2_end",
             "test_two_pass_asks_again_after_f2_end_if_the_bank_query_got_no_answer"]

MUTANTS = {
    "control (no change)": [],
    "M1 erase_must_be_seen: size only": [(
        "return self.sectors > self.ERASE_SURELY_SEEN_ABOVE or self.new_bank_is_filled(self.bank_before)",
        "return self.sectors > self.ERASE_SURELY_SEEN_ABOVE")],
    "M2 bank reply: flags not required": [(
        "flags_can_show_a_restart = any(reply[2:])", "flags_can_show_a_restart = True")],
    "M3 log line after the 20 s check (old order)": [(
        "            if number % 500 == 0:\n"
        "                self.log(f\"data chunk {number} of {len(self.chunks)} sent\")\n"
        "            done = clock()",
        "            done = clock()"), (
        "            previous_done = done\n",
        "            previous_done = done\n"
        "            if number % 500 == 0:\n"
        "                self.log(f\"data chunk {number} of {len(self.chunks)} sent\")\n")],
    "M4 query before F2 END repeated once": [(
        "        reply = self.gif_bank_reply(\"after the last chunk\")\n",
        "        try:\n"
        "            reply = self.gif_bank_reply(\"after the last chunk\")\n"
        "        except TransportError:\n"
        "            self.panel.sleep(self.UNANSWERED_QUERY_PAUSE)\n"
        "            reply = self.gif_bank_reply(\"after the last chunk, again\")\n")],
    "M5 query after F2 END not repeated": [(
        "        try:\n"
        "            reply = self.gif_bank_reply(\"after F2 END\")\n"
        "        except TransportError as error:\n"
        "            self.log(f\"GIF bank query after F2 END failed: {error}\")\n"
        "            self.panel.sleep(self.UNANSWERED_QUERY_PAUSE)\n"
        "            reply = self.gif_bank_reply(\"after F2 END, asked again\")\n",
        "        reply = self.gif_bank_reply(\"after F2 END\")\n")],
    "M6 whole pre-edit panel.py": "old",
}


def build(name, edits):
    target = WORK / name.split()[0]
    if target.exists():
        shutil.rmtree(target)
    shutil.copytree(ROOT / "aorus_lcd", target / "aorus_lcd", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "tests/test_panel_daemon.py", target / "test_panel_daemon.py")
    panel = target / "aorus_lcd/panel.py"
    if edits == "old":
        shutil.copy(OLD_PANEL, panel)
        return target
    text = panel.read_text()
    for old, new in edits:
        assert text.count(old) == 1, (name, old)
        text = text.replace(old, new)
    panel.write_text(text)
    return target


def run(target):
    env = {"PYTHONPATH": f"{target}:{ROOT / 'tools'}", "PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}
    result = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--rootdir",
                             str(target), "-c", "/dev/null", "test_panel_daemon.py"],
                            cwd=target, env=env, capture_output=True, text=True)
    failed = [line.split("::")[1].split(" ")[0] for line in result.stdout.splitlines() if line.startswith("FAILED")]
    summary = result.stdout.strip().splitlines()[-1] if result.stdout.strip() else result.stderr[-300:]
    return failed, summary


def main():
    WORK.mkdir(exist_ok=True)
    for name, edits in MUTANTS.items():
        target = build(name, edits)
        failed, summary = run(target)
        new_failed = [t for t in failed if t in NEW_TESTS]
        other_failed = [t for t in failed if t not in NEW_TESTS]
        print(f"== {name}: {summary}")
        print(f"   new tests failing : {new_failed or 'none'}")
        print(f"   other tests failing: {other_failed or 'none'}")


if __name__ == "__main__":
    main()
