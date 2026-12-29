#!/usr/bin/env python3
"""Run the app's voice pipeline on this machine and report what each stage did.

    tools/simulate/setup.sh                                                  # once
    .venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example
    .venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example --ask "Who is the electrician?"
    .venv-sim/bin/python tools/simulate/simulate.py tools/simulate/example --screen     # with the app's screen in a window

A scenario is a folder with `documents/`, files as a user would upload them,
and `questions.json`. The simulation indexes the documents with the app's
ingest, loads the models the way the boot does, starts the app's listener,
conversation, LLM client and speaker, and says each question to the
microphone in turn, wake phrase first. For every question it reports the wake
word, the recording, the transcript, the passages found in the documents, the
answer and the speech, with the time each took, and checks the answer against
what the scenario expects.

Real: every model (wake word, speech detector, Whisper, embedding model, LLM,
the small model that writes the phrase said while an answer is worked out,
the voice) at the board's versions, and all the app's code from reading the
microphone to running `aplay`. The voice's program is the board's at the
same version, built for this machine. The small model runs in a process of
its own, started by the app's code as on the board (aura/llm/filler.py).

A question that is given passages has a line `phrase` in its report: what the
small model wrote ("Let me check the electrician."), how long it took over
it, when its sound began and how long it lasted, or why it was not said. The
times of the speech (`first words`, the wait) are the answer's, as they were:
what the user hears first is then the phrase, and the line says when.

Stood in for: the microphone (room.py), the loudspeaker (bin/aplay) and the
user's voice (user.py). Whisper runs on the CPU unless the machine has a
GPU it can use (a board). The app's data folder is a new one inside the
output folder, so the repository's data/ is not touched.

The times are this machine's, not the board's. They show which stage the time
goes to and whether a change made one faster or slower.

With --screen the app's screen (aura/screen, the watch face drawn by the
GPU) is shown in a window, in this process as it is in the app's, and
hears the app as it does on the board. The report then says how smoothly it
was drawn while the models loaded and during each question (report.json has
the time of every wait of over 50 ms between two frames), and pictures of it
are kept: N_screen_1_listening.png, _2_thinking, _3_speaking and _4_after,
two of the start, 0_screen_1_starting.png and 0_screen_2_started.png, and one
of each thing a command does to it (_5_asleep, _6_woken, _7_shutting_down,
_8_called_off, _9_off).

questions.json is a list. Each entry is one thing the microphone hears:

    "ask": "What day is it?"        the wake phrase, a pause, and these words
    "say": "Hey Aura, what ..."     exactly these words: the phrase in one breath with the question, or no phrase
    "then": "sounds/chords.wav"     with "say": a sound that follows the words (a 16 kHz mono WAV file in the scenario)
    "wav": "kitchen.wav"            a recording of the wake phrase and the question (16 kHz, in the scenario folder)
    "after": 0.5                    with "say" or "ask": its first sound comes this many seconds after Aura's
                                    last sound of the entry before ended. After an answer and after her
                                    greeting the app listens for a few seconds with no wake phrase
                                    (FOLLOW_UP_S in aura/speech/listener.py): this is a reply said then, or
                                    said too late. The report says how long after her last sound it was
                                    said, from when she listened, and where the recording began. Any other
                                    entry is said when she no longer listens so

and optionally what must come of it:

    "hears": "What day is it?"      the transcript, compared without case and punctuation
    "expect": ["Tuesday"]           every one of these is in the answer; ["3:20", "twenty past three"] in
                                    place of a word means one of them is. "{time}" and "{weekday}" stand
                                    for the time and the day when the question was asked
    "never": ["September"]          none of these is in the answer (regular expressions)
    "not_found": true               the answer says that it was not found in the documents
    "source": "household_notes.txt" a passage from this file was found (a list: from one of these)
    "passage": "is 750 dollars"     these words, as the document has them, are in a passage that was found;
                                    a list: each of them is (a question that needs several passages)
    "where": {"page": 3, "paragraph": 2, "sentence": 1, "words": "the first 500 dollars"}
                                    where in the document the answer is: the sentence there (counted as
                                    aura/ingest/chunk.py counts, and with these words in it, if given) is in
                                    a passage that was found. A list of places: one of them is, or with
                                    "all": true every one (an answer that is a list of things). The report
                                    also says which sentence the answer most likely rests on
                                    (aura/ingest/where.py) and whether that is one of these places, by page,
                                    by paragraph and by sentence. That is told, not checked: it is an
                                    estimate, and a right answer does not fail for it
    "no_passages": true             the model is given nothing of the documents for it: a remark, a question
                                    about herself, the time, or what anybody knows, on a device that has
                                    documents (ask.py --index). With the search alone it also passes for what
                                    the search is not sure of: she is asked without it first, and it is read
                                    only if she does not know (llm/engine.py, SURE_FROM)
    "unanswered": true              nothing is passed on to be answered
    "does": ["sleep.begin"]         it is a command: the app does this and nothing else (the events of the bus
                                    in COMMANDS, in order), and the LLM is not asked
    "says": ["I'm here"]            every one of these is in what Aura says, the LLM's answer or not
    "tap": 4                        the screen is tapped this many seconds after the command begins (after
                                    "sleep.begin" or "shutdown.begin"). Without --screen the simulation
                                    says on the bus what the screen says when it is tapped then
    "user": "Elena Marsh"           ask.py only: the name the app has for the user while this is asked
    "on": "2026-04-20"              ask.py only: the day the app's clock says while this is asked

An entry that is itself a list is a conversation of several questions. Here
that makes no difference; ask.py, which asks in text, starts each one afresh.

The words are spoken by macOS's `say`, so its commands work in them:
"In which month [[slnc 700]] was it serviced?" has a pause of 0.7 s.

The questions are one conversation: the app remembers the last few turns.

Three options make a run on a board possible, where there is no `say` and
the documents are already there:

    --spoken DIR    the user's voice is kept in DIR: what has been said once is taken from there. Run
                    on a Mac first, the folder holds every question's sound for a machine without `say`
    --index FILE    ask what an ingest made, at FILE (a board's data/embeddings/ingest.db, made by its own ingest
                    from what was uploaded) in place of indexing the scenario's documents. It is copied
                    into the output folder; the board's data is not touched
    --set llm.engine.PASSAGES=4
                    give a constant of the app this value (JSON) for the run, before anything is loaded
    --only 3,14,78  say only these entries of questions.json, counted from 1

tools/simulate/on_board.sh runs this or ask.py on a board, in the app's
environment and with the board's index, and keeps tegrastats beside it.

At the end the report says where the wait went: from the question's last
word to the answer's first sound, in the parts it is made of (the listener's
wait for silence, Whisper, the search, the model reading the prompt, the
model writing its first sentence, the voice), in the middle of the
questions that were answered and at the longest.

Output folder (scratch/simulate/<time> unless --out names one): report.json,
app.log (everything the app printed, with times), stderr.log (what the
libraries under it wrote to the error stream), and for each question
N_heard.wav (what the microphone was given), N_recording.wav (what the
listener recorded) and N_answer.wav (what was spoken). Exit code 1 if a
question did not come out as expected.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import importlib
import json
import os
import re
import shutil
import statistics
import sys
import threading
import time
import unicodedata
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))

import user
from room import RATE, Room, install

NO_TRANSCRIPT_AFTER_S = 15.0    # with no transcript this long after a question ended, it was not heard
QUIET_FOR_S = 1.5               # an answer is over when nothing has happened for this long (the listener
                                # stays deaf for a while after speech, so the next question must not come sooner)
ANSWER_LIMIT_S = 120.0          # no answer is waited for longer than this
LOOKS_EVERY_S = 0.1             # how often it is looked at whether the app has finished with a question, and
LOOKS_FOR_HER_END_EVERY_S = 0.02    # how often when the next entry is said a given time after her last sound
# What a voice command does, as the app says it on the bus. After
# "shutdown.execute" the app powers the board off (aura.py); here nothing
# follows it, and the screen stays dark.
COMMANDS = ("sleep.begin", "sleep.wake", "shutdown.begin", "shutdown.called_off", "shutdown.execute")
EVENTS = (
    "listener.state", "listener.vad", "audio.captured", "transcript.ready",
    "llm.started", "llm.filler", "llm.sentence", "llm.finished", "llm.error",
    "tts.started", "tts.sentence", "tts.finished", "bargein", "shutdown.tick",
    "listener.wake", "follow_up.open", "listener.follow_up",
) + COMMANDS


# The wait from the question's last word to the answer's first sound, in the
# parts it is made of, in order: each ends where the next begins.
WAIT = (
    ("listening", "the listener waits for silence"),
    ("whisper", "Whisper, to the transcript"),
    ("search", "the search in the documents"),
    ("reading", "the model reads the prompt"),
    ("writing", "the model writes its first sentence"),
    ("voice", "the voice, to its first sound"),
)


class AppLog:
    """Takes sys.stdout's place while the app runs: each line the app prints
    goes to a file, with the seconds since the simulation began."""

    def __init__(self, path: Path) -> None:
        self.began = time.time()
        self._file = open(path, "w")
        self._line = ""
        self._lock = threading.Lock()

    def write(self, text: str) -> int:
        with self._lock:
            *lines, self._line = (self._line + text).split("\n")
            for line in lines:
                self._file.write(f"{time.time() - self.began:9.3f}  {line}\n")
            self._file.flush()
        return len(text)

    def flush(self) -> None:
        pass

    def isatty(self) -> bool:
        return False


tell = functools.partial(print, file=sys.__stdout__, flush=True)     # to the terminal, whatever sys.stdout is


@contextlib.contextmanager
def app_output_in(out: Path):
    """While this is open, what the app prints goes to app.log in `out`, and
    what the libraries under it write to the error stream (model loading,
    progress bars) goes to stderr.log. Gives the log."""
    sys.stdout = log = AppLog(out / "app.log")
    terminal = os.dup(2)
    with open(out / "stderr.log", "w") as errors:
        os.dup2(errors.fileno(), 2)
        try:
            yield log
        finally:
            sys.stdout = sys.__stdout__
            os.dup2(terminal, 2)


class Probes:
    """Notes what the app does and when (times as time.time())."""

    def __init__(self) -> None:
        self.events: list[tuple[float, str, dict]] = []          # (when, event, its values)
        self.wake_scores: list[tuple[float, float]] = []         # (when, score)
        self.transcriptions: list[tuple[float, float, tuple]] = []   # (from, to, (text, log prob, no-speech prob))
        self.searches: list[tuple[float, float, list]] = []      # (from, to, passages)
        self.not_read: dict[float, int] = {}                     # the search begun then: how many it found that were not read

    def attach(self) -> None:
        """Listen to the app's events and time its wake word, Whisper and document search."""
        from core.bus import bus
        from llm.engine import LLMEngine
        from speech.wake_word import WakeWord
        from speech.whisper_engine import whisper_engine

        for name in EVENTS:
            bus.on(name, functools.partial(self._event, name))
        WakeWord._score = timed(WakeWord._score, lambda start, end, score: self.wake_scores.append((end, score)))
        whisper_engine.transcribe = timed(
            whisper_engine.transcribe, lambda start, end, heard: self.transcriptions.append((start, end, heard)))
        LLMEngine.find = timed(LLMEngine.find, lambda start, end, found: self.searches.append((start, end, found)))
        LLMEngine._gives = timed(LLMEngine._gives, settled(self.searches, self.not_read))

    def _event(self, name: str, **values) -> None:
        self.events.append((time.time(), name, values))


