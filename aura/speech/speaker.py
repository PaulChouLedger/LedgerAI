"""
speech.speaker -- Says what the app has to say: the voice makes each sentence
into sound, and aplay plays it, as loud as the user has set (speech/volume.py).

Two threads. One has the voice make the sound of each thing in the order it
was asked for; the other plays the sounds. The voice (speech/voice.py) gives
a sentence's sound piece by piece while it is still making the rest, and the
sound is played as it comes: the first word of a long sentence is heard at
most LEAD_S after the voice gave the first of it, not when all of it has been
made (on the board 0.5 to 1 s after the sentence was asked for). The next
sentence is made while the one before it is played, so what lies between two
sentences is the quiet the first one ends with.

    listens: "llm.sentence"   text=str      a sentence of the reply, or the first part of a long one (it ends in a comma)
             "llm.filler"     text=str      the phrase said while an answer is worked out: said as a sentence is
             "llm.started"                  a reply begins
             "mute.toggled"   muted=bool    muted: stop, and say nothing until unmuted
             "bargein"                      the user spoke over Aura: stop
    emits:   "tts.started"                  there is something to say; before its first sound
             "tts.finished"                 all of it has been said, or speech was stopped
             "tts.sentence"   text=str      the sentence whose sound begins now, as it is written; of a
                                            sentence said in two parts, as far as she has come in it
             "tts.amplitude"  level=float   how loud the sound being played is, 0 to 1

Zero Qt imports.
"""

from __future__ import annotations

import math
import os
import queue
import re
import subprocess
import threading
import time
import wave
from collections import Counter
from typing import Iterable, Iterator, Optional

import numpy as np

from core.bus import bus
from core.config import playback_device, TTS_GAIN
from core.state import state
from core.diaglog import said as _diag_said
from speech.in_words import written_out
from speech.voice import SAMPLE_RATE, voice
from speech.volume import gain

# Silence after each sentence, so the sound card has played its last syllable
# before aplay closes it.
END_SILENCE_S = 0.15

# How much longer than a sound lasts aplay may take to play it. After that it
# is killed: a sound card that has stopped taking sound must not leave Aura
# "speaking", and the listener deaf, for good.
APLAY_PATIENCE_S = 5.0

# The voice's program does not give its sound evenly. It works out the sound
# from what it has made so far while it makes more, so the sound comes in
# lumps: on the board a first one of 0.03 to 0.4 s, then nothing for up to
# 0.86 s (0.46 s in the middle of 27 sentences), then a second or two at once.
# A sentence played from its first lump ran out of sound before the second
# came, in 9 of the 27. So a sentence begins to play when the sound there is of
# it, and the time since its first sound came, add up to this: the sound in hand
# then lasts until this long after the first lump. On those 27 sentences that
# is 0.2 s later on average (0.36 s at most) and none ran out; with 0.5 s it is
# 0.12 s later and four ran out, for 0.05 s at most.
LEAD_S = 0.7

# A long first sentence comes from the LLM in two parts (FIRST_PART_CHARS in
# llm/engine.py), the first ending in a comma, a semicolon or a colon. The
# voice ends whatever it is given with half a second of quiet (0.50 to 0.58 s
# on four such parts), a comma as a full stop; inside a sentence it pauses 0.2
# to 0.6 s at a comma. So of the quiet a part ends with, this much is played,
# and with END_SILENCE_S the pause before the rest of the sentence is a
# quarter of a second, if the rest has been made by then.
PART_QUIET_S = 0.1
_PART_ENDS = (",", ";", ":")

# How much speech aplay has in hand, in samples (0.17 s). It begins to play
# when it has been given this much, or all there is.
APLAY_BUFFER = 4096

# How often the loudness of the sound being played is put on the bus.
LEVEL_S = 0.02

# The volume is in the samples (speech/volume.py says why), and it is put in
# them as they are given to aplay, this much sound at a time and never more
# than this far ahead of what the loudspeaker is playing. So a level the user
# sets while she speaks is heard a third of a second later, and not when the
# sentence is over: without the limit aplay and the pipe to it take a second
# and a half of sound at once (the pipe 64 KB, 1.37 s of it), all at the level
# of that moment. What is ahead is more than aplay keeps in hand
# (APLAY_BUFFER), so it has what it needs, and whoever gives it may be 0.3 s
# late before the loudspeaker has nothing to play. If that happens the log
# says so (_feed), since aplay does not.
FED_S = 0.02
FED_AHEAD_S = 0.3
FED_LATE_S = 0.01               # given to aplay this long after the loudspeaker ran out of sound, it is late

# ---------------------------------------------------------------------------
# What is said: the text as the voice is given it
# ---------------------------------------------------------------------------

# Marks the model sometimes writes that are not to be read out: <pause> and
# the like, and Markdown's asterisks and heading signs.
_NOT_SPOKEN = [
    (re.compile(r"<[^>]+>"), ""),
    (re.compile(r"\*+|#+(?=\s|$)"), ""),
]

# Written forms, and the words the voice is given instead. They were found
# with the voice before this one (Piper), which read "Dr. Patel" as two
# sentences and "Ms." as "em ess". This voice reads the titles and "a.m."
# right as they are written, and the words here as well (both written down
# again by Whisper); "Prof." it said wrongly once in two, and "e.g." and
# "i.e." it spells out.
_WORDS_FOR = [
    (re.compile(r"\bMr\."), "Mister"),
    (re.compile(r"\bMrs\."), "Missus"),
    (re.compile(r"\bMs\."), "Miz"),
    (re.compile(r"\bDr\."), "Doctor"),
    (re.compile(r"\bProf\."), "Professor"),
    # "am" and "pm"; the full stop goes when the sentence goes on after it
    (re.compile(r"\b([aApP])\.[mM]\.(?=\s+[a-z0-9])|\b([aApP])\.[mM]\b"),
     lambda found: (found.group(1) or found.group(2)).lower() + "m"),
    (re.compile(r"\be\.g\."), "for example"),
    (re.compile(r"\bi\.e\."), "that is"),
    (re.compile(r"\bvs\."), "versus"),
    (re.compile(r"\s*°C\b"), " degrees Celsius"),
    (re.compile(r"\s*°F\b"), " degrees Fahrenheit"),
    # "5:00 pm" is "five pm"; the other times are put in words with the
    # numbers (speech/in_words.py): "9:00" as "nine o'clock", "7:05" as
    # "seven oh five".
    (re.compile(r"\b(\d{1,2}):00(?=\s*[aApP][mM]\b)"), r"\1"),
    (re.compile(r"#(?=\d)"), "number "),
]

# A measure after a number, and its word: the voice said "2 m" as "two mil".
_MEASURES = {"m": "meter", "cm": "centimeter", "mm": "millimeter", "km": "kilometer", "kg": "kilogram",
             "ml": "milliliter", "kW": "kilowatt", "kWh": "kilowatt hour", "mph": "miles an hour"}
_MEASURE = re.compile(r"(?<![\w.,$£€])(\d[\d,]*(?:\.\d+)?)\s?(" + "|".join(sorted(_MEASURES, key=len, reverse=True)) + r")\b(?!-)")

