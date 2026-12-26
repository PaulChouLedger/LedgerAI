"""
speech.listener -- The microphone, from waiting for the wake phrase to a transcript.

One thread reads the microphone. It waits for the wake phrase, records what
is said next until the speaker falls silent, has Whisper write it down, and
passes on what is to be answered. Whisper works on a thread of its own and
is begun before the recording is over, in the silence that may be its end.
While Aura speaks the listener listens only for the user speaking over her.
No Qt.

Bus events:
    emits:  "transcript.ready"  text         what was said, to be answered
            "transcript.heard"  text, ...    the same, for the screen
            "audio.captured"    audio, sr    the recording behind that transcript
            "listener.state"    state        "waiting" | "listening" | "transcribing"
            "listener.wake"                  the wake phrase was heard, whatever follows it. While she is
                                             locked that is all the phrase does: nothing is recorded after it.
                                             Where the lock holds the phrase to her owner's voice, only in it
            "listener.follow_up" open        she has spoken and what is said now needs no wake phrase (True),
                                             until something is said or FOLLOW_UP_S are over (False)
            "listener.vad"      active       a recording began / ended
            "mic.level"         rms          each frame heard while listening
            "bargein"                        the user spoke over Aura
            "lock.heard"        audio, sr, text, voiced_s, loudest   a recording made while she is locked, or while the
                                             lock listens: to the lock, as sound, and to nobody else. Not
                                             transcribed, but where the lock asked for the words of what is short
                                             (`text`). `voiced_s`: for how long the speech detector heard a voice
                                             in it, as the log says it: a knock on the puck is a tenth of a second.
                                             `loudest`: how loud its loudest frame was: a room's talk is far off
            "listener.not_his"  what         held to her owner's voice (boot/lock.py), a thing said was in
                                             another's and came to nothing: "wake", "question" or "reply"
    hears:  "tts.started", "tts.finished"    Aura is speaking
            "follow_up.open"    since        what she has just said may be replied to (an answer, her
                                             greeting): listen without the wake phrase. `since` is when
                                             her last sound ended, by time.monotonic()
            "mute.toggled"                   the microphone is muted
            "lock.state"        locked       she is locked (boot/lock.py): nothing recorded is transcribed
            "lock.listen"       on, words    the lock listens: what is said needs no wake phrase, and is the lock's.
                                             `words`: what is short is written down for it too (LOCK_WORDS_UP_TO_S)
            "setup.done"                     the first setup is gone through: from then the wake phrase
                                             and a reply are heard as at any start
"""

from __future__ import annotations

import collections
import concurrent.futures
import functools
import re
import time
import threading
from typing import Optional

import numpy as np
import torch
from scipy.fft import rfft, rfftfreq
from scipy.signal import butter, sosfilt

from core.diaglog import heard as _diag_heard, rejected as _diag_rejected

from core.bus import bus
from core.config import (
    SAMPLE_RATE, MIC_GAIN,
)
from core.state import state
from core.memlog import memlog
from speech.wake_word import WakeWord
from speech.whisper_engine import whisper_engine

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------

FRAME_SIZE          = int(SAMPLE_RATE * 0.032)      # ~512 samples, 32ms
MIC_CHANNEL         = 0                             # XVF3800 channel 0 (AEC-processed: beamformed + echo cancellation)

# After the wake phrase, what is said within this many seconds is recorded.
WAKE_WINDOW_S       = 8.0
# After an answer, after her greeting when she is woken, and after the
# welcome that ends the boot, what is said within this many seconds of her
# last sound is recorded with no wake phrase, so a conversation is not
# broken by the phrase at every turn. The conversation says when (the
# "follow_up.open" event); nothing else she says opens it. A recording
# begun in that time goes on to its end.
#
# When she has learned her owner's voice, such a reply is answered only in
# that voice (the user, 15 December, after the talk of friends in the room
# was recorded in that time and answered, each answer opening the next five
# seconds, for minutes). The lock says whose it is (`her_owner`, which
# aura.py gives the listener: boot/lock.py), with the model and the score
# that open her. The lock is asked in the silence that may be the reply's
# end, where Whisper is begun on any other recording, and Whisper follows on
# the same thread if it is his: so his reply waits for the comparing and no
# longer, and what somebody else says in the room is not written down, here
# or in the log. A reply that is not his is dropped, and the time in
# which no wake phrase is needed is over. One that holds too little speech
# to tell whose it is (a word, a door) is dropped too, and the time runs on,
# as it does after a noise: his reply may still come. The wake phrase is
# anybody's, as it was. A device that has learned no voice takes anybody's
# reply, as before: there is nothing to tell one by.
#
# Since 16 December the lock is asked of two more things, the same way: the
# wake phrase itself ("wake": the last PHRASE_FRAMES heard when the wake word
# reports it), and what follows the phrase ("question": the recording, with
# the phrase before it, so that a short question has more of the voice to
# tell by). Each of the three has a switch at the lock (`holds`). Held, a
# phrase in another voice wakes nobody and opens nothing, and a question in
# another voice is not written down and not answered. Not held, the lock is
# asked all the same, on a thread of its own, and nothing waits for what it
# says: the log then has the score of everything said to her. A phrase or a
# question with too little speech to tell by, or one the lock could not
# compare at all, goes on as if it were his: the wake word heard the phrase.
FOLLOW_UP_S         = 5.0
ANOTHERS, TOO_LITTLE = "another's voice", "too little speech to tell whose voice"     # why a recording was not given to Whisper
# The wake phrase as the lock is given it: this much of what was heard up to
# the wake word's report. The phrase lasts 0.6 to 1.0 s and is reported up
# to a quarter second after its end.
PHRASE_FRAMES       = 44                            # ~1.4 s
A_THING_SAID = {"wake": "the wake phrase", "question": "what followed the wake phrase", "reply": "a reply"}
# A report from the settings is the same, without the wake phrase, and no
# longer than this. What is said is not answered: it is sent on, with the log.
REPORT_S            = 20.0
# While she learns a voice (boot/lock.py) a recording no longer than this is
# written down for the lock as well, so that "say that again" can be told
# from something told her. A longer one is a sample of the voice, and is not.
LOCK_WORDS_UP_TO_S  = 4.0
# The wake word reports the phrase up to a quarter second after it ends. A
# command said in the same breath has begun by then, so a recording may reach
# this far back before the report. More, and the end of the phrase is in it.
WAKE_LEAD_FRAMES    = 8                             # ~0.26 s
# The speech detector goes on calling what it hears speech for a frame or two
# after a voice has stopped, and the frame the phrase is reported in is the
# phrase's own. Those three were enough to begin a recording (VAD_CONFIRM_FRAMES):
# on the Orin NX five of twelve recordings after the phrase began 63 to 65 ms
# after its report, two frames, on a sound at 0.008 to 0.017 (the detector at
# 0.56 to 0.85) where the phrase itself came at full scale. They held the
# phrase's last syllable from the frames before the report and were over
# 0.8 s into his pause: Whisper wrote "this." and "service." for "(Hey
# Jar)vis", and "Laura" for "(Hey) Aura" in the simulation, and she answered.
# The other seven began 0.77 to 2.9 s after the report, with his question.
#
# So for this long after the phrase a frame fainter than this part of the
# phrase's own loudest frame does not count towards a recording, whatever the
# detector makes of it. A question said in the same breath is about as loud as
# the phrase and is recorded as before. The time is no longer than the frames
# kept reach back from the moment the detector is sure (PRE_ROLL_FRAMES less
# VAD_CONFIRM_FRAMES), so a question in the same breath that is fainter than
# that is recorded from the phrase's report on. What it loses is what of the
# question came before the report (WAKE_LEAD_FRAMES: the model may report the
# phrase a quarter second after its end).
PHRASE_DIES_AWAY_S  = 0.35
FAINTER_THAN_PHRASE = 0.2

