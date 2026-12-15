"""She has not started until both models are loaded (aura/boot/orchestrator.py, aura/boot/without.py).

Seen on the Orin NX, 14 December, 19:51, the disk leaving two reads unanswered for thirty seconds
each while Whisper was read:

    19:52:40 [boot] Service timeout — proceeding anyway
    19:52:40 [boot] Complete (66.8s)
    19:52:47 [lock] Opened by her voice                     (her welcome is said)
    19:52:54 [whisper_engine] Model not loaded!             (his words after the welcome: lost)
    19:53:01 [whisper_engine] Model loaded in 82.4s
    19:53:05 [llm_client] LLM is not loaded; no reply       (heard, not answered)
    19:53:11 [llm_engine] Model loaded in 3.8s

The user at the puck: "looks lie models were not loaded until later, no response after
trasncription initially".

The boot is run for real, to its end. The stand-ins are the two models (a load is held back, or
fails as the engines' own do: it says so and returns), the voice (it notes what it is asked to
make), the boot's player of a line and the music.
"""

from __future__ import annotations

import ast
import importlib
import sys
import threading
import time
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
APP_MODULES = ("boot.orchestrator", "boot.without", "boot.voice_capture", "core.bus", "core.state", "device.health",
               "speech.whisper_engine", "llm.engine", "speech.speaker")


class Engine:
    """Stands in for Whisper or the LLM. Its load waits for `may_load`, and then loads it, or
    fails the way the engines do: `fails` returns False, `raises` raises."""

    def __init__(self):
        self.loaded, self.loaded_at, self.over_at = False, None, None
        self.may_load = threading.Event()
        self.may_load.set()
        self.fails = self.raises = False

    def load(self):
        self.may_load.wait(20)
        self.over_at = time.monotonic()
        if self.raises:
            raise RuntimeError("no such file")
        if self.fails:
            return False
        self.loaded, self.loaded_at = True, time.monotonic()
        return True


