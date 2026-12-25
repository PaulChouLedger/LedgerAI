"""Her first line is said as the boot's screen appears (aura/boot/orchestrator.py).

The user at the Orin NX, 14 December: "initial greeting plays long after UI starts, it needs to play
as soon as UI initial boot shows up". By the board's log the line was given to the loudspeaker 3.1 s
after the screen was shown: the voice's program had to start, the whole line was made, and the music
that had been started meanwhile was faded out. The line's sound is now kept from one start to the
next and given to the loudspeaker before anything else; the music begins when she has said it.

The same day: "initial greeting should be varied as well made with pocketTTS but as with other
promots, strict guardarails need to be in place so any greeting or promot generated makes sense. No
promot or greeting should be hardcoded or pre-recorded". The line is now one of a list, each held to
a test (boot/conversation_engine.py, "starting"), and another at every start: the voice makes the
next start's line once this start's has been said, and it is that sound which is kept.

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
               "speech.whisper_engine", "llm.engine", "speech.speaker", "speech.loudspeaker")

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
        self.lines = importlib.import_module("boot.conversation_engine")
        self.voice = made_of
        self.sounds: dict = {}                  # what the voice made of each line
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
                file.writeframes(bytes([sum(text.encode()) % 251]) * (2 * 2400))     # each line its own sound
            start.sounds[text] = Path(path).read_bytes()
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

            def wait_until_said(self, timeout=15.0):
                time.sleep(LINE_LASTS_S)

            def __getattr__(self, name):
                return lambda *args, **kwargs: None

        stand_ins = {
            "speech.whisper_engine": types.SimpleNamespace(whisper_engine=Engine()),
            "llm.engine": types.SimpleNamespace(llm_engine=Engine()),
            "speech.speaker": types.SimpleNamespace(
                warm_local_tts_background=lambda: None, _local_tts_ready=self.voice_started,
                voice=types.SimpleNamespace(is_running=lambda: True), _synth_to_file=synth),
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
        monkeypatch.setattr(module, "voice_made_of", lambda: made_of)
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
            self.next_is_made()
        return self

    def next_is_made(self) -> None:
        """The line for the start after this one has been made, or given up."""
        for thread in threading.enumerate():
            if thread.name == "boot-next-intro":
                thread.join(5)

    def name_of(self, words: str) -> str:
        """The file the sound of that line is kept in, in this start's voice."""
        return f"boot_intro_{self.module.intro_made_of(words, self.voice)}.wav"

    def said(self) -> str:
        """The line that was given to the loudspeaker, by the file it was given from or the sound it is."""
        given = [what[1] for what in self.happened if isinstance(what, tuple) and what[0] == "given"]
        assert len(given) == 1, self.happened
        of = {self.name_of(words): words for words in self.lines.STARTING}
        if given[0] in of:
            return of[given[0]]
        return next(words for words, sound in self.sounds.items() if sound == self.given_bytes)

    def until(self, what: str, wait: float = 5.0) -> None:
        deadline = time.monotonic() + wait
        while what not in self.at:
            assert time.monotonic() < deadline, f"{what} did not happen: {self.happened}"
            time.sleep(0.005)

    def kept(self) -> list[str]:
        return sorted(file.name for file in self.kept_dir.glob("*")) if self.kept_dir.is_dir() else []

    def made(self) -> list[str]:
        """What the voice was asked for that is an intro line."""
        return [what[1] for what in self.happened if isinstance(what, tuple) and what[0] == "made"
                and what[1] in self.lines.STARTING]

    def close(self) -> None:
        self.voice_started.set()
        # The boot's own threads, and then the one it starts for the next start's line: that one
        # keeps a sound, and must have done so while this test's folder is still where it keeps it.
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


def log(capsys) -> list[str]:
    return [line for line in capsys.readouterr().out.splitlines() if "The intro line" in line]


# --- A start that has the line's sound kept ----------------------------------------------

def test_a_first_start_has_the_voice_make_a_line_and_then_the_one_for_the_next_start(start, capsys):
    first = start().runs()
    now, then = first.made()
    assert now != then and first.said() == now
    assert first.kept() == [first.name_of(then)], "what is kept is the next start's line"
    order = [what if isinstance(what, str) else what[0] for what in first.happened]
    assert order[:5] == ["music", "made", "music ended", "given", "music"], \
        "as before: the music until the line is made, the line alone, the music again"
    assert first.happened.index(("made", then)) >= 5, "the next start's line is made when this start's has been said"
    out = capsys.readouterr().out
    assert "(made now, in 0.4 s)" in [line for line in out.splitlines() if "The intro line" in line][-1]
    assert f'[boot] The next start\'s intro line was made in 0.4 s and is kept: "{then}"' in out