# A recording starts when the speech detector has scored this many frames in
# a row at VAD_START_THRESH or more (single loud frames are doors and dishes),
# and ends after SILENCE_TIMEOUT seconds under VAD_SILENCE_THRESH.
VAD_START_THRESH    = 0.45                          # raised: 0.30 triggered on dishes/clanks, real speech at 4ft scores 0.6+
VAD_CONFIRM_FRAMES  = 3                             # ~96 ms
VAD_SILENCE_THRESH  = 0.10
# How long a pause ends a recording, and a pause as long as this inside a
# question cuts the question in two. It was 0.5: "What is the deductible ...
# on my home insurance?" with 0.8 s between the halves was answered as "What
# is the deductible?". And 0.8 until 15 December: a pause of 0.7 s as it is
# said is 0.6 to 0.8 s of silence to the speech detector (a word's last sound
# dies away under its threshold), and "In which month ... was the boiler
# serviced?" was cut at the pause in four of ten sayings in the simulation,
# and in none of six at a second. An answer is no later for it where Whisper
# takes longer than SILENCE_TIMEOUT less WHISPER_BEGINS_AFTER_S, which it
# does on a board (1.2 to 1.7 s): the transcript is what is waited for there.
SILENCE_TIMEOUT     = 1.0
# Whisper is begun on what has been recorded when the speaker has been silent
# this long, and the listener goes on listening. If the silence lasts the
# SILENCE_TIMEOUT, that transcript is the recording's, and it is there this
# much of the difference sooner; if the speaker goes on, it is dropped and
# Whisper is begun again in the next silence. So what Whisper hears of a
# recording ends this long into the silence, not SILENCE_TIMEOUT into it.
WHISPER_BEGINS_AFTER_S = 0.3
# A recording is cut off here. It was 15 s until 23 December: on the board at
# 10.0.0.99 that morning a turn with a voice for 12 of its 15 s was cut while
# the user was still speaking. Whisper's encoder is given 24 s at a time
# (ENCODER_WINDOW_S in whisper_engine.py) and takes the same time for any
# recording up to that; a longer one is transcribed in two pieces, twice the
# time, and may be cut in a word. The user had asked for 30 s.
MAX_RECORD_S        = 24.0
# A recording starts this long before the speech detector is sure, so the
# first word is whole. The detector needs about 100 ms of speech to be sure.
PRE_ROLL_FRAMES     = 15                            # ~0.5 s
# A recording whose sound lasted less than this is not sent to Whisper. The
# time is counted from the moment the speech detector was sure (about 0.1 s
# into the sound) to the start of the silence that closed the recording.
# "Stop." lasts 0.2 s by that count.
MIN_SPEECH_S        = 0.1
MIN_RMS_TO_RECORD   = 0.001                         # very low for cross-device audio
# The log says so when the app's gain took this share of a recording, or
# more, beyond full scale: the microphone is then handing over more than the
# gain was set for (its own gain control, boot/tune_xvf3800.py). With the
# app's gain at 1, as it is, nothing is taken there and this is never said.
BEYOND_FULL_SCALE_LOGGED = 0.05
# And when the microphone itself handed this share of a recording over at
# its own full scale, or more: its gain is then too high for that voice at
# that distance (PP_AGCGAIN in boot/tune_xvf3800.py). A voice from a laptop
# as loud as the laptop goes had 1.8 to 2.7 % of its loud part there, a
# little less loud 0.2 to 1.5 %, and the wake word and Whisper heard both.
AT_ITS_FULL_SCALE_LOGGED = 0.002
# Whisper is given the speech band of every recording at one level, however
# near the speaker was: an RMS of WHISPER_LEVEL. A faint one is raised no more
# than WHISPER_RAISED_AT_MOST times what the microphone gave, and one fainter
# than WHISPER_RAISED_FROM is left as it is. Both count from the microphone's
# own sound, so Whisper hears the same whatever the app's gain: with the gain
# at 3 they were 15 times, and 0.001, of the sound after it.
WHISPER_LEVEL          = 0.1
# A microphone that cannot be read for this long is closed and opened again.
# The XVF3800 drops off USB and is back a second later (a loose cable did it
# some thirty times in forty minutes on 23 December); the handle the app held
# stays dead, and every read fails at once, so the listener was deaf until
# the app was started again. A failure shorter than this is read through.
REOPEN_AFTER_S         = 2.0
WHISPER_RAISED_AT_MOST = 45.0
WHISPER_RAISED_FROM    = 0.001 / 3
MICROPHONES_FULL_SCALE   = 32766.5 / 32768          # its largest sample, with room for the gain's rounding

# Logged when the card threw away audio the app had not read yet (see
# BUFFER_S in alsa_mic.py). The listener's thread waits for Whisper once the
# recording is over, so a wait longer than the card keeps ends with this line;
# anywhere else it means something held the app up, and a word may be missing
# from a recording.
LOST_AUDIO = "[listener] The microphone lost audio: the app did not read it in time"

# Advanced filter thresholds (calibrated for XVF3800 + beamforming)
SPEECH_ZCR_MAX        = 0.50
SPEECH_FLATNESS_MAX   = 0.55                        # tightened: dish/metal clinks are spectrally flat (0.6-0.8), speech has formant peaks (0.2-0.5)
SPEECH_CENTROID_MIN   = 200.0
SPEECH_CENTROID_MAX   = 5000.0
SPEECH_BAND_MIN       = 0.03
SPEECH_DURATION_MIN   = 0.2
SPEECH_HIGH_FREQ_MAX  = 0.40
SPEECH_RMS_MIN        = 0.0005
SPEECH_RMS_MAX        = 0.90
SPEECH_PEAK_MIN       = 0.0008

# Barge-in: interrupt Aura when user speaks over her. Switched off: on the
# board she took her own voice for the user's and stopped mid-answer, at
# least four times. The rule below expects the microphone to have taken her
# voice out of channel 0, and it has not: the XVF3800 cancels only what is played
# through its own USB output (its reference), and the app plays to another
# sound card. Measured on the Orin Nano while a recorded prompt played:
# channel 0 at -11.5 dB without the reference and -63 dB with the same sound
# also played to the microphone's output. Switch this on again once the app
# does that; the rule can then be "any voice on channel 0 while she speaks".
BARGEIN_ENABLED       = False
# Strategy: compare ch0 (AEC) vs ch1 (raw). During speaker-only playback,
# ch0/ch1 ratio ≈ 0.5 (AEC provides ~2x suppression). When human speaks,
# their voice appears equally on both channels, pushing ratio toward 1.0.
BARGEIN_VAD_THRESH    = 0.85          # VAD on ch0 must detect speech (high to avoid false positives)
BARGEIN_FRAMES        = 6             # consecutive frames (~192ms)
BARGEIN_RATIO_MIN     = 1.2            # ch0 must be louder than ch1 — proves it's the user, not echo
BARGEIN_RMS_MIN       = 0.10          # minimum ch0 RMS
BARGEIN_AEC_WARMUP    = 1.0           # seconds after TTS starts before enabling barge-in
# After Aura stops speaking nothing begins a recording for this long, so the
# room's echo of her voice does not. The FOLLOW_UP_S are counted from her
# last sound, and this is taken off their start. What the microphone hears
# meanwhile is kept, and a recording begun when the wait is over starts with
# it (PRE_ROLL_FRAMES): a reply said a fifth of a second after her last word
# is whole. With the wait longer than those frames reach (it was 1.0 until
# 12 December) such a reply loses its beginning.
ECHO_HOLDOFF_S        = 0.3

# A transcript Whisper itself is this unsure of is not passed on. The
# simulation says little about where these belong. Words scored -0.07 to
# -0.89, and once -1.14 (a correct "cancel", rejected); the "you" Whisper
# writes for a noise scored -0.15 to -0.88, no worse than words. The
# no-speech score was at most 0.05 for a voice and 0.07 to 0.23 for other
# sounds, far from the limit. To be set from the board's log
# (`[whisper_engine] '...' (..., conf=, nsp=)`) with the real microphone.
WHISPER_MIN_LOG_PROB     = -1.0
WHISPER_MAX_NO_SPEECH    = 0.70
# More is asked of a reply with no wake phrase: only her having just spoken
# says that it is meant for her. The Orin NX, 15 December, the real
# microphone: of 43 transcripts that day the three Whisper was least sure of
# were all such replies, at -0.87, -0.79 and -0.75, and none of them was
# what anybody had said to her: the first was two words written of a
# recording that began at rms 0.008, which she answered and then kept as a
# thing about the user (llm/keeps.py), the others were the room's talk,
# garbled. The next was at -0.55, and from there up they read as what
# somebody said; the twelve said after the wake phrase were at -0.30 and
# better. In the simulation the replies that are answered are at -0.24 and
# better. One day of one board: to be looked at again with more. A reply
# under it is not answered, and the time for a reply runs on. None: a reply
# is held to WHISPER_MIN_LOG_PROB alone, as until 15 December.
REPLY_MIN_LOG_PROB       = -0.7

# Bandpass filter for speech (80-7500 Hz) — removes fan rumble + high-freq hiss
_BANDPASS_SOS = butter(4, [80.0, 7500.0], btype="bandpass", fs=SAMPLE_RATE, output="sos")

