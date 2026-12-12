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
the voice) at the board's versions, and all the app's code from reading the
microphone to running `aplay`. The voice's program is the board's at the
same version, built for this machine.

Stood in for: the microphone (room.py), the loudspeaker (bin/aplay) and the
user's voice (user.py). Whisper runs on the CPU. The
app's data folder is a new one inside the output folder, so the repository's
data/ is not touched.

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
    "say": "Hey Jarvis, what ..."   exactly these words: the phrase in one breath with the question, or no phrase
    "then": "sounds/chords.wav"     with "say": a sound that follows the words (a 16 kHz mono WAV file in the scenario)
    "wav": "kitchen.wav"            a recording of the wake phrase and the question (16 kHz, in the scenario folder)

and optionally what must come of it:

    "hears": "What day is it?"      the transcript, compared without case and punctuation
    "expect": ["Tuesday"]           every one of these is in the answer; ["3:20", "twenty past three"] in
                                    place of a word means one of them is. "{time}" and "{weekday}" stand
                                    for the time and the day when the question was asked
    "never": ["September"]          none of these is in the answer (regular expressions)
    "not_found": true               the answer says that it was not found in the documents
    "source": "household_notes.txt" a passage from this file was found (a list: from one of these)
    "passage": "is 750 dollars"     these words, as the document has them, are in a passage that was found
    "unanswered": true              nothing is passed on to be answered
    "does": ["sleep.begin"]         it is a command: the app does this and nothing else (the events of the bus
                                    in COMMANDS, in order), and the LLM is not asked
    "says": ["Good morning"]        every one of these is in what Aura says, the LLM's answer or not
    "tap": 4                        the screen is tapped this many seconds after the command begins (after
                                    "sleep.begin" or "shutdown.begin"). Without --screen the simulation
                                    says on the bus what the screen says when it is tapped then
    "user": "Elena Marsh"           ask.py only: the name the app has for the user while this is asked

An entry that is itself a list is a conversation of several questions. Here
that makes no difference; ask.py, which asks in text, starts each one afresh.

The words are spoken by macOS's `say`, so its commands work in them:
"In which month [[slnc 700]] was it serviced?" has a pause of 0.7 s.

The questions are one conversation: the app remembers the last few turns.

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
import json
import os
import re
import shutil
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
                                # stays deaf for 1 s after speech, so the next question must not come sooner)
ANSWER_LIMIT_S = 120.0          # no answer is waited for longer than this
# What a voice command does, as the app says it on the bus. After
# "shutdown.execute" the app powers the board off (aura.py); here nothing
# follows it, and the screen stays dark.
COMMANDS = ("sleep.begin", "sleep.wake", "shutdown.begin", "shutdown.called_off", "shutdown.execute")
EVENTS = (
    "listener.state", "listener.vad", "audio.captured", "transcript.ready",
    "llm.started", "llm.sentence", "llm.finished", "llm.error",
    "tts.started", "tts.sentence", "tts.finished", "bargein", "shutdown.tick",
) + COMMANDS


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

    def _event(self, name: str, **values) -> None:
        self.events.append((time.time(), name, values))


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
    listener._find_alsa_card = lambda *_args, **_kw: "simulated"
    whisper_engine.DEVICE = "cpu"
    whisper_engine.COMPUTE_TYPE = "int8"         # a CPU has no float16, the precision the board's GPU runs it in
    return room


def wake_phrase() -> str:
    """The phrase the app's wake word model listens for, read from the model."""
    import onnxruntime
    from speech.wake_word import MODEL_FILE, MODELS_DIR
    model = onnxruntime.InferenceSession(str(MODELS_DIR / MODEL_FILE), providers=["CPUExecutionProvider"])
    return model.get_modelmeta().custom_metadata_map["wake_word"]


def wait_until_answered(probes: Probes, said_at: float, ended_at: float) -> None:
    """Return when the app has finished with the question said at `said_at`."""
    from core.state import state
    while time.time() - ended_at < ANSWER_LIMIT_S:
        time.sleep(0.1)
        events = [event for event in probes.events if event[0] >= said_at]
        names = [name for _, name, _ in events]
        if "transcript.ready" not in names:
            listening = [values["state"] for _, name, values in events if name == "listener.state"]
            if time.time() - ended_at > NO_TRANSCRIPT_AFTER_S and listening[-1:] != ["transcribing"]:
                return
        elif (names.count("llm.started") == names.count("llm.finished") and not state.playing
                and time.time() - events[-1][0] > QUIET_FOR_S):
            return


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


