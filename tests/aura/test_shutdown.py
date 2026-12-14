"""The seconds between being told to shut down and doing it (aura/dialog/shutdown.py).

The module is run for real, with seconds of a hundredth of a second. The
stand-in is the speaker, which notes what it was asked to say, and is still
saying it for as long as a test has it so.
"""

import importlib
import os
import subprocess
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

        def told_to_restart(self):
            bus.emit("restart.begin")

        def tapped(self):
            bus.emit("shutdown.abort")

        def seconds(self):
            return [said["secs_left"] for event, said in self.events if event == "shutdown.tick"]

        def powered_off(self):
            return [event for event, _ in self.events].count("shutdown.execute")

        def restarted(self):
            return [event for event, _ in self.events].count("restart.execute")

    app = App()
    app.module = module
    bus.on("shutdown.tick", lambda **said: app.events.append(("shutdown.tick", said)))
    bus.on("shutdown.called_off", lambda **said: app.events.append(("shutdown.called_off", said)))
    bus.on("shutdown.execute", lambda **said: (app.events.append(("shutdown.execute", said)), app.over.set()))
    bus.on("restart.execute", lambda **said: (app.events.append(("restart.execute", said)), app.over.set()))
    module.Shutdown(app.speaker)
    yield app
    bus.clear()


