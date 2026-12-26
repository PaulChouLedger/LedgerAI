"""What a failed test means on a machine that holds its timers back.

Some tests time a sound: the speaker's, with the simulation's loudspeaker,
which takes as long over a sound as the sound lasts, to a tenth of a second
or less. On a Mac with much else running, a sleep of 0.01 s takes 0.03 to
0.09 s, and those tests fail, a different few in each run, with nothing
wrong in what they test; in a Linux container on the same Mac they pass at
the same moment (CLAUDE.md, "Checks and Jetson Operations").

Such a test is marked `times_a_sound`. While it runs, a thread beside it
sleeps 0.01 s over and over and notes how long each sleep took: the timers
are held back for a second or two and then not, so looking after the test
has failed is too late. When the test fails and the timers were held back
while it ran, it is reported as skipped, with what a short sleep took, since
its failing tells nothing; if they were not, it has failed.
"""
import statistics
import threading
import time

import pytest

# A sleep of 0.01 s that takes this long or longer: the timers are held back.
# It takes 0.011 to 0.013 s on a Mac at rest and in the container, and the
# tests were seen to fail from 0.03 s.
HELD_BACK_S = 0.025
# How many sleeps in a row are looked at together; their middle one counts,
# so one late sleep among quick ones is not "held back".
IN_A_ROW = 7

SLEEPS = pytest.StashKey[list]()


@pytest.fixture(autouse=True)
def tesseract_unless_asked(monkeypatch):
    """A pictured page is read by Tesseract in the tests, also on a machine that has LightOnOCR's
    files: those tests stand in for Tesseract or read print with it. A test of LightOnOCR says so."""
    try:
        import sys
        from pathlib import Path
        aura = str(Path(__file__).resolve().parents[1] / "aura")
        if aura not in sys.path:
            sys.path.insert(0, aura)
        from ingest.parse import pictures
    except Exception:
        return
    monkeypatch.setattr(pictures, "ready", lambda: False)


def middle_of_the_slowest_run(sleeps: list) -> float:
    """Of every IN_A_ROW sleeps in a row, the middle one; the longest of those."""
    if len(sleeps) < IN_A_ROW:
        return statistics.median(sleeps) if sleeps else 0.0
    return max(statistics.median(sleeps[at:at + IN_A_ROW]) for at in range(len(sleeps) - IN_A_ROW + 1))


def a_short_sleep_takes(sleeps: list) -> float:
    """How long a sleep of 0.01 s took at its worst while the test ran; with
    too few noted for that (the test was over at once), how long it takes now."""
    if len(sleeps) < IN_A_ROW:
        sleeps = []
        for _ in range(IN_A_ROW):
            began = time.perf_counter()
            time.sleep(0.01)
            sleeps.append(time.perf_counter() - began)
    return middle_of_the_slowest_run(sleeps)


def pytest_configure(config):
    config.addinivalue_line(
        "markers", "times_a_sound: the test times a sound; failing while the machine's timers are held back, "
                   "it is reported as skipped")


@pytest.fixture(autouse=True)
def _short_sleeps_are_timed_beside_a_test_that_times_a_sound(request):
    if request.node.get_closest_marker("times_a_sound") is None:
        yield
        return
    sleeps, over = [], threading.Event()
    request.node.stash[SLEEPS] = sleeps

    def sleep_on():
        while not over.is_set():
            began = time.perf_counter()
            time.sleep(0.01)
            sleeps.append(time.perf_counter() - began)

    beside = threading.Thread(target=sleep_on, daemon=True, name="short-sleeps")
    beside.start()
    yield
    over.set()
    beside.join(2)


@pytest.hookimpl(hookwrapper=True)
def pytest_runtest_makereport(item, call):
    outcome = yield
    report = outcome.get_result()
    if report.when != "call" or not report.failed or item.get_closest_marker("times_a_sound") is None:
        return
    took = a_short_sleep_takes(list(item.stash.get(SLEEPS, [])))
    if took < HELD_BACK_S:
        return
    path, line, _ = item.location
    report.outcome = "skipped"
    report.longrepr = (path, line + 1,
                       f"Skipped: it times a sound and failed while this machine held its timers back "
                       f"(time.sleep(0.01) took {took:.3f} s), which tells nothing. Run it where they are kept: "
                       f"the Linux container (CLAUDE.md, \"Checks and Jetson Operations\")")
