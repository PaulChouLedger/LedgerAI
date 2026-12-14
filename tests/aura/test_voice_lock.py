"""The voice lock: one person's voice opens her at the start (aura/boot/voice_lock.py),
what she says while she is locked (aura/boot/conversation_engine.py) and the voice she
learned (aura/boot/enrollment.py).

The lock and the lines are run for real. Stood in for: the microphone (it hears what a test
gives it), the voice (a line is noted, not made into sound), Whisper (a test says what was
heard) and the model that tells voices apart: resemblyzer is not on a development machine,
so a recording here is its own two numbers and a voice is the direction they point in.

Limit: no voice was told from another here. Whether resemblyzer can, with this microphone
and at which score, is not known; EMBEDDING_MATCH_THRESHOLD is what it was.
"""

import ast
import importlib
import math
import re
import sys
import threading
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
RATE = 16000


@pytest.fixture
def lines(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    return importlib.import_module("boot.conversation_engine")


def recording(seconds: float = 4.0, hers: bool = True) -> np.ndarray:
    return np.full(int(RATE * seconds), 0.1 if hers else 0.2, dtype=np.float32)


class Room:
    """One start of the lock: what is said to her, in order, and what she did.

    `said` is what the microphone hears, one entry for each time she listens: a
    recording, or None when nobody speaks. When it has run out the lock is stopped.
    `words` is what Whisper makes of the recordings it is given, in order.
    """

    def __init__(self, monkeypatch, said, words=(), learned=True, name="", voice_fails=False, compare_fails=False):
        monkeypatch.syspath_prepend(str(REPO / "aura"))
        self.module = importlib.import_module("boot.voice_lock")
        self.said, self.words = list(said), list(words)
        self.spoken, self.shown, self.listened, self.enrolled, self.compared = [], [], [], [], 0
        self.learned, self.voice_fails, self.compare_fails = learned, voice_fails, compare_fails
        self.stop = threading.Event()
        room = self

        class Mic:
            def drain_echo(self, seconds):
                pass

            def capture_utterance(self, max_duration, wait_timeout):
                room.listened.append((max_duration, wait_timeout))
                if not room.said:
                    room.stop.set()
                    return None
                return room.said.pop(0)

        class Voices:
            def is_first_boot(self):
                return not room.learned

            def speech_seconds(self, audio, rate):
                return len(audio) / rate

            def compare(self, audio, rate):
                room.compared += 1
                if room.compare_fails:
                    raise RuntimeError("out of memory")
                seconds = len(audio) / rate
                if seconds < 1.0:
                    return types.SimpleNamespace(user_id=None, score=None, speech_s=seconds)
                hers = float(audio[0]) == np.float32(0.1)
                return types.SimpleNamespace(user_id="u1" if hers else None, score=0.91 if hers else 0.31, speech_s=seconds)

            def enroll(self, name, audio, rate, more=()):
                room.enrolled.append((name, [len(sample) / rate for sample in (audio, *more)]))
                room.learned = True
                return "u1"

            def deepen_profile(self, *given):
                raise AssertionError("a voice that is let in does not change what the next is compared with")

        def say(text):
            if self.voice_fails:
                raise RuntimeError("the voice is not running")
            self.spoken.append(text)

        self.lock = self.module.VoiceLock(
            Mic(), Voices(), say=say, transcribe=lambda audio: self.words.pop(0) if self.words else "",
            told=lambda phase, text: self.shown.append((phase, text)), name=name, stop=self.stop)
        self.opened = self.lock.run()

    def kinds(self) -> list:
        """What she said, as the kind of each line."""
        engine = sys.modules["boot.conversation_engine"]
        found = []
        for text in self.spoken:
            kinds = [kind for kind, (pool, _, _) in engine.LINES.items()
                     if any(re.fullmatch(re.escape(line).replace(r"\{name\}", ".+"), text) for line in pool)]
            found.append(kinds[0] if len(kinds) == 1 else "/".join(kinds) or f"NOT A LINE: {text}")
        return found


@pytest.fixture
def room(monkeypatch):
    return lambda said, **how: Room(monkeypatch, said, **how)


# --- Locked: a voice has been learned ----------------------------------------------------

def test_the_users_voice_opens_her(room, capsys):
    a = room([recording()])
    assert a.opened == a.module.Opened(user_id="u1", enrolled=False, name="", score=0.91)
    assert a.kinds() == ["unlock_ask"] and a.enrolled == []
    assert a.shown == [("LOCKED", "Say a sentence to unlock"), ("UNLOCKED", "Unlocked")]
    assert "[voice_lock] The voice she learned (score 0.91, 0.75 needed): unlocked" in capsys.readouterr().out


def test_another_voice_does_not_open_her_and_is_not_learned(room, capsys):
    a = room([recording(hers=False), recording()])
    assert a.kinds() == ["unlock_ask", "not_known"] and a.enrolled == []
    assert a.opened.score == 0.91, "the user after it does"
    assert ("LOCKED", "Voice not recognized") in a.shown
    assert "[voice_lock] Not the voice she learned (score 0.31, 0.75 needed): she stays locked" in capsys.readouterr().out

    never = room([recording(hers=False)] * 6)
    assert never.opened is None and never.compared == 6


def test_with_nobody_in_the_room_she_asks_once_and_listens_in_silence(room):
    a = room([None] * 8)
    assert a.opened is None and a.kinds() == ["unlock_ask"]
    assert a.listened == [(6.0, 300.0)] * 9, "a look of five minutes, again and again"


def test_too_little_said_is_not_compared_as_a_voice(room, capsys):
    a = room([recording(0.6), recording()])
    assert a.kinds() == ["unlock_ask", "too_short"] and a.opened is not None
    assert "[voice_lock] 0.6 s of speech: too little to tell whose voice it is" in capsys.readouterr().out


def test_a_television_does_not_have_her_talking_all_evening(room, capsys):
    """She answers three voices in a row that do not open her, and then none until the room has been quiet."""
    a = room([recording(hers=False)] * 7 + [None, recording(hers=False)])
    assert a.kinds() == ["unlock_ask"] + ["not_known"] * 3 + ["not_known"]
    assert capsys.readouterr().out.count("[voice_lock] She says no more to this until the room has been quiet") == 1
    assert a.opened is None


def test_a_voice_that_cannot_be_compared_leaves_her_locked(room, capsys):
    a = room([recording(), recording()], compare_fails=True)
    assert a.opened is None and a.compared == 2
    assert "[voice_lock] The voice could not be compared, and she stays locked: RuntimeError: out of memory" \
        in capsys.readouterr().out


def test_a_line_the_voice_could_not_make_is_left_out_and_she_listens_all_the_same(room, capsys):
    a = room([recording()], voice_fails=True)
    assert a.spoken == [] and a.opened is not None
    assert "[voice_lock] A line was not said (unlock_ask): RuntimeError: the voice is not running" in capsys.readouterr().out


# --- A new device: one voice is learned --------------------------------------------------

def test_a_new_device_asks_the_name_says_it_back_and_learns_the_voice_from_three_things_told_her(room):
    a = room([recording(2)] * 2 + [recording(6)] * 3, words=["My name is Elena Marsh.", "Yes, that's right."], learned=False)
    assert a.kinds() == ["name_ask", "name_check", "voice_first", "voice_next", "voice_next", "enrolled_named"]
    assert a.enrolled == [("Elena Marsh", [6.0, 6.0, 6.0])], "the name's own recording is not what the voice is learned from"
    assert a.opened == a.module.Opened(user_id="u1", enrolled=True, name="Elena Marsh", score=None)
    assert "Elena Marsh" in a.spoken[1] and "Elena Marsh" in a.spoken[-1]
    assert len(set(a.spoken)) == len(a.spoken), "no line twice"
    assert [phase for phase, _ in a.shown] == ["ASK_NAME"] + ["ASK_VOICE_SAMPLE"] * 3 + ["ENROLLMENT", "UNLOCKED"]


def test_a_name_she_has_wrong_is_put_right(room):
    a = room([recording(2)] * 2 + [recording(6)] * 3, words=["Rob.", "No, it's Bob."], learned=False)
    assert a.enrolled[0][0] == "Bob"

    b = room([recording(2)] * 3 + [recording(6)] * 3, words=["Rob.", "No.", "Bob"], learned=False)
    assert b.kinds()[:3] == ["name_ask", "name_check", "name_again"] and b.enrolled[0][0] == "Bob"

    c = room([recording(2)] * 2 + [recording(6)] * 3, words=["Rob.", "Bob."], learned=False)
    assert c.enrolled[0][0] == "Bob", "the name said once more is the name"

    d = room([recording(2), None] + [recording(6)] * 3, words=["Rob."], learned=False)
    assert d.enrolled[0][0] == "Rob", "nobody said it was wrong"


def test_what_is_not_a_name_is_asked_for_again_and_then_done_without(room, capsys):
    a = room([recording(2)] * 3 + [recording(6)] * 3, words=["Thank you.", "Elena", "Yes"], learned=False)
    assert a.kinds()[:3] == ["name_ask", "name_again", "name_check"] and a.enrolled[0][0] == "Elena"

    b = room([recording(2)] * 2 + [recording(6)] * 3, words=["Thank you.", "I was not listening, sorry."], learned=False)
    assert b.enrolled == [("", [6.0, 6.0, 6.0])] and b.kinds()[-1] == "enrolled"
    assert b.opened.enrolled and b.opened.name == ""
    assert "[voice_lock] No name was made out: she goes on without one" in capsys.readouterr().out


def test_with_a_name_typed_already_she_does_not_ask_for_one(room):
    a = room([recording(6)] * 3, learned=False, name="Elena Marsh")
    assert a.kinds() == ["voice_first", "voice_next", "voice_next", "enrolled_named"]
    assert a.enrolled[0][0] == "Elena Marsh"

    b = room([recording(6)] * 3 + [None], words=["Elena"], learned=False, name="friend")
    assert b.kinds()[0] == "name_ask", "'friend' is what the app has when it has no name"


def test_nobody_answering_a_new_device_is_waited_for_in_silence(room):
    a = room([None] * 5 + [recording(1)] + [recording(2)] * 2 + [recording(6)] * 3, words=["Elena", "Yes"], learned=False)
    assert a.kinds() == ["name_ask", "name_ask", "name_check", "voice_first", "voice_next", "voice_next", "enrolled_named"]
    assert a.listened[:6] == [(6.0, 12.0)] + [(6.0, 300.0)] * 5, "twelve seconds for an answer, then looks of five minutes"
    assert a.enrolled[0][0] == "Elena"


def test_somebody_who_stops_answering_is_not_learned_from_half(room, capsys):
    a = room([recording(2)] * 2 + [recording(6), None, None], words=["Elena", "Yes"], learned=False)
    assert a.enrolled == [] and a.opened is None
    assert a.kinds() == ["name_ask", "name_check", "voice_first", "voice_next", "voice_next"]
    assert "[voice_lock] Nobody went on: she starts again when somebody speaks" in capsys.readouterr().out

    one_missed = room([recording(2)] * 2 + [recording(6), None, recording(6), recording(6)], words=["Elena", "Yes"], learned=False)
    assert one_missed.enrolled == [("Elena", [6.0, 6.0, 6.0])], "one ask that was not answered is asked again"


def test_too_little_speech_is_not_learned_from(room, capsys):
    a = room([recording(1.5)] * 3 + [recording(6)] * 3, learned=False, name="Elena Marsh")
    assert a.kinds() == ["voice_first", "voice_next", "voice_next", "not_enough",
                         "voice_first", "voice_next", "voice_next", "enrolled_named"]
    assert a.enrolled == [("Elena Marsh", [6.0, 6.0, 6.0])]
    assert "[voice_lock] 4.5 s of speech in 3 recordings: too little to learn a voice from (6 s needed)" in capsys.readouterr().out


def test_the_lock_names_nobody_in_the_log(room, capsys):
    room([recording(2)] * 2 + [recording(6)] * 3, words=["My name is Elena Marsh.", "Yes."], learned=False)
    assert "Elena" not in capsys.readouterr().out


# --- What she says ------------------------------------------------------------------------

def test_every_line_passes_the_test_of_its_kind(lines):
    for kind, (pool, passes, otherwise) in lines.LINES.items():
        assert len(set(pool)) == len(pool) >= 3, kind
        for text in [*pool, otherwise]:
            for name in ("Elena Marsh", "Jean-Luc O'Neil"):
                said = text.format(name=name)
                assert passes(said) and lines.plain(said), (kind, said)


def test_a_line_is_one_or_two_short_sentences_in_ordinary_letters(lines):
    assert lines.plain("Say a few words so I can hear that it's you.")
    for not_plain in ["", "One. Two. Three.", "No end", "Say a sentence \U0001F600.", "Sure! Here is a prompt: say your name.",
                      "Say a sentence.\nThen another.", "**Say** a sentence.", 'She said "hello".', "Say 3 words.",
                      "Say a sentence [warmly].", " Say a sentence.", "Say " + "a very " * 12 + "long sentence.",
                      "Output ONLY the question, under 22 words, no preamble, no quotes, no markdown, and vary your style each time.",
                      "<think>What is your name?"]:
        assert not lines.plain(not_plain), not_plain


def test_a_line_that_asks_for_the_name_asks_for_it_and_one_for_the_voice_asks_for_that(lines):
    assert lines.asks_the_name("What is your name?") and lines.asks_the_name("What should I call you?")
    assert not lines.asks_the_name("What do you do for a living?") and not lines.asks_the_name("Tell me your name.")
    assert lines.asks_for_the_voice("Now I'll learn your voice. Tell me about your day.")
    assert not lines.asks_for_the_voice("Pineapple on pizza, yes or no?")
    assert not lines.asks_for_the_voice("Tell me about your day.")
    assert lines.asks_to_unlock("Say a sentence so I know it's you.") and not lines.asks_to_unlock("Good to see you again.")
    assert lines.says_it_is_not_her("I don't know that voice.") and not lines.says_it_is_not_her("Welcome back.")


def test_a_line_that_fails_is_not_said_and_another_is_taken(lines, monkeypatch):
    good = "Say a sentence so I can hear your voice."
    monkeypatch.setitem(lines.LINES, "unlock_ask", (["What's percolating?", good, "You have awakened \U0001F31F."],
                                                   lines.asks_to_unlock, "Say a sentence so I know it's you."))
    assert {lines.line("unlock_ask") for _ in range(40)} == {good}
    monkeypatch.setitem(lines.LINES, "unlock_ask", (["What's percolating?"], lines.asks_to_unlock, "Say a sentence so I know it's you."))
    assert lines.line("unlock_ask") == "Say a sentence so I know it's you."


def test_the_wording_changes_and_is_not_said_twice_in_a_start_while_there_is_another(lines):
    assert len({lines.line("unlock_ask") for _ in range(200)}) == len(lines.UNLOCK_ASKS) >= 8
    said = []
    for _ in lines.VOICE_NEXT:
        said.append(lines.line("voice_next", not_these=said))
    assert sorted(said) == sorted(lines.VOICE_NEXT)
    assert lines.line("voice_next", not_these=said) in lines.VOICE_NEXT, "when all have been said, one is said again"


def test_the_model_is_not_asked_for_a_line(lines):
    source = "".join((REPO / "aura" / "boot" / file).read_text() for file in ("conversation_engine.py", "voice_lock.py"))
    assert "chat_direct" not in source and not re.search(r"\bllm_engine\b|\.llm\b|\bimport llm\b|\bfrom llm\b", source)


@pytest.mark.parametrize("heard, name", [
    ("My name is Elena Marsh.", "Elena Marsh"), ("Raul.", "Raul"), ("Hey Aura, I'm Raul Cabello", "Raul Cabello"),
    ("Laura.", "Laura"), ("No, it's Bob.", "Bob"), ("the name's Bond", "Bond"), ("Jean-Luc O'Neil", "Jean-Luc O'Neil"),
    ("elena", "Elena"), ("Noah", "Noah"), ("You can call me Al.", "Al"), ("José Ñandú", "José Ñandú"),
    ("Thank you.", None), ("Yes.", None), ("I think so", None), ("It's me", None), ("what?", None), ("", None),
    ("Thanks for watching!", None), ("2 pac", None), ("This is a long sentence about nothing", None), ("No.", None),
])
def test_the_name_in_what_was_heard(lines, heard, name):
    assert lines.name_in(heard) == name


def test_yes_and_no(lines):
    for yes in ("Yes.", "Yeah, that's right", "Correct.", "Exactly.", "That's right!", "yep"):
        assert lines.says_yes(yes) and not lines.says_no(yes), yes
    for no in ("No.", "No, it's Bob.", "Nope", "Not quite.", "Wrong."):
        assert lines.says_no(no) and not lines.says_yes(no), no
    for neither in ("", "Noah", "Elena Marsh", "Yesterday", "Notburga"):
        assert not lines.says_yes(neither) and not lines.says_no(neither), neither


# --- The voice she learned (aura/boot/enrollment.py) ---------------------------------------

def voice(degrees: float, seconds: float = 4.0) -> np.ndarray:
    """A recording whose voice points `degrees` round: two voices are as alike as the cosine between them."""
    sound = np.zeros(int(RATE * seconds), dtype=np.float32)
    sound[:2] = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
    return sound


@pytest.fixture
def voices(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "boot.enrollment", raising=False)
    module = importlib.import_module("boot.enrollment")
    monkeypatch.setattr(module, "VOICE_PROFILES_DIR", tmp_path / "voice_profiles")
    monkeypatch.setattr(module.VoiceEnrollment, "_speech", lambda self, audio, rate: audio)
    monkeypatch.setattr(module.VoiceEnrollment, "_embed", lambda self, speech: speech[:2] / np.linalg.norm(speech[:2]))
    return module


def test_she_learns_one_voice_and_no_second(voices, tmp_path, capsys):
    kept = voices.VoiceEnrollment()
    assert kept.is_first_boot()
    user = kept.enroll("Elena Marsh", voice(0))
    assert not kept.is_first_boot()
    with pytest.raises(voices.OneUserOnly):
        kept.enroll("Jonah Marsh", voice(90))
    again = voices.VoiceEnrollment()                 # the next start
    assert not again.is_first_boot() and again.get_name(user) == "Elena Marsh"
    with pytest.raises(voices.OneUserOnly):
        again.enroll("Jonah Marsh", voice(90))
    assert len(list((tmp_path / "voice_profiles").glob("*_embedding.npy"))) == 1
    said = capsys.readouterr().out
    assert "[enrollment] Learned a voice from 1 recordings" in said and "Elena" not in said and "Jonah" not in said


def test_a_voice_is_hers_at_the_score_the_config_says_and_over(voices, monkeypatch):
    monkeypatch.setattr(voices, "EMBEDDING_MATCH_THRESHOLD", 0.75)
    kept = voices.VoiceEnrollment()
    user = kept.enroll("", voice(0))
    near = kept.compare(voice(30))                      # cos 30° is 0.87
    assert near.user_id == user and near.score == pytest.approx(0.866, abs=0.001) and near.speech_s == 4.0
    far = kept.compare(voice(60))                       # cos 60° is 0.5
    assert far.user_id is None and far.score == pytest.approx(0.5, abs=0.001)
    assert kept.identify(voice(30)) == (user, pytest.approx(0.866, abs=0.001))
    assert kept.identify(voice(60)) == (None, pytest.approx(0.5, abs=0.001))


def test_the_score_a_voice_must_reach_is_the_users_and_is_still_to_be_measured():
    """0.75, his word of 14 December, 08:27, where it was 0.45. His own voice scored 0.80 on the board
    that morning, once; whether voices can be told apart there, and at which score, a script on the
    Mac is to say."""
    config = (REPO / "aura" / "core" / "config.py").read_text()
    line = next(line for line in config.splitlines() if line.startswith("EMBEDDING_MATCH_THRESHOLD"))
    assert re.match(r"EMBEDDING_MATCH_THRESHOLD = 0\.75\b", line) and "PENDING" in line


def test_less_than_a_second_of_speech_is_not_compared(voices):
    kept = voices.VoiceEnrollment()
    kept.enroll("", voice(0))
    heard = kept.compare(voice(0, seconds=0.7))
    assert (heard.user_id, heard.score) == (None, None) and heard.speech_s == pytest.approx(0.7)
    assert voices.VoiceEnrollment().compare(voice(0, seconds=0.7)).score is None
    assert kept.identify(voice(0, seconds=0.7)) == (None, 0.0)


def test_with_no_voice_learned_nothing_is_hers(voices):
    assert voices.VoiceEnrollment().compare(voice(0)) == voices.Heard(None, None, 4.0)


def test_the_voice_is_the_middle_of_the_recordings_it_was_learned_from(voices, tmp_path):
    kept = voices.VoiceEnrollment()
    user = kept.enroll("", voice(0), more=[voice(40), voice(80)])
    assert kept.compare(voice(40)).score == pytest.approx(1.0, abs=0.001)
    assert kept.compare(voice(0)).score == pytest.approx(math.cos(math.radians(40)), abs=0.001)
    assert len(list((tmp_path / "voice_profiles" / f"{user}_samples").glob("*.npy"))) == 3


def test_torch_is_loaded_before_resemblyzer():
    """On the Orin NX `import resemblyzer` alone ends with "libtorch_cpu.so: undefined symbol: sbgemm_": it
    imports scipy first, whose BLAS library torch cannot use. With torch imported first both load."""
    source = (REPO / "aura" / "boot" / "enrollment.py").read_text()
    tree = ast.parse(source)
    imports = [(node.lineno, ast.unparse(node)) for node in ast.walk(tree)
               if isinstance(node, (ast.Import, ast.ImportFrom)) and ("torch" in ast.unparse(node) or "resemblyzer" in ast.unparse(node))]
    assert [text for _, text in sorted(imports)] == [
        "import torch", "from resemblyzer import VoiceEncoder", "from resemblyzer import preprocess_wav"]
    speech = next(node for node in ast.walk(tree) if isinstance(node, ast.FunctionDef) and node.name == "_speech")
    assert ast.unparse(speech.body[1]) == "self._get_encoder()", "which is where torch is imported"


def test_a_voice_that_opens_her_does_not_move_what_the_next_is_compared_with():
    for file in ("voice_lock.py", "orchestrator.py"):
        assert "deepen_profile(" not in (REPO / "aura" / "boot" / file).read_text(), file