def settled(searches: list, not_read: dict):
    """For `timed(LLMEngine._gives, ...)`: the last of `searches` then has what the model was given in
    place of what was found, and `not_read` says of a search (by when it began) how many passages it
    found that were not read: she was asked without them first, and answered (llm/engine.py, SURE_FROM)."""
    def note(_start, _end, given) -> None:
        if searches:
            began, ended, found = searches[-1]
            if len(given) < len(found):
                not_read[began] = len(found)
            searches[-1] = (began, ended, given)
    return note


def timed(function, note):
    """`function`, with `note(start, end, result)` called after each call."""
    @functools.wraps(function)
    def wrapper(*args, **kwargs):
        start = time.time()
        result = function(*args, **kwargs)
        note(start, time.time(), result)
        return result
    return wrapper


def use_data_folder(data_dir: Path) -> None:
    """Make the app importable, with `data_dir` as its data folder. Runs
    before any of the app is imported."""
    sys.path.insert(0, str(REPO / "aura"))
    from core import config
    config.DATA_DIR = data_dir
    config.SETTINGS_FILE = data_dir / "app_settings.json"


def prepare(data_dir: Path, played_dir: Path) -> Room:
    """Put the stand-ins in place. Runs before any of the app is imported."""
    use_data_folder(data_dir)
    os.environ["PATH"] = f"{HERE / 'bin'}{os.pathsep}{os.environ['PATH']}"      # bin/aplay
    os.environ["AURA_SIM_PLAYED"] = str(played_dir)

    room = Room()
    install(room)
    from speech import listener, whisper_engine
    listener._alsa_card = lambda *_args, **_kw: "simulated"
    if not gpu_for_whisper():
        whisper_engine.DEVICE = "cpu"
        whisper_engine.COMPUTE_TYPE = "int8"     # a CPU has no float16, the precision the board's GPU runs it in
    return room


def gpu_for_whisper() -> bool:
    """Whether Whisper's engine has a GPU here, as on a board. On a Mac it has none."""
    try:
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def set_constants(settings: list[str]) -> dict:
    """Give constants of the app's modules other values: each setting is
    "module.NAME=value", the value in JSON. Returns what was set. Runs
    after use_data_folder() and before anything is loaded."""
    made = {}
    for setting in settings:
        name, _, value = setting.partition("=")
        module, _, constant = name.rpartition(".")
        module = importlib.import_module(module)
        if not hasattr(module, constant):
            raise SystemExit(f"{name} does not exist")
        setattr(module, constant, json.loads(value))
        made[name] = json.loads(value)
    return made


def wake_phrase() -> str:
    """The phrase the app's wake word model listens for, read from the model."""
    import onnxruntime
    from speech.wake_word import MODEL_PATH
    model = onnxruntime.InferenceSession(str(MODEL_PATH), providers=["CPUExecutionProvider"])
    return model.get_modelmeta().custom_metadata_map["wake_word"]


