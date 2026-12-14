"""Her first line is said as the boot's screen appears (aura/boot/orchestrator.py).

The user at the Orin NX, 14 December: "initial greeting plays long after UI starts, it needs to play
as soon as UI initial boot shows up". By the board's log the line was given to the loudspeaker 3.1 s
after the screen was shown: the voice's program had to start, the whole line was made, and the music
that had been started meanwhile was faded out. The line's sound is now kept from one start to the
next and given to the loudspeaker before anything else; the music begins when she has said it.

The boot is run for real, to its end. The stand-ins are the two models, the voice (it notes what it
is asked to make and writes a short sound), the boot's player of a line (it notes when it was given
one and takes as long as the line is said to last), the music (noted when it is started and ended)
and the loudspeaker's card (open from a moment the test chooses).
"""

from __future__ import annotations

import importlib
import re
import sys
import threading
import time
import types
import wave
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
APP_MODULES = ("boot.orchestrator", "boot.voice_capture", "core.bus", "core.state", "device.health",
               "speech.whisper_engine", "llm.engine", "speech.speaker", "speech.voicelines", "speech.loudspeaker")

LINE_LASTS_S = 0.3


class Engine:
    """Stands in for Whisper or the LLM: loaded when asked, and notes when."""
    loaded, loaded_at = False, None

    def load(self):
        self.loaded, self.loaded_at = True, time.monotonic()
        return True


class Start:
    """One start of the app's boot, and what happened in it, in order: ("given", file) when a line
    was given to the loudspeaker, ("made", words) when the voice was asked for a sound, "music" and
    "music ended"."""

    def __init__(self, monkeypatch, tmp_path, voice_started: bool = True, card_opens_after: float = 0.0,
                 made_of: str = "0123456789abcdef"):
        monkeypatch.syspath_prepend(str(REPO / "aura"))
        for name in APP_MODULES:
            monkeypatch.delitem(sys.modules, name, raising=False)
        self.happened: list = []
        self.at: dict = {}
        self.voice_started = threading.Event()
        if voice_started:
            self.voice_started.set()
        self.began = began = time.monotonic()
        start = self

        def note(what) -> None:
            self.happened.append(what)
            self.at.setdefault(what[0] if isinstance(what, tuple) else what, time.monotonic() - began)

        def synth(text, style, path):
            note(("made", text))
            with wave.open(str(path), "wb") as file:
                file.setnchannels(1), file.setsampwidth(2), file.setframerate(24000)
                file.writeframes(bytes(2 * 2400))
            return 400.0

        class Card:
            """The loudspeaker's card: open from `card_opens_after` on."""

            def open_for(self) -> float:
                return max(0.0, time.monotonic() - began - card_opens_after)

            def wait_until_open(self, for_s: float = 0.0, within_s: float = 0.0) -> bool:
                until = time.monotonic() + within_s
                while not (self.open_for() > 0.0 and self.open_for() >= for_s):
                    if time.monotonic() >= until:
                        return False
                    time.sleep(0.01)
                return True

        class Player:
            """Stands in for BootMic: a line takes LINE_LASTS_S to say."""

            def play_prompt(self, path):
                note(("given", Path(path).name))
                start.given_bytes = Path(path).read_bytes()

            def wait_for_prompt(self, timeout=15.0):
                time.sleep(LINE_LASTS_S)

            def __getattr__(self, name):
                return lambda *args, **kwargs: None

        stand_ins = {
            "speech.whisper_engine": types.SimpleNamespace(whisper_engine=Engine()),
            "llm.engine": types.SimpleNamespace(llm_engine=Engine()),
            "speech.speaker": types.SimpleNamespace(
                warm_local_tts_background=lambda: None, _local_tts_ready=self.voice_started,
                voice=types.SimpleNamespace(is_running=lambda: True), _synth_to_file=synth),
            "speech.voicelines": types.SimpleNamespace(
                random_voiceline=lambda category: (f"/x/{category}.wav", "Hi.", "warm"),
                category_size=lambda category: 1),
            "speech.loudspeaker": types.SimpleNamespace(loudspeaker=Card()),
        }
        for name, module in stand_ins.items():
            monkeypatch.setitem(sys.modules, name, module)
            package, _, part = name.rpartition(".")     # "import speech.speaker as x" asks the package
            if package in sys.modules:
                monkeypatch.setattr(sys.modules[package], part, module, raising=False)

        self.module = module = importlib.import_module("boot.orchestrator")
        monkeypatch.setattr(module, "BootMic", Player)
        monkeypatch.setattr(module, "KEPT_SOUNDS_DIR", tmp_path / "kept_sounds")
        monkeypatch.setattr(module, "CARD_OPEN_FOR_S", 0.05)
        monkeypatch.setattr(module, "intro_made_of", lambda: made_of)
        monkeypatch.setattr(sys.modules["core.state"], "SETTINGS_FILE", tmp_path / "app_settings.json")
        self.kept_dir = tmp_path / "kept_sounds"
        self.done = threading.Event()
        self._bus = module.bus
        self._bus.on("boot.complete", lambda **kw: self.done.set())

        self.boot = boot = module.BootOrchestrator()
        monkeypatch.setattr(boot, "_alsa_set_vol", lambda *args, **kwargs: None)
        monkeypatch.setattr(boot, "_start_music", lambda: note("music"))
        monkeypatch.setattr(boot, "_unduck_music", lambda: note("music"))
        monkeypatch.setattr(boot, "_duck_music", lambda: note("music ended"))
        monkeypatch.setattr(boot, "_stop_music", lambda: None)

    def runs(self, to_its_end: bool = True) -> "Start":
        self.boot.start()
        if to_its_end:
            assert self.done.wait(10), "the boot did not complete"
        return self

    def until(self, what: str, wait: float = 5.0) -> None:
        deadline = time.monotonic() + wait
        while what not in self.at:
            assert time.monotonic() < deadline, f"{what} did not happen: {self.happened}"
            time.sleep(0.005)

    def kept(self) -> list[str]:
        return sorted(file.name for file in self.kept_dir.glob("*")) if self.kept_dir.is_dir() else []

    def made(self) -> list[str]:
        """What the voice was asked for that is the intro line."""
        return [what[1] for what in self.happened if isinstance(what, tuple) and what[0] == "made"
                and what[1] == self.module.INTRO_TEXT]

    def close(self) -> None:
        self.voice_started.set()
        for thread in threading.enumerate():
            if thread.name in ("boot-orch", "engine-load", "tts-warmup", "boot-intro"):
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