# The digits of a code are said one by one: "The alarm code is 2749" is
# "two seven four nine". Without the word before them they cannot be told
# from a year or an amount, and are said as one.
_CODE = re.compile(r"\b((?:[Cc]ode|PIN|[Pp]in|[Pp]asscode|[Cc]ombination)(?: number)?(?: is|:)? )(\d{3,8})(?![\w,/:-]|\.\d)")

# A number to dial or to copy down, not a quantity: seven digits or more with
# no comma or point in them, in one group or in several with spaces or hyphens
# between ("0800 555 0142", "555-0142", "4471902"). The voice is given every
# digit, with a pause between the groups: "zero two zero, seven nine four
# six, zero one four three". (As a quantity "4471902" lost a digit.) A date
# written 2026-11-09 and the years 2024-2025 are not such numbers.
#
# So is a code: capital letters and, straight after them or after a hyphen,
# three digits or more of which the first two stand together ("RA-22017",
# "TP1351", "HH-4471-K"; not "M25", "F2" or "Q4-2025"). The letters are
# given one by one as well, with a pause after them: "H L, two zero, eight
# eight three one five four".
_NUMBER_TO_COPY = re.compile(r"(?<![\d$£€.,:/])(?:\b([A-Z]{1,5})(-?))?(\+?)(\d+(?:[ -]\d+)*)(?![.,:/]?\d)(-[A-Z]{1,5}\b)?")
_DATE = re.compile(r"\d{4}-\d\d-\d\d|(?:19|20)\d\d-(?:19|20)\d\d")

# A postcode ("SW1A 1AA", "M1 4BT"): its letters and digits one by one, with
# a pause between its halves. As it is written the voice lost its end.
_POSTCODE = re.compile(r"\b([A-Z]{1,2}\d[A-Z\d]?) ?(\d[A-Z]{2})\b")

# An amount with its sign: "$1,250.75" is "1,250 dollars and 75 cents", and
# "$3.5 million" (or "£3.5m") is "3.5 million dollars".
_MONEY_ROUND = re.compile(r"([$£€])(\d+(?:\.\d+)?)\s*(thousand|million|billion|k|m|bn)\b")
_ROUND = {"k": "thousand", "m": "million", "bn": "billion"}
_MONEY = re.compile(r"([$£€])(\d+(?:,\d{3})*)(?:\.(\d\d))?(?!\d|\.\d)")
_MONEY_WORDS = {"$": ("dollar", "dollars", "cent", "cents"),
                "£": ("pound", "pounds", "penny", "pence"),
                "€": ("euro", "euros", "cent", "cents")}


def _digit_by_digit(number: re.Match) -> str:
    letters, hyphen, plus, groups, ending = number.groups()
    digits = sum(character.isdigit() for character in groups)
    code = letters and digits >= 3 and re.match(r"\d\d", groups)
    if not code and (digits < 7 or _DATE.fullmatch(groups)):
        return number.group(0)
    said = ("plus " if plus else "") + ", ".join(" ".join(group) for group in re.split("[ -]", groups))
    if code:
        return f"{' '.join(letters)}, {said}" + (f", {' '.join(ending[1:])}" if ending else "")
    return f"{letters or ''}{hyphen or ''}{said}{ending or ''}"


def _measured(found: re.Match) -> str:
    number, measure = found.group(1), _MEASURES[found.group(2)]
    return f"{number} {measure}" + ("" if number == "1" or measure == "miles an hour" else "s")


def _in_words(amount: re.Match) -> str:
    one, many, part, parts = _MONEY_WORDS[amount.group(1)]
    whole, hundredths = amount.group(2), int(amount.group(3) or 0)
    said = f"{whole} {one if whole == '1' else many}"
    return f"{said} and {hundredths} {part if hundredths == 1 else parts}" if hundredths else said


# The voice is made for sentences of up to fifty of its tokens. Its program
# says a longer one in parts, which it cuts at commas, semicolons and colons;
# where it finds none it says the whole, and loses its way in it. Measured on
# sentences without a comma: 65 tokens (198 characters) were said whole, of 90
# (302 characters) eight of 61 words were lost or said twice, and 139 became 48
# seconds of sounds that are not words. So a stretch without one of those marks
# gets a comma when it is longer than this, which is 55 tokens at the most (the
# household answers' sentences are 0.25 to 0.43 tokens a character). The comma
# goes before a word a speaker would take a breath at, as near the middle as
# there is one.
BREATH_CHARS = 130
_BREATH_BEFORE = [
    re.compile(r" (?=(?:and|but|or|because|which|who|where|when|while|until|unless|although|so|then|if) )"),
    re.compile(r" (?=(?:at|on|in|for|with|from|by|before|after|about) )"),
    re.compile(r" "),
]
_NO_BREATH_AFTER = {"is", "are", "was", "were", "be", "been", "the", "a", "an", "of", "to", "and", "or"}


def _with_breaths(stretch: str) -> str:
    """`stretch`, which has no comma in it, with one put in if it is too long
    for the voice to say in one go."""
    if len(stretch) <= BREATH_CHARS:
        return stretch
    for places in _BREATH_BEFORE:
        found = [place.start() for place in places.finditer(stretch)
                 if len(stretch) / 4 <= place.start() <= len(stretch) * 3 / 4
                 and stretch[:place.start()].rsplit(" ", 1)[-1].lower() not in _NO_BREATH_AFTER]
        if found:
            at = min(found, key=lambda at: abs(at - len(stretch) / 2))
            return _with_breaths(stretch[:at] + ",") + _with_breaths(stretch[at:])
    return stretch


def spoken(text: str) -> str:
    """`text` as the voice is given it: without the marks that are not read
    out, with words for what the voice reads wrongly, every number in words,
    ending as a sentence, and with no stretch too long to say in one go."""
    for pattern, instead in _NOT_SPOKEN + _WORDS_FOR:
        text = pattern.sub(instead, text)
    text = _MONEY_ROUND.sub(lambda amount: f"{amount.group(2)} {_ROUND.get(amount.group(3), amount.group(3))} "
                                           f"{_MONEY_WORDS[amount.group(1)][1]}", text)
    text = _MEASURE.sub(_measured, text)
    text = _POSTCODE.sub(lambda code: f"{' '.join(code.group(1))}, {' '.join(code.group(2))}", text)
    text = _CODE.sub(lambda code: code.group(1) + " ".join(code.group(2)), text)
    text = _NUMBER_TO_COPY.sub(_digit_by_digit, text)
    text = written_out(_MONEY.sub(_in_words, text))
    text = " ".join(text.split())
    # The first part of a sentence (it ends in a comma) is left as it is: the
    # voice says it as one that goes on.
    if text and not text.endswith(_PART_ENDS) and not re.search(r"[.!?][\"')\]]*$", text):
        text += "."
    return "".join(_with_breaths(stretch) for stretch in re.split(r"(?<=[,;:.!?])", text))


def written(text: str) -> str:
    """`text` as the screen shows it while it is said: as the model wrote
    it, without the marks that are not read out."""
    for pattern, instead in _NOT_SPOKEN:
        text = pattern.sub(instead, text)
    return " ".join(text.split())