# Transcripts that are not passed on, compared in lower case without
# punctuation. Anything else Whisper is sure of is answered: after the wake
# phrase, "Yes.", "Thank you." and "Okay." are things people say.
NOT_SAID_TO_AURA = {
    # What this Whisper model writes for a sound that is not a voice. In the
    # simulation every such sound that got as far as Whisper came out as
    # this (21 of 21: doors, dishes, a fan, a breath, alert tones).
    "you",
    # Hesitation.
    "um", "uh", "hmm", "hm", "ah", "oh",
    # What Whisper is known to write over music and silence: the ends of
    # the videos it was trained on.
    "thanks for watching", "thank you for watching", "subscribe", "please subscribe", "like and subscribe",
}

# ---------------------------------------------------------------------------
# Silero VAD (loaded once, used by all Listener instances)
# ---------------------------------------------------------------------------

_vad_model = None
_vad_lock = threading.Lock()


def _get_vad():
    global _vad_model
    if _vad_model is None:
        with _vad_lock:
            if _vad_model is None:
                _vad_model, _ = torch.hub.load(
                    "snakers4/silero-vad", "silero_vad", onnx=False
                )
    return _vad_model


# ---------------------------------------------------------------------------
# Audio feature analysis
# ---------------------------------------------------------------------------

def calculate_audio_features(chunk: np.ndarray, sr: int = SAMPLE_RATE) -> dict:
    """Compute spectral features for speech/noise discrimination."""
    audio = chunk.astype(np.float32)

    rms = float(np.sqrt(np.mean(audio ** 2)))
    peak = float(np.max(np.abs(audio)))

    # Zero-crossing rate
    signs = np.sign(audio)
    zcr = float(np.mean(np.abs(np.diff(signs)) > 0))

    # Spectral analysis
    N = len(audio)
    if N < 64:
        return {"rms": rms, "peak": peak, "zcr": zcr,
                "centroid": 0, "flatness": 1.0, "band_energy": 0, "high_freq": 0}

    spec = np.abs(rfft(audio))
    freqs = rfftfreq(N, 1.0 / sr)
    total = np.sum(spec) + 1e-12

    centroid = float(np.sum(freqs * spec) / total)

    geo_mean = np.exp(np.mean(np.log(spec + 1e-12)))
    ari_mean = np.mean(spec)
    flatness = float(geo_mean / (ari_mean + 1e-12))

    band_mask = (freqs >= 300) & (freqs <= 3400)
    band_energy = float(np.sum(spec[band_mask]) / total) if np.any(band_mask) else 0.0

    hi_mask = freqs >= 6000
    high_freq = float(np.sum(spec[hi_mask]) / total) if np.any(hi_mask) else 0.0

    return {
        "rms": rms, "peak": peak, "zcr": zcr,
        "centroid": centroid, "flatness": flatness,
        "band_energy": band_energy, "high_freq": high_freq,
    }


def is_likely_speech(features: dict, duration: Optional[float] = None) -> tuple:
    """Multi-threshold check.  Returns (ok, reason)."""
    if features["rms"] < SPEECH_RMS_MIN:
        return False, "rms_too_low"
    if features["rms"] > SPEECH_RMS_MAX:
        return False, "rms_clipping"
    if features["peak"] < SPEECH_PEAK_MIN:
        return False, "peak_too_low"
    if features["zcr"] > SPEECH_ZCR_MAX:
        return False, "zcr_noise"
    if features["centroid"] < SPEECH_CENTROID_MIN:
        return False, "centroid_low"
    if features["centroid"] > SPEECH_CENTROID_MAX:
        return False, "centroid_high"
    if features["flatness"] > SPEECH_FLATNESS_MAX:
        return False, "flat_noise"
    if features["band_energy"] < SPEECH_BAND_MIN:
        return False, "low_band"
    if features["high_freq"] > SPEECH_HIGH_FREQ_MAX:
        return False, "hiss"
    if duration is not None and duration < SPEECH_DURATION_MIN:
        return False, "too_short"
    return True, "ok"


# ---------------------------------------------------------------------------
# Device detection
# ---------------------------------------------------------------------------

def _alsa_card(name_fragment: str = "Array") -> Optional[str]:
    """The reSpeaker's ALSA device this moment, or None. One look, no wait.

    The card number changes with the order USB enumerates, so it is never
    a fixed `hw:` name. A line looks like ` 1 [Array          ]: USB-Audio - ...`.
    """
    try:
        with open("/proc/asound/cards") as f:
            for line in f:
                line = line.strip()
                if not line or not line[0].isdigit():
                    continue
                parts = line.split("[", 1)
                if len(parts) < 2:
                    continue
                if name_fragment in line:
                    return f"hw:{parts[0].strip()},0"
    except Exception as e:
        print(f"[listener] ALSA card scan error: {e}")
    return None


def _find_alsa_card(name_fragment: str = "Array", max_retries: int = 10) -> Optional[str]:
    """Discover the ALSA hw: device for the reSpeaker, looking a few times.

    Returns e.g. 'hw:1,0'. The listener itself does not use the give-up:
    a microphone plugged in after the start is waited for (`_open_microphone`).
    """
    for attempt in range(max_retries):
        dev = _alsa_card(name_fragment)
        if dev:
            print(f"[listener] Found mic ALSA card: {dev}")
            return dev
        delay = min(1.0 * (2 ** attempt), 5.0)
        time.sleep(delay)
    print(f"[listener] ALSA card '{name_fragment}' not found after {max_retries} retries")
    return None


# ---------------------------------------------------------------------------
# From a recording to what is answered
# ---------------------------------------------------------------------------

def _channel(frames: np.ndarray) -> np.ndarray:
    """The microphone's speech channel as float samples."""
    return frames[:, MIC_CHANNEL].astype(np.float32) / 32768.0


def _loud(frames: np.ndarray) -> np.ndarray:
    """The speech channel with the app's gain, which may take a loud voice
    beyond full scale: what Whisper is given a recording as (`transcribe`
    brings it to one level, so nothing of it need be cut off). With the
    gain at 1 it is the channel as the microphone gave it."""
    return _channel(frames) * MIC_GAIN


def _voice(frames: np.ndarray) -> np.ndarray:
    """The speech channel with the app's gain, cut off at full scale: what the wake word, the speech detector
    and the lock hear. With the gain at 1 nothing is cut off, and it is the same sound as `_loud`."""
    return np.clip(_loud(frames), -1.0, 1.0)


def _rms(samples: np.ndarray) -> float:
    return float(np.sqrt(np.mean(samples ** 2)))


def _voiced_s(heard: list) -> float:
    """For how long the speech detector heard a voice in a recording (at
    VAD_START_THRESH, where a recording begins): `heard` is what it said of
    each frame since the recording began, and the frame's level."""
    return sum(1 for speech, _level in heard if speech >= VAD_START_THRESH) * FRAME_SIZE / SAMPLE_RATE


def _loudest(heard: list) -> float:
    """How loud the loudest frame of a recording was, of full scale: the
    log's "the loudest frame"."""
    return max((float(level) for _speech, level in heard), default=0.0)


def _what_it_held(heard: list) -> str:
    """What a recording held, for the log: for how long the speech detector
    heard a voice in it (at VAD_START_THRESH, where a recording begins), how
    sure it was at the most, and how loud the sound was where it heard one
    and where it heard none. `heard` is what the detector said of each frame
    since the recording began, and the frame's level.

    The line that says how a recording began tells of one frame. On the Orin
    NX, 15 December, a reply with no wake phrase began at vad 0.56 and rms
    0.008, lasted 2.4 s, and Whisper wrote two words of it that nobody had
    said, at a confidence of -0.87: whether there was a voice in it for a
    quarter of a second or for two seconds, the log could not say, and the
    recording is not kept. The start alone does not tell: of that day's 23
    replies three others began under 0.7 as well, and two of those were
    answered."""
    said = np.array(heard, dtype=np.float64).reshape(-1, 2)
    voiced = said[:, 0] >= VAD_START_THRESH
    frame_s = FRAME_SIZE / SAMPLE_RATE

    def level(of: np.ndarray) -> float:
        return float(np.sqrt(np.mean(said[of, 1] ** 2))) if of.any() else 0.0

    return (f"In it the speech detector heard a voice for {voiced.sum() * frame_s:.1f} s of {len(said) * frame_s:.1f} s "
            f"(vad {said[:, 0].max():.2f} at the most), at rms {level(voiced):.4f} "
            f"(the loudest frame {said[:, 1].max():.4f}); the rest was at rms {level(~voiced):.4f}")