def test_the_next_start_says_its_line_before_the_voice_has_started_and_before_the_music(start):
    first = start().runs()
    kept_for_it = first.made()[1]
    first.close()
    again = start(voice_started=False).runs(to_its_end=False)
    again.until("given")
    assert again.happened == [("given", again.name_of(kept_for_it))], \
        "the line is the first thing the boot does: nothing was made, and no music was started before it"
    assert again.at["given"] < 2.0 and not again.voice_started.is_set()
    time.sleep(LINE_LASTS_S + 0.2)
    assert again.made() == [], "the line after this one waits for the voice's program"
    again.voice_started.set()                   # the voice's program has started: the boot goes on
    assert again.done.wait(10)
    again.next_is_made()
    assert len(again.made()) == 1 and again.made()[0] != kept_for_it, "the voice makes the line for the start after this"
    assert again.kept() == [again.name_of(again.made()[0])], "and the one that was said is dropped"


def test_the_sound_that_is_given_is_the_one_the_voice_made_of_that_line(start):
    first = start().runs()
    now, then = first.made()
    first.close()
    again = start().runs()
    assert again.given_bytes == first.sounds[then] != first.sounds[now] and len(again.given_bytes) > 44


def test_she_begins_every_start_with_another_line(start):
    """The user, 14 December: "initial greeting should be varied as well made with pocketTTS"."""
    said = []
    for _ in range(8):
        one = start().runs()
        said.append(one.said())
        one.close()
    assert all(a != b for a, b in zip(said, said[1:])), f"the same line at two starts running: {said}"
    assert len(set(said)) >= 4 and set(said) <= set(one.lines.STARTING)


def test_with_two_lines_she_says_the_one_and_then_the_other(start, monkeypatch):
    """The line made for the next start is never the one this start began with."""
    lines = start().lines
    pool, passes, spare = lines.LINES["starting"]
    monkeypatch.setitem(lines.LINES, "starting", (pool[:2], passes, spare))
    said = []
    for _ in range(7):
        one = start().runs()
        said.append(one.said())
        one.close()
    assert set(said) == set(pool[:2]) and all(a != b for a, b in zip(said, said[1:])), said


def test_the_music_begins_when_she_has_said_the_line(start):
    start().runs().close()
    again = start().runs()
    order = [what if isinstance(what, str) else what[0] for what in again.happened]
    assert order[:2] == ["given", "music"] and "music ended" not in order
    assert again.at["music"] - again.at["given"] >= LINE_LASTS_S - 0.02, "the line is heard alone"
    assert again.at["made"] >= again.at["given"] + LINE_LASTS_S - 0.02, "nothing is made until she has said it"


def test_the_models_are_loaded_while_she_says_it(start):
    start().runs().close()
    again = start()
    engines = [sys.modules["speech.whisper_engine"].whisper_engine, sys.modules["llm.engine"].llm_engine]
    again.runs()
    said_by = again.began + again.at["music"]   # the music begins when the line has been said
    assert all(engine.loaded_at < said_by - LINE_LASTS_S / 2 for engine in engines), "the load waited for the line"


def test_the_welcome_and_the_next_starts_line_are_not_made_at_the_same_time():
    """One voice: the welcome made during the boot waits for the line, should the two meet."""
    source = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    # The intro, the next start's, the welcome, and the line that says a start is taking long.
    assert source.count("with self._voice_makes:") == 4 and source.count("_synth_to_file(") == 4


# --- Every line that is said passes the test of its kind ---------------------------------

def test_every_line_she_may_begin_a_start_with_says_who_she_is_and_that_she_needs_a_moment(start):
    lines = start().lines
    pool, passes, spare = lines.LINES["starting"]
    assert pool is lines.STARTING and len(pool) >= 8 and len(set(pool)) == len(pool)
    for said in (*pool, spare):
        assert passes(said) and lines.plain(said), said
        assert said.split()[0].strip(",.").lower() in ("hello", "hi", "hey") and "Aura" in said and "moment" in said, said
        assert "?" not in said and "{" not in said, f"nobody is heard while she starts, and she is not opened yet: {said}"
        assert not lines.hands_the_turn_over(said) and not lines.like_an_assistant(said), said
    assert len({" ".join(said.split()[3:]) for said in pool}) == len(pool), "not one sentence with another hello"


def test_what_is_no_line_for_a_start_fails_the_test(start):
    lines = start().lines
    for not_one in ("Hey, as you know, I'm Aura. Just give me a minute or two to set things up and then we can get to work.",
                    "Hello, I'm Aura. What's on your mind?",                 # nobody is heard yet
                    "Hello, I'm Aura. Give me a moment, will you?",
                    "Hello, who is there? I'm Aura, and I need a moment.",
                    "Hi, I'm Aura. Give me a moment, I'm listening.",
                    "Hey, I'm Aura. Give me a moment, and then go ahead.",
                    "Hello, I'm Aura. Give me a moment, and then I can help you.",   # an assistant's
                    "Hello, I'm Aura. How can I help you today?",
                    "Give me a moment.",                                    # who is speaking?
                    "Hello, I'm Aura.",                                     # and then?
                    "Hello, Rafael. I'm Aura. Give me a moment, {name}.",
                    "Hi, I'm Aura. Give me a moment \U0001F600.",
                    "System check complete: all 3 modules nominal, Aura online in a moment.",
                    "You have awakened Aura. A moment, mortal, while the stars align and I gather what I am and was and will be.",
                    ""):
        assert not lines.says_she_is_starting(not_one), not_one


