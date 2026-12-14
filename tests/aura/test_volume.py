"""How loud Aura is (aura/speech/volume.py, and the level in aura/core/state.py).

The module is run for real. The stand-in is `amixer`, the program that sets
the sound card's own volume control: one that notes what it was asked, takes
as long as a test has it take, and refuses the controls a test has it refuse.

The level is in the samples of what is played. What the speaker does with it
is in tests/aura/test_speaker.py ("As loud as the user has set"), and what the boot does in
tests/aura/test_boot_sounds.py.
"""

import importlib
import json
import math
import os
import re
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

AMIXER = '''#!/bin/sh
here="$(dirname "$0")"
[ -f "$here/takes" ] && sleep "$(cat "$here/takes")"
grep -qx "$4" "$here/refuses" 2>/dev/null && exit 1
echo "$*" >> "$here/asked"
'''


def until(happened, within_s=5.0):
    """Wait for `happened()`; whether it did."""
    give_up = time.monotonic() + within_s
    while not happened() and time.monotonic() < give_up:
        time.sleep(0.005)
    return happened()


@pytest.fixture
def app(monkeypatch, tmp_path, capsys):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("speech.volume", "core.bus", "core.state", "core.config"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    config = importlib.import_module("core.config")
    monkeypatch.setattr(config, "SETTINGS_FILE", tmp_path / "app_settings.json")
    programs = tmp_path / "bin"
    programs.mkdir()
    (programs / "amixer").write_text(AMIXER)
    (programs / "amixer").chmod(0o755)
    monkeypatch.setenv("PATH", f"{programs}{os.pathsep}{os.environ['PATH']}")

    class App:
        settings = tmp_path / "app_settings.json"
        changed: list = []

        def starts(self):
            """The app starts: the settings are read, and the volume is set up."""
            for name in ("speech.volume", "core.state", "core.bus"):
                sys.modules.pop(name, None)
            self.bus = importlib.import_module("core.bus").bus
            self.state = importlib.import_module("core.state").state
            self.state.load()
            self.changed = []
            self.bus.on("volume.changed", lambda level, **_: self.changed.append(level))
            self.volume = importlib.import_module("speech.volume")
            self.volume.Volume()
            return self

        def she_is_at(self):
            """How loud a sound is played now, in decibels under the loudest; None when it is silent."""
            gain = self.volume.gain()
            return round(-20 * math.log10(gain), 1) if gain else None

        def the_user_sets(self, level):
            self.bus.emit("volume.set", level=level)

        def the_card_was_asked(self):
            """What amixer was run with, each time."""
            asked = programs / "asked"
            return asked.read_text().splitlines() if asked.exists() else []

        def amixer_takes(self, seconds):
            (programs / "takes").write_text(str(seconds))

        def the_card_has_no(self, *controls):
            (programs / "refuses").write_text("\n".join(controls) + "\n")

        def kept(self):
            return json.loads(self.settings.read_text()).get("volume")

        def log_has(self, line):
            """Whether the app's log has `line`, now or in a moment."""
            self.logged = getattr(self, "logged", "")

            def has():
                self.logged += capsys.readouterr().out
                return line in self.logged
            return until(has)

    yield App()
    sys.modules["core.bus"].bus.clear()


def test_when_the_app_starts_she_is_at_three_quarters_and_the_cards_own_control_at_its_top(app):
    app.starts()
    assert app.volume.level() == 75 and app.she_is_at() == 4.2
    assert app.log_has("[volume] At 75%: 4.2 dB under the loudest")
    assert app.log_has("[volume] The card's own control is at 100% and stays there (PCM of hw:CARD=UACDemoV10)")
    assert app.the_card_was_asked() == ["-D hw:CARD=UACDemoV10 sset PCM 100%"]


def test_the_level_the_user_sets_holds_and_is_said_at_once(app):
    """Before anything is written down: what hears the screen runs between two of its frames."""
    app.starts()
    assert app.log_has("The card's own control")
    app.amixer_takes(0.3)
    saved = []
    app.state.set = lambda key, value: saved.append((key, value))
    app.the_user_sets(40)
    assert app.changed == [40] and app.volume.level() == 40 and saved == [], "whoever asked is answered before it is saved"
    assert until(lambda: saved == [("volume", 40)])


@pytest.mark.parametrize("level, under", [(100, 0.0), (95, 0.7), (80, 3.2), (75, 4.2), (50, 10.0), (25, 20.0),
                                          (10, 33.2), (5, 43.2), (0, None)])
def test_half_way_along_is_half_as_loud(app, level, under):
    """Ten decibels less is heard as half as loud. So 50 is ten under the loudest and 25 twenty; at 100 a
    sound is played as it was made, and at 0 nothing of it is."""
    app.starts().the_user_sets(level)
    assert app.she_is_at() == under
    assert (app.volume.gain() == 1.0) == (level == 100) and (app.volume.gain() == 0.0) == (level == 0)


def test_every_step_of_the_screens_is_heard_and_none_is_a_jump(app):
    app.starts()
    steps = [(level, 20 * math.log10(app.volume.gain(level) / app.volume.gain(level - 5))) for level in range(15, 105, 5)]
    assert all(0.7 < step < 6.0 for _, step in steps), steps
    assert 20 * math.log10(app.volume.gain(10) / app.volume.gain(5)) == pytest.approx(10.0), "the last one over silence"
    assert [step for _, step in steps] == sorted((step for _, step in steps), reverse=True), "smaller the louder she is"
    assert app.volume.gain(250) == 1.0 and app.volume.gain(-20) == 0.0, "nothing is played louder than it was made"


def test_the_level_holds_over_a_restart(app):
    app.starts().the_user_sets(35)
    assert until(lambda: app.kept() == 35)
    app.starts()
    assert app.state.volume == 35 and app.volume.level() == 35
    assert app.log_has("[volume] At 35%: 15.1 dB under the loudest")


def test_before_the_volume_is_set_up_the_level_is_the_one_the_settings_keep(app):
    """The boot plays its music before the app has made the volume."""
    app.starts().the_user_sets(35)
    assert until(lambda: app.kept() == 35)
    for name in ("speech.volume", "core.state", "core.bus"):
        sys.modules.pop(name, None)
    state = importlib.import_module("core.state").state
    state.load()
    volume = importlib.import_module("speech.volume")
    assert volume.level() == 35 and volume.gain() == pytest.approx(10 ** (-15.15 / 20), rel=0.01)


@pytest.mark.parametrize("asked, held", [(-20, 0), (0, 0), (100, 100), (250, 100), (62.4, 62), ("45", 45)])
def test_a_level_is_a_whole_number_from_nothing_to_a_hundred(app, asked, held):
    app.starts().the_user_sets(asked)
    assert app.changed == [held] and app.volume.level() == held
    assert until(lambda: app.kept() == held)


def test_dragged_across_she_is_where_the_finger_is_and_what_is_kept_is_where_it_stopped(app):
    app.starts()
    for level in range(70, 15, -5):
        app.the_user_sets(level)
        assert app.volume.level() == level
    assert app.changed == list(range(70, 15, -5)), "the screen is told each"
    assert until(lambda: app.kept() == 20)
    assert app.log_has("[volume] At 20%: 23.2 dB under the loudest")


def test_the_cards_own_control_is_put_at_its_top_once_and_left_there(app):
    """On a card whose control works, a level left under the top would turn everything down a second time."""
    app.starts()
    for level in (50, 0, 100, 30):
        app.the_user_sets(level)
    assert until(lambda: app.kept() == 30)
    time.sleep(0.3)
    assert app.the_card_was_asked() == ["-D hw:CARD=UACDemoV10 sset PCM 100%"]


def test_a_card_that_calls_its_volume_something_else_is_asked_by_that_name(app):
    app.the_card_has_no("PCM")
    app.starts()
    assert app.log_has("[volume] The card's own control is at 100% and stays there (Speaker of hw:CARD=UACDemoV10)")
    assert app.the_card_was_asked() == ["-D hw:CARD=UACDemoV10 sset Speaker 100%"]


def test_a_card_whose_control_cannot_be_set_is_in_the_log_once_and_the_volume_works_all_the_same(app):
    app.the_card_has_no("PCM", "Speaker", "Master")
    app.starts().the_user_sets(30)
    assert until(lambda: app.kept() == 30)
    app.the_user_sets(60)
    assert until(lambda: app.kept() == 60) and app.volume.level() == 60 and app.she_is_at() == 7.4
    assert app.the_card_was_asked() == []
    assert app.log_has("[volume] The control of hw:CARD=UACDemoV10 could not be put at 100%: "
                       "amixer took none of PCM, Speaker, Master")
    assert app.logged.count("could not be put") == 1


def test_a_card_that_was_not_there_when_the_app_started_is_set_when_the_user_next_moves_the_volume(app):
    app.the_card_has_no("PCM", "Speaker", "Master")
    app.starts()
    assert app.log_has("could not be put at 100%")
    app.the_card_has_no()
    app.the_user_sets(60)
    assert until(lambda: app.the_card_was_asked() == ["-D hw:CARD=UACDemoV10 sset PCM 100%"])


def test_without_amixer_the_app_goes_on_and_the_log_says_so(app, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path / "nothing here"))
    app.starts().the_user_sets(30)
    assert app.changed == [30] and app.volume.level() == 30 and until(lambda: app.kept() == 30)
    assert app.log_has("[volume] The control of hw:CARD=UACDemoV10 could not be put at 100%: there is no amixer here")