class Start:
    """One start of the boot: what the voice was asked to make, what was given to the loudspeaker,
    and what the bus said, each with when."""

    def __init__(self, monkeypatch, tmp_path, voice_cannot_make: tuple = ()):
        monkeypatch.syspath_prepend(str(REPO / "aura"))
        for name in APP_MODULES:
            monkeypatch.delitem(sys.modules, name, raising=False)
        self.whisper, self.llm = Engine(), Engine()
        self.made: list[str] = []           # every line the voice was asked for, in order
        self.given: list[str] = []          # the words of every line given to the loudspeaker by the boot itself
        self.music: list[str] = []
        self.said: list[tuple] = []         # (event, what it said) of the boot's, in order
        self.completed_at = None
        ready = threading.Event()
        ready.set()
        self.words_of = words_of = {}       # the words of the sound in each file the voice wrote

        def synth(text, style, path):
            if text in voice_cannot_make:
                raise RuntimeError("the voice's program has ended")
            self.made.append(text)
            words_of[str(path)] = text
            Path(path).write_bytes(b"sound")
            return 1.0

        start = self

        class Player:
            def play_prompt(self, path):
                start.given.append(words_of.get(str(path), str(path)))

            def __getattr__(self, name):
                return lambda *args, **kwargs: None

        stand_ins = {
            "speech.whisper_engine": types.SimpleNamespace(whisper_engine=self.whisper),
            "llm.engine": types.SimpleNamespace(llm_engine=self.llm),
            "speech.speaker": types.SimpleNamespace(
                warm_local_tts_background=lambda: None, _local_tts_ready=ready,
                voice=types.SimpleNamespace(is_running=lambda: True), _synth_to_file=synth),
        }
        for name, module in stand_ins.items():
            monkeypatch.setitem(sys.modules, name, module)
            package, _, part = name.rpartition(".")     # "import speech.speaker as x" asks the package
            if package in sys.modules:
                monkeypatch.setattr(sys.modules[package], part, module, raising=False)

        self.module = module = importlib.import_module("boot.orchestrator")
        self.without = importlib.import_module("boot.without")
        monkeypatch.setattr(module, "BootMic", Player)
        monkeypatch.setattr(module, "KEPT_SOUNDS_DIR", tmp_path / "kept_sounds")
        monkeypatch.setattr(module, "CARD_OPEN_FOR_S", 0.0)
        monkeypatch.setattr(module, "CARD_PATIENCE_S", 0.0)
        monkeypatch.setattr(module, "voice_made_of", lambda: "0123456789abcdef")
        monkeypatch.setattr(sys.modules["core.state"], "SETTINGS_FILE", tmp_path / "app_settings.json")
        self._bus = bus = module.bus
        for event in ("boot.service_up", "boot.late", "boot.complete"):
            bus.on(event, lambda event=event, **said: self._heard(event, said))

        self.boot = boot = module.BootOrchestrator()
        monkeypatch.setattr(boot, "_alsa_set_vol", lambda *args, **kwargs: None)
        monkeypatch.setattr(boot, "_start_music", lambda: self.music.append("begun"))
        monkeypatch.setattr(boot, "_unduck_music", lambda: self.music.append("back"))
        monkeypatch.setattr(boot, "_duck_music", lambda: self.music.append("away"))
        monkeypatch.setattr(boot, "_stop_music", lambda: None)
        self.limits = lambda late, given_up: (monkeypatch.setattr(module, "BOOT_SERVICE_TIMEOUT_S", late),
                                              monkeypatch.setattr(module, "MODELS_GIVEN_UP_AFTER_S", given_up))

    def _heard(self, event: str, said: dict) -> None:
        self.said.append((event, said))
        if event == "boot.complete":
            self.completed_at = time.monotonic()

    def runs(self) -> "Start":
        self.boot.start()
        return self

    def completes(self, within: float = 8.0) -> bool:
        deadline = time.monotonic() + within
        while self.completed_at is None and time.monotonic() < deadline:
            time.sleep(0.005)
        return self.completed_at is not None

    def complete(self) -> dict:
        """What boot.complete said."""
        return next(said for event, said in self.said if event == "boot.complete")

    def welcome(self) -> str:
        """The words of the sound the app is to say when the boot is over."""
        return self.words_of[self.boot._welcome_wav]

    def lines(self, name: str) -> tuple:
        return tuple(getattr(importlib.import_module("boot.conversation_engine"), name))

    def close(self) -> None:
        self.whisper.may_load.set()
        self.llm.may_load.set()
        for names in (("boot-orch", "engine-load", "tts-warmup", "boot-intro"), ("boot-next-intro",)):
            for thread in threading.enumerate():
                if thread.name in names:
                    thread.join(5)
        self._bus.clear()


@pytest.fixture
def start(monkeypatch, tmp_path):
    starts = []

    def make(**how) -> Start:
        starts.append(Start(monkeypatch, tmp_path, **how))
        return starts[-1]

    yield make
    for made in starts:
        made.close()


# --- A model that is late ---------------------------------------------------------------

@pytest.mark.parametrize("late", ["whisper", "llm"])
def test_a_model_that_is_still_being_loaded_is_waited_for_past_the_time_a_start_should_take(start, late):
    """The minute after which the boot used to go on is 0.3 s here, and the model takes a second."""
    one = start()
    one.limits(0.3, 60.0)
    getattr(one, late).may_load.clear()
    one.runs()
    assert not one.completes(within=1.0), "she said she had started with a model still being loaded"
    assert getattr(one, late).loaded is False
    getattr(one, late).may_load.set()
    assert one.completes()
    assert one.complete() == {}, "a start as it should be names nothing"
    assert one.whisper.loaded and one.llm.loaded and one.boot.without == []
    assert one.completed_at >= max(one.whisper.loaded_at, one.llm.loaded_at)
    assert one.welcome() in one.lines("WELCOME_GUEST"), "and she welcomes the user as at any start"


