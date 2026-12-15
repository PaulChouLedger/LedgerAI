"""The boot (aura/boot/orchestrator.py): the models are loaded and nobody is asked anything.

The orchestrator's own run loop is run for real, on its thread. Stood in for: the models and
the voice (modules that only note what they are asked), the boot's loudspeaker (BootMic: it
notes each call), the music player and the volume control.

Whether she is then locked is not the boot's: the lock (aura/boot/lock.py, test_lock.py) is
the app's, from when she has started, and the same after she has slept. Until 14 December,
08:18, the boot itself waited to hear the user's voice; these tests hold that it no longer
opens the microphone, whatever the switch says.

Limit: nothing here shows the boot on a board.
"""

import ast
import importlib
import sys
import threading
import time
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
APP_MODULES = ("boot.orchestrator", "boot.voice_capture", "core.bus", "core.state", "device.health",
               "speech.whisper_engine", "llm.engine", "speech.speaker")


class Engine:
    """Stands in for the Whisper or LLM engine: loaded once `load` has run, which waits for `may_load`."""

    def __init__(self):
        self.loaded, self.may_load = False, threading.Event()
        self.may_load.set()

    def load(self):
        self.may_load.wait(10)
        self.loaded = True
        return True


class Mic:
    """Stands in for BootMic: notes each call."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append(name)
            return {"wait_for_mic": True}.get(name)     # the microphone is there
        return call

    def used_the_microphone(self):
        return [call for call in self.calls if call in ("wait_for_mic", "capture_utterance", "drain_echo", "open", "close")]


class Music:
    """Stands in for the music player's process: playing until stopped."""

    def poll(self):
        return None


class Boot:
    """One boot: the orchestrator with its stand-ins, and what was seen of it."""

    def __init__(self, monkeypatch, tmp_path, enabled: bool = True):
        monkeypatch.syspath_prepend(str(REPO / "aura"))
        for name in APP_MODULES:
            monkeypatch.delitem(sys.modules, name, raising=False)

        self.whisper, self.llm = Engine(), Engine()
        self.phases, self.events, self.spoken = [], [], []
        ready = threading.Event()
        ready.set()

        def synth(text, style, path):
            self.spoken.append(text)
            Path(path).write_bytes(b"sound")
            return 1.0

        stand_ins = {
            "speech.whisper_engine": types.SimpleNamespace(whisper_engine=self.whisper),
            "llm.engine": types.SimpleNamespace(llm_engine=self.llm),
            "speech.speaker": types.SimpleNamespace(
                warm_local_tts_background=lambda: None, _local_tts_ready=ready,
                voice=types.SimpleNamespace(is_running=lambda: True), _synth_to_file=synth),
        }
        for name, module in stand_ins.items():
            monkeypatch.setitem(sys.modules, name, module)
            # "import speech.speaker as x" takes the module from its package, where a test that ran
            # before in this process has left the real one: the boot then waited for a voice nobody starts.
            package, _, part = name.rpartition(".")
            if package in sys.modules:
                monkeypatch.setattr(sys.modules[package], part, module, raising=False)

        # The switch says whether the app has a lock (aura.py). The boot is the same either way.
        monkeypatch.setattr(importlib.import_module("core.config"), "VOICE_ENROLLMENT_ENABLED", enabled)
        self.module = importlib.import_module("boot.orchestrator")
        monkeypatch.setattr(self.module, "BootMic", Mic)
        # The intro line's sound is kept from one start to the next: not in the repo's data.
        monkeypatch.setattr(self.module, "KEPT_SOUNDS_DIR", tmp_path / "kept_sounds")
        real_sleep = time.sleep
        monkeypatch.setattr(self.module.time, "sleep", lambda seconds: real_sleep(min(seconds, 0.02)))
        # What the boot keeps of the user goes in the settings: not in the repo's.
        monkeypatch.setattr(sys.modules["core.state"], "SETTINGS_FILE", tmp_path / "app_settings.json")
        self.state = self.module.state

        bus = self.module.bus
        bus.on("boot.phase", lambda phase="", **kw: self.phases.append(phase))
        bus.on("boot.complete", lambda **kw: self.events.append("complete"))
        self._bus = bus

        self.orchestrator = orchestrator = self.module.BootOrchestrator()
        self.mic = orchestrator._mic
        for hardware in ("_stop_music", "_duck_music", "_unduck_music", "_alsa_set_vol"):
            monkeypatch.setattr(orchestrator, hardware, lambda *args, **kwargs: None)
        monkeypatch.setattr(orchestrator, "_start_music", lambda: setattr(orchestrator, "_music_proc", Music()))

    def run(self, wait: float = 5.0) -> bool:
        """Start the boot; True if it completed within `wait` seconds."""
        self.orchestrator.start()
        return self.completed(wait)

    def completed(self, wait: float) -> bool:
        return self.until(lambda: self.events, wait)

    def until(self, happened, wait: float = 3.0) -> bool:
        deadline = time.time() + wait
        while time.time() < deadline and not happened():
            time.sleep(0.01)
        return bool(happened())

    def close(self):
        self.whisper.may_load.set()
        self.llm.may_load.set()
        # The boot's own threads, and then the one it starts for the next start's line: that one
        # keeps a sound, and must have done so while this test's folder is still where it keeps it.
        for names in (("boot-orch", "engine-load", "tts-warmup"), ("boot-next-intro",)):
            for thread in threading.enumerate():
                if thread.name in names:
                    thread.join(5)
        self._bus.clear()