def passages_found(found: list) -> list[dict]:
    """What the app's search gave back, as the report has it: each passage
    with its heading before its text."""
    return [{"file": passage.file, "score": round(passage.score, 2),
             "text": " ".join(f"{passage.heading} {passage.text}".split())} for passage in found]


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
            probes: Probes, sounds: list[dict], wake_threshold: float) -> dict:
    """What each stage did with one question, from what was noted between
    `said_at` and `until`. Times in the result are in seconds."""
    events = [event for event in probes.events if said_at <= event[0] < until]
    ended_at = said_at + utterance.ends_s
    result: dict = {"asked": question.get("ask") or question.get("wav")
                             or question["say"] + (f' [then {question["then"]}]' if "then" in question else ""),
                    "to_be_answered": not question.get("unanswered", False)}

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
    if searches:
        start, end, found = searches[0]
        result["passages"] = {"search_s": round(end - start, 2), "found_s": after_question(end),
                              "found": passages_found(found)}

    # Answer: the sentences the LLM client sent to the speaker.
    sentences = [(at, values["text"]) for at, event, values in events if event == "llm.sentence"]
    result["answer"] = {"text": " ".join(text for _, text in sentences),
                        "first_sentence_s": after_question(sentences[0][0] if sentences else None),
                        "finished_s": after_question(when("llm.finished"))}
    result["asked_the_llm"] = when("llm.started") is not None
    result["commands"] = [event for _, event, _ in events if event in COMMANDS]
    result["said"] = [values["text"] for _, event, values in events if event == "tts.sentence"]

    # Speech: sounds given to aplay on its input are words. (A sound aplay was given as a file is not part
    # of the answer; the speaker gives it none since the volume is in the samples, a recording's too.)
    played = [sound for sound in sounds if said_at <= sound["started"] < until]
    words = [sound for sound in played if sound["file"] is None]
    result["speech"] = {"first_sound_s": after_question(played[0]["started"] if played else None),
                        "first_words_s": after_question(words[0]["started"] if words else None),
                        "length_s": round(sum(sound["seconds"] for sound in words), 2),
                        # from the end of one sentence's sound to the start of the next one's
                        "between_sentences_s": [round(after["started"] - before["started"] - before["seconds"], 2)
                                                for before, after in zip(words, words[1:])],
                        "ended_s": after_question(words[-1]["started"] + words[-1]["seconds"] if words else None)}
    result["_spoken"] = words

    result["asked_at"] = said_at
    result["checks"] = checks(question, result)
    return result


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
    longer one: "750" is not in "1,750", nor "September 2" in "September 2026"."""
    return re.search(r"(?<!\d)" + re.escape(plain(fact)) + r"(?!\d)", plain(answer)) is not None


def checks(question: dict, result: dict, answered: bool = True) -> list[dict]:
    """Whether the question came out as the scenario expects. With
    `answered` false only the search is checked: nothing was asked of the LLM."""
    found = (result.get("passages") or {}).get("found", [])
    outcome = []
    if "hears" in question:
        heard = (result["transcript"] or {}).get("text", "")
        outcome.append({"what": f'it was heard as "{question["hears"]}"', "ok": words(heard) == words(question["hears"])})
    if answered:
        answer = result["answer"]["text"]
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
    if "passage" in question:
        outcome.append({"what": f'a passage with "{question["passage"]}" was found',
                        "ok": any(plain(question["passage"]) in plain(passage["text"]) for passage in found)})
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

    def with_checks() -> str:
        if "screen" in result:
            line("screen", frames(result["screen"]) + f"; {len(result['screen']['pictures'])} pictures"
                 + (f"; the tap kept it busy for {result['screen']['tap_s']:.2f} s" if "tap_s" in result["screen"] else ""))
        for check in result["checks"]:
            line("check", f"{'ok' if check['ok'] else 'FAILED'}: {check['what']}")
        return "\n".join(lines)

    transcript = result["transcript"]
    if transcript is None:
        line("recording", f"{result['recordings']} made, none answered"
                          + "".join(f'; Whisper heard "{text}"' for text in result["rejected"]))
        return with_checks()
    recording = result["recording"]
    began = (f"from {seconds(recording['began_before_question_s'])} before the question "
             if "began_before_question_s" in recording else "")
    line("recording", f"{seconds(recording['length_s'])}, {began}to {seconds(recording['ended_s'])} after the last word")
    line("transcript", f'"{transcript["text"]}" (Whisper took {seconds(transcript["whisper_s"])}, '
                       f'begun {seconds(transcript["begun_s"])} after the last word)')

    passages = result["passages"]
    if passages is None:
        line("passages", "the documents were not searched")
    else:
        line("passages", f"{len(passages['found'])} found (the search took {seconds(passages['search_s'])})")
        for passage in passages["found"]:
            line("", f"{passage['score']:.2f}  {passage['file']}: {passage['text'][:90]}...")

    answer, speech = result["answer"], result["speech"]
    line("answer", f'"{answer["text"]}"' if answer["text"] else "none from the LLM")
    if result["commands"]:
        line("command", ", ".join(result["commands"]))
        line("said", " ".join(f'"{sentence}"' for sentence in result["said"]) or "nothing")
    between = speech["between_sentences_s"]
    line("speech", "no words" if not speech["length_s"] else f"{seconds(speech['length_s'])} of words"
         + (f" in {len(between) + 1} sentences, {seconds(max(between))} at most from one to the next" if between else "")
         + f", over {seconds(speech['ended_s'])} after the question ended")
    line("timeline", "after the question ended: "
         + f"recorded {seconds(recording['ended_s'])}, transcribed {seconds(transcript['ready_s'])}, "
         + f"first sound {seconds(speech['first_sound_s'])}, "
         + (f"passages {seconds(passages['found_s'])}, " if passages else "")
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


def heard_by_the_microphone(question: dict, phrase: str, scenario: Path) -> user.Utterance:
    """The audio of one entry of questions.json."""
    if "ask" in question:
        return user.asking(phrase, question["ask"])
    if "say" in question:
        return user.saying(question["say"], user.read_wav(scenario / question["then"]) if "then" in question else None)
    return user.recorded(scenario / question["wav"])


def index_documents(scenario: Path, data: Path) -> dict:
    """Copy the scenario's documents into the app's data folder and index
    them with the app's ingest (what aura-ingest.service runs)."""
    (data / "input").mkdir(parents=True)
    for document in sorted((scenario / "documents").iterdir()):
        shutil.copy(document, data / "input")

    from rag.ingest import Ingest
    began = time.time()
    ingest = Ingest(data)
    ingest.sync(settled_only=False)
    documents = {"files": len(list((data / "input").iterdir())), "passages": ingest.passages(),
                 "unreadable": ingest.unreadable(), "index_s": round(time.time() - began, 1)}
    tell(f"Documents: {documents['files']} files indexed as {documents['passages']} passages in "
         f"{documents['index_s']} s, the embedding model's loading included"
         + "".join(f"\n  cannot use {name}: {why}" for name, why in documents["unreadable"].items()))
    return documents


