"""
boot.voice_lock -- One person's voice opens her at the start.

A new device learns one voice (`_learn`): she asks the name, says it back,
and asks for three things to be told her, a few sentences each, which the
voice is learned from. Every start after that she asks to hear the voice
and stays locked until she does (`_unlock`). The boot runs this before it
is complete, so while she is locked nothing of the app has started: not the
listener, not the upload page.

    lock = VoiceLock(mic, enrollment, say, transcribe)
    opened = lock.run()         # returns when she is open, however long that takes

What she says is a line of boot/conversation_engine.py, made into sound by
the voice when it is said. A line that could not be said is left out and
she listens all the same.

Locked means locked:
  - A voice that is not the one she learned does not open her, and is not
    learned. Nobody is added after the first.
  - Nothing else opens her: no tap, no code, and no wait that runs out.
    With nobody in the room she asks once and then listens in silence.
  - She answers a voice that is not hers three times at the most, and then
    not again until the room has been quiet for a while (QUIET_LOOK_S): a
    television does not have her talking all evening.
  - A voice that is let in does not change what the next one is compared
    with.

To make a device new again, data/voice_profiles/ is removed on the board.
"""

from __future__ import annotations

import threading
from typing import Callable, NamedTuple, Optional

import numpy as np

from core.config import SAMPLE_RATE, EMBEDDING_MATCH_THRESHOLD
from boot.conversation_engine import NO_NAME, line, name_in, says_no, says_yes

ASKED_FOR_S = 12.0          # how long an answer to a line of hers is waited for
QUIET_LOOK_S = 300.0        # one look for a voice while nobody answers
NAME_MAX_S = 6.0            # a name, at the longest
SAMPLE_MAX_S = 12.0         # one of the things told her, at the longest
UNLOCK_MAX_S = 6.0          # what is said to open her, at the longest
SAMPLES = 3                 # how many things she asks to be told
ENOUGH_SPEECH_S = 6.0       # of them together, to learn a voice from
SAID_AT_MOST = 3            # lines in a row to voices that do not open her
# Her own line is not listened to: what the microphone kept of it while it
# played is read away, and its end in the room. As long as the listener
# leaves after her last sound (ECHO_HOLDOFF_S, speech/listener.py); what is
# said to her sooner than this after her line loses its beginning.
ECHO_S = 0.3


class Opened(NamedTuple):
    """How she was opened."""
    user_id: str
    enrolled: bool              # the voice was learned at this start
    name: str                   # the name given when it was learned; "" otherwise, and when none was heard
    score: Optional[float]      # how like the learned voice what opened her was; None when it was learned now