def wait_until_answered(probes: Probes, said_at: float, ended_at: float, a_reply_follows: bool = False,
                        reply_within_s: float = 0.0) -> None:
    """Return when the app has finished with the question said at `said_at`:
    it has answered, and it no longer listens for a reply with no wake
    phrase (which it does for `reply_within_s`, the listener's FOLLOW_UP_S),
    so what the next entry says is heard as it would be on its own.

    With `a_reply_follows` the next entry is such a reply, said a given time
    after her last sound ("after"): return the moment she has said an
    answer or her greeting to its end. If what she says is neither, as ever."""
    from core.state import state
    while time.time() - ended_at < ANSWER_LIMIT_S:
        time.sleep(LOOKS_FOR_HER_END_EVERY_S if a_reply_follows else LOOKS_EVERY_S)
        events = [event for event in probes.events if event[0] >= said_at]
        names = [name for _, name, _ in events]
        if a_reply_follows and "follow_up.open" in names:
            return
        # Without a transcript the app may still have done something: the wake
        # phrase alone wakes her, and she greets.
        if "transcript.ready" not in names and not any(name in COMMANDS for name in names):
            listening = [values["state"] for _, name, values in events if name == "listener.state"]
            if time.time() - ended_at > NO_TRANSCRIPT_AFTER_S and listening[-1:] != ["transcribing"]:
                return
        elif (names.count("llm.started") == names.count("llm.finished") and not state.playing
                and time.time() - events[-1][0] > QUIET_FOR_S
                and not listens_for_a_reply(events, reply_within_s, time.time())):
            return


def listens_for_a_reply(events: list, within_s: float, now: float) -> bool:
    """Whether the app may still take what is said for a reply to what she
    has just said, with no wake phrase: the conversation has told the
    listener to listen on ("follow_up.open"), and the listener has not said
    that it is over, nor has the time passed in which it would have (it
    says nothing when it never listened: muted, or she spoke again)."""
    told = [at for at, name, _ in events if name == "follow_up.open"]
    if not told:
        return False
    over = any(at >= told[-1] and name == "listener.follow_up" and not values["open"] for at, name, values in events)
    return not over and now - told[-1] < within_s + 1.0


def her_last_sound_ended(played: Path) -> float | None:
    """When the last sound she made ended, as time.time(): by what the
    loudspeaker played, which is what somebody in the room hears. None if
    she has said nothing yet. A sound whose samples came slower than they are
    played ended later than its start and its length say (the voice, on a
    machine that is busy): the loudspeaker notes when it had played it out."""
    ends = [sound.get("ended", sound["started"] + sound["seconds"]) for sound in sounds_played(played)]
    return max(ends) if ends else None


def tap_the_screen(probes: Probes, said_at: float, after_s: float, screen, took: list) -> None:
    """Tap the screen `after_s` seconds after the command said at `said_at`
    has begun, and put in `took` how long the screen was busy with the tap.
    Without a screen, say on the bus what the screen says when it is tapped
    then: asleep a tap wakes her, and while she counts the seconds to
    shutting down it calls that off (aura/screen/screen.py)."""
    from core.bus import bus

    def begun() -> str | None:
        return next((name for at, name, _ in probes.events
                     if at >= said_at and name in ("sleep.begin", "shutdown.begin")), None)

    give_up = time.time() + ANSWER_LIMIT_S
    while begun() is None and time.time() < give_up:
        time.sleep(0.05)
    if begun() is None:
        return
    time.sleep(after_s)
    if screen:
        took.append(round(screen.tap(), 2))
    else:
        bus.emit("sleep.wake" if begun() == "sleep.begin" else "shutdown.abort")


def in_words_of(passages: dict) -> str:
    """How many passages the model was given, and what became of those the search was not sure of."""
    if passages.get("not_read"):
        return f"none read: {passages['not_read']} were found, the search was not sure of them, and she answered without them"
    return f"{len(passages['found'])} found" + (
        f", read after she did not know without them ({passages['first_without_s']:.2f} s)"
        if passages.get("first_without") == "did not know" else
        ", of which the search is not sure: she is asked without them first" if passages.get("not_sure") else "")


def passages_found(found: list) -> list[dict]:
    """What the app's search gave back, as the report has it: each passage
    with its heading before its text."""
    from ingest.api import where
    return [{"file": passage.file, "score": round(passage.score, 2),
             "text": " ".join(f"{passage.heading} {passage.text}".split()),
             # where it stands in its document, and each of its sentences with its place, if the index says
             **({"where": where.span(passage), "sentences": [as_place(sentence) for sentence in where.sentences(passage)]}
                if passage.parts else {})}
            for passage in found]


def as_place(sentence, score: float | None = None) -> dict:
    """A sentence of a document (ingest.where.Sentence) as the report has it."""
    return {"file": sentence.file, "page": sentence.page, "paragraph": sentence.paragraph,
            "sentence": sentence.sentence, "text": sentence.text,
            **({} if score is None else {"score": round(score, 2)})}


def rests_on(answer: str, found: list, question: str = "") -> dict:
    """The sentences of the passages `found` that `answer`, given to
    `question`, most likely rests on, likeliest first, as the app's search
    works it out, and how long that took."""
    from llm.engine import llm_engine
    began = time.time()
    given = llm_engine.said_in(answer, found, question) if answer and found else []
    return {"from": [as_place(sentence, score) for sentence, score in given], "from_s": round(time.time() - began, 2)}


def places_of(question: dict) -> list[dict]:
    """The places a question names for its answer ("where")."""
    places = question.get("where", [])
    return places if isinstance(places, list) else [places]


def in_words(place: dict) -> str:
    """"page 19, paragraph 2, sentence 1"."""
    return ", ".join(f"{part} {place[part]}" for part in ("page", "paragraph", "sentence") if place.get(part) is not None)


def agrees(expected: dict, given: dict, to: str) -> bool:
    """Whether the sentence `given` is at the place `expected`, as far as
    `to`: "page", "paragraph" or "sentence". To the sentence it also has
    the words the place names, if it names any."""
    parts = ("page", "paragraph", "sentence")
    parts = parts[:parts.index(to) + 1]
    return (all(given.get(part) == expected.get(part) for part in parts)
            and (to != "sentence" or plain(expected.get("words", "")) in plain(given["text"])))


def where_it_was(question: dict, result: dict) -> dict | None:
    """How what came back agrees with the places the question names for
    its answer: whether the passages found have them, and whether the
    sentence the answer is said to rest on is one of them, each by page,
    by paragraph and by sentence. None if the question names no place."""
    places = places_of(question)
    if not places:
        return None
    need = all if question.get("all") else any
    # A sentence too long for a passage is in two, a part in each: what was found of it counts together.
    parts: dict[tuple, dict] = {}
    for passage in (result.get("passages") or {}).get("found", []):
        for sentence in passage.get("sentences", []):
            place = (sentence["file"], sentence["page"], sentence["paragraph"], sentence["sentence"])
            if place in parts:
                parts[place]["text"] += " " + sentence["text"]
            else:
                parts[place] = dict(sentence)
    given = list(parts.values())
    about = {"expected": places,
             "found": {to: need(any(agrees(place, sentence, to) for sentence in given) for place in places)
                       for to in ("page", "paragraph", "sentence")}}
    rests = (result.get("answer") or {}).get("from")
    if rests is not None:
        about["answer"] = {to: bool(rests) and any(agrees(place, rests[0], to) for place in places)
                           for to in ("page", "paragraph", "sentence")}
        about["answer_among_three"] = any(agrees(place, one, "sentence") for place in places for one in rests[:3])
    return about


def sounds_played(folder: Path) -> list[dict]:
    """What bin/aplay played so far, in order: when each sound started, its
    samples, and the file it came from (None for speech made on the spot)."""
    sounds = []
    for about in folder.glob("*.json"):
        sound = json.loads(about.read_text())
        sound["pcm"] = about.with_suffix(".pcm").read_bytes()
        sound["seconds"] = len(sound["pcm"]) / (sound["rate"] * sound["channels"] * sound["width"])
        sounds.append(sound)
    return sorted(sounds, key=lambda sound: sound["started"])