def log(capsys) -> list[str]:
    return [line for line in capsys.readouterr().out.splitlines() if "intro line" in line]


# --- A start that has the line's sound kept ----------------------------------------------

def test_a_first_start_has_the_voice_make_the_line_and_keeps_it(start, capsys):
    first = start().runs()
    assert first.made() == [first.module.INTRO_TEXT]
    assert first.kept() == ["boot_intro_0123456789abcdef.wav"]
    order = [what if isinstance(what, str) else what[0] for what in first.happened]
    assert order[:5] == ["music", "made", "music ended", "given", "music"], \
        "as before: the music until the line is made, the line alone, the music again"
    assert "made now, in 0.4 s; it is kept for the next start" in log(capsys)[-1]


def test_the_next_start_says_the_line_before_the_voice_has_started_and_before_the_music(start):
    start().runs().close()
    again = start(voice_started=False).runs(to_its_end=False)
    again.until("given")
    assert again.happened == [("given", "boot_intro_0123456789abcdef.wav")], \
        "the line is the first thing the boot does: nothing was made, and no music was started before it"
    assert again.at["given"] < 2.0 and not again.voice_started.is_set()
    again.voice_started.set()                   # the voice's program has started: the boot goes on
    assert again.done.wait(10)
    assert again.made() == [], "the voice was not asked for the line again"


def test_the_sound_that_is_given_is_the_one_the_voice_made(start):
    first = start().runs()
    made = first.given_bytes
    first.close()
    again = start().runs()
    assert again.given_bytes == made and len(made) > 44


def test_the_music_begins_when_she_has_said_the_line(start):
    start().runs().close()
    again = start().runs()
    order = [what if isinstance(what, str) else what[0] for what in again.happened]
    assert order[:2] == ["given", "music"] and "music ended" not in order and again.made() == []
    assert again.at["music"] - again.at["given"] >= LINE_LASTS_S - 0.02, "the line is heard alone"


