"""The voice lock at the start, and its switch (VOICE_ENROLLMENT_ENABLED, core/config.py).

The boot orchestrator's own run loop is run for real, on its thread, and with
the switch on so is the lock (boot/voice_lock.py). Stood in for: the models
and the voice (modules that only note what they are asked), the boot
microphone and loudspeaker (BootMic: it hears what a test gives it to hear),
the music player, the volume control, Whisper's transcript, and the model that
tells voices apart (a recording here says whose it is).

What the lock says and does step by step is in test_voice_lock.py; these are
about the boot: that she is not started before the user's voice is heard, and
is with the switch off as she was.

Limit: nothing here shows the boot on a board, and no voice was told from
another here.
"""

import ast
import importlib
import queue
import sys
import threading
import time
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
APP_MODULES = ("boot.orchestrator", "boot.voice_capture", "boot.voice_lock", "boot.enrollment", "core.bus",
               "core.state", "device.health", "speech.whisper_engine", "llm.engine", "speech.speaker",
               "speech.voicelines", "speech.listener")
THE_USER, SOMEBODY_ELSE = 0.1, 0.2      # a recording is three seconds of one number, which says whose voice it is


def said_by(who: float, seconds: float = 3.0) -> np.ndarray:
    return np.full(int(16000 * seconds), who, dtype=np.float32)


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
    """Stands in for BootMic: notes each call, and hears what a test has it hear (`heard`), else nobody."""

    def __init__(self):
        self.calls, self.heard = [], queue.Queue()

    def __getattr__(self, name):
        def call(*args, **kwargs):
            self.calls.append(name)
            return {"wait_for_mic": True}.get(name)     # the microphone is there
        return call

    def capture_utterance(self, **_how):
        self.calls.append("capture_utterance")
        try:
            return self.heard.get(timeout=0.02)
        except queue.Empty:
            return None

    def used_the_microphone(self):
        return [call for call in self.calls if call in ("wait_for_mic", "capture_utterance", "drain_echo")]


class Voices:
    """Stands in for VoiceEnrollment: a recording of THE_USER is the voice she learned."""

    def __init__(self, learned: bool, loads: bool):
        self.learned, self.loads, self.enrolled, self.compared = learned, loads, [], []

    def is_first_boot(self):
        return not self.learned

    def warm_up(self):
        if not self.loads:
            raise ImportError("libtorch_cpu.so: undefined symbol: sbgemm_")
        return 0.1

    def speech_seconds(self, audio, sr):
        return len(audio) / sr

    def compare(self, audio, sr):
        hers = float(audio[0]) == np.float32(THE_USER)
        self.compared.append(hers)
        return types.SimpleNamespace(user_id="u1" if hers else None, score=0.9 if hers else 0.2, speech_s=len(audio) / sr)

    def enroll(self, name, audio, sr, more=()):
        self.enrolled.append((name, 1 + len(more)))
        self.learned = True
        return "u1"


class Music:
    """Stands in for the music player's process: playing until stopped."""

    def poll(self):
        return None


class Boot:
    """One boot: the orchestrator with its stand-ins, and what was seen of it."""

    def __init__(self, monkeypatch, tmp_path, enabled: bool, profiles: bool = False, loads: bool = True):
        monkeypatch.syspath_prepend(str(REPO / "aura"))
        for name in APP_MODULES:
            monkeypatch.delitem(sys.modules, name, raising=False)

        self.whisper, self.llm = Engine(), Engine()
        self.voices = Voices(learned=profiles, loads=loads)
        self.phases, self.events, self.spoken, self.transcripts = [], [], [], []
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
            "speech.voicelines": types.SimpleNamespace(
                random_voiceline=lambda category: (f"/x/{category}.wav", "Hi.", "warm"),
                category_size=lambda category: 1),
            "speech.listener": types.SimpleNamespace(
                transcribe=lambda audio, rate: (self.transcripts.pop(0) if self.transcripts else "", 0.0, 0.0)),
            "boot.enrollment": types.SimpleNamespace(VoiceEnrollment=lambda: self.voices),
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
        # What the boot keeps of the user goes in the settings: not in the repo's.
        monkeypatch.setattr(sys.modules["core.state"], "SETTINGS_FILE", tmp_path / "app_settings.json")
        self.state = self.module.state

        bus = self.module.bus
        bus.on("boot.phase", lambda phase="", **kw: self.phases.append(phase))
        bus.on("boot.complete", lambda **kw: self.events.append("complete"))
        self.unlocked = []
        bus.on("boot.unlocked", lambda **said: self.unlocked.append(said))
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

    def hears(self, who: float, seconds: float = 3.0) -> None:
        self.mic.heard.put(said_by(who, seconds))

    def lines_of(self, kind: str) -> list:
        """What she said of that kind (one without the name in it)."""
        from boot.conversation_engine import LINES
        return [text for text in self.spoken if text in LINES[kind][0]]

    def close(self):
        self.whisper.may_load.set()
        self.llm.may_load.set()
        self.voices.loads = True
        self.orchestrator._lock_stop.set()  # a boot left locked is ended, not opened
        for thread in threading.enumerate():
            if thread.name in ("boot-orch", "engine-load", "tts-warmup", "voice-lock-warm"):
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