def measure(question: dict, utterance: user.Utterance, said_at: float, until: float,
            probes: Probes, sounds: list[dict], wake_threshold: float, reply: dict | None = None,
            after_her: tuple[float, float] | None = None) -> dict:
    """What each stage did with one question, from what was noted between
    `said_at` and `until`. Times in the result are in seconds. `reply` is
    what the app's LLM engine says of how its last reply went (its
    `timing`), if that reply was to this question. `after_her` is for an
    entry said a given time after Aura's last sound ("after"): when that
    sound ended and when the entry's first sound came."""
    events = [event for event in probes.events if said_at <= event[0] < until]
    ended_at = said_at + utterance.ends_s
    result: dict = {"asked": question.get("ask") or question.get("wav")
                             or question["say"] + (f' [then {question["then"]}]' if "then" in question else ""),
                    "to_be_answered": not question.get("unanswered", False)}
    if after_her:
        her_end, first_sound_at = after_her
        # The speaker says she has finished a moment after her last sound, the listener waits its
        # ECHO_HOLDOFF_S from there, and then says that it listens for a reply.
        listens = [at for at, event, values in probes.events
                   if event == "listener.follow_up" and values["open"] and her_end <= at < until]
        result["after_her"] = {"said_s": round(first_sound_at - her_end, 2),
                               "listened_from_s": round(listens[0] - her_end, 2) if listens else None}

    def when(name: str, **having) -> float | None:
        return next((at for at, event, values in events if event == name
                     and all(values.get(key) == value for key, value in having.items())), None)

    def after_question(at: float | None) -> float | None:
        return None if at is None else round(at - ended_at, 2)

    # Wake word: the first score at the threshold, or the best one if none got there.
    scores = [(at, score) for at, score in probes.wake_scores if said_at <= at < until]
    woke = next(((at, score) for at, score in scores if score >= wake_threshold), None)
    result["wake_word"] = {
        "heard": woke is not None,
        "score": round(woke[1] if woke else max((score for _, score in scores), default=0.0), 2),
    }
    if woke and utterance.wake_ends_s is not None:
        result["wake_word"]["after_phrase_s"] = round(woke[0] - (said_at + utterance.wake_ends_s), 2)

    # Transcript, and the Whisper run it came from. Without one, what Whisper made of each recording.
    transcript_at = when("transcript.ready")
    runs = [run for run in probes.transcriptions if said_at <= run[0] < until]
    if transcript_at is None:
        result["transcript"] = None
        result["rejected"] = [run[2][0] for run in runs]
        result["recordings"] = sum(1 for _, event, values in events if event == "listener.vad" and values["active"])
    else:
        start, end, (text, log_prob, _) = [run for run in runs if run[1] <= transcript_at][-1]
        result["transcript"] = {"text": text, "whisper_s": round(end - start, 2), "log_prob": round(log_prob, 2),
                                "begun_s": after_question(start), "ready_s": after_question(transcript_at)}
        # The recording that was transcribed ended when the speech detector
        # let go, which is after Whisper was begun on it (the listener begins
        # Whisper in the silence that may be the end); its length says where
        # it began.
        recorded = next(values["audio"] for _, event, values in events if event == "audio.captured")
        stopped_at = [at for at, event, values in events
                      if event == "listener.vad" and not values["active"] and at <= transcript_at][-1]
        result["recording"] = {"length_s": round(len(recorded) / RATE, 2), "ended_s": after_question(stopped_at)}
        if utterance.question_starts_s is not None:
            result["recording"]["began_before_question_s"] = round(
                said_at + utterance.question_starts_s - (stopped_at - len(recorded) / RATE), 2)
        result["_recorded"] = recorded

    # Passages found in the documents for the question.
    searches = [search for search in probes.searches if said_at <= search[0] < until]
    result["passages"] = None
    found_at = None
    if searches:
        start, found_at, found = searches[0]
        result["passages"] = {"search_s": round(found_at - start, 2), "found_s": after_question(found_at),
                              "found": passages_found(found), "not_read": probes.not_read.get(start, 0),
                              "first_without": (reply or {}).get("first_without"),
                              "first_without_s": round((reply or {}).get("first_without_s", 0.0), 2)}

    # Answer: the sentences the LLM client sent to the speaker.
    sentences = [(at, values["text"]) for at, event, values in events if event == "llm.sentence"]
    result["answer"] = {"text": " ".join(text for _, text in sentences),
                        "first_sentence_s": after_question(sentences[0][0] if sentences else None),
                        "finished_s": after_question(when("llm.finished"))}
    result["asked_the_llm"] = when("llm.started") is not None
    if reply and "first_token_s" in reply and found_at is not None and sentences:
        # the engine counts from when the reply was asked for, which is when the search began
        first_token_at = found_at - reply["search_s"] + reply["first_token_s"]
        result["answer"].update(first_token_s=after_question(first_token_at), prompt_tokens=reply["prompt_tokens"],
                                tokens=reply["tokens"], written_s=round(reply["written_s"], 2))
    result["commands"] = [event for _, event, _ in events if event in COMMANDS]
    result["said"] = [values["text"] for _, event, values in events if event == "tts.sentence"]

    # Speech: sounds given to aplay on its input are words. (A sound aplay was given as a file is not part
    # of the answer; the speaker gives it none since the volume is in the samples, a recording's too.)
    played = [sound for sound in sounds if said_at <= sound["started"] < until]
    spoken = words = [sound for sound in played if sound["file"] is None]
    # The phrase said while the answer is worked out ("Let me check the lease.": llm/client.py): what it was,
    # when it was written, and its sound, which is the first of the words when it was said. The words after
    # it are the answer's, and the wait for the answer is counted to those.
    result["phrase"] = None
    phrases = [(at, values["text"]) for at, event, values in events if event == "llm.filler"]
    if phrases:
        result["phrase"] = {"text": phrases[0][1], "written_s": after_question(phrases[0][0]), "first_sound_s": None}
        if words and result["said"][:1] == [phrases[0][1]]:
            sound, words = words[0], words[1:]
            result["phrase"].update(first_sound_s=after_question(sound["started"]), length_s=round(sound["seconds"], 2),
                                    ended_s=after_question(sound["started"] + sound["seconds"]))
    result["speech"] = {"first_sound_s": after_question(played[0]["started"] if played else None),
                        "first_words_s": after_question(words[0]["started"] if words else None),
                        "length_s": round(sum(sound["seconds"] for sound in words), 2),
                        # from the end of one sentence's sound to the start of the next one's
                        "between_sentences_s": [round(after["started"] - before["started"] - before["seconds"], 2)
                                                for before, after in zip(words, words[1:])],
                        "ended_s": after_question(words[-1]["started"] + words[-1]["seconds"] if words else None)}
    result["_spoken"] = spoken
    result["wait"] = wait_in_parts(result)

    result["asked_at"] = said_at
    result["checks"] = checks(question, result)
    return result


def wait_in_parts(result: dict) -> dict | None:
    """The wait from the question's last word to the answer's first sound,
    in the parts of WAIT, and "in_all". None if there was no answer in
    words, or the model's first token was not timed."""
    if not result.get("transcript") or not result.get("passages"):
        return None
    marks = [result["recording"]["ended_s"], result["transcript"]["ready_s"], result["passages"]["found_s"],
             result["answer"].get("first_token_s"), result["answer"]["first_sentence_s"], result["speech"]["first_words_s"]]
    if None in marks:
        return None
    parts = {name: round(mark - before, 2) for (name, _), before, mark in zip(WAIT, [0.0, *marks], marks)}
    return {**parts, "in_all": marks[-1]}