def test_amixer_is_started_without_the_apps_process_being_copied(app, monkeypatch):
    """Copying it (a fork) holds every thread of the app up for as long as it takes, the one that draws the
    screen too, and it takes longer the more the app has loaded. Here a fork fails."""
    import subprocess

    def fork(*_, **__):
        raise AssertionError("the app's process was copied to start a program")

    # What subprocess starts a program with when it forks: Python 3.10, the board's, asks its C module
    # for it each time; later ones keep it under a name of their own.
    if hasattr(subprocess, "_fork_exec"):
        monkeypatch.setattr(subprocess, "_fork_exec", fork)
    else:
        monkeypatch.setattr(subprocess._posixsubprocess, "fork_exec", fork)
    app.starts()
    assert until(lambda: app.the_card_was_asked() == ["-D hw:CARD=UACDemoV10 sset PCM 100%"])
    with pytest.raises(AssertionError):
        subprocess.run(["amixer", "sset", "PCM", "50%"])     # started the usual way, it would have been


# --- Where the level is read ------------------------------------------------------------

def test_until_the_user_sets_it_the_level_is_the_one_in_the_config(app):
    app.starts()
    config = sys.modules["core.config"]
    assert config.TTS_VOLUME == 0.75 and app.state.volume == 75
    assert app.kept() is None, "nothing is written down until it is set"