def test_she_says_once_that_it_is_taking_long_and_the_music_gives_way_to_it(start):
    one = start()
    one.limits(0.2, 60.0)
    one.llm.may_load.clear()
    one.runs()
    deadline = time.monotonic() + 5
    while one.without.TAKING_LONG not in one.given and time.monotonic() < deadline:
        time.sleep(0.01)
    time.sleep(0.6)                 # twice the time a start should take, over again
    assert one.given.count(one.without.TAKING_LONG) == 1, one.given
    assert [said for event, said in one.said if event == "boot.late"] == [{"names": ["llm"]}], "and the screen may be told"
    assert one.music == ["begun", "away", "back", "away", "back"], "for her first line, and for this one"
    assert not one.completes(within=0.1)
    one.llm.may_load.set()
    assert one.completes() and one.complete() == {}


def test_a_start_that_takes_no_longer_than_it_should_says_nothing_of_it(start):
    one = start().runs()
    assert one.completes()
    assert one.without.TAKING_LONG not in one.made and not [event for event, _ in one.said if event == "boot.late"]
    assert all(line not in one.made for line in one.without.LINES)


def test_the_boot_goes_on_the_moment_the_last_model_is_loaded(start):
    """It used to look every two seconds: a start waited up to two seconds for a model that was there."""
    one = start()
    one.llm.may_load.clear()
    one.runs()
    time.sleep(0.7)                 # the intro has been said, and the boot is waiting
    one.llm.may_load.set()
    assert one.completes()
    assert one.completed_at - one.llm.loaded_at < 0.8, "the welcome is made in that time, and no more"


def test_a_line_that_cannot_be_said_does_not_end_the_wait(start, capsys):
    """The voice does not make it: the line is left out, the log says so, and the model is still waited for."""
    one = start(voice_cannot_make=("This is taking me longer than usual. I am still getting ready.",))
    one.limits(0.2, 60.0)
    one.llm.may_load.clear()
    one.runs()
    assert not one.completes(within=0.9)
    assert one.without.TAKING_LONG not in one.given and [event for event, _ in one.said if event == "boot.late"] == ["boot.late"]
    assert "[boot] Not said, the voice did not make it" in capsys.readouterr().out
    one.llm.may_load.set()
    assert one.completes() and one.complete() == {}


# --- A model that could not be loaded, and one that never is ---------------------------

@pytest.mark.parametrize("which, how", [("whisper", "fails"), ("whisper", "raises"), ("llm", "fails"), ("llm", "raises")])
def test_a_model_that_could_not_be_loaded_is_not_waited_for_and_she_says_what_is_wrong(start, which, how, capsys):
    """Its load is over at once and says why. The wait is not the minute, and not the ten."""
    one = start()
    setattr(getattr(one, which), how, True)
    began = time.monotonic()
    one.runs()
    assert one.completes(within=4.0), "a load that failed was waited for"
    assert time.monotonic() - began < 4.0
    assert one.complete() == {"without": [which]} and one.boot.without == [which]
    other = one.llm if which == "whisper" else one.whisper
    assert other.loaded, "the other model is loaded all the same"
    expected = one.without.CANNOT_HEAR if which == "whisper" else one.without.CANNOT_ANSWER
    assert one.welcome() == expected, "in place of her welcome"
    assert not set(one.made) & set(one.lines("WELCOME_GUEST")), "she does not welcome him as if nothing were wrong"
    assert [said["name"] for event, said in one.said if event == "boot.service_up" and said["name"] != "voice"] == \
        [other is one.whisper and "whisper" or "llm"], "the screen is not told that it is loaded"
    assert f"[boot] Not loaded: {which}" in capsys.readouterr().out


def test_with_neither_model_she_says_that_she_cannot_hear(start):
    one = start()
    one.whisper.fails = one.llm.fails = True
    assert one.runs().completes(within=4.0)
    assert one.complete() == {"without": ["whisper", "llm"]}
    assert one.welcome() == one.without.CANNOT_HEAR