def where_the_wait_went(results: list[dict]) -> list[str]:
    """The parts of the wait over all the questions that have them, as
    lines of the report: each part in the middle of the questions and at
    its longest, and its share of the whole."""
    waits = [result["wait"] for result in results if result.get("wait")]
    if not waits:
        return []
    whole = statistics.median(wait["in_all"] for wait in waits)
    lines = [f"Where the wait went, from the question's last word to the answer's first sound ({len(waits)} questions; "
             "the middle one, the longest):"]
    for name, what in WAIT:
        took = [wait[name] for wait in waits]
        lines.append(f"  {what:<36} {statistics.median(took):5.2f} s  {max(took):5.2f} s  "
                     f"{100 * statistics.median(took) / whole:3.0f} %")
    lines.append(f"  {'in all':<36} {whole:5.2f} s  {max(wait['in_all'] for wait in waits):5.2f} s")
    # With a phrase said while the answer is worked out, her first sound is the phrase's, and the voice's part
    # above has in it the answer's wait for the phrase to be over.
    # Those given none have one only for the conversation so far or a look for Memory (llm/client.py), apart.
    waited = [result for result in results if result.get("wait")]
    given = [result for result in waited if (result.get("passages") or {}).get("found")]
    for among, what in ((given, "that were given passages"), ([result for result in waited if not any(result is one for one in given)],
                                                              "that were given none (the conversation so far, or a look for Memory)")):
        heard = [result for result in among if (result.get("phrase") or {}).get("first_sound_s") is not None]
        if heard:
            first = [result["phrase"]["first_sound_s"] for result in heard]
            lines.append(f"  For {len(heard)} of the {len(among)} {what} a phrase was said meanwhile: her first sound came "
                         f"{statistics.median(first):.2f} s after the question's last word (the longest {max(first):.2f} s), "
                         f"and the answer's {statistics.median(result['wait']['in_all'] for result in heard):.2f} s.")
    return lines


def where_the_answers_came_from(results: list[dict]) -> list[str]:
    """How the places the questions name for their answers agree with what
    came back, over all the questions that name one, as lines of the report."""
    about = [result["where"] for result in results if result.get("where")]
    if not about:
        return []
    def count(which: str, to: str) -> str:
        have = [one[which][to] for one in about if which in one]
        return f"{sum(have)} of {len(have)}"
    lines = [f"Where the answers are, for the {len(about)} questions that name the place:",
             f"  in the passages found:       the page {count('found', 'page')}, the paragraph {count('found', 'paragraph')}, "
             f"the sentence {count('found', 'sentence')}"]
    if any("answer" in one for one in about):
        among = [one["answer_among_three"] for one in about if "answer" in one]
        lines.append(f"  the sentence the answer is said to rest on: the page {count('answer', 'page')}, "
                     f"the paragraph {count('answer', 'paragraph')}, the sentence {count('answer', 'sentence')} "
                     f"(among the first three: {sum(among)} of {len(among)})")
    return lines


def words(text: str) -> list[str]:
    """The words of `text` without case and punctuation, for comparing transcripts."""
    return re.sub(r"[^\w\s']", " ", text.lower()).split()


def plain(text: str) -> str:
    """`text` for looking a fact up in: one case, single spaces, "1,240" as
    "1240", and letters a PDF joined ("ﬀ") apart again."""
    text = unicodedata.normalize("NFKC", text).lower()
    return " ".join(re.sub(r"(?<=\d),(?=\d{3})", "", text).split())


# How an answer says that the documents do not have what was asked: a "not"
# or "no" and, later in the sentence, what was not done or is not there.
NOT_FOUND = re.compile(
    r"(\bnot|n't|\bno|\bcannot|\bunable)\b[^.?!]*\b(find|found|mention\w*|list\w*|shown?|stated?|given?|specif\w*|"
    r"includ\w*|record\w*|appear\w*|say|contain\w*|have|information|details?|in (your|the) (documents?|notes?))\b", re.I)


def says(answer: str, fact: str) -> bool:
    """Whether `answer` has `fact` in it. A number is not found inside a
    longer one: "750" is not in "1,750", nor "September 2" in "September 2026".
    A fact that ends in a decimal is found with zeros after it, or without them:
    "1199.4" in "1199.40", and "1199.40" in "1199.4", but not "1199.4" in "1199.45"."""
    fact = plain(fact)
    decimal = re.search(r"\d\.\d*?(0*)$", fact)
    pattern = re.escape(fact[:len(fact) - len(decimal.group(1))]) + "0*" if decimal else re.escape(fact)
    return re.search(r"(?<!\d)" + pattern + r"(?!\d)", plain(answer)) is not None


def checks(question: dict, result: dict, answered: bool = True) -> list[dict]:
    """Whether the question came out as the scenario expects. With
    `answered` false only the search is checked: nothing was asked of the LLM."""
    found = (result.get("passages") or {}).get("found", [])
    outcome = []
    if "hears" in question:
        heard = (result["transcript"] or {}).get("text", "")
        outcome.append({"what": f'it was heard as "{question["hears"]}"', "ok": words(heard) == words(question["hears"])})
    if answered:
        # the model writes "don’t" as often as "don't", and the scenarios say it the second way
        answer = result["answer"]["text"].replace("\u2019", "'")
        for expected in question.get("expect", []):
            any_of = expected if isinstance(expected, list) else [expected]
            outcome.append({"what": "the answer says " + " or ".join(f'"{one}"' for one in any_of),
                            "ok": any(says(answer, way) for one in any_of for way in at_the_time(one, result["asked_at"]))})
        outcome += [{"what": f'the answer does not say "{pattern}"', "ok": not re.search(pattern, answer, re.I)}
                    for pattern in question.get("never", [])]
        if question.get("not_found"):
            outcome.append({"what": "the answer says it was not found", "ok": bool(NOT_FOUND.search(answer))})
    if "source" in question:
        files = question["source"] if isinstance(question["source"], list) else [question["source"]]
        outcome.append({"what": f"a passage from {' or '.join(files)} was found",
                        "ok": any(passage["file"] in files for passage in found)})
    for wanted in ([question["passage"]] if isinstance(question.get("passage"), str) else question.get("passage", [])):
        outcome.append({"what": f'a passage with "{wanted}" was found',
                        "ok": any(plain(wanted) in plain(passage["text"]) for passage in found)})
    places = places_of(question)
    if places:
        about = where_it_was(question, result)
        outcome.append({"what": "a passage that was found has " + (" and " if question.get("all") else " or ").join(
                                    in_words(place) for place in places),
                        "ok": about["found"]["sentence"]})
    if question.get("no_passages"):
        # The search alone cannot say of what it is not sure of: she is asked without it first, and it is read
        # only if she does not know (llm/engine.py, SURE_FROM). With the model, `found` is what she was given.
        not_sure = not answered and bool((result.get("passages") or {}).get("not_sure"))
        outcome.append({"what": "it was given nothing of the documents" + (", unless she does not know without them" if not_sure else ""),
                        "ok": not found or not_sure})
    if question.get("unanswered"):
        outcome.append({"what": "nothing was passed on to be answered", "ok": result["transcript"] is None})
    if "does" in question:
        outcome.append({"what": "the app did " + ", ".join(question["does"]) + " and did not ask the LLM",
                        "ok": result["commands"] == question["does"] and not result["asked_the_llm"]})
    outcome += [{"what": f'Aura says "{words}"', "ok": any(says(sentence, words) for sentence in result["said"])}
                for words in question.get("says", [])]
    return outcome