def test_the_voice_lock_is_switched_on_and_the_household_service_is_not():
    config = ast.parse((REPO / "aura" / "core" / "config.py").read_text())
    values = {node.targets[0].id: node.value.value for node in config.body
              if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)}
    assert values["VOICE_ENROLLMENT_ENABLED"] is True
    assert values["HOUSEHOLD_SERVICE_ENABLED"] is False


# --- With the switch off: as she was ----------------------------------------------------

@pytest.mark.parametrize("profiles", [False, True])
def test_with_it_off_the_boot_asks_nobody_anything_and_completes(boot, profiles):
    off = boot(enabled=False, profiles=profiles)
    assert off.run()
    assert off.voices.compared == [] and off.voices.enrolled == [] and off.unlocked == []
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
    from boot.conversation_engine import WELCOME_GUEST
    assert off.spoken[-1] in WELCOME_GUEST and len(off.spoken) == 2
    assert off.orchestrator._enrolled_this_boot is False, "so the welcome is the one for someone she knows or a guest"


def test_with_it_off_nothing_is_said_while_the_models_load_but_the_intro(boot):
    off = boot(enabled=False)
    off.whisper.may_load.clear()
    assert not off.run(wait=0.5), "the boot waits for Whisper"
    off.whisper.may_load.set()
    assert off.completed(5.0)
    assert off.mic.used_the_microphone() == []
    assert off.mic.calls.count("play_prompt") == 1, "only the intro line was spoken"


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


def test_with_it_off_an_llm_that_never_loads_holds_the_boot_only_for_the_timeout(boot, monkeypatch):
    off = boot(enabled=False)
    monkeypatch.setattr(off.module, "BOOT_SERVICE_TIMEOUT_S", 0.3)
    off.llm.may_load.clear()
    assert off.run(wait=5.0)
    assert not off.llm.loaded


# --- With it on, and a voice learned: locked until that voice is heard -------------------

def test_she_is_not_started_until_the_users_voice_is_heard(boot):
    on = boot(enabled=True, profiles=True)
    assert not on.run(wait=0.6), "nobody has spoken"
    assert on.whisper.loaded and on.llm.loaded, "the models were not what she waited for"
    assert "LOCKED" in on.phases and "COMPLETE" not in on.phases and on.unlocked == []
    assert len(on.lines_of("unlock_ask")) == 1, "she asks once, and then listens in silence"

    on.hears(THE_USER)
    assert on.completed(5.0)
    assert on.unlocked == [{"enrolled": False, "score": 0.9}]
    assert on.phases.index("LOCKED") < on.phases.index("UNLOCKED") < on.phases.index("COMPLETE")
    assert on.orchestrator.opened.user_id == on.state.active_user_id == "u1"
    assert on.mic.calls.index("close") > on.mic.calls.index("capture_utterance"), "the microphone is the listener's now"


def test_a_voice_that_is_not_the_users_does_not_start_her_and_is_not_learned(boot):
    on = boot(enabled=True, profiles=True)
    on.hears(SOMEBODY_ELSE)
    assert not on.run(wait=0.6)
    assert on.voices.compared == [False] and on.voices.enrolled == []
    assert len(on.lines_of("not_known")) == 1 and on.unlocked == []
    on.hears(THE_USER)
    assert on.completed(5.0)


def test_a_tap_on_the_boot_screen_does_not_open_her(boot):
    on = boot(enabled=True, profiles=True)
    assert not on.run(wait=0.3)
    on.module.bus.emit("boot.skip")
    assert not on.completed(0.5) and on.unlocked == []
    source = "".join(path.read_text() for path in (REPO / "aura").rglob("*.py"))
    assert "boot.skip" not in source, "nothing in the app says it or listens for it"