@pytest.fixture
def boot(monkeypatch, tmp_path):
    boots = []

    def make(**settings) -> Boot:
        boots.append(Boot(monkeypatch, tmp_path, **settings))
        return boots[-1]

    yield make
    for made in boots:
        made.close()


def test_the_lock_is_switched_on_and_the_household_service_is_not():
    config = ast.parse((REPO / "aura" / "core" / "config.py").read_text())
    values = {node.targets[0].id: node.value.value for node in config.body
              if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)}
    assert values["VOICE_ENROLLMENT_ENABLED"] is True
    assert values["HOUSEHOLD_SERVICE_ENABLED"] is False


# --- The boot asks nobody anything, with the switch on or off ----------------------------

@pytest.mark.parametrize("enabled", [True, False])
def test_the_boot_asks_nobody_anything_and_completes(boot, enabled):
    off = boot(enabled=enabled)
    assert off.run()
    assert off.mic.used_the_microphone() == [], "the microphone is the listener's, from when she has started"
    assert set(off.phases) == {"WAITING_SERVICES", "COMPLETE"} and off.phases[-1] == "COMPLETE"
    assert off.whisper.loaded and off.llm.loaded


def lines_made(boot) -> tuple[list, list]:
    """What the voice was asked for in that boot: the intro lines (this start's when none was kept,
    and the next start's, which is made on a thread of its own), and the welcome."""
    from boot.conversation_engine import STARTING
    for thread in threading.enumerate():
        if thread.name == "boot-next-intro":
            thread.join(5)
    return [text for text in boot.spoken if text in STARTING], [text for text in boot.spoken if text not in STARTING]


def test_the_intro_line_and_the_welcome_are_still_there(boot):
    """Both are lines of a list, made by the voice: the recorded welcomes are the old voice, and
    there are none on a board. Making the welcome costs the boot the time the voice takes, about
    half a second."""
    off = boot()
    assert off.run()
    assert "play_prompt" in off.mic.calls, "the intro line is spoken during the boot screen"
    assert off.orchestrator._welcome_wav == "/tmp/aura_welcome.wav"
    from boot.conversation_engine import WELCOME_GUEST
    intros, welcomes = lines_made(off)
    assert len(welcomes) == 1 and welcomes[0] in WELCOME_GUEST
    assert len(intros) == len(set(intros)) == 2, "this start's, and another for the next start"