def _is_garbage(text: str) -> bool:
    """One letter or one word over and over ("GGGGGG", "the the the the"):
    what the model writes when its sampling has gone wrong (seen after an
    interrupted reply, before the engine was changed). Never said."""
    letters = [character.lower() for character in text if character.isalpha()]
    if len(letters) >= 2 and len(set(letters)) == 1:
        return True
    if len(letters) >= 5 and Counter(letters).most_common(1)[0][1] / len(letters) > 0.70:
        return True
    words = text.lower().split()
    return any(len(set(words[at:at + 4])) == 1 for at in range(len(words) - 3))


# ---------------------------------------------------------------------------
# The speech as the loudspeaker is given it
# ---------------------------------------------------------------------------

# The puck's loudspeaker is a small one. Against 1000 Hz it gives 27 dB less
# at 160 Hz, 17 dB less at 200 Hz and 6 dB less at 315 Hz (a sweep, heard by
# the puck's own microphone; a phone a step away heard the same). The voice's
# strongest sound lies there: its pitch, 140 to 230 Hz. Left in, that sound
# decides how loud a sentence is taken to be and where its peaks are, and
# nobody hears it. So the speech goes to the loudspeaker without what lies
# under this: the filter is down 6 dB here, 0.6 dB at 315 Hz and 31 dB at
# 125 Hz, and a sentence loses 2.2 dB of its level. What the loudspeaker
# made of that sound was not the sound: of a tone of 250 Hz it gave mostly
# overtones (10 to 35 % of what the microphone heard).
LOUDSPEAKER_FROM_HZ = 230.0
_FILTER_TAPS = 301                  # 12.5 ms of sound

# The level the voice's sentences come at, filtered so: the RMS of a sentence
# from its first sound to its last, of full scale. Measured for VOICE_FILE on
# 123 sentences of the answers to the household questions: this is the one in
# the middle, nine in ten came within 2.2 dB of it and all within 4.2 dB. It
# belongs to the voice's file; another voice has another.
VOICE_LEVEL = 0.034

# Speech at that level is brought to this one (RMS, of full scale) and then
# multiplied by TTS_GAIN. With these the loudest moment of a sentence comes
# to 0.76 of full scale in the middle sentence and to 1.00 at the most: the
# peaks of 3 sentences in 123 had to be held (below), by half a dB.
#
# It is not set higher because the loudspeaker stops following: a tone of
# 1000 Hz is given in step up to half of full scale (-6 dB); at -3 dB it
# comes 1 to 2 dB short with 2.5 % of overtones, at -1 dB 2.4 to 3.8 dB short
# with 6 to 7 %. That is so wherever the card's volume control stands, which
# changes nothing on the puck. With the 0.05 of before and the low sound left
# in, a quarter of the speech (5 ms at a time) was over -3 dB; now 1.2 % is.
_TARGET_RMS = 0.043

# The voice's loudness moves more within a sentence than a person's does.
# As the loudspeaker gives it, the loud tenth of a sentence's 50 ms stretches
# lay 24.2 dB over the quiet tenth; in Olga's own recordings 21.3 dB. So what
# is louder than EVEN_OVER_DB over the voice's level is turned down by half
# of what it is over (EVEN_RATIO), from 15 to 25 ms before it, and what it
# is taken to be over falls at EVEN_BACK_DB_S after it. That brings the
# 24.2 dB to 19.2.
EVEN_OVER_DB = -3.0
EVEN_RATIO = 2.0
EVEN_BACK_DB_S = 60.0

# What the voice gives between its words and after the last one is not
# silence: a breath of noise that fades for 0.2 to 0.5 s after a sentence,
# 25 to 45 dB under the speech. What is more than QUIET_UNDER_DB under the
# voice's level is turned down by as much again as it is under, and by
# QUIET_MOST_DB at the most.
QUIET_UNDER_DB = -23.0
QUIET_MOST_DB = 24.0

# The loudness is worked out for stretches this long, and changes evenly
# from the middle of one to the middle of the next.
_BLOCK_S = 0.01

# A text shorter than this is made whole before any of it is played, and its
# loudness is set from the whole of it. The voice says a word or two at any
# level: "Okay." came 9 dB under its sentences and "Hello!" 8 dB over them.
# Such a text lasts under two seconds and is made in half a second on the
# board.
WHOLE_UNDER = 30

# The loudest a sample may be, of full scale, and the stretch of speech that
# is turned down together around one that would be louder.
_PEAK = 0.95
_PEAK_BLOCK_S = 0.005

# The voice is speaking where 10 ms of its sound are louder than this (RMS, of
# full scale, as the voice gives it). Its quiet lies 55 dB under its speech,
# at 0.00007; the softest word measured, at 0.016.
_VOICED = 0.004
_VOICED_BLOCK = int(SAMPLE_RATE * 0.01)

# The voice begins every sentence with 0.3 to 0.9 s of quiet. It is left out,
# all but this much, over which the sound fades in.
_LEAD_IN = int(SAMPLE_RATE * 0.03)

# The voice's program stops a sentence three steps of 80 ms after its model
# says the sentence is over, and ends it with 0.2 s of nothing. A sentence
# that is whole has died away by then: the last 80 ms before the nothing were
# 27 dB or more under VOICE_LEVEL in 412 sentences. One the model ended too
# soon stops in the middle of its last sound, 0 to 16 dB under it ("... of
# LedgerAI." was heard as "LedgerA", with the model's end taken where Kyutai's
# config has it: voices/pocket-tts.yaml). The log says so for a sentence whose
# last 80 ms are louder than this, in dB under VOICE_LEVEL: nobody at the log
# can hear her.
STOPPED_SHORT_OVER_DB = -15.0
_LAST_SOUND = int(SAMPLE_RATE * 0.08)

# The loudness of 20 ms of speech that the screen is shown as 1: the most
# there was in those sentences as they are played (0.40; 0.31 in the middle
# sentence).
_LOUDEST = 0.4


def _voiced_blocks(audio_np: np.ndarray) -> np.ndarray:
    """Which stretches of 10 ms of `audio_np` have the voice in them."""
    blocks = audio_np.size // _VOICED_BLOCK
    stretches = audio_np[:blocks * _VOICED_BLOCK].reshape(blocks, _VOICED_BLOCK)
    return np.nonzero(np.sqrt(np.mean(stretches ** 2, axis=1)) > _VOICED)[0]


def _level(audio_np: np.ndarray) -> float:
    """The level of the speech in `audio_np`: its RMS from the first sound
    of the voice to the last, the quiet before and after left out."""
    voiced = _voiced_blocks(audio_np)
    if voiced.size:
        audio_np = audio_np[voiced[0] * _VOICED_BLOCK:(voiced[-1] + 1) * _VOICED_BLOCK]
    return float(np.sqrt(np.mean(audio_np ** 2))) if audio_np.size else 0.0


