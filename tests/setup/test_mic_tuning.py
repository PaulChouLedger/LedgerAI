"""Tests for boot/tune_xvf3800.py, which sends the microphone its settings at boot.

No microphone is needed. Seeed's `xvf_host`, `lsusb` and `arecord` are
replaced by stand-ins that record what the script asked for.

Limit: this shows which commands the script sends and when it gives up. It
does not show that the microphone accepts them; that needs the hardware.
"""

import importlib.util
import stat
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "boot" / "tune_xvf3800.py"

FAKES = {
    # Answers the way the real tool does: the command name, then the values.
    "xvf_host": """
echo "$*" >> "$FAKE_STATE/sent.log"
if [ -e "$FAKE_STATE/no_permission" ]; then
  echo "Error  : Failed to open device. Ensure adequate permissions if using Linux," >&2
  exit 255
fi
echo "Device (USB)::device_init() -- Found device VID: 10374 PID: 26 interface: 3"
if [ "$1" = GPO_READ_VALUES ]; then echo "GPO_READ_VALUES 0 0 0 1 0"; else echo "$1 1"; fi
""",
    "lsusb": """
echo "lsusb $*" >> "$FAKE_STATE/asked.log"
[ -e "$FAKE_STATE/microphone_plugged_in" ]
""",
    "arecord": """
echo "card 1: Array [reSpeaker XVF3800 4-Mic Array], device 0: USB Audio [USB Audio]"
""",
}


class ItsOwnClock:
    """What the script has in place of the `time` module: its sleeps are noted and not slept, and the rest
    is the module's. The process's `time.sleep` is left alone. Replaced there, every sleep of every thread
    alive in the process went into the script's list: on 14 December a test found 21,475 sleeps of 0.001 to
    0.05 s beside its own thirty, a thread an earlier test of the same run had left behind."""

    def __init__(self, sleep):
        self.sleep = sleep

    def __getattr__(self, name):
        return getattr(time, name)


class Tuner:
    """The tuning script, loaded with its tool and the system's commands replaced."""

    def __init__(self, tmp: Path, monkeypatch):
        self.state = tmp / "state"
        self.bin = tmp / "bin"
        for folder in (self.state, self.bin):
            folder.mkdir()
        for name, body in FAKES.items():
            path = self.bin / name
            path.write_text("#!/bin/bash\n" + body.lstrip("\n"))
            path.chmod(path.stat().st_mode | stat.S_IEXEC)
        (self.state / "microphone_plugged_in").touch()

        spec = importlib.util.spec_from_file_location("tune_xvf3800", SCRIPT)
        self.module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.module)
        self.slept = []
        monkeypatch.setattr(self.module, "XVF_HOST_PATH", str(self.bin / "xvf_host"))
        monkeypatch.setattr(self.module, "STAMP", str(self.state / "stamp"))
        monkeypatch.setattr(self.module, "time", ItsOwnClock(self.slept.append))
        monkeypatch.setenv("PATH", f"{self.bin}:/usr/bin:/bin")
        monkeypatch.setenv("FAKE_STATE", str(self.state))
        self.monkeypatch = monkeypatch

    def run(self, *args: str) -> int:
        self.monkeypatch.setattr(sys, "argv", [str(SCRIPT), *args])
        return self.module.main()

    def sent(self) -> list[str]:
        log = self.state / "sent.log"
        return log.read_text().splitlines() if log.exists() else []


@pytest.fixture
def tuner(tmp_path, monkeypatch):
    return Tuner(tmp_path, monkeypatch)


def test_default_restarts_the_microphone_then_unmutes_and_tunes_it(tuner):
    assert tuner.run() == 0
    sent = tuner.sent()
    # Restart first: everything sent before it would be lost.
    assert sent[:4] == ["REBOOT 1", "GPO_WRITE_VALUE 30 0", "GPO_WRITE_VALUE 31 0", "GPO_READ_VALUES"]
    # The gain is held. PP_AGCTIME 0.1 is not sent: the microphone refuses it
    # (the range is 0.5 to 4). The control is switched off before the gain is set.
    assert sent[4:8] == ["AEC_HPFONOFF 1", "PP_AGCONOFF 0", "PP_AGCGAIN 2", "PP_ECHOONOFF 1"]
    # Then the LEDs go off, and nothing else is sent.
    assert set(sent[10:]) == {"LED_EFFECT 0", "LED_BRIGHTNESS 0", "LED_COLOR 0x000000", "LED_SPEED 1"}
    assert sent[-1] == "LED_BRIGHTNESS 0"


def test_the_unit_asks_for_the_default_preset(tuner):
    assert tuner.run() == 0
    by_default = tuner.sent()
    (tuner.state / "sent.log").unlink()
    (tuner.state / "stamp").unlink()
    unit = (REPO / "setup" / "units" / "xvf3800-tuning.service.in").read_text()
    assert "boot/tune_xvf3800.py agc_20_ec\n" in unit
    assert tuner.run("agc_20_ec") == 0
    assert tuner.sent() == by_default


