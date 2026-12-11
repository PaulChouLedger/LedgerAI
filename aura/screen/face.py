"""What the watch face shows, worked out from what the app does.

The face (Face.qml) draws a mode and two texts. This module keeps them: it
is told every event of the bus that matters and says what the face shows
after it. No Qt here; screen.py hands it the events and sets what it says
on the face.

    mode        rest        waiting for the wake phrase
                listening   the wake phrase was heard; the user's words are
                            still to come, or have just been written down
                thinking    the answer is being worked out
                speaking    Aura is saying something
                after       she has finished; the conversation stays on the
                            face for a while
    heard       what the user said, as Whisper wrote it
    answer      the sentence Aura is saying, or said last
    level       how loud her voice is at this moment, 0 to 1
    muted       the microphone is off
"""

import time

# How long the conversation stays on the face after Aura's last word, and
# how long the user's words stay when nothing is said in answer (a voice
# command, or a reply that failed).
STAYS_AFTER_AN_ANSWER_S = 8.0
STAYS_UNANSWERED_S = 3.0

# The events of the bus the face is told.
EVENTS = ("listener.state", "transcript.heard", "llm.started", "llm.finished",
          "tts.started", "tts.sentence", "tts.amplitude", "tts.finished", "mute.toggled")


class Face:
    def __init__(self, now=time.monotonic):
        self._now = now
        self.mode = "rest"
        self.heard = ""
        self.answer = ""
        self.level = 0.0
        self.muted = False
        self._working = False       # the LLM is working on a reply
        self._sounding = False      # the speaker has something to say that has not ended
        self._rests_at = 0.0        # when "after" ends

    def shows(self) -> dict:
        """The properties of Face.qml and their values."""
        return {"mode": self.mode, "heard": self.heard, "answer": self.answer,
                "level": self.level, "muted": self.muted}

    def tick(self) -> None:
        """Called a few times a second: the conversation leaves the face
        when it has stayed its time."""
        if self.mode == "after" and self._now() >= self._rests_at:
            self._rest()

    def on(self, event: str, **said) -> None:
        if event == "mute.toggled":
            self.muted = bool(said.get("muted"))
            self._rest()
        elif self.muted and event in ("listener.state", "transcript.heard"):
            pass        # what the listener was in the middle of when it was muted is not shown
        elif event == "listener.state":
            self._listener(said.get("state"))
        elif event == "transcript.heard":
            self.heard = said.get("text", "")
        elif event == "llm.started":
            self._working = True
            self.mode, self.answer = "thinking", ""
        elif event == "llm.finished":
            self._working = False
            if self.mode == "thinking" and not self._sounding:
                self._settle()      # nothing came of it
        elif event == "tts.started":
            self._sounding = True
            if not self._working:
                # Not an answer: a recorded line, or the reply to a command.
                # What an earlier answer left on the face goes.
                if self.answer:
                    self.heard = ""
                self.mode, self.answer = "speaking", ""
            # An answer's first sentence is still being made into sound: the
            # dots stay until it is heard.
        elif event == "tts.sentence":
            self.mode, self.answer = "speaking", said.get("text", "")
        elif event == "tts.amplitude":
            self.level = max(0.0, min(1.0, float(said.get("level", 0.0))))
        elif event == "tts.finished":
            self._sounding = False
            self.level = 0.0
            if self._working:
                self.mode = "thinking"      # more of the answer is to come
            elif self.mode in ("thinking", "speaking"):
                self._settle()

    def _listener(self, state: str) -> None:
        if state == "listening":
            self.mode, self.heard, self.answer = "listening", "", ""     # a new exchange begins
        elif state == "waiting" and self.mode == "listening":
            # The listener has finished with what it recorded. If there were
            # words, the answer is on its way, or it was a command.
            self._settle()

    def _settle(self) -> None:
        """Nothing more is coming: what was said stays for a while."""
        if not (self.heard or self.answer):
            self._rest()
            return
        self.mode = "after"
        self._rests_at = self._now() + (STAYS_AFTER_AN_ANSWER_S if self.answer else STAYS_UNANSWERED_S)

    def _rest(self) -> None:
        self.mode, self.heard, self.answer, self.level = "rest", "", "", 0.0


def clock(now: time.struct_time) -> str:
    """The time as the face shows it: "9:41", "12:05"."""
    return f"{now.tm_hour % 12 or 12}:{now.tm_min:02d}"


def day(now: time.struct_time) -> str:
    """The date under the time: "Friday 11 December"."""
    return f"{time.strftime('%A', now)} {now.tm_mday} {time.strftime('%B', now)}"