def at_the_time(expected: str, asked_at: float) -> list[str]:
    """`expected` with "{time}" and "{weekday}" filled in for a question
    asked at `asked_at`, and for a minute later, when it may have been answered."""
    ways = []
    for at in (asked_at, asked_at + 60):
        now = time.localtime(at)
        ways.append(expected.replace("{time}", f"{now.tm_hour % 12 or 12}:{now.tm_min:02d}")
                            .replace("{weekday}", time.strftime("%A", now)))
    return ways


def failed(results: list[dict]) -> list[int]:
    """The numbers of the questions that did not come out as expected. One
    that was not answered counts, unless the scenario says it should not be."""
    return [number for number, result in enumerate(results, 1)
            if (result["transcript"] is None and result["to_be_answered"])
            or not all(check["ok"] for check in result["checks"])]


def describe(number: int, result: dict) -> str:
    """One question's result as the lines of the report."""
    def seconds(value) -> str:
        return "never" if value is None else f"{value:.2f} s"

    lines = [f'{number}. "{result["asked"]}"']
    def line(stage: str, text: str) -> None:
        lines.append(f"   {stage:<11} {text}")

    wake = result["wake_word"]
    if not wake["heard"]:
        line("wake word", f"not heard (best score {wake['score']:.2f})")
    elif "after_phrase_s" in wake:
        line("wake word", f"heard {seconds(wake['after_phrase_s'])} after the phrase ended (score {wake['score']:.2f})")
    else:
        line("wake word", f"heard (score {wake['score']:.2f})")
    if "after_her" in result:
        after = result["after_her"]
        line("after her", f"said {seconds(after['said_s'])} after her last sound; "
             + ("she did not listen for a reply" if after["listened_from_s"] is None
                else f"she listened for a reply from {seconds(after['listened_from_s'])} after it"))

    def with_checks() -> str:
        if "screen" in result:
            line("screen", frames(result["screen"]) + f"; {len(result['screen']['pictures'])} pictures"
                 + (f"; the tap kept it busy for {result['screen']['tap_s']:.2f} s" if "tap_s" in result["screen"] else ""))
        for check in result["checks"]:
            line("check", f"{'ok' if check['ok'] else 'FAILED'}: {check['what']}")
        return "\n".join(lines)

    def what_it_did() -> None:
        if result["commands"]:
            line("command", ", ".join(result["commands"]))
            line("said", " ".join(f'"{sentence}"' for sentence in result["said"]) or "nothing")

    transcript = result["transcript"]
    if transcript is None:
        line("recording", f"{result['recordings']} made, none answered"
                          + "".join(f'; Whisper heard "{text}"' for text in result["rejected"]))
        what_it_did()       # the wake phrase alone wakes her
        return with_checks()
    recording = result["recording"]
    before = recording.get("began_before_question_s")
    began = ("" if before is None else f"from {seconds(before)} before the question " if before >= 0
             else f"from {seconds(-before)} INTO the question ")
    line("recording", f"{seconds(recording['length_s'])}, {began}to {seconds(recording['ended_s'])} after the last word")
    line("transcript", f'"{transcript["text"]}" (Whisper took {seconds(transcript["whisper_s"])}, '
                       f'begun {seconds(transcript["begun_s"])} after the last word)')

    passages = result["passages"]
    if passages is None:
        line("passages", "the documents were not searched")
    else:
        line("passages", in_words_of(passages) + f" (the search took {seconds(passages['search_s'])})")
        for passage in passages["found"]:
            line("", f"{passage['score']:.2f}  {passage['file']}"
                     + (f" ({passage['where']})" if passage.get("where") else "") + f": {passage['text'][:90]}...")

    answer, speech = result["answer"], result["speech"]
    phrase = result.get("phrase")
    if phrase and phrase.get("not_said"):
        line("phrase", f'"{phrase["text"]}", written in {seconds(phrase["took_s"])}, NOT said ({phrase["not_said"]}); '
             "nothing is said in its place")
    elif phrase:
        line("phrase", f'"{phrase["text"]}"' + (f' (in place of "{phrase["in_place_of"]}", which is not said: {phrase["why"]})'
                                                if phrase.get("in_place_of") else "")
             + f', written {seconds(phrase["written_s"])} after the question ended, '
             + ("not heard" if phrase["first_sound_s"] is None else
                f'heard from {seconds(phrase["first_sound_s"])} to {seconds(phrase["ended_s"])}; the answer\'s first '
                f'sentence was written at {seconds(answer["first_sentence_s"])} and heard from '
                f'{seconds(speech["first_words_s"])}'))
    line("answer", f'"{answer["text"]}"' if answer["text"] else "none from the LLM")
    for rests in answer.get("from", [])[:1]:
        line("from", f'{in_words(rests)} of {rests["file"]} ({rests["score"]:.2f}): "{" ".join(rests["text"].split())[:90]}"')
    if result.get("where") and "answer" in result["where"]:
        agreed = result["where"]["answer"]
        line("", "the place the scenario names: " + ("the same sentence" if agreed["sentence"]
             else "the same paragraph, another sentence" if agreed["paragraph"]
             else "the same page, another paragraph" if agreed["page"] else "another page")
             + " (" + " or ".join(in_words(place) for place in result["where"]["expected"]) + ")")
    what_it_did()
    between = speech["between_sentences_s"]
    line("speech", "no words" if not speech["length_s"] else f"{seconds(speech['length_s'])} of words"
         + (f" in {len(between) + 1} sentences, {seconds(max(between))} at most from one to the next" if between else "")
         + f", over {seconds(speech['ended_s'])} after the question ended")
    line("timeline", "after the question ended: "
         + f"recorded {seconds(recording['ended_s'])}, transcribed {seconds(transcript['ready_s'])}, "
         + f"first sound {seconds(speech['first_sound_s'])}, "
         + (f"passages {seconds(passages['found_s'])}, " if passages else "")
         + (f"first token {seconds(answer['first_token_s'])}, " if "first_token_s" in answer else "")
         + f"first sentence {seconds(answer['first_sentence_s'])}, first words {seconds(speech['first_words_s'])}")
    return with_checks()


def frames(drawn: dict) -> str:
    """How smoothly the screen was drawn (what Screen.drawn() gave), in words."""
    if not drawn["frames"] or not drawn["seconds"]:
        return "not drawn"
    waits, longest = len(drawn["waits"]), f"{drawn['longest_wait_ms']:.0f} ms"
    held_up = (f"no wait of over 50 ms between two frames (the longest {longest})" if not waits
               else f"1 wait of over 50 ms between two frames, of {longest}" if waits == 1
               else f"{waits} waits of over 50 ms between two frames, the longest {longest}")
    return f"{drawn['frames'] / drawn['seconds']:.0f} frames a second for {drawn['seconds']:.0f} s; {held_up}"


def write_wav(path: Path, samples: bytes, rate: int, channels: int = 1) -> None:
    with wave.open(str(path), "wb") as file:
        file.setnchannels(channels)
        file.setsampwidth(2)
        file.setframerate(rate)
        file.writeframes(samples)


def as_int16(sound: np.ndarray) -> bytes:
    return np.clip(sound * 32767.0, -32768, 32767).astype(np.int16).tobytes()