def test_nothing_is_said_while_the_models_load_but_the_intro(boot):
    off = boot()
    off.whisper.may_load.clear()
    assert not off.run(wait=0.5), "the boot waits for Whisper"
    off.whisper.may_load.set()
    assert off.completed(5.0)
    assert off.mic.used_the_microphone() == []
    assert off.mic.calls.count("play_prompt") == 1, "only the intro line was spoken"


def test_the_boot_screen_stays_until_the_llm_has_loaded(boot):
    off = boot()
    off.llm.may_load.clear()
    assert not off.run(wait=0.5), "listening before the LLM can answer"
    assert off.whisper.loaded and "COMPLETE" not in off.phases
    off.llm.may_load.set()
    assert off.completed(5.0)


def test_a_tap_on_the_boot_screen_does_not_end_it_before_the_llm_has_loaded(boot):
    """On the board a tap during the boot brought the watch face up 40 s
    before the LLM had loaded."""
    off = boot()
    off.llm.may_load.clear()
    assert not off.run(wait=0.3)
    off.module.bus.emit("boot.skip")
    assert not off.completed(0.5), "listening before the LLM can answer"
    off.llm.may_load.set()
    assert off.completed(5.0)


def test_an_llm_that_never_loads_holds_the_boot_until_it_is_given_up(boot, monkeypatch):
    """Not for the minute after which the boot used to say she had started (tests/aura/test_boot_waits.py)."""
    off = boot()
    monkeypatch.setattr(off.module, "BOOT_SERVICE_TIMEOUT_S", 0.2)
    monkeypatch.setattr(off.module, "MODELS_GIVEN_UP_AFTER_S", 1.0)
    off.llm.may_load.clear()
    assert not off.run(wait=0.6), "the boot waits on after the time a start should take"
    assert off.completed(5.0)
    assert not off.llm.loaded


def test_the_boot_plays_no_recording_of_a_line_and_does_not_know_the_lock(boot):
    on = boot()
    assert on.run()
    intros, welcomes = lines_made(on)
    assert on.mic.calls.count("play_prompt") == len(welcomes) == 1 and len(intros) == 2, \
        "the intro was made by the voice; the welcome is the speaker's to play, and the other intro is the next start's"
    for file in ("orchestrator.py", "conversation_engine.py", "voice_capture.py", "lock.py"):
        source = (REPO / "aura" / "boot" / file).read_text()
        assert "boot_prompts" not in source and "BOOT_PROMPTS_DIR" not in source and "filler" not in source, file
    assert not (REPO / "aura" / "boot" / "prompts.py").exists()
    tree = ast.parse((REPO / "aura" / "boot" / "orchestrator.py").read_text())
    imported = {node.module for node in ast.walk(tree) if isinstance(node, ast.ImportFrom)}
    assert not imported & {"boot.lock", "boot.enrollment", "boot.passcode", "boot.voice_lock", "speech.listener"}


def test_the_users_name_is_not_in_the_boots_log(boot, capsys):
    """Seen on the Orin NX, 14 December: [boot] Synthesizing welcome: "Hey, <the name>. ..."."""
    named = boot()
    named.state.active_user_name = "Elena Marsh"
    assert named.run()
    assert any("Elena Marsh" in text for text in named.spoken), "she says it"
    log = capsys.readouterr().out
    assert "Elena" not in log and "Marsh" not in log and '[boot] Synthesizing welcome: "H' in log and "<name>" in log


def test_the_phases_of_a_boot_are_three(boot):
    """A screen that showed "locked" at a phase of the boot waits for nothing now: the lock says it ("lock.state")."""
    module = boot().module
    assert [phase.name for phase in module.Phase] == ["INIT", "WAITING_SERVICES", "COMPLETE"]

