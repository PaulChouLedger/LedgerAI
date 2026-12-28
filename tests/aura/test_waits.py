"""The app measures its waits with a clock nothing sets.

A board has no battery for its clock. After a power cut it starts at about
the time it was switched off, and the network puts it right when it is
reached: on the Orin NX that was six minutes, 21 s into the app's start, and
the log said "[llm_engine] Model loaded in 368.8s" for a model that loaded
in six. A device that is given its Wi-Fi from its own screen is put right
whenever that happens, while it listens. So a wait (how long a silence has
lasted, when the wake phrase's window ends, how long the boot may take) is
counted with time.monotonic(), which only goes on, and time.time() is for
what is a date: the name of a file.
"""
import ast
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]

# Where the wall clock is read, how often, and what for.
A_DATE = {
    "aura/device/report.py": (1, "the name of a report that waits to be sent"),
    "aura/boot/enrollment.py": (1, "the name of a voice sample's file"),
    "aura/boot/voice_capture.py": (1, "the name of a recording kept for looking into"),
    # The household service is switched off (HOUSEHOLD_SERVICE_ENABLED). It
    # keeps when it last greeted whom, beginning at 0, which a steady clock
    # (seconds since the board started) would take for "just now".
    "aura/dialog/household.py": (4, "when somebody was last greeted"),
    "aura/ingest/store/jobs.py": (1, "when a job was last noted; nothing waits by it"),
    # A file's time of writing is the wall clock's, so the age of an upload's part is too: a day is not
    # measured to the minute, and a clock put right moves it by minutes.
    "aura/device/upload.py": (1, "how old a part of an upload that did not end is"),
}


def wall_clock_readings(path: Path) -> int:
    return sum(isinstance(node, ast.Call) and ast.unparse(node.func) == "time.time"
               for node in ast.walk(ast.parse(path.read_text())))


def test_no_wait_is_measured_with_the_clock_the_network_sets():
    found = {}
    for path in sorted((REPO / "aura").rglob("*.py")):
        readings = wall_clock_readings(path)
        if readings:
            found[path.relative_to(REPO).as_posix()] = readings
    assert found == {name: count for name, (count, _) in A_DATE.items()}, (
        "time.time() jumps when the network sets the board's clock; count a wait with time.monotonic()")


def test_the_scan_sees_a_reading_of_the_wall_clock(tmp_path):
    source = tmp_path / "part.py"
    source.write_text("import time\nbegan = time.time()\nwaited = time.monotonic() - 3\nname = f'{time.time():.0f}.json'\n")
    assert wall_clock_readings(source) == 2