def test_a_model_that_is_never_loaded_is_given_up_and_she_says_what_is_wrong(start, capsys):
    one = start()
    one.limits(0.2, 0.9)
    one.llm.may_load.clear()
    began = time.monotonic()
    one.runs()
    assert not one.completes(within=0.6)
    assert one.completes(within=5.0)
    assert time.monotonic() - began >= 0.9
    assert one.complete() == {"without": ["llm"]}
    assert one.given.count(one.without.TAKING_LONG) == 1 and one.welcome() == one.without.CANNOT_ANSWER
    assert "[boot] Still not loaded after" in capsys.readouterr().out


def test_the_time_a_load_may_take_is_more_than_any_has_taken_and_less_than_the_guard_gives_a_pack():
    orchestrator = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    values = {node.targets[0].id: node.value.value for node in ast.parse(orchestrator).body
              if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)}
    config = {node.targets[0].id: node.value.value for node in ast.parse((REPO / "aura" / "core" / "config.py").read_text()).body
              if isinstance(node, ast.Assign) and isinstance(node.value, ast.Constant)}
    guard = (REPO / "setup" / "update_guard.sh").read_text()
    assert 'within="${4:-900}"' in guard
    assert 82.4 * 2 < values["MODELS_GIVEN_UP_AFTER_S"] < 900 - 120, "the guard looks every two minutes"
    assert config["BOOT_SERVICE_TIMEOUT_S"] < values["MODELS_GIVEN_UP_AFTER_S"]
    assert "proceeding anyway" not in orchestrator


# --- The app, with a start that has not got a model ------------------------------------

def test_a_start_without_a_model_is_not_counted_as_a_finished_one_and_is_not_welcomed():
    """aura.py is read, not run. A pack whose start is not marked is put back by the guard
    (tests/aura/test_update.py: "a start that does not finish")."""
    app = (REPO / "aura" / "aura.py").read_text()
    on_complete = next(node for node in ast.walk(ast.parse(app))
                       if isinstance(node, ast.FunctionDef) and node.name == "_on_boot_complete")
    assert [argument.arg for argument in on_complete.args.args] == ["without"], "what boot.complete names"

    def calls(nodes) -> set:
        return {ast.unparse(node.func) for part in nodes for node in ast.walk(part) if isinstance(node, ast.Call)}

    branches = [node for node in ast.walk(on_complete) if isinstance(node, ast.If) and ast.unparse(node.test) == "without"]
    marks = [node for node in branches if "mark_booted" in calls(node.orelse)]
    assert len(marks) == 1 and "mark_booted" not in calls(marks[0].body), "only a start with both models is marked"
    assert sum(ast.unparse(node.func) == "mark_booted" for node in ast.walk(on_complete) if isinstance(node, ast.Call)) == 1
    # Whoever she is spoken to by is told, from the moment she listens.
    assert "Without(speaker)" in app and app.index("Without(speaker)") < app.index("listener.start()")
    # What she says first is what is wrong, and it is not a greeting to be replied to.
    welcome = next(node for node in ast.walk(on_complete) if isinstance(node, ast.FunctionDef) and node.name == "_welcome")
    wrong = [node for node in ast.walk(welcome) if isinstance(node, ast.If) and ast.unparse(node.test) == "without"]
    assert len(wrong) == 1 and "said_of" in calls(wrong[0].body), "the voice makes it when the boot did not"
    assert "write_greeting" in calls(wrong[0].orelse) and "write_greeting" not in calls(wrong[0].body)
    greeted = [node for node in ast.walk(welcome) if isinstance(node, ast.If) and ast.unparse(node.test) == "not without"]
    assert len(greeted) == 1 and calls(greeted[0].body) == {"conversation.the_welcome"}
    assert sum(ast.unparse(node.func) == "conversation.the_welcome" for node in ast.walk(welcome) if isinstance(node, ast.Call)) == 1


# --- Spoken to while she cannot hear or cannot answer -----------------------------------

class Speaker:
    def __init__(self):
        self.said = []

    def enqueue(self, text):
        self.said.append(text)


