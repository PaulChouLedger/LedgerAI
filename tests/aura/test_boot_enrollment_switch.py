"""The switch for voice enrollment at boot (VOICE_ENROLLMENT_ENABLED, core/config.py).

The boot orchestrator's own run loop is run for real, on its thread. Stood in
for: the models and the voice (modules that only note what they are asked),
the boot microphone and loudspeaker (BootMic), the music player and the volume
control. The two enrollment conversations themselves (returning user, first
boot) are replaced by a note that they began; these tests are about whether
the boot starts them, not about what they say.

Limit: nothing here shows the boot on a board. How long the LLM takes to load
there, and so how long the boot screen stays, is not known yet.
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
APP_MODULES = ("boot.orchestrator", "boot.voice_capture", "boot.prompts", "boot.enrollment", "core.bus",
               "core.state", "device.health", "speech.whisper_engine", "llm.engine", "speech.speaker",
               "speech.voicelines", "speech.listener")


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
    """Stands in for BootMic: notes each call, hears nobody."""

    def __init__(self):
        self.calls = []

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append(name)
            return {"wait_for_mic": True}.get(name)     # the microphone is there; nobody answers
        return call

    def used_the_microphone(self):
        return [call for call in self.calls if call in ("wait_for_mic", "capture_utterance", "drain_echo")]


class Music:
    """Stands in for the music player's process: playing until stopped."""

    def poll(self):
        return None


class Boot:
    """One boot: the orchestrator with its stand-ins, and what was seen of it."""

    def __init__(self, monkeypatch, enabled: bool, profiles: bool = False):
        monkeypatch.syspath_prepend(str(REPO / "aura"))
        for name in APP_MODULES:
            monkeypatch.delitem(sys.modules, name, raising=False)

        self.whisper, self.llm = Engine(), Engine()
        self.enrollments_made, self.conversations, self.phases, self.events, self.spoken = [], [], [], [], []
        ready = threading.Event()
        ready.set()

        def voice_enrollment():
            self.enrollments_made.append(True)
            return types.SimpleNamespace(is_first_boot=lambda: not profiles)

        stand_ins = {
            "speech.whisper_engine": types.SimpleNamespace(whisper_engine=self.whisper),
            "llm.engine": types.SimpleNamespace(llm_engine=self.llm),
            "speech.speaker": types.SimpleNamespace(
                warm_local_tts_background=lambda: None, _local_tts_ready=ready,
                voice=types.SimpleNamespace(is_running=lambda: True),
                _synth_to_file=lambda text, style, path: self.spoken.append(text) or 1.0),
            "speech.voicelines": types.SimpleNamespace(
                random_voiceline=lambda category: (f"/x/{category}.wav", "Hi.", "warm"),
                category_size=lambda category: 1),
            "boot.enrollment": types.SimpleNamespace(VoiceEnrollment=voice_enrollment),
        }
        for name, module in stand_ins.items():
            monkeypatch.setitem(sys.modules, name, module)
            # "import speech.speaker as x" takes the module from its package, where a test that ran
            # before in this process has left the real one: the boot then waited for a voice nobody starts.
            package, _, part = name.rpartition(".")
            if package in sys.modules:
                monkeypatch.setattr(sys.modules[package], part, module, raising=False)

        self.module = importlib.import_module("boot.orchestrator")
        monkeypatch.setattr(self.module, "VOICE_ENROLLMENT_ENABLED", enabled)
        monkeypatch.setattr(self.module, "BootMic", Mic)
        real_sleep = time.sleep
        monkeypatch.setattr(self.module.time, "sleep", lambda seconds: real_sleep(min(seconds, 0.02)))

        bus = self.module.bus
        bus.on("boot.phase", lambda phase="", **kw: self.phases.append(phase))
        bus.on("boot.complete", lambda **kw: self.events.append("complete"))
        self._bus = bus

        self.orchestrator = orchestrator = self.module.BootOrchestrator()
        self.mic = orchestrator._mic
        orchestrator._filler_wavs = ["/x/filler_000.wav"]
        orchestrator._response_wavs = []
        for hardware in ("_stop_music", "_duck_music", "_unduck_music", "_alsa_set_vol"):
            monkeypatch.setattr(orchestrator, hardware, lambda *args, **kwargs: None)
        monkeypatch.setattr(orchestrator, "_start_music", lambda: setattr(orchestrator, "_music_proc", Music()))
        for conversation in ("_boot_returning_user", "_boot_first_time"):
            monkeypatch.setattr(orchestrator, conversation,
                                lambda enrollment, name=conversation: self.conversations.append(name))

    def run(self, wait: float = 5.0) -> bool:
        """Start the boot; True if it completed within `wait` seconds."""
        self.orchestrator.start()
        return self.completed(wait)

    def completed(self, wait: float) -> bool:
        deadline = time.time() + wait
        while time.time() < deadline and not self.events:
            time.sleep(0.01)
        return bool(self.events)

    def close(self):
        self.whisper.may_load.set()
        self.llm.may_load.set()
        for thread in threading.enumerate():
            if thread.name in ("boot-orch", "engine-load", "tts-warmup"):
                thread.join(5)
        self._bus.clear()