def heard_by_the_microphone(question: dict, phrase: str, scenario: Path, quiet_before_s: float | None = None) -> user.Utterance:
    """The audio of one entry of questions.json. `quiet_before_s` is how long
    after the start its first sound comes, for an entry that is said a given
    time after Aura's last sound ("after"); otherwise as long as ever."""
    quiet = {} if quiet_before_s is None else {"quiet_before_s": quiet_before_s}
    if "ask" in question:
        return user.asking(phrase, question["ask"], **quiet)
    if "say" in question:
        return user.saying(question["say"], user.read_wav(scenario / question["then"]) if "then" in question else None,
                           a_question="after" in question, **quiet)
    return user.recorded(scenario / question["wav"])


def index_documents(scenario: Path, data: Path, index: Path | None = None) -> dict:
    """Copy the scenario's documents into the app's data folder and take them in with the app's
    ingest (what aura-ingest.service runs). With `index`, what an ingest has made already (a
    board's data/embeddings/ingest.db, of what was uploaded there, or a run's) is copied there
    in their place, without the conversations that were put away there (aura/ingest/memory/):
    a run begins as a device that was asked nothing, and a board's own are the user's."""
    from ingest import api
    from ingest.run import Ingest
    if index:
        if index.suffix != ".db":
            raise SystemExit(f"{index} is not an ingest's database (data/embeddings/ingest.db): an index.npz was "
                             "made by the ingest of before, and this app does not read it")
        into = api.database(data)
        into.parent.mkdir(parents=True)
        for beside in index.parent.glob(index.name + "*"):         # the file, and what was written to it last
            shutil.copy(beside, into.parent / (into.name + beside.name[len(index.name):]))
        # ... with the maps of its documents, where there are some beside it (aura/llm/maps.py): those a
        # run with --maps made, or a board's own.
        if (index.parent / "maps").is_dir():
            shutil.copytree(index.parent / "maps", into.parent / "maps")
        made = api.Documents(data)
        passages, files, unreadable = made.every(), sorted(made.files()), made.unreadable()
        left_out = made.forget_talk()
        made.close()
        if not passages:
            raise SystemExit(f"{index} has no passages this app can use: it is empty, or was made another way "
                             "(the ingest makes it again when it is started with this code)")
        placed = sum(bool(passage.parts) for passage in passages)
        tell(f"Documents: the ingest's database at {index}, {len(passages)} passages of {len(files)} files "
             f"({', '.join(files)}); {placed} of the passages say where they stand in their document"
             + (f"; {left_out} exchange(s) of earlier conversations in it are left out" if left_out else ""))
        return {"index": str(index), "files": len(files), "names": files, "passages": len(passages),
                "with_their_place": placed, "unreadable": unreadable}
    documents = scenario / "documents"      # a scenario without the folder is a device nothing was uploaded to
    if documents.is_dir():                  # with the folders in it, as a directory is uploaded
        shutil.copytree(documents, data / "input", ignore=shutil.ignore_patterns("__pycache__", ".*"))
    else:
        (data / "input").mkdir(parents=True)

    began = time.time()
    ingest = Ingest(data)
    ingest.sync()
    documents = {"files": sum(path.is_file() for path in (data / "input").rglob("*")), "passages": ingest.passages(),
                 "unreadable": ingest.unreadable(), "index_s": round(time.time() - began, 1)}
    ingest.close()
    tell(f"Documents: {documents['files']} files indexed as {documents['passages']} passages in "
         f"{documents['index_s']} s, the embedding model's loading included"
         + "".join(f"\n  cannot use {name}: {why}" for name, why in documents["unreadable"].items()))
    return documents


def read_through(report: dict, wanted: bool) -> None:
    """The documents' maps (aura/llm/reads.py). In the app she reads a document through when it
    has arrived, and answers nothing meanwhile. Here that never happens by itself, in the middle
    of the questions: with `wanted` (--maps) every document that is to have a map and has none is
    read through now, before the first question, and the report says how long each took and how
    long was worked out for it; without, none is, and the documents are asked about as they are.
    After the LLM is loaded."""
    from llm import reads
    reads.READS_THROUGH = False
    if not wanted:
        return
    began = time.time()
    report["read_through"] = reads.reader.read(reads.reader.waiting())
    took = time.time() - began
    read = report["read_through"]
    tell(f"Read through: {len(read)} document(s), {sum(one['parts'] for one in read)} parts, in {took:.0f} s "
         f"({sum(one['worked_out_s'] for one in read):.0f} s were worked out for a board)"
         + "".join(f"\n  {one['parts']} parts, {one['chars']} characters, in {one['took_s']} s (worked out: "
                   f"{one['worked_out_s']} s); filed under {one['section']}"
                   + (f"; {one['left_out']} sentence(s) left out" if one["left_out"] else "") for one in read))


def questions_of(scenario: Path) -> list:
    """The scenario's questions.json: each entry a question, or a list of
    questions that are one conversation."""
    return json.loads((scenario / "questions.json").read_text())


