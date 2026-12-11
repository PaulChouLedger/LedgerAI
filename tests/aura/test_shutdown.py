"""The seconds between being told to shut down and doing it (aura/dialog/shutdown.py).

The module is run for real, with seconds of a hundredth of a second. The
stand-in is the speaker, which notes what it was asked to say, and is still
saying it for as long as a test has it so.
"""

import importlib
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


class Speaker:
    def __init__(self):
        self.said, self.interrupted, self.takes_her_time, self.speaking = [], 0, False, False

    def enqueue(self, text):
        self.said.append(text)
        self.speaking = self.takes_her_time

    def is_playing(self):
        return self.speaking

    def interrupt(self):
        self.interrupted += 1
        self.speaking = False


def until(happened, within_s=3.0):
    """Wait for `happened()`; whether it did."""
    give_up = time.monotonic() + within_s
    while not happened() and time.monotonic() < give_up:
        time.sleep(0.005)
    return happened()


@pytest.fixture
def app(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("dialog.shutdown", "core.bus"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("dialog.shutdown")
    bus = importlib.import_module("core.bus").bus
    monkeypatch.setattr(module, "SECOND_S", 0.01)

    class App:
        speaker, events, over = Speaker(), [], threading.Event()

        def told_to_shut_down(self):
            bus.emit("shutdown.begin")

        def tapped(self):
            bus.emit("shutdown.abort")

        def seconds(self):
            return [said["secs_left"] for event, said in self.events if event == "shutdown.tick"]

        def powered_off(self):
            return [event for event, _ in self.events].count("shutdown.execute")

    app = App()
    app.module = module
    bus.on("shutdown.tick", lambda **said: app.events.append(("shutdown.tick", said)))
    bus.on("shutdown.called_off", lambda **said: app.events.append(("shutdown.called_off", said)))
    bus.on("shutdown.execute", lambda **said: (app.events.append(("shutdown.execute", said)), app.over.set()))
    module.Shutdown(app.speaker)
    yield app
    bus.clear()


def test_told_to_shut_down_she_says_so_counts_the_seconds_says_goodbye_and_the_power_goes(app):
    app.told_to_shut_down()
    assert app.over.wait(3)
    assert app.seconds() == [10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
    assert all(said["of"] == 10 for event, said in app.events if event == "shutdown.tick")
    assert app.events[-1][0] == "shutdown.execute" and app.powered_off() == 1
    assert app.speaker.said == ["Shutting down in ten seconds. Tap the screen to cancel.", "Goodbye."]


def test_the_words_say_how_long_it_takes(app):
    assert app.module.SECONDS == 10 and "ten seconds" in app.module.BEGINS_WITH


def test_each_second_lasts_a_second(app, monkeypatch):
    assert sys.modules["dialog.shutdown"].SECOND_S == 0.01, "the fixture's"
    source = (REPO / "aura" / "dialog" / "shutdown.py").read_text()
    assert "\nSECOND_S = 1.0 " in source
    monkeypatch.setattr(app.module, "SECOND_S", 0.05)
    began = time.monotonic()
    app.told_to_shut_down()
    assert app.over.wait(5)
    assert time.monotonic() - began >= 0.5


def test_there_are_ten_seconds_and_not_one_more_after_the_last(app, monkeypatch):
    """With nothing left to say, the power goes as the last second ends."""
    bus, at = sys.modules["core.bus"].bus, {}
    bus.on("shutdown.tick", lambda secs_left, **_: at.setdefault(secs_left, time.monotonic()))
    bus.on("shutdown.execute", lambda **_: at.setdefault("off", time.monotonic()))
    monkeypatch.setattr(app.module, "SECOND_S", 0.3)
    app.told_to_shut_down()
    assert app.over.wait(15) and until(lambda: "off" in at)
    assert at[0] - at[10] >= 3.0 and at["off"] - at[0] < 0.15


def test_the_ten_seconds_are_ten_by_the_clock_however_long_a_screen_takes_over_each(app, monkeypatch):
    bus, at = sys.modules["core.bus"].bus, {}

    def a_slow_screen(secs_left, **_):
        at[secs_left] = time.monotonic()
        time.sleep(0.15)

    bus.on("shutdown.tick", a_slow_screen)
    monkeypatch.setattr(app.module, "SECOND_S", 0.3)
    app.told_to_shut_down()
    assert app.over.wait(15)
    assert 3.0 <= at[0] - at[10] < 3.6, "ten of 0.3 s; with the screen's time on top it would be 4.5 s"


def test_the_power_goes_when_the_goodbye_has_been_said_not_before(app):
    app.speaker.takes_her_time = True
    app.told_to_shut_down()
    assert until(lambda: app.speaker.said[-1] == "Goodbye.") and app.seconds()[-1] == 0
    time.sleep(0.3)
    assert app.powered_off() == 0, "she is still saying goodbye"
    app.speaker.speaking = False
    assert app.over.wait(2)


def test_a_speaker_that_never_finishes_does_not_keep_the_power_on(app, monkeypatch):
    monkeypatch.setattr(app.module, "GOODBYE_PATIENCE_S", 0.2)
    app.speaker.takes_her_time = True
    app.told_to_shut_down()
    assert app.over.wait(3)


def test_a_tap_calls_it_off_and_she_says_so(app, monkeypatch):
    monkeypatch.setattr(app.module, "SECOND_S", 0.3)
    app.told_to_shut_down()
    assert until(lambda: app.seconds() == [10, 9, 8])
    app.tapped()
    time.sleep(1.0)
    assert app.powered_off() == 0
    assert app.seconds() == [10, 9, 8], "the count stopped where it was"
    assert app.events[-1][0] == "shutdown.called_off", "the last thing a screen is told"
    assert app.speaker.interrupted == 1, "what she was saying about shutting down ends"
    assert app.speaker.said[-1] == "Shutdown cancelled."


def test_a_tap_while_she_says_goodbye_still_calls_it_off(app):
    app.speaker.takes_her_time = True
    app.told_to_shut_down()
    assert until(lambda: app.speaker.said[-1] == "Goodbye.")
    app.tapped()
    app.speaker.speaking = False
    time.sleep(0.5)
    assert app.powered_off() == 0 and app.speaker.said[-1] == "Shutdown cancelled."
    assert app.events[-1][0] == "shutdown.called_off"


def test_told_twice_there_is_one_count(app):
    app.told_to_shut_down()
    app.told_to_shut_down()
    assert app.over.wait(3)
    time.sleep(0.3)
    assert app.seconds() == [10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0] and app.powered_off() == 1


def test_called_off_it_can_be_asked_for_again(app, monkeypatch):
    monkeypatch.setattr(app.module, "SECOND_S", 0.5)
    app.told_to_shut_down()
    assert until(lambda: app.seconds() == [10])
    app.tapped()
    monkeypatch.setattr(app.module, "SECOND_S", 0.01)
    app.told_to_shut_down()
    assert app.over.wait(3)
    assert app.seconds() == [10] + [10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0] and app.powered_off() == 1
    assert [event for event, _ in app.events][:3] == ["shutdown.tick", "shutdown.called_off", "shutdown.tick"]


def test_a_tap_after_the_time_is_up_is_too_late(app):
    app.told_to_shut_down()
    assert app.over.wait(3)
    app.tapped()
    assert app.events[-1][0] == "shutdown.execute" and app.speaker.said[-1] == "Goodbye."


def test_a_tap_with_nothing_to_call_off_does_nothing(app):
    app.tapped()
    assert app.speaker.said == [] and app.speaker.interrupted == 0 and app.events == []