def test_told_to_shut_down_she_says_so_counts_the_seconds_says_goodbye_and_the_power_goes(app):
    app.told_to_shut_down()
    assert app.over.wait(3)
    assert app.seconds() == [10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
    assert all(said["of"] == 10 for event, said in app.events if event == "shutdown.tick")
    assert not any(said["restart"] for event, said in app.events if event == "shutdown.tick")
    assert app.events[-1][0] == "shutdown.execute" and app.powered_off() == 1 and app.restarted() == 0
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


# --- Told to restart ("Restart" on the screen's Shut down page): the same count, to the board starting again ---

def test_told_to_restart_she_says_so_counts_the_same_seconds_and_the_board_is_started_again(app):
    app.told_to_restart()
    assert app.over.wait(3)
    assert app.seconds() == [10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0]
    ticks = [said for event, said in app.events if event == "shutdown.tick"]
    assert all(said["restart"] is True and said["of"] == 10 for said in ticks), "the face says Restarting by this"
    assert app.events[-1][0] == "restart.execute" and app.restarted() == 1
    assert app.powered_off() == 0, "the power stays on"
    assert app.speaker.said == ["Restarting in ten seconds. Tap the screen to cancel.", "Back in a moment."]
    assert "ten seconds" in app.module.RESTART_BEGINS_WITH


def test_the_board_is_started_again_when_her_last_words_have_been_said_not_before(app):
    app.speaker.takes_her_time = True
    app.told_to_restart()
    assert until(lambda: app.speaker.said[-1] == "Back in a moment.")
    time.sleep(0.3)
    assert app.restarted() == 0
    app.speaker.speaking = False
    assert app.over.wait(3) and app.restarted() == 1


def test_a_tap_calls_a_restart_off_as_it_does_a_shutdown_and_she_says_which(app, monkeypatch):
    monkeypatch.setattr(app.module, "SECOND_S", 0.3)
    app.told_to_restart()
    assert until(lambda: app.seconds() == [10, 9])
    app.tapped()
    time.sleep(0.8)
    assert app.restarted() == 0 and app.powered_off() == 0 and app.seconds() == [10, 9]
    assert app.events[-1][0] == "shutdown.called_off", "what a screen that shows the count hears, whichever it was"
    assert app.speaker.interrupted == 1 and app.speaker.said[-1] == "Restart cancelled."


def test_told_to_do_the_other_meanwhile_the_count_goes_on_to_what_it_was_begun_for(app):
    app.told_to_shut_down()
    app.told_to_restart()
    assert app.over.wait(3)
    time.sleep(0.3)
    assert app.seconds() == [10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0] and app.powered_off() == 1 and app.restarted() == 0
    assert app.speaker.said == ["Shutting down in ten seconds. Tap the screen to cancel.", "Goodbye."]


def test_a_restart_called_off_leaves_nothing_of_itself_in_the_shutdown_after_it(app, monkeypatch):
    monkeypatch.setattr(app.module, "SECOND_S", 0.5)
    app.told_to_restart()
    assert until(lambda: app.seconds() == [10])
    app.tapped()
    monkeypatch.setattr(app.module, "SECOND_S", 0.01)
    app.told_to_shut_down()
    assert app.over.wait(3)
    assert [said["restart"] for event, said in app.events if event == "shutdown.tick"] == [True] + [False] * 11
    assert app.powered_off() == 1 and app.restarted() == 0 and app.speaker.said[-1] == "Goodbye."
    app.tapped()
    assert app.speaker.said[-1] == "Goodbye.", "too late for a tap"


# --- Starting the board again ("restart.execute"): what aura.py does at it ---

class Asked:
    """In place of subprocess.run: notes what was run and how, and ends as the test says."""

    def __init__(self, returncode=0, stderr="", raises=None):
        self.returncode, self.stderr, self.stdout, self.raises, self.ran = returncode, stderr, "", raises, []

    def __call__(self, command, **how):
        self.ran.append((command, how))
        if self.raises:
            raise self.raises
        return self


def test_the_board_is_started_again_by_systemd_through_sudo_which_is_never_waited_on_for_a_password(app):
    asked = Asked()
    assert app.module.restart_the_board(run=asked) == ""
    (command, how), = asked.ran
    assert command == ["sudo", "-n", "systemctl", "reboot"]
    assert how["stdin"] == app.module.subprocess.DEVNULL and 0 < how["timeout"] <= 30


def test_a_board_without_the_sudo_rule_says_why_and_nothing_hangs(app):
    """A board installed before 14 December: sudo -n ends at once and says that a password is needed."""
    refused = app.module.restart_the_board(run=Asked(1, "sudo: a password is required\n"))
    assert refused == "sudo: a password is required"
    assert app.module.restart_the_board(run=Asked(1)) == "`sudo -n systemctl reboot` ended with 1"


@pytest.mark.parametrize("error, says", [
    (FileNotFoundError(2, "No such file or directory: 'sudo'"), "FileNotFoundError"),      # not a board
    (subprocess.TimeoutExpired(["sudo"], 10.0), "TimeoutExpired"),                         # it never answered
])
def test_what_cannot_be_run_or_does_not_answer_is_said_and_not_raised(app, error, says):
    assert says in app.module.restart_the_board(run=Asked(raises=error))


def test_sudo_as_it_is_on_a_board_without_the_rule_is_run_for_real(app, tmp_path, monkeypatch):
    """A `sudo` that ends with 1 and the words sudo has for it, first on PATH.

    It writes what it was given with printf: Linux's sh takes the `-n` of `echo -n systemctl reboot`
    for echo's own, and the test failed there (the container) where it passed on the Mac.
    """
    sudo = tmp_path / "sudo"
    sudo.write_text('#!/bin/sh\nprintf "%s\\n" "$*" > "$(dirname "$0")/ran"\necho "sudo: a password is required" >&2\nexit 1\n')
    sudo.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    assert app.module.restart_the_board() == "sudo: a password is required"
    assert (tmp_path / "ran").read_text().split() == ["-n", "systemctl", "reboot"]


def test_the_app_starts_the_board_again_at_one_event_and_starts_itself_again_where_it_cannot():
    """ "restart.execute" is all it takes: the count says it at its end, and another part that has
    counted seconds of its own (the reset) says it without these ten. Refused, the app still ends,
    and its unit starts it again (Restart=always), with the reason in the log."""
    source = (REPO / "aura" / "aura.py").read_text()
    assert source.count('"restart.execute"') == 1 and "reboot" not in source
    handler = source[source.index("def _on_restart_execute"):source.index('bus.on("restart.execute", _on_restart_execute)')]
    assert "refused = restart_the_board()" in handler and "was NOT restarted: {refused}" in handler
    assert handler.rstrip().endswith("_quit()") and handler.count("_quit()") == 1, "whether or not the board took it"
    assert "Restart=always" in (REPO / "setup" / "units" / "aura4.service.in").read_text()
    module = (REPO / "aura" / "dialog" / "shutdown.py").read_text()
    assert module.count('"restart.execute"') >= 1 and "reset" in module