def test_the_models_are_loaded_while_she_says_it(start):
    start().runs().close()
    again = start()
    engines = [sys.modules["speech.whisper_engine"].whisper_engine, sys.modules["llm.engine"].llm_engine]
    again.runs()
    said_by = again.began + again.at["music"]   # the music begins when the line has been said
    assert all(engine.loaded_at < said_by - LINE_LASTS_S / 2 for engine in engines), "the load waited for the line"


# --- When what is kept is of no use ------------------------------------------------------

def test_another_voice_or_other_words_have_the_line_made_again_and_the_old_sound_dropped(start):
    start().runs().close()
    other = start(made_of="fedcba9876543210").runs()
    assert other.made() == [other.module.INTRO_TEXT]
    assert other.kept() == ["boot_intro_fedcba9876543210.wav"], "one sound is kept, of the voice she has"


@pytest.mark.parametrize("left", [b"", b"half a file", None])
def test_a_kept_file_that_is_not_a_sound_is_made_again(start, capsys, left):
    first = start().runs()
    kept = first.kept_dir / first.kept()[0]
    if left is None:
        with wave.open(str(kept), "wb") as file:                # a sound with nothing in it
            file.setnchannels(1), file.setsampwidth(2), file.setframerate(24000)
    else:
        kept.write_bytes(left)
    first.close()
    capsys.readouterr()
    again = start().runs()
    assert again.made() == [again.module.INTRO_TEXT]
    assert any("is made again" in line for line in log(capsys))
    with wave.open(str(kept)) as file:
        assert file.getnframes() > 0, "and what is kept now is the sound"


def test_a_voice_that_is_not_installed_has_the_line_made_and_not_kept(start, capsys, monkeypatch):
    first = start()

    def cannot():
        raise FileNotFoundError("models/pocket-tts/model.safetensors")

    monkeypatch.setattr(first.module, "intro_made_of", cannot)
    first.runs()
    assert first.made() == [first.module.INTRO_TEXT] and first.kept() == []
    assert any("is not kept from one start to the next" in line for line in log(capsys))


def test_nothing_of_a_line_half_kept_is_left_for_the_next_start(start):
    """The sound is written beside its place and put there whole."""
    source = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    keeping = source[source.index("def _keep_the_intro"):source.index("# Service polling")]
    assert "os.replace(beside, kept)" in keeping and 'with_suffix(".new")' in keeping
    first = start().runs()
    assert not [name for name in first.kept() if name.endswith(".new")]


# --- The loudspeaker's card --------------------------------------------------------------

def test_the_line_waits_until_the_loudspeakers_card_is_open(start, capsys):
    """Somebody else's for a moment at a start: PulseAudio kept it for five seconds on the Orin NX."""
    start().runs().close()
    capsys.readouterr()
    again = start(card_opens_after=0.6).runs()
    assert again.at["given"] >= 0.6 + 0.05 - 0.02, "given when the card had been open as long as it takes to be loud"
    said = log(capsys)[-1]
    waited = re.search(r"its card had been open for \d\.\d s, which the line waited (\d\.\d) s for", said)
    assert waited and float(waited.group(1)) >= 0.6, said


def test_a_card_that_does_not_open_holds_neither_the_line_nor_the_boot(start, capsys, monkeypatch):
    start().runs().close()
    capsys.readouterr()
    again = start(card_opens_after=3600)
    monkeypatch.setattr(again.module, "CARD_PATIENCE_S", 0.3)
    again.runs()
    assert 0.3 <= again.at["given"] < 3.0
    assert re.search(r"its card was still not open after \d\.\d s, and the line may not be heard", log(capsys)[-1])


def test_the_log_says_when_the_line_was_given_to_the_loudspeaker(start, capsys):
    """So the next start can be read: the [memlog] line of the screen counts from the same moment."""
    start().runs().close()
    capsys.readouterr()
    start().runs()
    said = log(capsys)
    assert len(said) == 1 and re.fullmatch(
        r"\[boot\] The intro line was given to the loudspeaker \d+\.\d s after the app's start "
        r"\(kept from an earlier start\); its card had been open for \d+\.\d s", said[0]), said