def questions_of(scenario: Path) -> list:
    """The scenario's questions.json: each entry a question, or a list of
    questions that are one conversation."""
    return json.loads((scenario / "questions.json").read_text())


def run(scenario: Path, questions: list[dict], out: Path, log: AppLog, screen=None) -> dict:
    """Index the scenario's documents, start the app and ask the questions.
    `screen` is the app's screen if it is shown (watching.Watching)."""
    data, played = out / "data", out / "played"
    played.mkdir()
    room = prepare(data, played)
    probes = Probes()
    probes.attach()
    report: dict = {"scenario": str(scenario), "questions": []}
    report["documents"] = index_documents(scenario, data)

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

    # The app, wired as aura.py wires it.
    from dialog.conversation import Conversation
    from dialog.shutdown import Shutdown
    from speech.listener import Listener
    from llm.client import LLMClient
    from speech.speaker import Speaker
    from speech.volume import Volume
    from speech.wake_word import THRESHOLD
    llm_client, listener, speaker = LLMClient(), Listener(), Speaker()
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

    phrase = wake_phrase()
    tell(f'The app is listening for "{phrase}".\n')
    for number, question in enumerate(questions, 1):
        utterance = heard_by_the_microphone(question, phrase, scenario)
        if screen:
            screen.question(number)
        said_at = room.say(utterance.sound)
        if "tap" in question:
            tap_took: list = []
            tap = threading.Thread(target=tap_the_screen, args=(probes, said_at, question["tap"], screen, tap_took))
            tap.start()
        wait_until_answered(probes, said_at, said_at + utterance.ends_s)
        if "tap" in question:
            tap.join()
            wait_until_answered(probes, said_at, said_at + utterance.ends_s)
        result = measure(question, utterance, said_at, time.time(), probes, sounds_played(played), THRESHOLD)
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


def main() -> int:
    parser = argparse.ArgumentParser(description="Run the app's voice pipeline on this machine and report each stage.")
    parser.add_argument("scenario", type=Path, help="folder with documents/ and questions.json")
    parser.add_argument("--ask", action="append", metavar="QUESTION",
                        help="ask this in place of the scenario's questions (may be given more than once)")
    parser.add_argument("--out", type=Path, help="folder for the report and the audio (must not exist)")
    parser.add_argument("--screen", action="store_true",
                        help="show the app's new screen in a window, and report how smoothly it was drawn")
    arguments = parser.parse_args()

    questions = ([{"ask": text} for text in arguments.ask] if arguments.ask
                 else [question for entry in questions_of(arguments.scenario)
                       for question in (entry if isinstance(entry, list) else [entry])])
    out = (arguments.out or REPO / "scratch" / "simulate" / time.strftime("%Y%m%d-%H%M%S")).resolve()
    out.mkdir(parents=True)

    tell(f"Output: {out}\nTimes are this machine's, not the board's.\n")
    with app_output_in(out) as log:
        if arguments.screen:
            # Qt has this thread, and the simulation one of its own.
            sys.path.insert(0, str(REPO / "aura"))
            from watching import Watching
            screen = Watching(out)
            report = screen.run(lambda: run(arguments.scenario.resolve(), questions, out, log, screen))
        else:
            report = run(arguments.scenario.resolve(), questions, out, log)

    (out / "report.json").write_text(json.dumps(report, indent=2) + "\n")
    wrong = failed(report["questions"])
    print(f"{len(report['questions']) - len(wrong)} of {len(report['questions'])} questions came out as expected"
          + (f"; not: {', '.join(map(str, wrong))}" if wrong else "") + f". Details: {out}")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
