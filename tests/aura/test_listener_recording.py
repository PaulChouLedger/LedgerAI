"""What goes into a recording: the whole command, and next to nothing from before the wake phrase.
And what becomes of it: which transcripts are passed on to be answered.

These tests run the listener's real loop (aura/speech/listener.py) on scripted
microphone frames. The stand-ins are the microphone, the speech detector
(loud frame = speech), the wake word (it is told at which frame to wake),
Whisper (it keeps what it is handed and answers what the test says) and the clock (it advances with the
audio, so 20 seconds of audio take no time). Each frame carries its number
in its first sample, so a test can say exactly which frames were recorded.
"""

import importlib
import sys
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
FRAME = 512                 # samples in one microphone frame (32 ms)
FRAMES_TO_BE_SURE = 3       # speech frames in a row before the listener starts a recording
LOUD = 6000                 # of 32767; the stand-in speech detector calls a frame this loud speech
STAND_INS = ("torch", "soundfile", "scipy", "scipy.fft", "scipy.signal", "onnxruntime")


@pytest.fixture
def listener_module(monkeypatch):
    """The app's listener module, imported with stand-ins for the libraries this machine lacks."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in STAND_INS:
        monkeypatch.setitem(sys.modules, name, types.ModuleType(name))
    sys.modules["torch"].from_numpy = lambda array: array
    sys.modules["scipy.fft"].rfft = np.fft.rfft
    sys.modules["scipy.fft"].rfftfreq = np.fft.rfftfreq
    sys.modules["scipy.signal"].butter = lambda *args, **kwargs: None
    sys.modules["scipy.signal"].sosfilt = lambda sos, audio: audio
    for name in ("speech.listener", "speech.wake_word"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("speech.listener")
    yield module
    for name in ("speech.listener", "speech.wake_word"):
        sys.modules.pop(name, None)


class Probability(float):
    def detach(self):
        return self


class SpeechDetector:
    """Loud frames are speech."""

    def __call__(self, frame, rate):
        return Probability(0.9 if np.sqrt(np.mean(frame ** 2)) > 0.05 else 0.0)

    def reset_states(self):
        pass


def frame_number(samples, gain):
    return int(round(float(samples[0]) * 32768 / gain))


def run(module, monkeypatch, *, frames, speech, wake_at=(), wake_word_on=True, aura_speaks=(), muted=(), lost_before=(),
        whisper_says=(), muted_while_whisper_runs=False, emitted=None):
    """Feed `frames` microphone frames to the listener's loop.

    speech       frame numbers that are loud
    wake_at      the frames at which the wake word reports the phrase
    aura_speaks  frame numbers during which Aura is talking
    muted        frame numbers read while the microphone is muted
    lost_before  frame numbers the card reports lost audio with
    whisper_says what Whisper makes of each recording in turn: (text, log probability, no-speech score)
    muted_while_whisper_runs  the microphone is muted between the end of a recording and its transcript
    emitted      a list that is given every transcript event the listener sends: (name, text)
    Returns the list of recordings handed to Whisper, each a list of frame numbers.
    """
    listener = module.Listener()
    position = [0]

    class Clock:
        now = 1_000_000.0
        time = staticmethod(lambda: Clock.now)

        @staticmethod
        def sleep(seconds):
            Clock.now += seconds

    class Microphone:
        def __init__(self, device, rate, period_size):
            assert period_size == FRAME

        def read(self, count):
            number = position[0]
            position[0] += 1
            Clock.now += count / 16000
            if number >= frames:
                listener._stop.set()
            samples = np.zeros(count, np.int16)
            if number in speech:
                samples[1::2], samples[2::2] = LOUD, -LOUD
            samples[0] = number
            app_state.playing = number in aura_speaks
            listener._muted = number in muted
            return np.stack([samples, samples], axis=1), number in lost_before

        def close(self): pass

    class WakeWord:
        def heard(self, mono):
            return frame_number(mono, module.MIC_GAIN) in wake_at

    recordings = []
    answers = list(whisper_says)

    def transcribe(audio, sr=16000):
        assert len(audio) % FRAME == 0
        recordings.append([frame_number(audio[start:], module.MIC_GAIN) for start in range(0, len(audio), FRAME)])
        listener._muted = muted_while_whisper_runs
        return answers.pop(0) if answers else ("", 0.0, 0.0)

    handlers = {name: (lambda text, name=name, **_: emitted.append((name, text)))
                for name in ("transcript.heard", "transcript.ready") if emitted is not None}
    for name, handler in handlers.items():
        module.bus.on(name, handler)

    app_state = types.SimpleNamespace(wake_word_enabled=wake_word_on, playing=False, conversation_mode_until=0.0)
    monkeypatch.setitem(sys.modules, "speech.alsa_mic", types.SimpleNamespace(AlsaMic=Microphone))
    monkeypatch.setattr(module, "state", app_state)
    monkeypatch.setattr(module, "time", Clock)
    monkeypatch.setattr(module, "WakeWord", WakeWord)
    monkeypatch.setattr(module, "_get_vad", SpeechDetector)
    monkeypatch.setattr(module, "warmup_whisper", lambda: None)
    monkeypatch.setattr(module, "_find_alsa_card", lambda *args, **kwargs: "stand-in")
    monkeypatch.setattr(module, "is_likely_speech", lambda features, duration=None: (True, ""))
    monkeypatch.setattr(module, "transcribe", transcribe)
    try:
        listener._run()
    finally:
        for name, handler in handlers.items():
            module.bus.off(name, handler)
    return recordings


def frames_between(first, last):
    return set(range(first, last + 1))


def test_a_command_after_a_pause_is_recorded_from_before_its_first_sound(listener_module, monkeypatch):
    command = frames_between(100, 160)                      # about 2 s of speech, 2.5 s after the wake phrase
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=command)
    sure_at = 100 + FRAMES_TO_BE_SURE - 1
    assert recording[0] == sure_at - (listener_module.PRE_ROLL_FRAMES - 1)
    assert recording[0] < 100 - 5, "at least 5 frames (160 ms) of lead before the first sound"
    assert recording == list(range(recording[0], recording[-1] + 1)), "no frame missing or repeated"
    assert command <= set(recording)


def test_a_command_in_one_breath_with_the_wake_phrase_is_recorded_whole(listener_module, monkeypatch):
    """The wake word reports the phrase a moment after it ends; the command has begun by then."""
    lead = listener_module.WAKE_LEAD_FRAMES
    command = frames_between(40 - lead, 100)                # begins before the wake word reports at 40
    [recording] = run(listener_module, monkeypatch, frames=200, wake_at={40}, speech=command)
    assert recording[0] == 40 - lead
    assert recording == list(range(recording[0], recording[-1] + 1)), "no frame missing or repeated"
    assert command <= set(recording)


def test_a_recording_reaches_a_quarter_second_back_before_the_wake_and_no_further(listener_module, monkeypatch):
    lead = listener_module.WAKE_LEAD_FRAMES
    assert 0.2 <= lead * FRAME / 16000 <= 0.3
    talk_before = frames_between(2, 38)                     # the wake phrase itself, and talk before it
    command = frames_between(41, 100)
    [recording] = run(listener_module, monkeypatch, frames=200, wake_at={40}, speech=talk_before | command)
    assert min(recording) == 40 - lead
    assert command <= set(recording)


def test_a_command_after_a_pause_holds_nothing_from_before_the_wake_phrase(listener_module, monkeypatch):
    talk_before = frames_between(2, 38)
    command = frames_between(100, 160)
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={40}, speech=talk_before | command)
    assert min(recording) > 40
    assert command <= set(recording)


def test_without_the_wake_phrase_nothing_is_recorded(listener_module, monkeypatch):
    assert run(listener_module, monkeypatch, frames=200, speech=frames_between(20, 80)) == []


def test_a_wake_phrase_followed_by_silence_does_not_leave_the_recorder_open(listener_module, monkeypatch):
    nine_seconds = 9 * 16000 // FRAME
    late = frames_between(20 + nine_seconds, 20 + nine_seconds + 60)
    assert run(listener_module, monkeypatch, frames=20 + nine_seconds + 150, wake_at={20}, speech=late) == []


def test_a_second_wake_does_not_bring_back_what_was_heard_after_the_first(listener_module, monkeypatch):
    nine_seconds = 9 * 16000 // FRAME
    second_wake = 20 + nine_seconds + 40
    command = frames_between(second_wake + 1, second_wake + 60)
    [recording] = run(listener_module, monkeypatch, frames=second_wake + 150, wake_at={20, second_wake}, speech=command)
    assert recording[0] == second_wake - listener_module.WAKE_LEAD_FRAMES
    assert recording == list(range(recording[0], recording[-1] + 1))


def test_a_wake_just_as_the_first_one_runs_out_reaches_no_further_back_either(listener_module, monkeypatch):
    eight_seconds = 8 * 16000 // FRAME
    recorded = 0
    for second_wake in range(20 + eight_seconds - 2, 20 + eight_seconds + 5):
        command = frames_between(second_wake + 1, second_wake + 60)
        for recording in run(listener_module, monkeypatch, frames=second_wake + 150, wake_at={20, second_wake},
                             speech=command):
            recorded += 1
            assert recording[0] >= second_wake - listener_module.WAKE_LEAD_FRAMES
    assert recorded >= 4


def test_with_the_wake_word_off_one_recording_does_not_reach_back_into_the_last(listener_module, monkeypatch):
    first, second = frames_between(20, 80), frames_between(100, 160)
    one, two = run(listener_module, monkeypatch, frames=300, wake_word_on=False, speech=first | second)
    assert first <= set(one) and second <= set(two)
    assert two[0] == one[-1] + 1, "the second starts with the first frame after the first"
    assert two == list(range(two[0], two[-1] + 1))


def test_what_was_heard_while_aura_spoke_is_not_in_the_next_recording(listener_module, monkeypatch):
    command = frames_between(53, 110)
    [recording] = run(listener_module, monkeypatch, frames=250, wake_word_on=False, speech=command,
                      aura_speaks=frames_between(30, 50))
    assert min(recording) == 51
    assert command <= set(recording)


def test_what_was_heard_while_aura_spoke_is_not_kept_for_the_next_wake(listener_module, monkeypatch):
    command = frames_between(54, 110)
    [recording] = run(listener_module, monkeypatch, frames=250, wake_at={53}, speech=command,
                      aura_speaks=frames_between(30, 50))
    assert min(recording) == 51
    assert command <= set(recording)


def test_what_was_heard_before_the_microphone_was_muted_is_not_kept_for_the_next_wake(listener_module, monkeypatch):
    command = frames_between(54, 110)
    [recording] = run(listener_module, monkeypatch, frames=250, wake_at={53}, speech=command,
                      muted=frames_between(45, 50))
    assert min(recording) == 51, "the first frame read after the mute ended"
    assert command <= set(recording)


def test_what_was_heard_before_the_microphone_was_muted_is_not_in_the_next_recording(listener_module, monkeypatch):
    command = frames_between(53, 110)
    [recording] = run(listener_module, monkeypatch, frames=250, wake_word_on=False, speech=command,
                      muted=frames_between(45, 50))
    assert min(recording) == 51, "the first frame read after the mute ended"
    assert command <= set(recording)


def test_while_muted_nothing_is_heard_or_recorded(listener_module, monkeypatch):
    """Muted audio is read from the card and thrown away: not the wake phrase, not what follows it."""
    muted = frames_between(30, 150)
    assert run(listener_module, monkeypatch, frames=300, wake_at={40}, speech=frames_between(41, 100), muted=muted) == []
    recordings = run(listener_module, monkeypatch, frames=300, wake_word_on=False, speech=frames_between(41, 200),
                     muted=muted)
    assert recordings and min(min(recording) for recording in recordings) == 151


def test_muting_in_the_middle_of_a_recording_throws_it_away(listener_module, monkeypatch):
    assert run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(21, 100),
               muted=frames_between(60, 120)) == []


def test_audio_the_card_lost_is_reported_in_the_log(listener_module, monkeypatch, capsys):
    """Waiting for the wake phrase or in the middle of a recording: a gap in the audio is never silent."""
    command = frames_between(41, 100)
    [recording] = run(listener_module, monkeypatch, frames=200, wake_at={40}, speech=command, lost_before={10, 70})
    assert command <= set(recording)
    assert capsys.readouterr().out.count("[listener] The microphone lost audio") == 2
    run(listener_module, monkeypatch, frames=200, wake_at={40}, speech=command)
    assert "lost audio" not in capsys.readouterr().out


def test_a_short_noise_is_still_rejected_however_much_lead_is_kept(listener_module, monkeypatch):
    """The minimum length counts from the moment speech is confirmed, not from the lead before it."""
    clink = frames_between(100, 103)                        # 0.13 s
    assert run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=clink) == []


def test_a_word_of_one_syllable_is_long_enough_to_be_recorded(listener_module, monkeypatch):
    """ "Stop." and "No." take a third of a second to say."""
    word = frames_between(100, 109)                         # 0.32 s
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=word)
    assert word <= set(recording)


# ── What becomes of a recording ───────────────────────────────────────────────

SAID_TO_AURA = ["Yes.", "No.", "Stop.", "Okay.", "Thank you.", "Hi.", "Hello.", "Thanks.", "Be quiet.", "Shut down.",
                "What time is it?", "You are late.", "Oh no.", "No, no.", "Thank you for watching the dog."]
NOT_SAID_TO_AURA = ["you", "You.", " you ", "Um.", "uh", "Hmm...", "...", "?", "Thanks for watching!",
                    "La la la la la", "Do, do, do, do, do, do.", "Ha ha ha"]


@pytest.mark.parametrize("text", SAID_TO_AURA)
def test_whatever_whisper_is_sure_was_said_is_passed_on(listener_module, text):
    assert listener_module.why_not_answered(text, -0.6, 0.02) is None


@pytest.mark.parametrize("text", NOT_SAID_TO_AURA)
def test_what_whisper_writes_for_noise_and_hesitation_is_not_passed_on(listener_module, text):
    assert listener_module.why_not_answered(text, -0.2, 0.02)


def test_a_transcript_whisper_is_unsure_of_is_not_passed_on(listener_module):
    module = listener_module
    assert module.why_not_answered("What time is it?", module.WHISPER_MIN_LOG_PROB - 0.01, 0.0)
    assert module.why_not_answered("What time is it?", -0.2, module.WHISPER_MAX_NO_SPEECH + 0.01)
    assert module.why_not_answered("What time is it?", module.WHISPER_MIN_LOG_PROB, module.WHISPER_MAX_NO_SPEECH) is None


def test_a_short_answer_goes_to_the_screen_and_on_to_be_answered(listener_module, monkeypatch):
    emitted = []
    run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 110),
        whisper_says=[("Yes.", -0.53, 0.03)], emitted=emitted)
    assert emitted == [("transcript.heard", "Yes."), ("transcript.ready", "Yes.")]


def test_a_noise_after_the_wake_phrase_is_not_answered_and_the_question_after_it_still_is(listener_module, monkeypatch):
    """A door closes between the phrase and the question: Whisper writes "you" for the door."""
    emitted = []
    door, question = frames_between(30, 45), frames_between(100, 160)
    recordings = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=door | question,
                     whisper_says=[("you", -0.3, 0.16), ("Who is the plumber?", -0.24, 0.0)], emitted=emitted)
    assert len(recordings) == 2 and question <= set(recordings[1])
    assert emitted == [("transcript.heard", "Who is the plumber?"), ("transcript.ready", "Who is the plumber?")]


def test_a_transcript_is_dropped_if_the_microphone_was_muted_while_whisper_ran(listener_module, monkeypatch):
    said = dict(frames=300, wake_at={20}, speech=frames_between(100, 160), whisper_says=[("Who is the plumber?", -0.24, 0.0)])
    emitted = []
    assert len(run(listener_module, monkeypatch, **said, muted_while_whisper_runs=True, emitted=emitted)) == 1
    assert ("transcript.ready", "Who is the plumber?") not in emitted
    run(listener_module, monkeypatch, **said, emitted=emitted)
    assert ("transcript.ready", "Who is the plumber?") in emitted
