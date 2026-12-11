"""How loud the loudspeaker is set (aura/speech/volume.py, and the level in aura/core/state.py).

The module is run for real. The stand-in is `amixer`, the program that sets
the sound card's volume: one that notes what it was asked, takes as long as
a test has it take, and refuses the controls a test has it refuse.
"""

import importlib
import json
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
            importlib.import_module("speech.volume").Volume()
            return self

        def the_user_sets(self, level):
            self.bus.emit("volume.set", level=level)

        def the_card_was_asked(self):
            """What amixer was run with, each time."""
            asked = programs / "asked"
            return asked.read_text().splitlines() if asked.exists() else []

        def the_card_is_at(self):
            asked = self.the_card_was_asked()
            return int(asked[-1].split()[-1].rstrip("%")) if asked else None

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


def test_when_the_app_starts_the_loudspeaker_is_set_to_three_quarters(app):
    app.starts()
    assert until(lambda: app.the_card_is_at() == 75)
    assert app.the_card_was_asked() == ["-D hw:CARD=UACDemoV10 sset PCM 75%"]
    assert app.log_has("[volume] Set to 75% (PCM of hw:CARD=UACDemoV10)")


def test_the_level_the_user_sets_is_put_on_the_card_and_said_at_once(app):
    app.starts()
    assert until(lambda: app.the_card_is_at() == 75)
    app.amixer_takes(0.3)
    app.the_user_sets(40)
    assert app.changed == [40] and app.the_card_is_at() == 75, "whoever asked is answered before the card is set"
    assert until(lambda: app.the_card_is_at() == 40)


def test_the_level_holds_over_a_restart(app):
    app.starts().the_user_sets(35)
    assert until(lambda: app.kept() == 35)
    app.starts()
    assert app.state.volume == 35
    assert until(lambda: app.the_card_was_asked()[-2:] == ["-D hw:CARD=UACDemoV10 sset PCM 35%"] * 2)


@pytest.mark.parametrize("asked, held", [(-20, 0), (0, 0), (100, 100), (250, 100), (62.4, 62), ("45", 45)])
def test_a_level_is_a_whole_number_from_nothing_to_a_hundred(app, asked, held):
    app.starts().the_user_sets(asked)
    assert app.changed == [held]
    assert until(lambda: app.the_card_is_at() == held and app.kept() == held)


def test_dragged_across_the_card_gets_where_the_finger_stopped_not_every_level_on_the_way(app):
    app.starts()
    assert until(lambda: app.the_card_is_at() == 75)
    app.amixer_takes(0.2)
    for level in range(70, 15, -5):
        app.the_user_sets(level)
    assert app.changed == list(range(70, 15, -5)), "the screen is told each"
    assert until(lambda: app.the_card_is_at() == 20 and app.kept() == 20)
    assert len(app.the_card_was_asked()) <= 4, "amixer was not run for each of the eleven"


def test_the_level_the_card_has_already_is_not_set_again(app):
    app.starts().the_user_sets(50)
    assert until(lambda: app.the_card_is_at() == 50)
    asked = len(app.the_card_was_asked())
    app.the_user_sets(50)
    time.sleep(0.3)
    assert len(app.the_card_was_asked()) == asked and app.changed == [50, 50]


def test_a_card_that_calls_its_volume_something_else_is_asked_by_that_name_from_then_on(app):
    app.the_card_has_no("PCM")
    app.starts()
    assert until(lambda: app.the_card_is_at() == 75)
    app.the_user_sets(60)
    assert until(lambda: app.the_card_is_at() == 60)
    assert app.the_card_was_asked() == ["-D hw:CARD=UACDemoV10 sset Speaker 75%",
                                        "-D hw:CARD=UACDemoV10 sset Speaker 60%"]
    assert app.log_has("(Speaker of hw:CARD=UACDemoV10)")


def test_a_card_whose_volume_cannot_be_set_is_in_the_log_and_the_level_is_kept_all_the_same(app):
    app.the_card_has_no("PCM", "Speaker", "Master")
    app.starts().the_user_sets(30)
    assert until(lambda: app.kept() == 30)
    assert app.the_card_was_asked() == []
    assert app.log_has("[volume] The volume of hw:CARD=UACDemoV10 could not be set to 30%: "
                       "amixer took none of PCM, Speaker, Master")


def test_without_amixer_the_app_goes_on_and_the_log_says_so(app, monkeypatch, tmp_path):
    monkeypatch.setenv("PATH", str(tmp_path / "nothing here"))
    app.starts().the_user_sets(30)
    assert app.changed == [30] and until(lambda: app.kept() == 30)
    assert app.log_has("[volume] The volume of hw:CARD=UACDemoV10 could not be set to 30%: there is no amixer here")


def test_amixer_is_started_without_the_apps_process_being_copied(app, monkeypatch):
    """Copying it (a fork) holds every thread of the app up for as long as it takes, the one that draws the
    screen too, and it takes longer the more the app has loaded. Here a fork fails."""
    import subprocess

    def fork(*_, **__):
        raise AssertionError("the app's process was copied to start a program")

    monkeypatch.setattr(subprocess, "_fork_exec", fork)      # what subprocess starts a program with when it forks
    app.starts().the_user_sets(45)
    assert until(lambda: app.the_card_is_at() == 45)
    assert app.the_card_was_asked() == ["-D hw:CARD=UACDemoV10 sset PCM 75%", "-D hw:CARD=UACDemoV10 sset PCM 45%"]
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


def test_one_place_sets_the_cards_volume_when_the_app_runs():
    """The speaker used to set it when it started, to the config's level,
    which would undo what the user had set."""
    speaker = (REPO / "aura" / "speech" / "speaker.py").read_text()
    assert "amixer" not in speaker and "TTS_VOLUME" not in speaker
    app = (REPO / "aura" / "aura.py").read_text()
    assert re.search(r"speaker = Speaker\(\)\n +Volume\(\)", app)


def test_the_boot_brings_its_sounds_back_to_the_level_the_user_set():
    """It fades its music in and out on the card's volume control, and
    leaves the card at the level it takes for the app's."""
    boot = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    assert "TTS_VOLUME" not in boot and boot.count("vol_pct = state.volume\n") == 6
    assert len(re.findall(r"vol_pct = ", boot)) == 6