class VoiceLock:
    def __init__(self, mic, enrollment, say: Callable[[str], None], transcribe: Callable[[np.ndarray], str],
                 told: Callable[[str, str], None] = lambda phase, text: None, name: str = "",
                 stop: Optional[threading.Event] = None) -> None:
        """`mic` is the boot's microphone (BootMic), `enrollment` the voice
        she learned (VoiceEnrollment). `say` makes a line into sound and
        plays it to its end; `transcribe` gives what Whisper makes of a
        recording, "" when it cannot. `told` is given each step as the
        screen may show it. `name` is the name the app has for the user
        already (typed at the upload page): with one she does not ask."""
        self._mic = mic
        self._enrollment = enrollment
        self._say_it = say
        self._transcribe = transcribe
        self._told = told
        self._name = "" if name in NO_NAME else name
        self._stop = stop or threading.Event()
        self._said: list[str] = []

    def run(self) -> Optional[Opened]:
        """Learn a voice when there is none, else wait for the one she
        learned. None only when told to stop."""
        if self._enrollment.is_first_boot():
            return self._learn()
        return self._unlock()

    # ------------------------------------------------------------------
    # Locked: a voice has been learned
    # ------------------------------------------------------------------

    def _unlock(self) -> Optional[Opened]:
        print("[voice_lock] Locked. She opens when she hears the voice she learned")
        self._told("LOCKED", "Say a sentence to unlock")
        self._say("unlock_ask")
        answered = 0
        while not self._stop.is_set():
            audio = self._listen(UNLOCK_MAX_S, QUIET_LOOK_S)
            if audio is None:
                answered = 0            # the room has been quiet: the next voice is answered again
                continue
            try:
                heard = self._enrollment.compare(audio, SAMPLE_RATE)
            except Exception as error:
                print(f"[voice_lock] The voice could not be compared, and she stays locked: "
                      f"{type(error).__name__}: {error}")
                continue
            if heard.score is None:
                print(f"[voice_lock] {heard.speech_s:.1f} s of speech: too little to tell whose voice it is")
                answered = self._answer("too_short", "Say a whole sentence", answered)
                continue
            if heard.user_id is None:
                print(f"[voice_lock] Not the voice she learned (score {heard.score:.2f}, "
                      f"{EMBEDDING_MATCH_THRESHOLD:.2f} needed): she stays locked")
                answered = self._answer("not_known", "Voice not recognized", answered)
                continue
            print(f"[voice_lock] The voice she learned (score {heard.score:.2f}, "
                  f"{EMBEDDING_MATCH_THRESHOLD:.2f} needed): unlocked")
            self._told("UNLOCKED", "Unlocked")
            return Opened(heard.user_id, False, "", heard.score)
        return None

    def _answer(self, kind: str, shown: str, answered: int) -> int:
        """Say a line to a voice that did not open her, unless enough have been said."""
        self._told("LOCKED", shown)
        if answered < SAID_AT_MOST:
            self._say(kind)
        elif answered == SAID_AT_MOST:
            print("[voice_lock] She says no more to this until the room has been quiet")
        return answered + 1

    # ------------------------------------------------------------------
    # A new device: one voice is learned
    # ------------------------------------------------------------------

    def _learn(self) -> Optional[Opened]:
        print("[voice_lock] No voice has been learned: she learns the first person's")
        while not self._stop.is_set():
            name = self._name
            if not name:
                self._told("ASK_NAME", "What is your name?")
                self._say("name_ask")
                audio = self._listen(NAME_MAX_S, ASKED_FOR_S)
                if audio is None:
                    self._until_somebody_speaks()
                    continue
                name = self._the_name(audio)

            samples = self._the_samples()
            if samples is None:                 # nobody went on
                self._until_somebody_speaks()
                continue
            try:
                speech_s = sum(self._enrollment.speech_seconds(sample, SAMPLE_RATE) for sample in samples)
                if speech_s < ENOUGH_SPEECH_S:
                    print(f"[voice_lock] {speech_s:.1f} s of speech in {len(samples)} recordings: "
                          f"too little to learn a voice from ({ENOUGH_SPEECH_S:.0f} s needed)")
                    self._say("not_enough")
                    continue
                self._told("ENROLLMENT", "Learning your voice")
                user_id = self._enrollment.enroll(name, samples[0], SAMPLE_RATE, more=samples[1:])
            except Exception as error:
                print(f"[voice_lock] The voice could not be learned: {type(error).__name__}: {error}")
                self._until_somebody_speaks()
                continue
            print(f"[voice_lock] A voice was learned from {speech_s:.1f} s of speech "
                  f"({'with' if name else 'without'} a name): unlocked")
            self._say("enrolled_named" if name else "enrolled", name=name)
            self._told("UNLOCKED", "Unlocked")
            return Opened(user_id, True, name, None)
        return None

    def _the_name(self, audio: np.ndarray) -> str:
        """The name in what was said, said back and corrected once; "" when
        none was made out (she goes on without, and it can be typed at the
        upload page)."""
        name = name_in(self._transcribe(audio))
        if name is None:
            self._say("name_again")
            again = self._listen(NAME_MAX_S, ASKED_FOR_S)
            name = name_in(self._transcribe(again)) if again is not None else None
            if name is None:
                print("[voice_lock] No name was made out: she goes on without one")
                return ""
        self._say("name_check", name=name)
        reply = self._listen(NAME_MAX_S, ASKED_FOR_S)
        said = self._transcribe(reply) if reply is not None else ""
        if says_yes(said):
            return name
        if says_no(said):
            corrected = name_in(said)           # "No, it's Bob."
            if corrected:
                return corrected
            self._say("name_again")
            again = self._listen(NAME_MAX_S, ASKED_FOR_S)
            return (name_in(self._transcribe(again)) if again is not None else None) or ""
        return name_in(said) or name            # the name once more, or nothing that says it is wrong

    def _the_samples(self) -> Optional[list[np.ndarray]]:
        """What she is told when she asks, SAMPLES times; None when two
        asks in a row were not answered."""
        samples: list[np.ndarray] = []
        unanswered = 0
        while len(samples) < SAMPLES:
            self._told("ASK_VOICE_SAMPLE", f"Learning your voice, {len(samples) + 1} of {SAMPLES}")
            self._say("voice_next" if samples or unanswered else "voice_first")
            audio = self._listen(SAMPLE_MAX_S, ASKED_FOR_S)
            if audio is None:
                unanswered += 1
                if unanswered == 2:
                    print("[voice_lock] Nobody went on: she starts again when somebody speaks")
                    return None
                continue
            unanswered = 0
            samples.append(audio)
        return samples

    def _until_somebody_speaks(self) -> None:
        """Nobody answered. She says nothing more until a voice is heard."""
        self._told("ASK_NAME", "Say something to begin")
        while not self._stop.is_set():
            if self._listen(NAME_MAX_S, QUIET_LOOK_S) is not None:
                return

    # ------------------------------------------------------------------
    # Her line, and what is said to it
    # ------------------------------------------------------------------

    def _say(self, kind: str, name: str = "") -> None:
        text = line(kind, name=name, not_these=self._said)
        self._said.append(text)
        try:
            self._say_it(text)
        except Exception as error:
            print(f"[voice_lock] A line was not said ({kind}): {type(error).__name__}: {error}")
            return
        print(f"[voice_lock] She said ({kind}): " + (text if not name else "a line with the name in it"))
        self._mic.drain_echo(ECHO_S)

    def _listen(self, longest: float, wait: float) -> Optional[np.ndarray]:
        """What is said next, or None when nothing is within `wait` seconds."""
        if self._stop.is_set():
            return None
        audio = self._mic.capture_utterance(max_duration=longest, wait_timeout=wait)
        if audio is None or len(audio) < SAMPLE_RATE * 0.5:
            return None
        return audio