def _loudspeaker_filter(rate: int = SAMPLE_RATE) -> np.ndarray:
    """The filter that leaves out what lies under LOUDSPEAKER_FROM_HZ: what
    a sound is to be convolved with."""
    at = np.arange(_FILTER_TAPS) - (_FILTER_TAPS - 1) / 2
    low = np.sinc(2 * LOUDSPEAKER_FROM_HZ / rate * at) * np.hamming(_FILTER_TAPS)
    high = -low / low.sum()
    high[(_FILTER_TAPS - 1) // 2] += 1.0
    return high.astype(np.float32)


_FILTER = _loudspeaker_filter()


def _filtered(audio_np: np.ndarray) -> np.ndarray:
    """A whole sound without what the loudspeaker does not give."""
    return np.convolve(audio_np, _FILTER)[(_FILTER.size - 1) // 2:][:audio_np.size].astype(np.float32)


class _ForTheLoudspeaker:
    """The voice's sound made for the loudspeaker, piece by piece as it comes:
    without what the loudspeaker does not give, its loud moments turned down
    and its quiet ones quieter, at the loudness speech is given. What it
    gives, piece after piece, is what it makes of the whole. It keeps back
    the last 35 to 45 ms it was given: how far a moment is turned down
    depends on the 25 ms after it, and the filter needs the 6 ms after a
    moment to make it.

    `scale` is what the voice's sound is multiplied by first: 1 for a
    sentence, which comes at VOICE_LEVEL; for a text made whole, what brings
    its own level there."""

    def __init__(self, scale: float = 1.0, rate: int = SAMPLE_RATE) -> None:
        self._scale = scale
        self._block = max(1, int(rate * _BLOCK_S))
        self._back = EVEN_BACK_DB_S * self._block / rate        # dB from one block to the next
        self._loudness = (_TARGET_RMS / VOICE_LEVEL) * TTS_GAIN
        self._came = np.zeros(_FILTER.size - 1, dtype=np.float32)   # the end of what came: the filter needs it for what comes next
        self._early = (_FILTER.size - 1) // 2                   # samples the filter gives before the sound's own first: left out
        self._sound = np.zeros(0, dtype=np.float32)             # the filtered sound that has not been given yet
        self._given = 0                                         # how many samples have been given
        self._squares: list[float] = []                         # the mean square of each block there has been
        self._gains: list[float] = []                           # what each block is multiplied by, as far as that is settled
        self._held = -200.0                                     # the loudness the last settled block was taken to have

    def take(self, piece: np.ndarray) -> np.ndarray:
        """Add `piece`; returns what can be given now (it may be nothing)."""
        self._filter(piece.astype(np.float32, copy=False) * self._scale)
        self._measure(whole_blocks=(self._given + self._sound.size) // self._block)
        while len(self._gains) + 2 < len(self._squares):
            self._settle()
        if not self._gains:
            return np.zeros(0, dtype=np.float32)
        return self._give((len(self._gains) - 1) * self._block + self._block // 2)

    def rest(self) -> np.ndarray:
        """What was kept back, at the sound's end."""
        self._filter(np.zeros((_FILTER.size - 1) // 2, dtype=np.float32))     # what the filter still has of the sound
        there_is = self._given + self._sound.size
        blocks = -(-there_is // self._block)
        self._sound = np.pad(self._sound, (0, blocks * self._block - there_is))
        self._measure(whole_blocks=blocks)
        while len(self._gains) < len(self._squares):
            self._settle()
        return self._give(there_is)

    def _filter(self, piece: np.ndarray) -> None:
        if not piece.size:
            return
        sound = np.convolve(np.concatenate([self._came, piece]), _FILTER, mode="valid")
        self._came = np.concatenate([self._came, piece])[-(_FILTER.size - 1):]
        skip = min(self._early, sound.size)
        self._early -= skip
        self._sound = np.concatenate([self._sound, sound[skip:].astype(np.float32, copy=False)])

    def _measure(self, whole_blocks: int) -> None:
        for number in range(len(self._squares), whole_blocks):
            begins = number * self._block - self._given
            self._squares.append(float(np.mean(self._sound[begins:begins + self._block] ** 2)))

    def _settle(self) -> None:
        """Work out what the next block is multiplied by, from its loudness,
        the block's before it and the two after it."""
        number = len(self._gains)

        def over_the_voice(*blocks: int) -> float:
            """The loudness of those blocks together, in dB over VOICE_LEVEL."""
            squares = [self._squares[block] for block in blocks if 0 <= block < len(self._squares)]
            return 10 * math.log10(max(sum(squares) / len(blocks), 1e-20) / VOICE_LEVEL ** 2)

        loudest_ahead = max(over_the_voice(block) for block in (number, number + 1, number + 2))
        self._held = max(loudest_ahead, self._held - self._back)
        down = max(0.0, self._held - EVEN_OVER_DB) * (1 - 1 / EVEN_RATIO)
        down += min(QUIET_MOST_DB, max(0.0, QUIET_UNDER_DB - over_the_voice(number - 1, number, number + 1)))
        self._gains.append(10 ** (-down / 20) * self._loudness)

    def _give(self, until: int) -> np.ndarray:
        """The sound from where it was last given up to sample `until`, each
        sample multiplied by what lies between its block's gain and the
        next one's."""
        count = until - self._given
        if count <= 0:
            return np.zeros(0, dtype=np.float32)
        first = max(0, self._given // self._block - 1)
        middles = np.arange(first, len(self._gains)) * self._block + self._block / 2
        gains = np.interp(np.arange(self._given, until), middles, self._gains[first:]).astype(np.float32)
        given = self._sound[:count] * gains
        self._sound, self._given = self._sound[count:], until
        return given


def _peak_gains(audio_np: np.ndarray, rate: int) -> np.ndarray:
    """What each sample is to be multiplied by, so that none is over _PEAK."""
    block = max(1, int(rate * _PEAK_BLOCK_S))
    blocks = -(-audio_np.size // block)
    loudest = np.abs(np.pad(audio_np, (0, blocks * block - audio_np.size))).reshape(blocks, block).max(axis=1)
    needed = np.minimum(1.0, _PEAK / np.maximum(loudest, 1e-9))
    # A sample gets a gain between its own block's and a neighbour's. Both
    # are the least needed over two blocks either side, so neither is more
    # than the sample's own block needs.
    around = np.pad(needed, 2, constant_values=1.0)
    least = np.min([around[i:i + blocks] for i in range(5)], axis=0)
    middles = np.arange(blocks) * block + block / 2
    return np.interp(np.arange(audio_np.size), middles, least).astype(audio_np.dtype)


def _hold_the_peaks(audio_np: np.ndarray, rate: int = SAMPLE_RATE) -> np.ndarray:
    """Turn the loudest moments down far enough to fit, and leave the rest.

    Few moments need it now: of 123 sentences, 3 had one over _PEAK, by
    half a dB. (Before the speech was made for the loudspeaker, a seventh of
    it was turned down here, by up to 8 dB.) Cut off flat at full scale, such
    a moment is heard as distortion. Here each 5 ms of the speech is turned
    down by what its loudest sample needs, or what a neighbour up to 10 ms
    away needs if that is more, and the change is spread evenly from one 5 ms
    to the next, so the shape of the wave is kept.
    """
    if not audio_np.size or float(np.abs(audio_np).max()) <= _PEAK:
        return audio_np
    return audio_np * _peak_gains(audio_np, rate)


def _for_the_loudspeaker(audio_np: np.ndarray, scale: float = 1.0) -> np.ndarray:
    """A whole sound of the voice as the loudspeaker is given it."""
    made = _ForTheLoudspeaker(scale)
    return _hold_the_peaks(np.concatenate([made.take(audio_np), made.rest()]))


class _PeakHolder:
    """_hold_the_peaks for a sound that comes in pieces: what it gives, piece
    after piece, is what _hold_the_peaks makes of the whole. It keeps back
    the last 15 to 20 ms it was given, because how far a moment is turned
    down depends on the 15 ms after it."""

    _AROUND = 3                 # blocks either side that a block's gain depends on

    def __init__(self, rate: int = SAMPLE_RATE) -> None:
        self._rate = rate
        self._block = max(1, int(rate * _PEAK_BLOCK_S))
        self._kept = np.zeros(0, dtype=np.float32)      # whole blocks already given (for what follows them) and all not yet given
        self._given = 0                                 # how many samples of _kept were given already

    def take(self, piece: np.ndarray) -> np.ndarray:
        """Add `piece`; returns what can be given now (it may be nothing)."""
        self._kept = np.concatenate([self._kept, piece.astype(np.float32, copy=False)])
        settled = (self._kept.size // self._block - self._AROUND) * self._block
        if settled <= self._given:
            return np.zeros(0, dtype=np.float32)
        ready = (self._kept * _peak_gains(self._kept, self._rate))[self._given:settled]
        drop = max(0, settled - self._AROUND * self._block)
        self._kept, self._given = self._kept[drop:], settled - drop
        return ready

    def rest(self) -> np.ndarray:
        """What was kept back, at the sound's end."""
        ready = (self._kept * _peak_gains(self._kept, self._rate))[self._given:] if self._kept.size else self._kept
        self._kept, self._given = np.zeros(0, dtype=np.float32), 0
        return ready


# ---------------------------------------------------------------------------
# The voice: text to sound
# ---------------------------------------------------------------------------

_local_tts_ready = threading.Event()            # set when starting the voice is over, whether it worked or not


def load_voice() -> None:
    """Start the voice's program and have it say a word, so that an answer's
    first sentence is not the one that waits for it."""
    voice.start()
    for _piece in voice.sound_of("Ready."):
        pass


def warm_local_tts_background() -> None:
    """Start the voice on a thread of its own; the boot does not wait for it."""
    def load() -> None:
        began = time.perf_counter()
        try:
            load_voice()
            print(f"[speaker] The voice is ready ({time.perf_counter() - began:.1f} s)")
        except Exception as error:
            print(f"[speaker] The voice could not be started: {error}")
        finally:
            _local_tts_ready.set()
    threading.Thread(target=load, daemon=True, name="tts-local-warm").start()


def _from_its_first_sound(pieces: Iterable[np.ndarray]) -> Iterator[np.ndarray]:
    """`pieces` without the quiet the voice begins with: from _LEAD_IN before
    its first sound on, fading in."""
    pieces = iter(pieces)
    try:
        kept = np.zeros(0, dtype=np.float32)
        for piece in pieces:
            kept = np.concatenate([kept, piece])
            voiced = _voiced_blocks(kept)
            if voiced.size:
                kept = kept[max(0, voiced[0] * _VOICED_BLOCK - _LEAD_IN):].copy()
                fade = min(_LEAD_IN, kept.size)
                kept[:fade] *= np.linspace(0.0, 1.0, fade, dtype=np.float32)
                yield kept
                break
            kept = kept[-(_LEAD_IN + _VOICED_BLOCK):]       # no voice in it yet: only its end can be wanted
        yield from pieces
    finally:
        close = getattr(pieces, "close", None)              # tells the voice to make no more of it
        if close:
            close()


def _to_its_last_sound(pieces: Iterable[np.ndarray], quiet_s: float = PART_QUIET_S) -> Iterator[np.ndarray]:
    """`pieces` without the quiet the voice ends with, but for `quiet_s` of
    it. Quiet in the middle is given whole: its first `quiet_s` as it comes,
    the rest when a sound has followed it."""
    pieces, most = iter(pieces), int(SAMPLE_RATE * quiet_s)
    try:
        kept = np.zeros(0, dtype=np.float32)        # quiet that has come and is the end's, unless a sound follows it
        quiet_given = 0                             # of the quiet since the last sound
        for piece in pieces:
            kept = np.concatenate([kept, piece])
            voiced = _voiced_blocks(kept)
            sound = (voiced[-1] + 1) * _VOICED_BLOCK if voiced.size else 0
            if sound:
                quiet_given = 0
            quiet = min(kept.size - sound, most - quiet_given)
            quiet_given += quiet
            if sound + quiet:
                yield kept[:sound + quiet]
                kept = kept[sound + quiet:]
    finally:
        close = getattr(pieces, "close", None)              # tells the voice to make no more of it
        if close:
            close()


def _how_it_ends(pieces: Iterable[np.ndarray], ends: list) -> Iterator[np.ndarray]:
    """`pieces` as they come. When they are over, `ends` is given how loud
    the voice's last 80 ms were, in dB under VOICE_LEVEL (the nothing the
    program ends with left out), if there was that much sound."""
    pieces, last = iter(pieces), np.zeros(0, dtype=np.float32)
    try:
        for piece in pieces:
            yield piece
            last = np.concatenate([last, piece])[-(SAMPLE_RATE // 2):]
        sound = np.nonzero(np.abs(last) > 1.5 / 32768.0)[0]
        if sound.size and sound[-1] + 1 >= _LAST_SOUND:
            level = float(np.sqrt(np.mean(last[sound[-1] + 1 - _LAST_SOUND:sound[-1] + 1] ** 2)))
            ends.append(20 * math.log10(max(level, 1e-9) / VOICE_LEVEL))
    finally:
        close = getattr(pieces, "close", None)              # tells the voice to make no more of it
        if close:
            close()


# A text of several sentences is given to the voice a sentence at a time.
# Given two at once ("Good. Now tell me what you would do with a week off.",
# as the lock and the boot say their lines), the voice makes the pause between
# them itself, and now and then never comes out of it: after the first
# sentence it makes a noise that swells, where the second should be, until the
# program stops it at the longest it lets a text of that length be ("Maximum
# generation length reached without EOS"). On the Orin NX, 15 December, that
# was her welcome at 12:28 and her second ask while she learned a voice at
# 22:19 ("Said 6.7 s" for a line of under four): he heard "Good.", and then
# the noise. On the Mac, as the app runs the voice, 6 of 1732 takes of such
# lines went so (her ten asks, 1 of 600; the lines of the lock, the boot and
# her welcome that have more than one sentence, 4 of 1032; the line the board
# broke on, 1 of 100), and with the model's end taken sooner too (1 of 100
# at -3.0), so it is not that threshold; none of 720 takes of the same asks
# given a sentence at a time, as none of 412 of an answer's sentences had the
# day before: an answer comes a sentence at a time already (llm/engine.py).
# Made as below, none of the same 1776 takes went so. The pause the voice
# makes itself between two sentences is also 0.7 s in the middle and 2.4 s
# at the most (23 of 599 over a second and a half); given one after the
# other they are 0.7 s apart in the middle and 0.9 s at the most, which is
# what lies between an answer's.
#
# A sentence ends at . ! or ? (and what closes a quotation after it) where a
# space and a capital letter follow, as the text is when the voice gets it:
# its titles and "e.g." are words by then, and its numbers too (`spoken`).
# What is left of the full stops that end nothing is below, and a single
# letter ("J. K. Rowling"): cut there, the voice would only make a pause.
_SENTENCE_END = re.compile(r"[.!?]+[\"')\]]*\s+(?=[\"'(\[]?[A-Z])")
_ENDS_NO_SENTENCE = {"sr", "jr", "st", "mt", "no", "vs", "etc", "inc", "ltd", "co", "approx", "est", "ave", "rd"}


def _sentences(text: str) -> list[str]:
    """`text` as the sentences the voice is given one after the other."""
    found, begins = [], 0
    for end in _SENTENCE_END.finditer(text):
        sentence = text[begins:end.end()].strip()
        last = re.sub(r"[^\w.]", "", sentence.split()[-1]).rstrip(".").lower() if sentence.split() else ""
        if text[end.start()] == "." and (last in _ENDS_NO_SENTENCE or len(last) == 1 or "." in last):
            continue
        if any(character.isalnum() for character in sentence):
            found.append(sentence)
            begins = end.end()
    rest = text[begins:].strip()
    if any(character.isalnum() for character in rest) or not found:
        found.append(rest)
    elif rest:
        found[-1] += " " + rest
    joined: list[str] = []
    for sentence in found:
        if joined and _too_short_alone(joined[-1]):
            joined[-1] = joined[-1][:-1] + ", " + sentence
        else:
            joined.append(sentence)
    return joined


# A sentence of two words or fewer is not given to the voice alone: it is the
# next one's beginning, with a comma. Alone, "Hello, Sam." was said with the
# name twice ("Hello, Sam, Sam.") in 8 of 12 takes on the Mac, the voice
# stopping in the middle of a sound each time; the user heard it at starts
# on 23 December. As "Hello, Sam, what's on your mind?", 0 of 72 takes of six
# such greetings, and given whole (two sentences at once), 0 of 72 as well,
# which is the way that now and then ends in a noise (above).
def _too_short_alone(sentence: str) -> bool:
    return len(sentence.split()) <= 2 and sentence.endswith(".") and not sentence.endswith("..")


def _speech(text: str) -> Iterator[np.ndarray]:
    """The sound of `text` as it is played, float32 at SAMPLE_RATE, piece by
    piece as the voice makes it: from the voice's first sound, made for the
    loudspeaker, and ending with END_SILENCE_S of silence. What lies between
    two sentences is the quiet the voice ends a sentence with (0.2 to 0.6 s),
    turned down, and that silence; after the first part of a sentence
    (`text` ends in a comma), PART_QUIET_S of that quiet and that silence.

    A `text` of several sentences is given to the voice a sentence at a time
    (above), and is one sound all the same: each sentence is asked for when
    the one before it has been made, which is well before it has been played."""
    for sentence in _sentences(text):
        yield from _speech_of(sentence)


def _speech_of(text: str) -> Iterator[np.ndarray]:
    """The sound of one sentence, or of the first part of one."""
    ends: list = []
    from_the_voice = _from_its_first_sound(_how_it_ends(voice.sound_of(text), ends))
    if text.endswith(_PART_ENDS):
        from_the_voice = _to_its_last_sound(from_the_voice)
    try:
        pieces, scale = from_the_voice, 1.0
        if len(text) < WHOLE_UNDER:
            whole = list(pieces)
            if whole:
                whole = [np.concatenate(whole)]
                level = _level(_filtered(whole[0]))
                scale = VOICE_LEVEL / level if level > 1e-8 else 1.0
            pieces = iter(whole)
        made, peaks, any_sound = _ForTheLoudspeaker(scale), _PeakHolder(), False
        for piece in pieces:
            any_sound = True
            held = peaks.take(made.take(piece))
            if held.size:
                yield held
        if not any_sound:
            raise ValueError("the voice made no sound of it")
        if ends and ends[0] > STOPPED_SHORT_OVER_DB:
            print(f"[speaker] The voice stopped in the middle of a sound: the last 80 ms of \"{_for_the_log(text)[-40:]}\" "
                  f"were {-ends[0]:.0f} dB under its level, where a sentence that is whole has died away")
        yield np.concatenate([peaks.take(made.rest()), peaks.rest()])
        yield np.zeros(int(SAMPLE_RATE * END_SILENCE_S), dtype=np.float32)
    finally:
        from_the_voice.close()


# ---------------------------------------------------------------------------
# A sound to be played
# ---------------------------------------------------------------------------

class _Sound:
    """A recording, which is all there from the start, or speech, which comes
    piece by piece and is played while more of it is being made."""

    def __init__(self, said: str, written: str = "", file: str = "", seconds: float = 0.0,
                 levels: Iterable[float] = (), rate: int = SAMPLE_RATE, channels: int = 1,
                 samples: Optional[np.ndarray] = None) -> None:
        self.said = said                        # the words, or the name of the recording
        self.written = written                  # speech: the sentence as the screen shows it
        self.file = file                        # a recording: the WAV file it was read from
        self.seconds = seconds                  # how long it is; of speech, what there is of it so far
        self.levels = list(levels)              # its loudness every LEVEL_S, from 0 to 1
        self.rate, self.channels = rate, channels
        self.whole = bool(file)                 # speech: all of it has been made, or no more is coming
        self.made_s = 0.0                       # speech: how long the voice took over it
        self.came = 0.0                         # speech: when the first of it came (time.monotonic)
        # (when it came, the samples as they are at the loudest volume:
        # float32 from -1 to 1, channel beside channel); None after the last.
        self._pieces: queue.Queue = queue.Queue()
        self._for_levels = np.zeros(0, dtype=np.float32)
        if samples is not None:
            self._pieces.put((time.monotonic(), samples))
            self._pieces.put(None)

    def add(self, samples: np.ndarray) -> None:
        """More of the speech, float32 at SAMPLE_RATE and as loud as it is at the loudest volume."""
        if not samples.size:
            return
        now = time.monotonic()
        self.came = self.came or now
        self._pieces.put((now, samples))
        heard = np.concatenate([self._for_levels, samples])
        measured = heard.size - heard.size % int(SAMPLE_RATE * LEVEL_S)
        self.levels.extend(_levels(heard[:measured], SAMPLE_RATE, _LOUDEST).tolist())
        self._for_levels = heard[measured:]
        self.seconds += samples.size / SAMPLE_RATE

    def end(self) -> None:
        """No more of it is coming."""
        self.whole = True
        self._pieces.put(None)

    def pieces(self) -> Iterator[tuple[float, np.ndarray]]:
        """Its pieces, each when it has been made, until its end, and when
        each came (time.monotonic)."""
        while (piece := self._pieces.get()) is not None:
            yield piece


def _levels(samples: np.ndarray, rate: int, loudest: float = 0.0) -> np.ndarray:
    """The loudness of each LEVEL_S of `samples`, from 0 to 1: of `loudest`,
    or of the sound's own loudest moment."""
    block = max(1, int(rate * LEVEL_S))
    blocks = samples.size // block
    levels = np.sqrt(np.mean(samples[:blocks * block].reshape(blocks, block) ** 2, axis=1))
    if loudest:
        return np.minimum(1.0, levels / loudest)
    return levels / levels.max() if blocks and levels.max() > 1e-6 else levels


def _recording(path: str) -> _Sound:
    """A WAV file, with how long and how loud it is. It is played as it is
    at the loudest volume, sample for sample."""
    with wave.open(path) as file:
        rate, channels = file.getframerate(), file.getnchannels()
        if file.getsampwidth() != 2:
            raise ValueError(f"its samples are {8 * file.getsampwidth()}-bit, not 16-bit")
        samples = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").astype(np.float32) / 32767.0
    return _Sound(said=os.path.basename(path), file=path, seconds=samples.size / channels / rate,
                  levels=_levels(samples[::channels], rate), rate=rate, channels=channels, samples=samples)


def _for_the_log(said: str) -> str:
    """What she said, as the log has it: without the user's name, which a
    greeting has in it."""
    name = " ".join(str(state.active_user_name or "").split())
    if len(name) < 2:
        return said
    return re.sub(rf"(?<!\w){re.escape(name)}(?!\w)", "<name>", said)


def _synth_to_file(text: str, style: str, out_path: str) -> float:
    """Write `text` as speech to a WAV file; the boot makes its lines this
    way. Returns how long it took, in ms. (`style` does nothing: this voice
    has one. The boot's lines each carry one, from an earlier voice.)"""
    began = time.perf_counter()
    text = spoken(text)
    if not text:
        return 0.0
    audio = np.concatenate(list(_speech(text)))
    with wave.open(out_path, "wb") as file:
        file.setnchannels(1)
        file.setsampwidth(2)
        file.setframerate(SAMPLE_RATE)
        file.writeframes((np.clip(audio, -1.0, 1.0) * 32767.0).astype("<i2").tobytes())
    return (time.perf_counter() - began) * 1000


def _at_the_volume(samples: np.ndarray, was: float, now: float, channels: int = 1) -> bytes:
    """`samples` as aplay is given them, 16-bit. They begin as loud as the
    volume was (`was` and `now` are what volume.gain() said) and end as loud
    as it is now, going evenly from the one to the other: a step in the
    loudness from one sample to the next is a click."""
    if was != now:
        samples = samples * np.repeat(np.linspace(was, now, samples.size // channels, dtype=np.float32), channels)
    elif now != 1.0:
        samples = samples * np.float32(now)
    return np.rint(np.clip(samples, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()


def _feed(aplay: subprocess.Popen, sound: _Sound) -> None:
    """Give aplay the sound, FED_S at a time and at the volume that holds
    when each is given, no further ahead of the loudspeaker than FED_AHEAD_S;
    of speech, each piece when it has been made. Then tell aplay there is no
    more."""
    step = max(1, int(sound.rate * FED_S)) * sound.channels
    was = gain()
    sounds_until = 0.0                          # when what aplay has been given will have been played
    late_s = 0.0                                # how long it had nothing to play with the sound there to be given
    try:
        for came, piece in sound.pieces():
            for at in range(0, piece.size, step):
                part = piece[at:at + step]
                early = sounds_until - FED_AHEAD_S - time.monotonic()
                if early > 0:
                    time.sleep(early)
                now = gain()
                aplay.stdin.write(_at_the_volume(part, was, now, sound.channels))
                aplay.stdin.flush()
                was = now
                # It is played when what came before it has been, or from
                # now if the loudspeaker had run out of sound. If it ran
                # out before the piece came, it waited for the voice (_play
                # counts that); with the piece there, for this thread.
                given = time.monotonic()
                if came <= sounds_until < given - FED_LATE_S:
                    late_s += given - sounds_until
                sounds_until = max(sounds_until, given) + part.size / sound.channels / sound.rate
        if late_s:
            print(f"[speaker] The sound was there and aplay was given it late: "
                  f"the loudspeaker had nothing to play for about {late_s:.2f} s")
    except (OSError, ValueError):
        pass                                    # aplay has ended: it was stopped, or it failed
    finally:
        try:
            aplay.stdin.close()
        except OSError:
            pass


# ---------------------------------------------------------------------------
# The speaker
# ---------------------------------------------------------------------------

class Speaker:
    """Says texts and plays recordings, one after the other in the order they
    were asked for, until told to stop."""

    def __init__(self) -> None:
        self._to_make: queue.Queue = queue.Queue()      # (stops, when asked, text or WAV path, is it a file, the text for the screen)
        self._to_play: queue.Queue = queue.Queue()      # (stops, when asked, _Sound)
        self._threads: list[threading.Thread] = []
        # The lock keeps what follows in step, and "tts.started" and
        # "tts.finished" in the order things happened.
        self._lock = threading.RLock()
        self._stops = 0                 # how often speech has been stopped; what was asked for before the last time is dropped
        self._waiting = 0               # things asked for since then that have not been played to their end
        self._aplay: Optional[subprocess.Popen] = None
        self._muted = False             # while muted nothing is said
        self._sentence_so_far = ""      # the first part of a sentence, as written, until the rest of it is asked for

        bus.on("llm.sentence", lambda text="", **_kw: self.enqueue(text))
        # The phrase said while an answer is worked out (llm/client.py): said as a sentence is, and the
        # answer's first sentence, which comes after it, is made meanwhile and said when it is over.
        bus.on("llm.filler", lambda text="", **_kw: self.enqueue(text))
        bus.on("llm.started", lambda **_kw: self._a_reply_begins())
        bus.on("mute.toggled", self._on_mute_toggled)
        bus.on("bargein", lambda **_kw: self.interrupt())

    # ----- What the app asks for -----

    def enqueue(self, text: str) -> None:
        """Say `text`, after everything asked for before it."""
        shown, text = written(text), spoken(text)
        if _is_garbage(text):
            print(f"[speaker] Dropped degenerate output: {text[:50]!r}")
        elif any(character.isalnum() for character in text):
            with self._lock:
                # The screen shows a sentence said in two parts as far as she
                # has come in it: its first part, then the whole of it.
                shown = f"{self._sentence_so_far} {shown}".strip()
                self._sentence_so_far = shown if shown.endswith(_PART_ENDS) else ""
                self._ask(text, shown=shown)

    def enqueue_wav(self, wav_path: str) -> None:
        """Play a recording, after everything asked for before it."""
        if os.path.exists(wav_path):
            self._ask(wav_path, is_file=True)
        else:
            print(f"[speaker] Pre-synth WAV not found: {wav_path}")

    def is_playing(self) -> bool:
        """Whether there is anything still to be said, the sound being
        played included."""
        return self._waiting > 0

    def interrupt(self) -> None:
        """Stop: the sound being played ends at once, and nothing that was
        asked for until now is said."""
        with self._lock:
            self._stops += 1
            self._sentence_so_far = ""
            if self._aplay is not None:
                self._aplay.kill()
            if self._waiting:
                self._waiting = 0
                self._speaking(False)

    def start(self) -> None:
        if not self._threads:
            self._threads = [threading.Thread(target=self._make_sounds, daemon=True, name="speaker-make"),
                             threading.Thread(target=self._play_sounds, daemon=True, name="speaker-play")]
            for thread in self._threads:
                thread.start()

    def stop(self) -> None:
        """Stop speaking and end the two threads."""
        self.interrupt()
        self._to_make.put(None)
        self._to_play.put(None)
        self._threads = []

    # ----- Inside -----

    def _a_reply_begins(self) -> None:
        """A first part whose sentence the reply before never finished (it
        was cancelled, or cut at its length) is not the beginning of this
        reply's first sentence."""
        with self._lock:
            self._sentence_so_far = ""

    def _on_mute_toggled(self, muted: bool = False, **_kw) -> None:
        with self._lock:
            self._muted = muted
            if muted:
                self.interrupt()

    def _ask(self, what: str, is_file: bool = False, shown: str = "") -> None:
        with self._lock:
            if self._muted:
                return
            self._waiting += 1
            if self._waiting == 1:
                # Before any sound, so the listener stops listening in time.
                self._speaking(True)
            self._to_make.put((self._stops, time.monotonic(), what, is_file, shown))

    def _speaking(self, speaking: bool) -> None:
        state.playing = speaking
        if speaking:
            bus.emit("tts.started")
        else:
            bus.emit("tts.finished")

    def _over(self, stops: int) -> None:
        """One thing asked for has been played to its end, or could not be."""
        with self._lock:
            if stops == self._stops:
                self._waiting -= 1
                if self._waiting == 0:
                    self._speaking(False)

    def _make_sounds(self) -> None:
        while (asked := self._to_make.get()) is not None:
            stops, asked_at, what, is_file, shown = asked
            if stops != self._stops:
                continue
            if is_file:
                try:
                    self._to_play.put((stops, asked_at, _recording(what)))
                except Exception as error:
                    print(f"[speaker] Cannot say {what[:70]!r}: {error}")
                    self._over(stops)
            else:
                self._make_speech(stops, asked_at, what, shown)

    def _make_speech(self, stops: int, asked_at: float, text: str, shown: str) -> None:
        """Have the voice make `text`. The sound goes to be played with its
        first piece; the rest is added to it as it is made."""
        sound = _Sound(said=text, written=shown)
        began = time.perf_counter()
        pieces = _speech(text)
        try:
            for piece in pieces:
                if stops != self._stops:
                    break                       # she was stopped: no more of it is made
                begins = not sound.seconds
                sound.add(piece)
                if begins and sound.seconds:
                    self._to_play.put((stops, asked_at, sound))
        except Exception as error:
            if sound.seconds:
                print(f"[speaker] The voice broke off after {sound.seconds:.1f} s of {_for_the_log(text)[:70]!r}: {error}")
            else:
                print(f"[speaker] Cannot say {_for_the_log(text)[:70]!r}: {error}")
                self._over(stops)
        finally:
            pieces.close()
            sound.made_s = time.perf_counter() - began
            sound.end()

    def _play_sounds(self) -> None:
        print(f"[speaker] Started (aplay -> {playback_device()})")
        while (ready := self._to_play.get()) is not None:
            stops, asked_at, sound = ready
            try:
                self._play(stops, asked_at, sound)
            except Exception as error:
                print(f"[speaker] Cannot play {_for_the_log(sound.said)[:70]!r}: {error}")
            finally:
                self._over(stops)

    def _play(self, stops: int, asked_at: float, sound: _Sound) -> None:
        """Run aplay on one sound and wait until it has been played, or
        until interrupt() kills aplay. The sound is given to aplay as it
        is played (_feed), speech as it is made."""
        while not sound.file and not sound.whole and sound.seconds + time.monotonic() - sound.came < LEAD_S:
            if stops != self._stops:
                return
            time.sleep(0.005)               # speech that has just begun to come: see LEAD_S
        command = ["aplay", "-D", playback_device(), "-f", "S16_LE", "-r", str(sound.rate), "-c", str(sound.channels),
                   "--buffer-size", str(APLAY_BUFFER)]
        with self._lock:
            if stops != self._stops:
                return
            aplay = self._aplay = subprocess.Popen(command, stdin=subprocess.PIPE,
                                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        began = time.monotonic()
        waited = began - asked_at
        if sound.written:
            bus.emit("tts.sentence", text=sound.written)
        if sound.file:
            print(f"[speaker] Playing {sound.said} ({sound.seconds:.1f} s)")
        else:
            said = _for_the_log(sound.said)[:70]
            print(f"[speaker] Saying \"{said}\", begun {waited:.2f} s after it was asked for")
            _diag_said(said, waited * 1000)
        threading.Thread(target=_feed, args=(aplay, sound), daemon=True, name="speaker-feed").start()
        # Every LEVEL_S: tell the screen how loud the sound is at this moment,
        # and see whether the loudspeaker has anything left to play.
        ran_dry_s, last, told_quiet, gave_up = 0.0, began, False, False
        sounds_since = None                 # aplay begins to play when it has been given APLAY_BUFFER, or all there is
        try:
            while aplay.poll() is None:
                now = time.monotonic()
                if sounds_since is None and (sound.whole or sound.seconds >= APLAY_BUFFER / SAMPLE_RATE):
                    sounds_since = now
                played = now - sounds_since - ran_dry_s if sounds_since else 0.0    # how much of the sound has been played
                if sounds_since and not sound.whole and played >= sound.seconds:
                    ran_dry_s += now - last                 # the voice is behind: nothing to play until it has made more
                elif sound.whole and played > sound.seconds + APLAY_PATIENCE_S:
                    gave_up = True
                    aplay.kill()
                    print(f"[speaker] aplay was still running {APLAY_PATIENCE_S:.0f} s after the sound should have ended; killed")
                    break
                at = int(played / LEVEL_S)
                if at < len(sound.levels):
                    bus.emit("tts.amplitude", level=sound.levels[at])
                    told_quiet = False
                elif not told_quiet:
                    bus.emit("tts.amplitude", level=0.0)
                    told_quiet = True
                last = now
                time.sleep(max(0.0, LEVEL_S - (time.monotonic() - now)))
            aplay.wait()
            error = aplay.stderr.read()
        finally:
            if not told_quiet:
                bus.emit("tts.amplitude", level=0.0)
            aplay.stderr.close()
            with self._lock:
                self._aplay = None
        if stops != self._stops or gave_up:
            return                              # she was stopped
        if aplay.returncode:
            print(f"[speaker] aplay failed (exit {aplay.returncode}): {error.decode(errors='replace').strip()[-300:]}")
        elif not sound.file:
            # Worked out above, from what the voice had made at each moment:
            # aplay does not say when it ran out of sound (through "plughw" it
            # goes on without a word; tried on the board).
            print(f"[speaker] Said {sound.seconds:.1f} s, made in {sound.made_s:.2f} s"
                  + (f"; the voice fell behind, and the loudspeaker had nothing to play for {ran_dry_s:.2f} s" if ran_dry_s >= 0.05 else ""))