def test_no_wait_runs_out_and_opens_her(boot, monkeypatch):
    on = boot(enabled=True, profiles=True)
    monkeypatch.setattr(on.module, "BOOT_SERVICE_TIMEOUT_S", 0.2)
    assert not on.run(wait=1.0), "the limit is for the models, and is not counted while she is locked"
    on.hears(THE_USER)
    assert on.completed(5.0)


def test_without_the_model_that_tells_voices_apart_she_stays_locked_and_says_why(boot, capsys):
    """resemblyzer is on a board when the install could get it, and is not checked for (it is on the
    optional list). Imported before torch it fails as here, on the Orin NX."""
    on = boot(enabled=True, profiles=True, loads=False)
    on.hears(THE_USER)
    assert not on.run(wait=0.6)
    assert on.voices.compared == [] and on.unlocked == []
    said = capsys.readouterr().out
    assert said.count("[boot] The voice lock cannot be used, and she stays locked: ImportError: libtorch_cpu.so") == 1


def test_the_models_load_while_she_is_locked_and_she_starts_only_when_they_have(boot):
    on = boot(enabled=True, profiles=True)
    on.llm.may_load.clear()
    on.hears(THE_USER)
    assert not on.run(wait=0.6), "listening before the LLM can answer"
    assert on.unlocked == [{"enrolled": False, "score": 0.9}], "she did not wait for the LLM to hear the user"
    on.llm.may_load.set()
    assert on.completed(5.0)


def test_what_is_typed_as_the_users_name_is_not_changed_by_her_voice(boot):
    on = boot(enabled=True, profiles=True)
    on.state.active_user_name = "Elena Marsh"
    on.hears(THE_USER)
    assert on.run()
    assert on.state.active_user_name == "Elena Marsh"
    from boot.conversation_engine import WELCOME_RETURNING
    assert on.spoken[-1] in [text.format(name="Elena Marsh") for text in WELCOME_RETURNING]


def test_the_boot_plays_no_recording_of_a_line(boot):
    on = boot(enabled=True, profiles=True)
    on.hears(SOMEBODY_ELSE)
    on.hears(THE_USER)
    assert on.run()
    assert on.mic.calls.count("play_prompt") == len(on.spoken) - 1 == 3, \
        "the intro, the ask and the answer to the other voice were made by the voice; the welcome is the speaker's to play"
    for file in ("orchestrator.py", "voice_lock.py", "conversation_engine.py", "voice_capture.py"):
        source = (REPO / "aura" / "boot" / file).read_text()
        assert "boot_prompts" not in source and "BOOT_PROMPTS_DIR" not in source and "filler" not in source, file
    assert not (REPO / "aura" / "boot" / "prompts.py").exists()


# --- With it on, and no voice learned: a new device learns one ---------------------------

def test_a_new_device_learns_the_first_voice_and_starts(boot):
    on = boot(enabled=True, profiles=False)
    on.transcripts += ["My name is Elena Marsh.", "Yes."]
    for _ in range(5):                      # the name, that it is right, and three things told her
        on.hears(THE_USER, seconds=4.0)
    assert on.run()
    assert on.voices.enrolled == [("Elena Marsh", 3)]
    assert on.unlocked == [{"enrolled": True, "score": None}]
    assert on.state.active_user_name == "Elena Marsh" and on.state.active_user_id == "u1"
    assert on.orchestrator._enrolled_this_boot is True
    from boot.conversation_engine import WELCOME_FIRST_TIME
    assert on.spoken[-1] in [text.format(name="Elena Marsh") for text in WELCOME_FIRST_TIME]
    assert [phase for phase in on.phases if phase in ("ASK_NAME", "ENROLLMENT", "UNLOCKED", "COMPLETE")] == \
        ["ASK_NAME", "ENROLLMENT", "UNLOCKED", "COMPLETE"]


def test_a_new_device_with_nobody_in_the_room_waits(boot):
    on = boot(enabled=True, profiles=False)
    assert not on.run(wait=0.6)
    assert on.voices.enrolled == [] and len(on.lines_of("name_ask")) == 1, "she asked once"


def test_a_new_device_asks_for_the_name_only_when_whisper_can_hear_it(boot):
    on = boot(enabled=True, profiles=False)
    on.whisper.may_load.clear()
    assert not on.run(wait=0.5)
    assert on.lines_of("name_ask") == [] and "capture_utterance" not in on.mic.calls
    on.whisper.may_load.set()
    assert on.until(lambda: on.lines_of("name_ask")) and len(on.lines_of("name_ask")) == 1