def test_the_settings_file_is_never_half_written(app, monkeypatch):
    """It is read by whoever comes, and the power may go at any moment: a
    file cut short would be read as no settings at all, the user's name gone."""
    app.starts()
    app.state.active_user_name = "Elena Marsh"
    whole = app.settings.read_text()
    json_module = sys.modules["core.state"].json

    def the_power_goes(settings, file, **_):
        file.write('{"volume": 4')
        raise OSError("the power went")

    monkeypatch.setattr(json_module, "dump", the_power_goes)
    with pytest.raises(OSError):
        app.state.volume = 40
    assert app.settings.read_text() == whole and json.loads(whole)["active_user_name"] == "Elena Marsh"


def test_one_place_sets_the_cards_control_when_the_app_runs():
    """The speaker used to set it when it started, to the config's level,
    and the boot to the level the settings keep, through PulseAudio."""
    speaker = (REPO / "aura" / "speech" / "speaker.py").read_text()
    assert "amixer" not in speaker and "TTS_VOLUME" not in speaker
    app = (REPO / "aura" / "aura.py").read_text()
    assert re.search(r"speaker = Speaker\(\)\n +Volume\(\)", app)
    boot = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    assert "set-sink-volume" not in boot and "TTS_VOLUME" not in boot


def test_the_boot_leaves_the_cards_control_at_its_top():
    """It fades its music in and out on the card's control (heard only on a card whose control does
    something), and brings the control back to where the volume keeps it, not to the user's level:
    that is in the samples. Three places: the music down, the music back, and the intro line (there
    were two more while the boot played recorded questions, which it no longer does)."""
    boot = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    assert "state.volume" not in boot and boot.count("vol_pct = CARD_AT\n") == 3
    assert len(re.findall(r"vol_pct = ", boot)) == 3
    assert "from speech.volume import CARD_AT" in boot