def test_show_reads_the_settings_and_changes_nothing(tuner, capsys):
    assert tuner.run("show") == 0
    sent = tuner.sent()
    assert sent == ["AEC_HPFONOFF", "PP_AGCONOFF", "PP_AGCGAIN", "PP_AGCDESIREDLEVEL",
                    "PP_AGCMAXGAIN", "PP_AGCTIME", "PP_ECHOONOFF"]
    shown = capsys.readouterr().out
    assert "PP_AGCONOFF 1" in shown
    assert "device_init" not in shown


def test_apply_sends_the_settings_without_restarting_the_microphone(tuner):
    assert tuner.run("apply") == 0
    sent = tuner.sent()
    assert "REBOOT 1" not in sent
    assert "PP_AGCONOFF 0" in sent and "PP_AGCGAIN 2" in sent
    assert "PP_AGCTIME 0.1" not in sent


def test_a_start_soon_after_a_send_does_not_restart_the_microphone(tuner, capsys):
    assert tuner.run() == 0
    sent = tuner.sent()
    assert tuner.run() == 0
    assert tuner.sent() == sent
    assert "not sent again" in capsys.readouterr().out


def test_reset_switches_the_processing_off(tuner):
    assert tuner.run("reset") == 0
    assert tuner.sent()[-3:] == ["AEC_HPFONOFF 0", "PP_AGCONOFF 0", "PP_ECHOONOFF 0"]


def test_an_unknown_preset_sends_nothing(tuner, capsys):
    assert tuner.run("louder") == 1
    assert tuner.sent() == []
    assert "Unknown preset: louder" in capsys.readouterr().out


def test_without_the_tool_it_says_how_to_install_it(tuner, capsys):
    (tuner.bin / "xvf_host").unlink()
    assert tuner.run() == 1
    assert "setup/install_board.sh --stage system" in capsys.readouterr().out


def test_without_a_microphone_it_waits_then_gives_up_and_sends_nothing(tuner, capsys):
    (tuner.state / "microphone_plugged_in").unlink()
    assert tuner.run() == 1
    assert tuner.sent() == []
    # One look a second, for as long as the setting says.
    asked = (tuner.state / "asked.log").read_text().splitlines()
    assert asked == ["lsusb -d 2886:"] * tuner.module.USB_WAIT_S
    assert tuner.slept == [1] * tuner.module.USB_WAIT_S
    assert "No microphone on USB" in capsys.readouterr().out


def test_the_sleeps_counted_are_the_tunings_own(tuner):
    """Somebody else's thread sleeps while the tuning waits for a microphone: its sleeps are slept, and are
    not in the tuning's list."""
    (tuner.state / "microphone_plugged_in").unlink()
    stop = threading.Event()
    slept_by_another = []

    def another():
        while not stop.is_set():
            time.sleep(0.001)
            slept_by_another.append(0.001)

    thread = threading.Thread(target=another, daemon=True)
    thread.start()
    try:
        assert tuner.run() == 1
    finally:
        stop.set()
        thread.join(timeout=5)
    assert slept_by_another, "the other thread slept meanwhile"
    assert tuner.slept == [1] * tuner.module.USB_WAIT_S
    assert time.sleep.__self__ is time, "the process's own sleep is what it was"


def test_a_microphone_that_comes_back_is_sent_its_settings_without_a_restart(tuner):
    """Unplugged, then plugged back: the settings go out, and the microphone is not restarted."""
    (tuner.state / "microphone_plugged_in").unlink()
    looks = {"n": 0}

    def sleep(seconds):
        # The watch looks every 2 s, and so does the wait after the microphone
        # is seen. The third of those is after the settings have been sent.
        if seconds != 2:
            return
        looks["n"] += 1
        if looks["n"] == 1:
            (tuner.state / "microphone_plugged_in").touch()
        if looks["n"] >= 3:
            raise KeyboardInterrupt

    tuner.monkeypatch.setattr(tuner.module.time, "sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        tuner.module.watch()
    sent = tuner.sent()
    assert "REBOOT 1" not in sent
    assert "PP_AGCONOFF 0" in sent and "PP_AGCGAIN 2" in sent


def test_a_microphone_that_comes_back_just_after_a_send_is_left_alone(tuner):
    assert tuner.run("apply") == 0
    sent = tuner.sent()
    (tuner.state / "sent.log").unlink()
    (tuner.state / "microphone_plugged_in").unlink()

    looks = {"n": 0}

    def sleep(seconds):
        if seconds != 2:
            return
        looks["n"] += 1
        if looks["n"] == 1:
            (tuner.state / "microphone_plugged_in").touch()
        if looks["n"] >= 3:
            raise KeyboardInterrupt

    tuner.monkeypatch.setattr(tuner.module.time, "sleep", sleep)
    with pytest.raises(KeyboardInterrupt):
        tuner.module.watch()
    assert tuner.sent() == []
    assert sent  # the earlier apply is what the stamp remembers


def test_each_start_of_the_app_sends_the_settings_and_the_app_watches():
    script = (REPO / "boot" / "start_aura.sh").read_text()
    assert 'tune_xvf3800.py" agc_20_ec' in script
    app = (REPO / "aura" / "aura.py").read_text()
    assert "target=module.watch" in app


def test_a_microphone_that_refuses_every_command_is_a_failure(tuner, capsys):
    """What a missing udev rule looks like: the tool cannot open the USB device."""
    tuner.state.joinpath("no_permission").touch()
    assert tuner.run() == 1
    assert "did not accept its settings" in capsys.readouterr().out