@pytest.fixture
def boot(monkeypatch):
    boots = []

    def make(**settings) -> Boot:
        boots.append(Boot(monkeypatch, **settings))
        return boots[-1]

    yield make
    for made in boots:
        made.close()


def test_voice_enrollment_is_off_unless_switched_on():
    config = ast.parse((REPO / "aura" / "core" / "config.py").read_text())
    values = {node.targets[0].id: node.value.value for node in config.body
              if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)}
    assert values["VOICE_ENROLLMENT_ENABLED"] is False
    assert values["HOUSEHOLD_SERVICE_ENABLED"] is False


@pytest.mark.parametrize("profiles", [False, True])
def test_with_it_off_the_boot_asks_nobody_anything_and_completes(boot, profiles):
    off = boot(enabled=False, profiles=profiles)
    assert off.run()
    assert off.conversations == [] and off.enrollments_made == []
    assert off.mic.used_the_microphone() == []
    assert set(off.phases) == {"WAITING_SERVICES", "COMPLETE"} and off.phases[-1] == "COMPLETE"
    assert off.whisper.loaded and off.llm.loaded


def test_with_it_off_the_intro_line_and_the_welcome_are_still_there(boot):
    """The intro line is the one that does not change. The welcome is a line of the list,
    made by the voice at this boot: the recorded welcomes are the old voice, and there are
    none on a board. Making it costs the boot the time the voice takes, about half a second."""
    off = boot(enabled=False)
    assert off.run()
    assert "play_prompt" in off.mic.calls, "the intro line is spoken during the boot screen"
    assert off.orchestrator._welcome_wav == "/tmp/aura_welcome.wav"
    from boot.conversation_engine import WELCOME_FIRST_TIME, WELCOME_GUEST, WELCOME_RETURNING
    from core.state import state
    name = state.active_user_name or "friend"
    if off.orchestrator._enrolled_this_boot:
        pool = WELCOME_FIRST_TIME
    elif name not in ("User", "friend"):
        pool = WELCOME_RETURNING
    else:
        pool = WELCOME_GUEST
    assert off.spoken[-1] in [line.format(name=name) for line in pool]
    assert off.orchestrator._enrolled_this_boot is False, "so the welcome is the one for someone she knows or a guest"


def test_with_it_off_no_questions_are_asked_while_the_models_load(boot):
    off = boot(enabled=False)
    off.whisper.may_load.clear()
    assert not off.run(wait=0.5), "the boot waits for Whisper"
    off.whisper.may_load.set()
    assert off.completed(5.0)
    assert off.mic.used_the_microphone() == []
    assert off.mic.calls.count("play_prompt") == 1, "only the intro line was spoken"


def test_with_it_on_questions_are_asked_while_the_models_load_and_the_replies_recorded(boot):
    on = boot(enabled=True)
    on.whisper.may_load.clear()
    assert not on.run(wait=0.5)
    on.whisper.may_load.set()
    assert on.completed(5.0)
    assert "capture_utterance" in on.mic.calls and on.mic.calls.count("play_prompt") >= 2


def test_with_it_off_the_boot_screen_stays_until_the_llm_has_loaded(boot):
    off = boot(enabled=False)
    off.llm.may_load.clear()
    assert not off.run(wait=0.5), "listening before the LLM can answer"
    assert off.whisper.loaded and "COMPLETE" not in off.phases
    off.llm.may_load.set()
    assert off.completed(5.0)


def test_with_it_off_a_tap_on_the_boot_screen_does_not_end_it_before_the_llm_has_loaded(boot):
    """On the board a tap during the boot brought the watch face up 40 s
    before the LLM had loaded."""
    off = boot(enabled=False)
    off.llm.may_load.clear()
    assert not off.run(wait=0.3)
    off.module.bus.emit("boot.skip")
    assert not off.completed(0.5), "listening before the LLM can answer"
    off.llm.may_load.set()
    assert off.completed(5.0)


def test_with_it_on_a_tap_on_the_boot_screen_skips_the_conversation(boot):
    on = boot(enabled=True, profiles=False)
    on.module.bus.emit("boot.skip")
    assert on.run()
    assert on.conversations == []


def test_with_it_off_an_llm_that_never_loads_holds_the_boot_only_for_the_timeout(boot, monkeypatch):
    off = boot(enabled=False)
    monkeypatch.setattr(off.module, "BOOT_SERVICE_TIMEOUT_S", 0.3)
    off.llm.may_load.clear()
    assert off.run(wait=5.0)
    assert not off.llm.loaded


@pytest.mark.parametrize("profiles, conversation", [(False, "_boot_first_time"), (True, "_boot_returning_user")])
def test_with_it_on_the_boot_starts_the_conversation_for_this_puck(boot, profiles, conversation):
    on = boot(enabled=True, profiles=profiles)
    assert on.run()
    assert on.conversations == [conversation] and on.enrollments_made == [True]
    assert "close" in on.mic.calls, "the boot microphone is released for the listener"


def test_with_it_on_the_boot_does_not_wait_for_the_llm(boot):
    on = boot(enabled=True)
    on.llm.may_load.clear()
    assert on.run(), "the LLM goes on loading while the user is spoken to"
    assert not on.llm.loaded