def run(scenario: Path, questions: list[dict], out: Path, log: AppLog, screen=None,
        settings: list[str] = (), index: Path | None = None, maps: bool = False) -> dict:
    """Index the scenario's documents, start the app and ask the questions.
    `screen` is the app's screen if it is shown (watching.Watching);
    `settings`, `index` and `maps` are what --set, --index and --maps gave."""
    data, played = out / "data", out / "played"
    played.mkdir()
    room = prepare(data, played)
    probes = Probes()
    probes.attach()
    report: dict = {"scenario": str(scenario), "set": set_constants(list(settings)), "questions": []}
    if report["set"]:
        tell("Set for this run: " + ", ".join(f"{name} = {value!r}" for name, value in report["set"].items()))
    from speech import whisper_engine as whisper_module
    report["whisper_on"] = whisper_module.DEVICE
    report["documents"] = index_documents(scenario, data, index)

    # The models, in the order the boot loads them. The app's boot says on
    # the bus when each is loaded and when it is done (boot/orchestrator.py),
    # and the screen's ring goes by that; there is no boot here, so this
    # says it.
    from core.bus import bus
    from speech import speaker as speaker_module
    from speech.voice import voice
    from llm.engine import llm_engine
    from speech.whisper_engine import whisper_engine
    report["models"] = {}
    def load_voice() -> bool:
        speaker_module.warm_local_tts_background()
        speaker_module._local_tts_ready.wait()
        return voice.is_running()

    for name, load in (("Whisper", whisper_engine.load), ("LLM", llm_engine.load), ("voice", load_voice)):
        began = time.time()
        if not load():
            raise SystemExit(f"simulate: {name} did not load; see {out / 'app.log'}")
        report["models"][name] = round(time.time() - began, 1)
        bus.emit("boot.service_up", name=name.lower())
    tell("Models: " + ", ".join(f"{name} loaded in {took} s" for name, took in report["models"].items()))
    if screen:
        report["screen_while_the_models_loaded"] = screen.drawn()
        tell("Screen while they loaded: " + frames(report["screen_while_the_models_loaded"]))
    bus.emit("boot.complete")
    if screen:
        report["screen_while_the_models_loaded"]["pictures"] = screen.pictures()
    read_through(report, maps)

    # The app, wired as aura.py wires it.
    from dialog.conversation import Conversation
    from dialog.shutdown import Shutdown
    from speech.listener import FOLLOW_UP_S, Listener
    from llm.client import LLMClient
    from speech.speaker import Speaker
    from speech.volume import Volume
    from speech.wake_word import THRESHOLD
    llm_client, listener, speaker = LLMClient(), Listener(), Speaker()
    from core import config
    from llm.library import names_of_documents
    from speech.whisper_engine import whisper_engine
    whisper_engine.names_from(lambda most: names_of_documents(config.DATA_DIR, most))
    Volume()
    Conversation(speaker, llm_client)
    Shutdown(speaker)
    speaker.start()
    listener.start()
    began = time.time()
    while not any(name == "listener.state" for _, name, _ in probes.events):
        if time.time() - began > 60:
            raise SystemExit(f"simulate: the listener did not start; see {out / 'app.log'}")
        time.sleep(0.1)
    # The small model that writes the phrase said while an answer is worked out is started with the client
    # (llm/filler.py). On a device it has long been loaded when the first question comes.
    from llm.filler import filler
    if filler.is_running():
        filler.ready.wait(60)

    phrase = wake_phrase()
    tell(f'The app is listening for "{phrase}".\n')
    for number, question in enumerate(questions, 1):
        # An entry with "after" is said that long after her last sound ended: the quiet before its
        # first sound is what is left of that time now. (With nothing said by her yet, as any entry.)
        her_end = her_last_sound_ended(played) if "after" in question else None
        quiet = max(0.0, her_end + question["after"] - time.time()) if her_end else None
        utterance = heard_by_the_microphone(question, phrase, scenario, quiet)
        if screen:
            screen.question(number)
        said_at = room.say(utterance.sound)
        if "tap" in question:
            tap_took: list = []
            tap = threading.Thread(target=tap_the_screen, args=(probes, said_at, question["tap"], screen, tap_took))
            tap.start()
        a_reply_follows = "after" in (questions[number] if number < len(questions) else {})
        if a_reply_follows:
            # The reply's voice is made now (user.py keeps it), not in the time it is to be said in.
            heard_by_the_microphone(questions[number], phrase, scenario, 0.0)
        wait_until_answered(probes, said_at, said_at + utterance.ends_s, a_reply_follows, FOLLOW_UP_S)
        if "tap" in question:
            tap.join()
            wait_until_answered(probes, said_at, said_at + utterance.ends_s, a_reply_follows, FOLLOW_UP_S)
        result = measure(question, utterance, said_at, time.time(), probes, sounds_played(played), THRESHOLD,
                         reply=dict(llm_engine.timing), after_her=(her_end, said_at + quiet) if her_end else None)
        # Which sentence the answer rests on is worked out now, with nothing waiting for it.
        searched = [search for search in probes.searches if search[0] >= said_at]
        if searched and result["answer"]["text"]:
            result["answer"].update(rests_on(result["answer"]["text"], searched[0][2], result["transcript"]["text"]))
        result["where"] = where_it_was(question, result)
        # A phrase the small model wrote for this question and that was not said: what it was and why not.
        # When the plain phrase was said in its place, that is the phrase, and it says which it stands for.
        wrote = filler.wrote
        if result["transcript"] and wrote.get("question") == result["transcript"]["text"]:
            if result["phrase"] is None:
                result["phrase"] = {"text": wrote["phrase"], "took_s": round(wrote["took_s"], 2),
                                    "not_said": wrote["why"] or "the answer was there first"}
            elif wrote["why"]:
                result["phrase"].update(in_place_of=wrote["phrase"], why=wrote["why"])
        filler.wrote = {}
        result["app_log_from_s"] = round(said_at - log.began, 1)
        if screen:
            result["screen"] = {**screen.drawn(), "pictures": screen.pictures()}
            if "tap" in question and tap_took:
                result["screen"]["tap_s"] = tap_took[0]

        write_wav(out / f"{number}_heard.wav", as_int16(utterance.sound), RATE,
                  channels=1 if utterance.sound.ndim == 1 else utterance.sound.shape[1])
        if "_recorded" in result:
            write_wav(out / f"{number}_recording.wav", as_int16(result.pop("_recorded")), RATE)
        spoken = result.pop("_spoken")
        if spoken:
            write_wav(out / f"{number}_answer.wav", b"".join(sound["pcm"] for sound in spoken), spoken[0]["rate"])

        report["questions"].append(result)
        tell(describe(number, result) + "\n")
    return report


def the_model_is_let_go() -> None:
    """Before a run ends: llama.cpp's build for a Mac's GPU stops the process when it is taken down
    with a model still loaded, and the run would end as one that failed (LLMEngine.unload)."""
    engine = sys.modules.get("llm.engine")
    unload = getattr(getattr(engine, "llm_engine", None), "unload", None)
    if unload is not None:
        unload()


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the app's voice pipeline on this machine and report each stage.")
    parser.add_argument("scenario", type=Path, help="folder with documents/ and questions.json")
    parser.add_argument("--ask", action="append", metavar="QUESTION",
                        help="ask this in place of the scenario's questions (may be given more than once)")
    parser.add_argument("--out", type=Path, help="folder for the report and the audio (must not exist)")
    parser.add_argument("--screen", action="store_true",
                        help="show the app's new screen in a window, and report how smoothly it was drawn")
    parser.add_argument("--spoken", type=Path, metavar="DIR",
                        help="keep the user's voice in DIR, and take from there what has been said before")
    parser.add_argument("--index", type=Path, metavar="FILE",
                        help="ask what this ingest made (a board's data/embeddings/ingest.db) in place of the scenario's documents")
    parser.add_argument("--set", action="append", default=[], metavar="MODULE.NAME=VALUE",
                        help="for this run, give a constant of the app this value (JSON)")
    parser.add_argument("--only", metavar="N,N", help="say only the entries with these numbers, counted from 1")
    parser.add_argument("--maps", action="store_true",
                        help="have her read the long documents through first, for their maps (aura/llm/reads.py)")
    arguments = parser.parse_args()
    if arguments.spoken:
        user.KEPT = arguments.spoken.resolve()
        user.KEPT.mkdir(parents=True, exist_ok=True)

    only = {int(number) for number in (arguments.only or "").split(",") if number}
    questions = ([{"ask": text} for text in arguments.ask] if arguments.ask
                 else [question for number, entry in enumerate(questions_of(arguments.scenario), 1)
                       if not only or number in only
                       for question in (entry if isinstance(entry, list) else [entry])])
    out = (arguments.out or REPO / "scratch" / "simulate" / time.strftime("%Y%m%d-%H%M%S")).resolve()
    out.mkdir(parents=True)

    tell(f"Output: {out}\nTimes are this machine's" + ("" if gpu_for_whisper() else ", not the board's") + ".\n")
    with app_output_in(out) as log:
        options = {"settings": arguments.set, "index": arguments.index and arguments.index.resolve(),
                   "maps": arguments.maps}
        if arguments.screen:
            # Qt has this thread, and the simulation one of its own.
            sys.path.insert(0, str(REPO / "aura"))
            from watching import Watching
            screen = Watching(out)
            report = screen.run(lambda: run(arguments.scenario.resolve(), questions, out, log, screen, **options))
        else:
            report = run(arguments.scenario.resolve(), questions, out, log, **options)

    the_model_is_let_go()
    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    print("\n".join(where_the_wait_went(report["questions"]) + where_the_answers_came_from(report["questions"])))
    wrong = failed(report["questions"])
    print(f"{len(report['questions']) - len(wrong)} of {len(report['questions'])} questions came out as expected"
          + (f"; not: {', '.join(map(str, wrong))}" if wrong else "") + f". Details: {out}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