@pytest.fixture
def spoken_to(monkeypatch):
    """`Without` with a speaker that notes what it is asked to say, models that are loaded or not
    as the test says, and a clock the test moves."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("boot.without", "core.bus", "device.health"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("boot.without")
    loaded = {"whisper": True, "llm": True}
    clock = [1000.0]
    speaker = Speaker()
    without = module.Without(speaker, loaded=lambda name: loaded[name], now=lambda: clock[0])
    yield types.SimpleNamespace(module=module, bus=module.bus, loaded=loaded, clock=clock, said=speaker.said)
    without.close()
    module.bus.clear()


def test_what_is_said_to_her_without_whisper_is_not_dropped_in_silence(spoken_to):
    spoken_to.loaded["whisper"] = False
    spoken_to.bus.emit("listener.state", state="listening")
    assert spoken_to.said == [], "not while he is still speaking"
    spoken_to.bus.emit("listener.state", state="transcribing")
    assert spoken_to.said == [spoken_to.module.CANNOT_HEAR]
    spoken_to.bus.emit("listener.state", state="waiting")
    assert len(spoken_to.said) == 1


def test_what_she_heard_and_cannot_answer_is_not_dropped_in_silence(spoken_to):
    spoken_to.loaded["llm"] = False
    spoken_to.bus.emit("listener.state", state="transcribing")
    assert spoken_to.said == [], "she hears"
    spoken_to.bus.emit("llm.error", error="LLM is not loaded")
    assert spoken_to.said == [spoken_to.module.CANNOT_ANSWER]


def test_with_both_models_loaded_nothing_is_said_whatever_went_wrong(spoken_to):
    """A reply that failed for another reason is not a start without a model."""
    spoken_to.bus.emit("listener.state", state="transcribing")
    spoken_to.bus.emit("llm.error", error="the model stopped")
    assert spoken_to.said == []


def test_a_model_that_was_loaded_after_all_ends_it(spoken_to):
    """One given up while it was still being loaded, and loaded a minute later."""
    spoken_to.loaded["whisper"] = False
    spoken_to.bus.emit("listener.state", state="transcribing")
    spoken_to.loaded["whisper"] = True
    spoken_to.clock[0] += 60
    spoken_to.bus.emit("listener.state", state="transcribing")
    assert len(spoken_to.said) == 1


def test_one_thing_said_to_her_is_told_once_and_the_next_again(spoken_to):
    spoken_to.loaded["llm"] = False
    spoken_to.bus.emit("llm.error")
    spoken_to.clock[0] += 1
    spoken_to.bus.emit("llm.error")
    assert len(spoken_to.said) == 1
    spoken_to.clock[0] += spoken_to.module.NOT_AGAIN_WITHIN_S
    spoken_to.bus.emit("llm.error")
    assert len(spoken_to.said) == 2


def test_what_she_says_of_a_start_names_what_she_cannot_do(spoken_to):
    module = spoken_to.module
    assert module.said_of([]) == "" and module.said_of(["voice"]) == ""
    assert module.said_of(["llm"]) == module.CANNOT_ANSWER
    assert module.said_of(["whisper"]) == module.said_of(["llm", "whisper"]) == module.CANNOT_HEAR
    assert "cannot hear" in module.CANNOT_HEAR and "cannot answer" in module.CANNOT_ANSWER and "can hear" in module.CANNOT_ANSWER


def test_every_line_is_one_the_voice_can_say_and_tells_him_what_to_do(spoken_to):
    """Whole sentences of plain words: nothing the voice would spell out, no name of a part he never
    heard of. The two that end a wait tell him the one thing he can do."""
    module = spoken_to.module
    assert len(set(module.LINES)) == 3
    for line in module.LINES:
        assert line[0].isupper() and line.endswith(".") and 6 <= len(line.split()) <= 24, line
        assert all(character.isalpha() or character in " ,.'" for character in line), line
        for word in ("Whisper", "LLM", "model", "error", "boot", "Aura"):
            assert word.lower() not in line.lower(), (word, line)
    for line in (module.CANNOT_HEAR, module.CANNOT_ANSWER):
        assert line.endswith("Please restart me from my screen.")
    assert "restart" not in module.TAKING_LONG.lower() and "still" in module.TAKING_LONG