def transcribe(audio: np.ndarray, sr: int = SAMPLE_RATE) -> tuple[str, float, float]:
    """What Whisper makes of a recording: (text, avg_log_prob, no_speech_prob).
    A recording that does not sound like speech is not given to Whisper.

    `audio` is the recording with the app's gain and may go beyond full scale
    (`_loud`). Whether it sounds like speech is judged on it cut off there, as
    the thresholds were set; Whisper is given it whole. Cut off, a loud voice
    is a square wave: on the Mac, with six samples in ten at full scale,
    Whisper wrote "power insurance" for "car insurance", which is what the
    Orin NX heard in recordings that began at 0.6 to 0.9 of full scale (RMS)."""
    ok, reason = is_likely_speech(calculate_audio_features(np.clip(audio, -1.0, 1.0), sr), len(audio) / sr)
    if not ok:
        print(f"[listener] Rejected: {reason}")
        _diag_rejected("(audio)", reason)
        return "", -1.0, 1.0

    beyond = float(np.mean(np.abs(audio) > 1.0))
    if beyond >= BEYOND_FULL_SCALE_LOGGED:
        print(f"[listener] The app's gain took {beyond:.0%} of the recording beyond full scale; Whisper is given it "
              f"whole (the microphone's own loudest sample was {float(np.abs(audio).max()) / MIC_GAIN:.2f} of 1)")
    at_its_full_scale = float(np.mean(np.abs(audio) >= MICROPHONES_FULL_SCALE * MIC_GAIN))
    if at_its_full_scale >= AT_ITS_FULL_SCALE_LOGGED:
        print(f"[listener] The microphone itself handed {at_its_full_scale:.1%} of the recording over at its full scale")

    # Whisper gets the speech band at one level, however near the speaker was.
    filtered = sosfilt(_BANDPASS_SOS, audio).astype(np.float32)
    level = _rms(filtered)
    if level > WHISPER_RAISED_FROM * MIC_GAIN:
        filtered = np.clip(filtered * min(WHISPER_LEVEL / level, WHISPER_RAISED_AT_MOST / MIC_GAIN), -1.0, 1.0)
    return whisper_engine.transcribe(filtered, sr)


def why_not_answered(text: str, avg_log_prob: float, no_speech_prob: float, a_reply: bool = False) -> Optional[str]:
    """Why a transcript is not passed on to be answered; None if it is.
    `a_reply`: it was said with no wake phrase, after she spoke."""
    if avg_log_prob < WHISPER_MIN_LOG_PROB or no_speech_prob > WHISPER_MAX_NO_SPEECH:
        return f"low confidence (log_prob={avg_log_prob:.2f}, nsp={no_speech_prob:.2f})"
    if a_reply and REPLY_MIN_LOG_PROB is not None and avg_log_prob < REPLY_MIN_LOG_PROB:
        return (f"Whisper was not sure enough of a reply with no wake phrase: log_prob={avg_log_prob:.2f}, "
                f"under {REPLY_MIN_LOG_PROB}")
    words = re.sub(r"[^\w\s']", " ", text.lower()).split()
    if not words:
        return "no words"
    if " ".join(words) in NOT_SAID_TO_AURA:
        return "not said to Aura"
    if len(words) >= 3 and len(set(words)) == 1:
        return "one word over and over"         # Whisper on singing and music: "La la la la la"
    return None


def _what_a_recording_does(report_token: int, still: int, text: Optional[str]) -> str:
    """What happens to a recording. `report_token` is the arm it was begun
    for, 0 when it is an ordinary one, and `still` is the arm now.

    "answer"  it is said to Aura
    "report"  it is the report, and that arm is still the one open
    "drop"    it was a report and the page was closed, or there were no words
    """
    if not report_token:
        return "answer" if text else "drop"
    if still == report_token and text:
        return "report"
    return "drop"


# ---------------------------------------------------------------------------
# Listener class
# ---------------------------------------------------------------------------