def test_a_kept_sound_of_a_line_that_is_no_longer_one_of_hers_is_not_said(start, monkeypatch):
    """A list that was changed, or a line that no longer passes: what was made of it at the start before is dropped."""
    first = start().runs()
    kept_for_it = first.made()[1]
    first.close()
    again = start()
    pool, passes, spare = again.lines.LINES["starting"]
    monkeypatch.setitem(again.lines.LINES, "starting", ([words for words in pool if words != kept_for_it], passes, spare))
    again.runs()
    order = [what if isinstance(what, str) else what[0] for what in again.happened]
    assert order[:4] == ["music", "made", "music ended", "given"] and kept_for_it not in again.made()
    assert again.said() != kept_for_it and again.name_of(kept_for_it) not in again.kept()


def test_a_line_that_fails_its_test_is_neither_made_nor_said(start, monkeypatch):
    one = start()
    good = "Hello, I'm Aura. Give me a moment."
    monkeypatch.setitem(one.lines.LINES, "starting", (["What's percolating?", "Hello, I'm Aura. What can I do for you?", good],
                                                    one.lines.says_she_is_starting, good))
    one.runs()
    made = [what[1] for what in one.happened if isinstance(what, tuple) and what[0] == "made"]
    assert set(made[:2]) == {good}, "with one line that passes, that is the line, this start and the next"


# --- When what is kept is of no use ------------------------------------------------------

def test_another_voice_has_the_line_made_again_and_the_old_sound_dropped(start):
    start().runs().close()
    other = start(made_of="fedcba9876543210").runs()
    order = [what if isinstance(what, str) else what[0] for what in other.happened]
    assert order[:4] == ["music", "made", "music ended", "given"], "what was kept is of the other voice: made now"
    assert other.kept() == [other.name_of(other.made()[1])], "one sound is kept, of the voice she has"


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
    assert len(again.made()) == 2, "this start's line, and the next start's"
    assert any("is made again" in line for line in log(capsys))
    assert len(again.kept()) == 1
    with wave.open(str(again.kept_dir / again.kept()[0])) as file:
        assert file.getnframes() > 0, "and what is kept now is a sound"


def test_a_voice_that_is_not_installed_has_the_line_made_and_not_kept(start, capsys, monkeypatch):
    first = start()

    def cannot():
        raise FileNotFoundError("models/pocket-tts/model.safetensors")

    monkeypatch.setattr(first.module, "voice_made_of", cannot)
    first.runs()
    assert len(first.made()) == 2 and first.kept() == []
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
        r"\(made at the start before\); its card had been open for \d+\.\d s", said[0]), said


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


WORDS = "Hello, I'm Aura. Give me a moment."


def test_the_same_words_in_the_same_voice_are_kept_under_the_same_name(made_of):
    name = made_of.module.intro_made_of(WORDS)
    assert re.fullmatch(r"[0-9a-f]{16}", name) and made_of.module.intro_made_of(WORDS) == name
    assert made_of.module.intro_made_of(WORDS, made_of.module.voice_made_of()) == name


def test_another_voice_is_another_name_though_its_file_is_as_large(made_of):
    """A voice made again is a file of the same size."""
    was = made_of.module.intro_made_of(WORDS)
    made_of.files["VOICE_FILE"].write_bytes(b"OTHER_FILE" * 10)
    assert made_of.files["VOICE_FILE"].stat().st_size == 100 and made_of.module.intro_made_of(WORDS) != was


def test_other_words_another_model_or_other_settings_are_another_name(made_of, monkeypatch):
    names = {made_of.module.intro_made_of(WORDS)}
    names.add(made_of.module.intro_made_of("Hello. I'm starting."))
    made_of.model.write_bytes(b"a larger model" * 10)
    names.add(made_of.module.intro_made_of(WORDS))
    made_of.files["MODEL_CONFIG"].write_text("temperature: 0.5")
    names.add(made_of.module.intro_made_of(WORDS))
    monkeypatch.setattr(made_of.voice, "EIGHT_BIT", not made_of.voice.EIGHT_BIT)
    names.add(made_of.module.intro_made_of(WORDS))
    assert len(names) == 5


def test_the_code_that_makes_words_into_speech_is_part_of_the_name():
    """A change to how she sounds (speech/speaker.py) has the line made again at the next start."""
    source = (REPO / "aura" / "boot" / "orchestrator.py").read_text()
    naming = source[source.index("def voice_made_of"):source.index("def intro_made_of")]
    for file in ('"speaker.py"', '"voice.py"', '"in_words.py"'):
        assert file in naming


def test_a_voice_that_is_missing_has_no_name(made_of):
    made_of.model.unlink()
    with pytest.raises(OSError):
        made_of.module.intro_made_of(WORDS)


def test_what_a_device_keeps_of_its_voice_is_not_in_git():
    ignored = (REPO / ".gitignore").read_text().splitlines()
    assert "data/kept_sounds/" in ignored