def test_the_line_asks_for_a_card_that_has_been_open_long_enough_to_be_loud():
    """It brings its loudness up over the first second: 7 to 15 dB short at 0.2 to 0.4 s, 1 to 3 dB at 0.7 to 1 s."""
    sys.path.insert(0, str(REPO / "aura"))
    try:
        module = importlib.import_module("boot.orchestrator")
        assert 0.7 <= module.CARD_OPEN_FOR_S <= 1.0
        assert module.CARD_PATIENCE_S >= 6.0, "PulseAudio keeps a card for five seconds"
    finally:
        sys.path.remove(str(REPO / "aura"))


def test_the_card_is_opened_before_the_screen_is_made():
    """Making the screen takes half a second: the card has been open that long when it appears."""
    app = (REPO / "aura" / "aura.py").read_text()
    assert app.index("loudspeaker.keep_awake()") < app.index("Screen(") < app.index("orchestrator.start()")


# --- What the sound is made of -----------------------------------------------------------

@pytest.fixture
def made_of(monkeypatch, tmp_path):
    """The real intro_made_of, with a voice of this test's own."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("boot.orchestrator", "speech.voice"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    voice = importlib.import_module("speech.voice")
    files = {"VOICE_FILE": tmp_path / "olga.safetensors", "MODEL_CONFIG": tmp_path / "pocket-tts.yaml",
             "PROGRAM": tmp_path / "tts" / "pocket-tts"}
    (tmp_path / "tts").mkdir()
    for name, file in files.items():
        file.write_bytes(name.encode() * 10)
        monkeypatch.setattr(voice, name, file)
    monkeypatch.setattr(voice, "VOICE_DIR", tmp_path / "tts")
    for name in voice.MODEL_FILES:
        (tmp_path / "tts" / name).write_bytes(b"model" * 10)
    module = importlib.import_module("boot.orchestrator")
    return types.SimpleNamespace(module=module, voice=voice, files=files, model=tmp_path / "tts" / voice.MODEL_FILES[0])


def test_the_same_words_in_the_same_voice_are_kept_under_the_same_name(made_of):
    name = made_of.module.intro_made_of()
    assert re.fullmatch(r"[0-9a-f]{16}", name) and made_of.module.intro_made_of() == name


def test_another_voice_is_another_name_though_its_file_is_as_large(made_of):
    """A voice made again is a file of the same size."""
    was = made_of.module.intro_made_of()
    made_of.files["VOICE_FILE"].write_bytes(b"OTHER_FILE" * 10)
    assert made_of.files["VOICE_FILE"].stat().st_size == 100 and made_of.module.intro_made_of() != was


def test_other_words_another_model_or_other_settings_are_another_name(made_of, monkeypatch):
    names = {made_of.module.intro_made_of()}
    monkeypatch.setattr(made_of.module, "INTRO_TEXT", "Hello. I'm starting.")
    names.add(made_of.module.intro_made_of())
    made_of.model.write_bytes(b"a larger model" * 10)
    names.add(made_of.module.intro_made_of())
    made_of.files["MODEL_CONFIG"].write_text("temperature: 0.5")
    names.add(made_of.module.intro_made_of())
    monkeypatch.setattr(made_of.voice, "EIGHT_BIT", not made_of.voice.EIGHT_BIT)
    names.add(made_of.module.intro_made_of())
    assert len(names) == 5


def test_the_code_that_makes_words_into_speech_is_part_of_the_name():
    """A change to how she sounds (speech/speaker.py) has the line made again at the next start."""
    source = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    naming = source[source.index("def intro_made_of"):source.index("def _since_the_app_began")]
    for file in ('"speaker.py"', '"voice.py"', '"in_words.py"'):
        assert file in naming


def test_a_voice_that_is_missing_has_no_name(made_of):
    made_of.model.unlink()
    with pytest.raises(OSError):
        made_of.module.intro_made_of()


def test_what_a_device_keeps_of_its_voice_is_not_in_git():
    ignored = (REPO / ".gitignore").read_text().splitlines()
    assert "data/kept_sounds/" in ignored