class Listener:
    """Daemon-thread listener: mic → wake word → VAD → Whisper → bus events."""

    def __init__(self, her_owner=None) -> None:
        """`her_owner` says whose voice the wake phrase, what follows it and
        a reply with no wake phrase are (the lock, boot/lock.py:
        `tells_voices_apart()`, `holds(what)` and `is_hers(what, audio, sr)`,
        which is True, False, or None for too little speech to tell).
        Without one, anybody's is taken."""
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        self._her_owner = her_owner
        self._playing = False                  # Aura is speaking
        self._hears_again_at = 0.0             # she stopped, and until then the room may still have her voice
        self._follow_up_until = 0.0            # what is said until then needs no wake phrase
        self._muted = False
        self._tts_started = 0.0
        self._bargein_frames = 0               # frames in a row that sounded like the user over Aura
        self._echo_gate_logged = 0.0
        # Whisper's thread: one, so what it is given is transcribed in turn,
        # and the microphone is read on while it works.
        self._whisper = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="listener-whisper")
        # And one on which the lock is asked whose voice a thing was where
        # nothing is held to the answer: beside, for the log.
        self._beside = concurrent.futures.ThreadPoolExecutor(max_workers=1, thread_name_prefix="listener-voice")
        self._lately = collections.deque(maxlen=PHRASE_FRAMES)     # the last frames heard that were not her own voice
        self._phrase: list = []                # those the wake phrase was last heard in

        self._report = 0                    # a report is being taken: which arm, or 0
        self._report_until = 0.0            # it is listened for until then
        # The lock (boot/lock.py). Locked, nothing that is recorded is given
        # to Whisper or answered: it goes to the lock, as sound. And while
        # the lock listens, what is said needs no wake phrase and goes there.
        self._locked = False
        self._wake_word = None             # the wake word's model, while the microphone is read
        self._for_the_lock = False
        # The first setup: the names are typed, so the room is not listened
        # to, but the lock still is when it asks for a sentence (learning a
        # voice). Settings not loaded is not that setup (the tests, the
        # simulation).
        self._in_setup = bool(getattr(state, "_loaded", False) and state.get("setup_done") is False)
        # The Wi-Fi page is open (the screen's wifi.typing): a network's name and password are typed,
        # and nothing the room says is listened for or answered until the page is left.
        self._typing = False
        self._voiced_s = 0.0                # for how long a voice was heard in the last recording
        self._loudest = 0.0                 # and how loud its loudest frame was
        self._lock_wants_words = False
        bus.on("lock.state", self._on_lock)
        bus.on("lock.listen", self._on_lock_listens)
        bus.on("tts.started", self._on_tts_start)
        bus.on("tts.finished", self._on_tts_end)
        bus.on("follow_up.open", self._open_follow_up)
        bus.on("mute.toggled", self._on_mute)
        bus.on("setup.done", self._on_setup_done)
        bus.on("wifi.typing", self._on_typing)
        bus.on("report.arm", self._arm_report)
        bus.on("report.cancel", self._cancel_report)

    # ----- Bus callbacks -----

    def _on_tts_start(self, **_kw):
        print("[listener] tts.started → echo gate ON")
        self._playing = True
        self._tts_started = time.monotonic()
        self._follow_up_until = 0.0         # she speaks again: what she said before is not what is replied to

    def _on_tts_end(self, **_kw):
        # The moment she may be heard again is kept, and looked at with each
        # frame. (A thread used to sleep the time and then open the
        # microphone: two ends close together, as when the model is slower
        # than the voice, and the first one's thread opened it too early
        # for the second.)
        print(f"[listener] tts.finished → holdoff {ECHO_HOLDOFF_S}s")
        self._hears_again_at = time.monotonic() + ECHO_HOLDOFF_S
        self._playing = False

    def _aura_is_heard(self) -> bool:
        """She is speaking, or stopped less than ECHO_HOLDOFF_S ago: what the
        microphone hears is her voice, or may be the room's echo of it."""
        return self._playing or state.playing or time.monotonic() < self._hears_again_at

    def _open_follow_up(self, since: Optional[float] = None, **_kw) -> None:
        """She has said something that may be replied to: what is said in the
        FOLLOW_UP_S after her last sound (`since`) needs no wake phrase."""
        if self._muted:
            return
        self._follow_up_until = (time.monotonic() if since is None else since) + FOLLOW_UP_S

    def _arm_report(self, **_kw) -> None:
        """The report page is open: the next thing said is the report."""
        self._report += 1
        self._report_until = time.monotonic() + REPORT_S
        self._follow_up_until = 0.0
        print("[listener] Report — listening without the wake phrase")

    def _cancel_report(self, **_kw) -> None:
        """The report page was closed before anything was sent."""
        self._report = 0

    def _on_lock(self, locked: bool = False, **_kw) -> None:
        self._locked = bool(locked)
        if locked:
            self._follow_up_until = 0.0     # what she said last is not replied to

    def _on_lock_listens(self, on: bool = False, words: bool = False, **_kw) -> None:
        self._for_the_lock = bool(on)
        self._lock_wants_words = bool(on and words)
        if on:
            self._follow_up_until = 0.0

    def _on_mute(self, muted: bool = False, **_kw):
        self._muted = muted
        if muted:
            self._follow_up_until = 0.0
        print("[listener] MUTED" if muted else "[listener] UNMUTED")

    def _on_typing(self, on: bool = False, **_kw) -> None:
        self._typing = bool(on)
        if on:
            self._follow_up_until = 0.0     # what she said last is not replied to
        print("[listener] A page that is typed on is open: not listening until it is left" if on
              else "[listener] The page that was typed on is left: waiting for the wake phrase")

    def _on_setup_done(self, **_kw) -> None:
        self._in_setup = False
        print("[listener] The first setup is done: waiting for the wake phrase")

    # ----- Control -----

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="listener")
        self._thread.start()

    def stop(self):
        self._stop.set()

    # ----- The listener's thread -----

    def _run(self):
        memlog.delta("listener: before VAD load")
        vad = _get_vad()
        memlog.delta("listener: VAD loaded")
        whisper_engine.warmup()
        memlog.delta("listener: Whisper warmed up")

        # With the wake word on, nothing is recorded until it is heard, so
        # without its model the app cannot listen at all.
        wake_word = None
        if state.wake_word_enabled:
            try:
                wake_word = WakeWord()
            except Exception as e:
                print(f"[listener] The wake word model did not load — cannot listen: {e}")
                return
        self._wake_word = wake_word

        self._stream = self._open_microphone()
        if self._stream is None:
            return
        print("[listener] Listening...")
        bus.emit("listener.state", state="waiting")
        try:
            self._listen(self._stream, vad, wake_word)
        finally:
            if self._stream is not None:
                self._stream.close()
            print("[listener] Stopped")

    def _open_microphone(self):
        """The microphone, opened. None only if she is stopped first.

        A microphone that is plugged in after the start used to be missed:
        ten looks, then she stayed up and deaf until somebody restarted her.
        The card is waited for, and an open that fails is tried again, so a
        card number that changed while it was unplugged is the one used.
        """
        from speech.alsa_mic import AlsaMic
        said = False
        failed = None
        while not self._stop.is_set():
            mic_dev = _alsa_card("Array")
            if mic_dev is None:
                if not said:
                    print("[listener] No reSpeaker mic yet — waiting for it")
                    said = True
                self._stop.wait(2.0)
                continue
            said = False
            try:
                stream = AlsaMic(device=mic_dev, rate=SAMPLE_RATE, period_size=FRAME_SIZE)
            except Exception as e:
                # The card is there and will not open (busy, or no permission).
                # Tried again until it does, and the reason is logged once.
                if str(e) != failed:
                    print(f"[listener] Cannot open mic stream ({mic_dev}): {e}")
                    failed = str(e)
                self._stop.wait(2.0)
                continue
            print(f"[listener] Found mic ALSA card: {mic_dev}")
            return stream
        return None

    def _listen(self, stream, vad, wake_word: Optional[WakeWord]):
        """Read the microphone frame by frame until stopped. `wake_word` is None with the wake word switched off."""
        wake_enabled = wake_word is not None
        listening = not wake_enabled       # False while waiting for the wake phrase
        window_ends = 0.0                  # the wake phrase was heard, and what is said until then is recorded
        report_window = False              # this listen was opened by the report page, not by the wake phrase
        lock_window = False                # this one by the lock, which listens for her owner's voice
        follow_up = False                  # this one by her having spoken (FOLLOW_UP_S), with no wake phrase either
        # The last frames heard; a recording starts with them. While the app
        # waits for the wake phrase it holds WAKE_LEAD_FRAMES at most, so a
        # recording reaches no further back than that before the phrase was
        # reported. Emptied while Aura speaks and on mute.
        recent = collections.deque(maxlen=PRE_ROLL_FRAMES)
        speech_frames = 0                  # frames in a row the speech detector called speech
        phrase_until = 0.0                 # the wake phrase was just heard: until then its own end is not taken for speech,
        phrase_floor = 0.0                 # which is anything fainter than this
        phrase_end_logged = 0.0            # the `phrase_until` of the phrase the log has that line for
        unreadable = 0.0                   # when reading the microphone began to fail
        heartbeat = time.monotonic()

        while not self._stop.is_set():
            if time.monotonic() - heartbeat >= 30.0:
                heartbeat = time.monotonic()
                print(f"[listener] heartbeat (playing={self._playing}, "
                      f"state.playing={state.playing}, muted={self._muted})")

            try:
                data, lost_audio = stream.read(FRAME_SIZE)
            except Exception as e:
                if not unreadable:
                    print(f"[listener] The microphone cannot be read: {e}")
                    unreadable = time.monotonic()
                elif time.monotonic() - unreadable >= REOPEN_AFTER_S:
                    print(f"[listener] The microphone has not been read for {REOPEN_AFTER_S:.0f} s: "
                          f"it is closed and opened again")
                    stream.close()
                    stream = self._stream = self._open_microphone()
                    if stream is None:
                        return
                    print("[listener] Listening again")
                    unreadable = 0.0
                    continue
                time.sleep(0.01)
                continue
            unreadable = 0.0
            if lost_audio:
                print(LOST_AUDIO)
            # Just after the wake phrase the wake word is given what follows
            # it, whatever else becomes of the frame (wake_word.WENT_ON_FRAMES).
            after_a_wake = self._the_wake_goes_on(data)

            if self._muted:
                # Muted: what the microphone hears is read and thrown away.
                recent.clear()
                self._lately.clear()
                if follow_up:
                    follow_up = listening = False
                    window_ends = 0.0
                    speech_frames = 0
                    bus.emit("listener.follow_up", open=False)
                    bus.emit("listener.state", state="waiting")
                continue

            if (self._in_setup or self._typing) and not self._for_the_lock:
                # The first setup is on the screen, or the Wi-Fi page: the names
                # are typed, and the room is not a question. The lock still is,
                # when it asks for a sentence (above: `_for_the_lock`).
                recent.clear()
                self._lately.clear()
                if follow_up or listening:
                    follow_up = listening = False
                    window_ends = 0.0
                    speech_frames = 0
                    bus.emit("listener.follow_up", open=False)
                    bus.emit("listener.state", state="waiting")
                continue

            if self._aura_is_heard():
                self._lately.clear()
                if self._playing or state.playing:
                    recent.clear()
                else:
                    # The wait after her last sound. Nothing begins a
                    # recording in it, and what is heard is kept, so a reply
                    # begun in it has its beginning when the wait is over.
                    recent.append(data)
                if wake_enabled and listening and not report_window and not lock_window:
                    # She has begun to speak with a listen open and nothing
                    # recorded in it: the wake phrase woke her and she greets,
                    # or the screen was tapped. What the phrase opened is over.
                    listening = False
                    window_ends = 0.0
                    speech_frames = 0
                    if follow_up:
                        follow_up = False
                        bus.emit("listener.follow_up", open=False)
                    bus.emit("listener.state", state="waiting")
                self._while_aura_speaks(data, vad)
                continue

            self._lately.append(data)
            mono = _voice(data)

            # A report needs no wake phrase. The window is the one set when
            # the page opened; it is not pushed on every frame. Closing the
            # page drops it at once: the time it had left is not kept.
            if self._report and time.monotonic() < self._report_until:
                report_window = True
                if follow_up:
                    follow_up = False       # what is said now is the report
                    bus.emit("listener.follow_up", open=False)
                if not listening:
                    listening = True
                    vad.reset_states()
                    bus.emit("listener.state", state="listening")
                window_ends = max(window_ends, self._report_until)
            elif report_window and not self._report:
                report_window = False
                listening = False
                window_ends = 0.0
                speech_frames = 0
                recent.clear()
                vad.reset_states()
                bus.emit("listener.state", state="waiting")
                print("[listener] The report page was closed — waiting for the wake phrase")
                continue

            # The lock needs no wake phrase either, for as long as it
            # listens: what is said is recorded and given to it.
            if self._for_the_lock:
                lock_window = True
                if follow_up:
                    follow_up = False
                    bus.emit("listener.follow_up", open=False)
                if not listening:
                    listening = True
                    vad.reset_states()
                    bus.emit("listener.state", state="listening")
                window_ends = float("inf")
            elif lock_window:
                lock_window = False
                if report_window:
                    window_ends = self._report_until
                else:
                    listening = not wake_enabled
                    window_ends = 0.0
                    speech_frames = 0
                    recent.clear()
                    vad.reset_states()
                    bus.emit("listener.state", state="waiting")
                    continue

            # Waiting for the wake phrase: only the wake word hears the frame.
            if wake_enabled and not listening:
                if time.monotonic() < state.conversation_mode_until:
                    # Aura asked something; the answer needs no wake phrase.
                    listening = True
                    vad.reset_states()
                    bus.emit("listener.state", state="listening")
                    print("[listener] Conversation mode — wake word bypassed")
                elif not after_a_wake and wake_word.heard(mono):
                    if not self._the_wake_is_his():
                        # Held to her owner's voice, and said in another:
                        # nothing comes of it, locked or open.
                        recent.clear()
                        vad.reset_states()
                        continue
                    if self._locked:
                        # Locked, the phrase is a sign of somebody and no
                        # more: the lock's page comes up and she asks for
                        # what opens her (boot/lock.py). Neither the phrase's
                        # end nor what is said in the same breath is recorded,
                        # so only what is said once she has asked is the
                        # lock's to compare.
                        self._follow_up_until = 0.0
                        recent.clear()
                        vad.reset_states()
                        bus.emit("listener.wake")
                        continue
                    listening = True
                    window_ends = time.monotonic() + WAKE_WINDOW_S
                    phrase_until, phrase_floor = self._the_phrase_dies_away([*recent, data])
                    self._follow_up_until = 0.0
                    vad.reset_states()
                    bus.emit("listener.state", state="listening")
                    # Asleep, this wakes her and she greets: she is speaking
                    # by the time the next frame is read.
                    bus.emit("listener.wake")
                elif time.monotonic() < self._follow_up_until:
                    # She has just answered, or greeted: what is said now is
                    # for her. The face is told so, and not that a question is
                    # being listened to ("listener.state"), which would take
                    # her answer off it before anything is said.
                    listening = follow_up = True
                    window_ends = self._follow_up_until
                    vad.reset_states()
                    bus.emit("listener.follow_up", open=True)
                    print(f"[listener] Listening for a follow-up, {window_ends - time.monotonic():.1f} s more, "
                          "with no wake phrase")
                else:
                    recent.append(data)
                    while len(recent) > WAKE_LEAD_FRAMES:
                        recent.popleft()
                    continue
            elif follow_up and not after_a_wake and wake_word.heard(mono) and self._the_wake_is_his():
                # The wake phrase, said where none was needed: from here on
                # it is as after the phrase anywhere. (In another voice, where
                # it is held to his, it is a sound like any other in that time.)
                follow_up = False
                self._follow_up_until = 0.0
                window_ends = time.monotonic() + WAKE_WINDOW_S
                speech_frames = 0
                while len(recent) > WAKE_LEAD_FRAMES - 1:
                    recent.popleft()
                phrase_until, phrase_floor = self._the_phrase_dies_away([*recent, data])
                vad.reset_states()
                bus.emit("listener.follow_up", open=False)
                bus.emit("listener.state", state="listening")
                bus.emit("listener.wake")

            # Nothing was said in the time allowed (after the wake phrase,
            # after she spoke, or after a question from Aura): back to the
            # wake phrase.
            if wake_enabled and time.monotonic() >= max(window_ends, state.conversation_mode_until):
                listening = False
                window_ends = 0.0
                speech_frames = 0
                recent.clear()
                vad.reset_states()
                if self._report:
                    self._report = 0
                    bus.emit("report.missed")
                if follow_up:
                    follow_up = False
                    self._follow_up_until = 0.0
                    bus.emit("listener.follow_up", open=False)
                bus.emit("listener.state", state="waiting")
                print("[listener] Nothing was said in the time allowed — waiting for the wake phrase")
                continue

            recent.append(data)
            level = _rms(mono)
            bus.emit("mic.level", rms=level)

            speech = float(vad(torch.from_numpy(mono), SAMPLE_RATE).detach())
            if speech < VAD_START_THRESH:
                speech_frames = 0
                continue
            if level < phrase_floor and time.monotonic() < phrase_until:
                # The wake phrase's own end, by the detector still speech.
                if phrase_end_logged != phrase_until:
                    phrase_end_logged = phrase_until
                    print(f"[listener] The wake phrase's own end is not taken for speech (vad={speech:.3f}, "
                          f"rms={level:.4f}, the phrase's loudest {phrase_floor / FAINTER_THAN_PHRASE:.4f})")
                speech_frames = 0
                continue
            speech_frames += 1
            if speech_frames < VAD_CONFIRM_FRAMES:
                continue
            speech_frames = 0

            # Someone is speaking. The recording starts with the frames just
            # heard (this one is the last of them).
            bus.emit("listener.state", state="listening")
            bus.emit("listener.vad", active=True)
            print(f"[listener] Recording started (vad={speech:.3f}, rms={level:.4f})"
                  + (f", {time.monotonic() - (window_ends - FOLLOW_UP_S):.1f} s after she stopped, with no wake phrase"
                     if follow_up else ""))
            report_token = self._report
            for_the_lock = self._locked or self._for_the_lock
            # What it is to the lock: a reply with no wake phrase, or what
            # follows the wake phrase (a listen that nothing else opened: not
            # the report's page, not a question of hers, not the wake word
            # switched off). On a device that knows its owner's voice and
            # holds that to it, Whisper is given it only when the lock has
            # said it is his.
            what = None if for_the_lock else "reply" if follow_up else "question" if (
                wake_enabled and not report_window and time.monotonic() >= state.conversation_mode_until) else None
            held = what if what and self._held(what) else None
            lead = list(self._phrase) if what == "question" else []
            frames, spoke_s, begun, woken = self._record(stream, vad, list(recent), wake_word if follow_up else None,
                                                         for_whisper=not for_the_lock, held=held, lead=lead,
                                                         for_the_lock=for_the_lock)
            recent.clear()
            bus.emit("listener.vad", active=False)
            if woken and not self._the_wake_is_his():
                # The wake phrase in another voice, where it is held to his:
                # what was being recorded is dropped with it, and the time in
                # which no phrase is needed runs on.
                vad.reset_states()
                continue
            if woken:
                # What was being recorded was the wake phrase, said where none
                # was needed. It is dropped, and from here on it is as after
                # the phrase anywhere: what follows it is recorded, with the
                # frames just heard to begin it.
                follow_up = False
                self._follow_up_until = 0.0
                window_ends = time.monotonic() + WAKE_WINDOW_S
                recent.extend(frames)
                phrase_until, phrase_floor = self._the_phrase_dies_away(frames)
                vad.reset_states()
                bus.emit("listener.follow_up", open=False)
                bus.emit("listener.state", state="listening")
                bus.emit("listener.wake")
                continue

            if for_the_lock:
                # Not transcribed, and not answered: whose voice it is, is all that is asked of it.
                self._to_the_lock(frames, spoke_s)
                text = None
            elif held:
                # In another voice it is not transcribed and not answered, and
                # the room is not listened to on: what is said next takes the
                # wake phrase. After too little to tell, the time runs on.
                text, whose = self._if_his(held, frames, spoke_s, begun, lead)
                if whose == ANOTHERS:
                    window_ends = 0.0
                    bus.emit("listener.not_his", what=held)
            else:
                if what:
                    self._noted(what, frames, spoke_s, lead)
                text = self._transcript(frames, spoke_s, begun, a_reply=follow_up)
            vad.reset_states()
            if text and self._muted:
                # Muted while Whisper ran
                print(f"[listener] Discarding post-transcribe text — muted: '{text[:60]}'")
            else:
                outcome = _what_a_recording_does(report_token, self._report, text)
                if outcome == "report":
                    window_ends = 0.0
                    self._report = 0
                    bus.emit("report.heard", text=text)
                elif outcome == "answer":
                    window_ends = 0.0
                    if follow_up:
                        follow_up = False
                        self._follow_up_until = 0.0
                        bus.emit("listener.follow_up", open=False)
                    bus.emit("transcript.ready", text=text)
            # A recording that was not answered (a noise, a word cut short)
            # leaves the window running, the wake phrase's or the one after
            # she spoke: the question may still come. A report the page was
            # closed on does not.
            if report_window and not self._report:
                report_window = False
                window_ends = 0.0
            still_asked = wake_enabled and time.monotonic() < window_ends
            if follow_up and not still_asked:
                follow_up = False
                self._follow_up_until = 0.0
                bus.emit("listener.follow_up", open=False)
            bus.emit("listener.state", state="listening" if still_asked else "waiting")
            listening = still_asked or not wake_enabled

    def _held(self, what: str) -> bool:
        """She has learned her owner's voice, and a thing said ("wake",
        "question", "reply") comes to nothing unless it is said in it."""
        owner = self._her_owner
        return owner is not None and bool(owner.holds(what))

    def _is_his(self, what: str, voice: np.ndarray) -> Optional[bool]:
        """What the lock says of a thing said, which it writes in the log:
        True, False, or None for too little speech to tell. If the lock
        cannot be asked, a reply is not his (he can say it again after the
        wake phrase) and the phrase and what follows it are not told."""
        try:
            return self._her_owner.is_hers(what, voice, SAMPLE_RATE)
        except Exception as error:
            print(f"[listener] Whose voice {A_THING_SAID[what]} was could not be asked: {type(error).__name__}: {error}")
            return False if what == "reply" else None

    @staticmethod
    def _for_the_lock_to_hear(frames: list, lead: list = ()) -> np.ndarray:
        """A recording as the lock is given it: the speech channel, with the
        frames of the wake phrase before it (`lead`) that are not its own."""
        own = {id(frame) for frame in frames}
        return _voice(np.concatenate([frame for frame in lead if id(frame) not in own] + list(frames)))

    def _noted(self, what: str, frames: list, spoke_s: float, lead: list = ()) -> None:
        """A recording that is held to nobody's voice, on a device that
        knows its owner's: the lock is asked whose it was all the same, on
        its own thread, and nothing waits for the answer. One that is not for
        Whisper (too short, too faint, her own voice in it) is not asked about."""
        owner = self._her_owner
        if owner is None or not frames or not owner.tells_voices_apart() or self._not_for_whisper(frames, spoke_s):
            return
        self._beside.submit(self._is_his, what, self._for_the_lock_to_hear(frames, lead))

    def _the_wake_is_his(self) -> bool:
        """The wake word has just reported the phrase: whether anything
        comes of it. On a device that knows its owner's voice the lock is
        asked whose the last PHRASE_FRAMES were. Held to his voice, it is
        asked here and now (a tenth of a second on a board, in which the card
        keeps what the microphone hears), and a phrase in another voice comes
        to nothing; too little speech to tell, or a lock that cannot say, and
        it goes on. Not held, the lock is asked beside, for the log."""
        self._phrase = list(self._lately)
        owner = self._her_owner
        if owner is None or not self._phrase or not owner.tells_voices_apart():
            return True
        voice = _voice(np.concatenate(self._phrase))
        if not self._held("wake"):
            self._beside.submit(self._is_his, "wake", voice)
            return True
        if self._is_his("wake", voice) is False:
            print("[listener] The wake phrase was not said in her owner's voice: nothing comes of it")
            self._phrase = []
            bus.emit("listener.not_his", what="wake")
            return False
        return True

    def _if_his(self, what: str, frames: list, spoke_s: float, begun: Optional[concurrent.futures.Future] = None,
                lead: list = ()) -> tuple[Optional[str], Optional[str]]:
        """What was said in a recording that is held to her owner's voice (a
        reply with no wake phrase after she spoke, or what followed the wake
        phrase), on a device that knows its owner's voice: the words, if they
        are to be answered, and why it was not given to Whisper (ANOTHERS,
        TOO_LITTLE), or None if it was. `begun` is the work on the recording
        that was begun before it was over (`_written_if_his`). A recording
        that is not for Whisper anyway (too short, too faint, her own voice
        in it) is not asked about: `_transcript` says why it is not answered."""
        if not frames or self._not_for_whisper(frames, spoke_s):
            return self._transcript(frames, spoke_s, begun, a_reply=what == "reply"), None
        bus.emit("listener.state", state="transcribing")
        recording = np.concatenate(frames)
        written = begun.result() if begun else self._written_if_his(
            _loud(recording), self._for_the_lock_to_hear(frames, lead), what)
        if isinstance(written, str):
            return None, written
        return self._transcript(frames, spoke_s, written=written, a_reply=what == "reply"), None

    def _written_if_his(self, loud: np.ndarray, voice: np.ndarray, what: str = "reply"):
        """Whisper's transcript of a recording (`loud`, as Whisper is given
        it), if the lock says it is in her owner's voice (`voice`, as the lock
        is given it); if not, why Whisper was not given it: ANOTHERS (or, of a
        reply, it could not be compared), or TOO_LITTLE speech to tell whose
        a reply was. What followed the wake phrase is written down when there
        is too little to tell by, or the lock cannot say: the phrase was
        heard. The lock says in the log what it found. This is run on
        Whisper's thread."""
        hers = self._is_his(what, voice)
        if hers or (hers is None and what != "reply"):
            return transcribe(loud)
        if hers is None:
            print("[listener] The reply is not transcribed and not answered; one that holds more speech still may be")
            return TOO_LITTLE
        if what == "reply":
            print("[listener] The reply is not transcribed and not answered, and from here the wake phrase is needed")
        else:
            print("[listener] What followed the wake phrase was not said in her owner's voice: "
                  "it is not transcribed and not answered")
        return ANOTHERS

    def _the_wake_goes_on(self, data: np.ndarray) -> bool:
        """For a moment after the wake phrase the wake word is given every
        frame, so the log can say what the phrase's score went on to: it is
        given `data` here, and True says so. Nothing is heard by it then, and
        it is not to be asked about the same frame."""
        wake_word = self._wake_word
        if wake_word is None or not getattr(wake_word, "follows_a_wake", False):
            return False
        wake_word.goes_on(_voice(data))
        return True

    @staticmethod
    def _the_phrase_dies_away(frames: list) -> tuple[float, float]:
        """The wake phrase was reported with `frames` the last heard, its own
        end among them: until when, and under which level, what follows is
        the phrase dying away and not somebody speaking (PHRASE_DIES_AWAY_S)."""
        loudest = max((_rms(_voice(frame)) for frame in frames), default=0.0)
        return time.monotonic() + PHRASE_DIES_AWAY_S, loudest * FAINTER_THAN_PHRASE

    def _while_aura_speaks(self, data: np.ndarray, vad) -> None:
        """One frame heard while Aura speaks: nothing is recorded, and the
        user speaking over her stops her (the "bargein" event). The
        microphone cancels her voice on the speech channel and not on the
        other, so a voice that is louder on the speech channel is the user's."""
        if not BARGEIN_ENABLED:
            return
        # The microphone needs a moment to start cancelling
        if time.monotonic() - self._tts_started < BARGEIN_AEC_WARMUP:
            self._bargein_frames = 0
            return

        cancelled = _channel(data)
        level = _rms(cancelled)
        ratio = level / max(_rms(data[:, 1 - MIC_CHANNEL].astype(np.float32) / 32768.0), 0.0001)
        speech = float(vad(torch.from_numpy(cancelled), SAMPLE_RATE).detach())
        if speech >= BARGEIN_VAD_THRESH and level >= BARGEIN_RMS_MIN and ratio >= BARGEIN_RATIO_MIN:
            self._bargein_frames += 1
        else:
            self._bargein_frames = max(0, self._bargein_frames - 1)

        if self._bargein_frames >= BARGEIN_FRAMES:
            print(f"[listener] BARGE-IN detected (vad={speech:.2f}, "
                  f"ch0={level:.4f}, ratio={ratio:.2f}, frames={self._bargein_frames})")
            bus.emit("bargein")
            self._bargein_frames = 0
            time.sleep(0.15)                # for the speaker to stop
            vad.reset_states()
        elif time.monotonic() - self._echo_gate_logged > 2.0:
            self._echo_gate_logged = time.monotonic()
            print(f"[listener] Echo gate (vad={speech:.2f}, rms0={level:.4f}, "
                  f"ratio={ratio:.2f}, cnt={self._bargein_frames})")

    def _record(self, stream, vad, frames: list, wake_word: Optional[WakeWord] = None, for_whisper: bool = True,
                held: Optional[str] = None, lead: list = (),
                for_the_lock: bool = False) -> tuple[list, float, Optional[concurrent.futures.Future], bool]:
        """Add what the microphone hears to `frames` until the speaker has
        been silent for SILENCE_TIMEOUT. Returns the frames (none if the
        microphone was muted meanwhile), how long the sound lasted, in
        seconds (from now to the start of the silence that ended it),
        Whisper's work on the recording, if it was begun in that silence, and
        False. A recording that is not `for_whisper` (it is the lock's) is
        not begun on by Whisper, and one that is `held` to her owner's voice
        (as a "reply" or a "question", where she knows it) only once the
        lock has said it is his, of the recording with `lead` before it (the
        wake phrase's frames).

        With a `wake_word` (a recording begun with no wake phrase, after she
        spoke) the recording ends when the wake phrase is heard in it: people
        say it from habit, and what follows it is the question. Then it
        returns the last WAKE_LEAD_FRAMES frames, nothing of Whisper's, and
        True."""
        started = time.monotonic()
        silent_since: Optional[float] = None
        # Whisper's work on the frames so far, begun in the silence there is
        # now. False: there is nothing in them to give it. None: not looked at.
        begun = None
        aura_stopped = False
        heard: list = []            # of each frame read here: what the speech detector said of it, and its level
        while not self._stop.is_set():
            if self._muted:
                print("[listener] Mute during recording — discarding buffer")
                frames = []
                break

            # A recording for the lock, and the lock has let go of her: she was
            # opened meanwhile, by the passcode typed while the room was
            # recorded. It is nobody's now, and what she begins to say is her
            # greeting, which it is not to stop (the Orin NX, 26 December,
            # 15:18: opened, and nothing said).
            if for_the_lock and not (self._locked or self._for_the_lock):
                print("[listener] She was opened while a recording for the lock was made: "
                      "it is dropped, and what she says is not stopped")
                frames = []
                break

            # Aura began to speak while the user is speaking: she stops, and
            # the recording goes on (the microphone cancels her voice).
            if (self._playing or state.playing) and not aura_stopped:
                print("[listener] TTS playing mid-recording — barge-in, stopping TTS")
                bus.emit("bargein")
                aura_stopped = True

            try:
                data, lost_audio = stream.read(FRAME_SIZE)
            except Exception as e:
                print(f"[listener] The microphone cannot be read: {e}")
                break
            if lost_audio:
                print(LOST_AUDIO)
            frames.append(data)
            self._lately.append(data)

            if self._the_wake_goes_on(data):
                pass                    # the phrase was just heard: this is what follows it
            elif wake_word is not None and wake_word.heard(_voice(data)):
                print("[listener] The wake phrase, in a recording that needed none: the recording is dropped, "
                      "and what follows the phrase is recorded")
                if begun:
                    begun.cancel()
                return frames[-WAKE_LEAD_FRAMES:], 0.0, None, True

            mono = _voice(data)
            speech = float(vad(torch.from_numpy(mono), SAMPLE_RATE).detach())
            heard.append((speech, _rms(mono)))
            if time.monotonic() - started >= MAX_RECORD_S:
                print(f"[listener] Recording hit {MAX_RECORD_S}s cap — stopping")
                break
            if speech >= VAD_SILENCE_THRESH:
                if begun:
                    # Not the end after all. Whisper cannot be stopped at its
                    # work; what it makes of the first part is not used.
                    print(f"[listener] The speaker went on after {time.monotonic() - silent_since:.1f} s of silence; "
                          "what Whisper was begun on is dropped")
                    begun.cancel()
                begun = None
                silent_since = None
            elif silent_since is None:
                silent_since = time.monotonic()
            elif time.monotonic() - silent_since >= SILENCE_TIMEOUT:
                break
            elif for_whisper and begun is None and time.monotonic() - silent_since >= WHISPER_BEGINS_AFTER_S:
                begun = self._begin_whisper(frames, silent_since - started, held, lead)

        ended = time.monotonic()
        spoke_s = (silent_since or ended) - started
        self._voiced_s, self._loudest = _voiced_s(heard), _loudest(heard)
        print(f"[listener] Recording ended: {ended - started:.1f}s, {len(frames)} frames")
        if heard and frames:
            print(f"[listener] {_what_it_held(heard)}")
        if begun and not frames:
            begun.cancel()
        return frames, spoke_s, (begun if begun and frames else None), False

    def _not_for_whisper(self, frames: list, spoke_s: float) -> Optional[str]:
        """Why a recording is not given to Whisper, as the log says it; None if it is."""
        if spoke_s < MIN_SPEECH_S:
            return f"Rejected (too short): {spoke_s:.2f}s of sound < {MIN_SPEECH_S}s"
        level = _rms(_channel(np.concatenate(frames)))
        if level < MIN_RMS_TO_RECORD:
            return f"Rejected (too quiet): rms={level:.4f} < {MIN_RMS_TO_RECORD}"
        if self._aura_is_heard():
            return "TTS active after recording — discarding"
        return None

    def _to_the_lock(self, frames: list, spoke_s: float) -> None:
        """Give a recording to the lock, as sound: the speech channel as the
        wake word and the speech detector hear it. Whisper is not given it."""
        if not frames:
            return
        why_not = self._not_for_whisper(frames, spoke_s)
        if why_not:
            print(f"[listener] {why_not}")
            return
        recording = np.concatenate(frames)
        text = ""
        if self._lock_wants_words and not self._locked and spoke_s <= LOCK_WORDS_UP_TO_S:
            # She is learning a voice, and this was short enough to be "say
            # that again". The lock is told the words; nobody else is, and
            # they are not printed.
            bus.emit("listener.state", state="transcribing")
            text = transcribe(_loud(recording))[0] or ""
            print(f"[listener] The recording goes to the lock, with its words ({spoke_s:.1f} s of sound)")
        else:
            print("[listener] The recording goes to the lock, and is not transcribed")
        bus.emit("lock.heard", audio=_voice(recording), sr=SAMPLE_RATE, text=text, voiced_s=self._voiced_s,
                 loudest=self._loudest)

    def _begin_whisper(self, frames: list, spoke_s: float, held: Optional[str] = None, lead: list = ()):
        """Have Whisper begin on the frames recorded so far, on its own
        thread, while this one goes on reading the microphone. False if they
        are not for Whisper (`_transcript` says why when the recording is
        over). `held` (as a "reply" or a "question"): the lock is asked first
        whose voice it is, on that thread, with `lead` before the recording,
        and Whisper is given it only if it is his."""
        if self._not_for_whisper(frames, spoke_s):
            return False
        recording = np.concatenate(frames)
        if held:
            return self._whisper.submit(functools.partial(
                self._written_if_his, voice=self._for_the_lock_to_hear(frames, lead), what=held), _loud(recording))
        return self._whisper.submit(transcribe, _loud(recording))

    def _transcript(self, frames: list, spoke_s: float, begun: Optional[concurrent.futures.Future] = None,
                    written: Optional[tuple] = None, a_reply: bool = False) -> Optional[str]:
        """What was said in a recording, if it is to be answered. If not, the
        log says why. `begun` is Whisper's work on the recording, where it was
        begun before the recording was over; `written` is its transcript,
        where that has been waited for already (`_a_reply`). `a_reply`: it
        was said with no wake phrase, and more is asked of its transcript
        (REPLY_MIN_LOG_PROB)."""
        if not frames:
            return None
        why_not = self._not_for_whisper(frames, spoke_s)
        if why_not:
            print(f"[listener] {why_not}")
            if begun:
                begun.cancel()
            return None

        recording = np.concatenate(frames)
        if written is None:
            bus.emit("listener.state", state="transcribing")
            # Whisper has the recording already, as far as the silence that ended
            # it, or is given it now; this thread waits for the transcript.
            written = begun.result() if begun else transcribe(_loud(recording))
        text, avg_log_prob, no_speech_prob = written
        audio = _voice(recording)
        if not text:
            return None
        why_not = why_not_answered(text, avg_log_prob, no_speech_prob, a_reply)
        if why_not:
            print(f"[listener] Rejected ({why_not}): '{text}'")
            _diag_rejected(text, why_not)
            return None

        # The words on the screen
        bus.emit("transcript.heard", text=text,
                 avg_log_prob=float(avg_log_prob),
                 no_speech_prob=float(no_speech_prob))
        print(f"[mic] \"{text}\" (conf={avg_log_prob:.2f}, nsp={no_speech_prob:.2f})")
        _diag_heard(text)
        # The recording itself, for telling who spoke (household)
        bus.emit("audio.captured", audio=audio.copy(), sr=SAMPLE_RATE)
        return text
