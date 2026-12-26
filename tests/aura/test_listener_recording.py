"""What goes into a recording: the whole command, and next to nothing from before the wake phrase.
And what becomes of it: which transcripts are passed on to be answered.

These tests run the listener's real loop (aura/speech/listener.py) on scripted
microphone frames. The stand-ins are the microphone, the speech detector
(loud frame = speech), the wake word (it is told at which frame to wake),
Whisper (it keeps what it is handed and answers what the test says), the
thread Whisper works on (what it is given is transcribed when the listener
asks for the transcript, so a test reads the same every time; the tests of
that thread itself run it for real) and the clock (it advances with the
audio, so 20 seconds of audio take no time). Each frame carries its number
in the first sample of the microphone's speech channel and nowhere else, so
a test can say exactly which frames were recorded, and a listener that took
the other channel would record frame 0 over and over.
"""

import contextlib
import importlib
import re
import sys
import threading
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
FRAME = 512                 # samples in one microphone frame (32 ms)
FRAMES_TO_BE_SURE = 3       # speech frames in a row before the listener starts a recording
LOUD = 6000                 # of 32767; the stand-in speech detector calls a frame this loud speech
STAND_INS = ("torch", "scipy", "scipy.fft", "scipy.signal", "onnxruntime")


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
    """Loud frames are speech. With `lingers`, so are that many frames after a loud one, however faint
    they are: the real detector has a memory, and goes on saying "speech" after a voice has stopped."""
    lingers = 0

    def __init__(self):
        self._since_loud = None

    def __call__(self, frame, rate):
        if np.sqrt(np.mean(frame ** 2)) > 0.05:
            self._since_loud = 0
            return Probability(0.9)
        if self._since_loud is not None and self._since_loud < self.lingers:
            self._since_loud += 1
            return Probability(0.7)
        return Probability(0.0)

    def reset_states(self):
        self._since_loud = None


def frame_number(samples, gain):
    return int(round(float(samples[0]) * 32768 / gain))


def frame_numbers(audio, gain):
    assert len(audio) % FRAME == 0
    return [frame_number(audio[start:], gain) for start in range(0, len(audio), FRAME)]


EVENTS = ("transcript.heard", "transcript.ready", "bargein", "listener.state", "listener.vad")


def run(module, monkeypatch, *, frames, speech, wake_at=(), wake_word_on=True, aura_speaks=(), muted=(), lost_before=(),
        whisper_says=(), muted_while_whisper_runs=False, emitted=None, events=EVENTS[:2], user_over_aura=(),
        wake_word=None, conversation_until_frame=0, unreadable=(), whole=None, begun=None, whisper_thread=False,
        whisper_works_until_frame=0, report_at=None, cancel_at=None, she_says=(), said_on_the_bus=(),
        faint=(), detector_lingers=0, wake_goes_on=0, given_after_wakes=None, her_owner=None, beside_thread=False,
        in_setup=False, gone_at=None):
    """Feed `frames` microphone frames to the listener's loop.

    speech       frame numbers that are loud
    wake_at      the frames at which the wake word reports the phrase
    aura_speaks  frame numbers during which Aura is talking
    muted        frame numbers read while the microphone is muted
    lost_before  frame numbers the card reports lost audio with
    whisper_says what Whisper makes of each recording in turn: (text, log probability, no-speech score)
    muted_while_whisper_runs  the microphone is muted between the end of a recording and its transcript
    emitted      a list that is given the events the listener sends: (name, its text, state or active)
    events       which events those are; the two transcript events unless the test says otherwise
    user_over_aura  frame numbers in which the speech is the user's: louder on the speech channel than on
                 the other one. Any other loud frame is as loud on both, as Aura's own voice is.
    wake_word    a wake word to use in place of the stand-in
    unreadable   frame numbers at which reading the microphone fails
    conversation_until_frame  the app has asked a question and listens without the wake phrase until this frame
    whole        a list that is given every recording from its first frame to its last, as frame numbers
    begun        a list that is given what Whisper was begun on before a recording was over, the ones
                 the listener then dropped included
    whisper_thread  Whisper works on the listener's real thread for it, not on the stand-in
    whisper_works_until_frame  with that thread: Whisper is not done with a recording until the
                 microphone has been read as far as this frame
    report_at    the frame on which the report page starts listening, with no wake phrase
    cancel_at    the frame on which that page is closed
    she_says     what Aura says, as the speaker and the conversation tell it on the bus: (first, last,
                 replied_to) for each thing, frame numbers. "tts.started" with the first frame,
                 "tts.finished" with the one after the last, and with it, if `replied_to`, the
                 conversation's "follow_up.open" (an answer or her greeting, not a command's reply)
    said_on_the_bus  what another part of the app says while the microphone is read: (frame, event, values)
    faint        frame numbers with a sound a twentieth as loud as speech, which the detector does not call speech
    detector_lingers  frames after a loud one that the speech detector still calls speech, faint or silent
    wake_goes_on  the wake word wants this many frames after the phrase (to say what its score went on to);
                 `given_after_wakes` is given the frame numbers it got after each wake
    her_owner    what says whose voice the wake phrase, what follows it and a reply are, as the lock does (`Owner` below)
    beside_thread  what the lock is asked for the log alone is asked on the listener's real thread for it,
                 not at once where it is handed over
    in_setup     the first setup is on the screen: the room is not listened to, but the lock still is
    gone_at      the frame at which the microphone drops off USB and is back at once: every handle open
                 then fails at every read from then on, and one opened after it reads on
    Returns the list of recordings Whisper transcribed, each a list of frame numbers. A recording Whisper
    was begun on early is in it as far as Whisper was given it: up to WHISPER_BEGINS_AFTER_S into the
    silence that ended it. (With `whisper_thread`, what the listener dropped is in the list too.)
    """
    listener = module.Listener(her_owner=her_owner)
    listener._in_setup = in_setup
    position = [0]
    read_so_far = threading.Condition()

    class Clock:
        now = 1_000_000.0
        monotonic = staticmethod(lambda: Clock.now)

        @staticmethod
        def time():
            # The network sets that clock, by minutes after a power cut, at any moment.
            raise AssertionError("the listener measured a wait with the clock that can be set while it waits")

        @staticmethod
        def sleep(seconds):
            Clock.now += seconds

    handles, dead_reads = [], [0]

    class Microphone:
        def __init__(self, device, rate, period_size):
            assert period_size == FRAME
            self.dead = False
            handles.append(self)

        def read(self, count):
            if self.dead:
                dead_reads[0] += 1
                if dead_reads[0] > 5000:
                    listener._stop.set()        # a listener that never opens it again fails, and does not hang
                raise OSError("File descriptor in bad state [hw:1,0]")
            number = position[0]
            if number == gone_at and len(handles) == 1:
                for handle in handles:
                    handle.dead = True
                raise OSError("File descriptor in bad state [hw:1,0]")
            with read_so_far:
                position[0] += 1
                read_so_far.notify_all()
            Clock.now += count / 16000
            if number >= frames:
                listener._stop.set()
            if number == report_at:
                listener._arm_report()
            if number == cancel_at:
                listener._cancel_report()
            for at, event, values in said_on_the_bus:
                if number == at:
                    module.bus.emit(event, **values)
            for first, last, replied_to in she_says:
                if number == first:
                    module.bus.emit("tts.started")
                if number == last + 1:
                    module.bus.emit("tts.finished")
                    if replied_to:
                        module.bus.emit("follow_up.open", since=Clock.now)
            if number in unreadable:
                raise OSError("No such device")
            samples = np.zeros(count, np.int16)
            if number in speech:
                samples[1::2], samples[2::2] = LOUD, -LOUD
            elif number in faint:
                samples[1::2], samples[2::2] = LOUD // 20, -(LOUD // 20)
            other = samples // 2 if number in user_over_aura else samples.copy()
            samples[0] = number
            app_state.playing = number in aura_speaks or any(first <= number <= last for first, last, _ in she_says)
            if (number in muted) != listener._muted:
                listener._on_mute(muted=number in muted)
            channels = [other, other]
            channels[module.MIC_CHANNEL] = samples
            return np.stack(channels, axis=1), number in lost_before

        def close(self): pass

    asked_of_the_wake_word = []

    class WakeWord:
        """The model has a memory: when it has heard the phrase it starts again from silence, so the
        same frame given to it a second time is not the phrase (aura/speech/wake_word.py)."""

        follows_a_wake = False          # as the real one: for some steps after the phrase it is given what follows it
        given_after = []

        def heard(self, mono):
            assert not self.follows_a_wake, "asked for the phrase while it is given what follows a wake"
            number = frame_number(mono, module.MIC_GAIN)
            asked_of_the_wake_word.append(number)
            woke = number in wake_at and asked_of_the_wake_word.count(number) == 1
            if woke and wake_goes_on:
                self.follows_a_wake = True
                del self.given_after[:]
            return woke

        def goes_on(self, mono):
            self.given_after.append(frame_number(mono, module.MIC_GAIN))
            if len(self.given_after) >= wake_goes_on:
                given_after_wakes.append(list(self.given_after))
                self.follows_a_wake = False

    recordings = []
    answers = list(whisper_says)

    at_work = threading.Event()

    def transcribe(audio, sr=16000):
        recordings.append(frame_numbers(audio, module.MIC_GAIN))
        at_work.set()
        with read_so_far:
            assert read_so_far.wait_for(lambda: position[0] > whisper_works_until_frame, timeout=5), \
                "the microphone was not read while Whisper worked"
        listener._muted = muted_while_whisper_runs
        return answers.pop(0) if answers else ("", 0.0, 0.0)

    class WhenAskedFor:
        """Stands in for Whisper's thread."""

        def submit(self, function, audio):
            if begun is not None:
                begun.append(frame_numbers(audio, module.MIC_GAIN))
            return types.SimpleNamespace(result=lambda: function(audio), cancel=lambda: True)

    if not beside_thread:
        # What is asked beside is asked at once, so a test reads the same every time.
        listener._beside = types.SimpleNamespace(submit=lambda function, *given: function(*given))
    if not whisper_thread:
        listener._whisper = WhenAskedFor()
    else:
        # The real thread, and the microphone is not read on until it has taken up what it was given:
        # as on the board, where it does so within a frame, and so that a test reads the same every time.
        hand_over = listener._whisper.submit

        def submit(function, audio):
            at_work.clear()
            handed_over = hand_over(function, audio)
            assert at_work.wait(timeout=5), "Whisper's thread did not take up the recording"
            return handed_over

        listener._whisper.submit = submit
    if whole is not None:
        transcript = listener._transcript
        listener._transcript = lambda frames, *more, **how: (
            whole.append([int(frame[0, module.MIC_CHANNEL]) for frame in frames]), transcript(frames, *more, **how))[1]

    def note(name):
        return lambda **values: emitted.append((name, next((values[key] for key in ("text", "state", "active", "open")
                                                              if key in values), None)))

    handlers = {name: note(name) for name in events if emitted is not None}
    for name, handler in handlers.items():
        module.bus.on(name, handler)

    app_state = types.SimpleNamespace(wake_word_enabled=wake_word_on, playing=False,
                                      conversation_mode_until=Clock.now + conversation_until_frame * FRAME / 16000)
    monkeypatch.setitem(sys.modules, "speech.alsa_mic", types.SimpleNamespace(AlsaMic=Microphone))
    monkeypatch.setattr(module, "state", app_state)
    monkeypatch.setattr(module, "time", Clock)
    monkeypatch.setattr(module, "WakeWord", wake_word or WakeWord)
    monkeypatch.setattr(module, "_get_vad", type("Detector", (SpeechDetector,), {"lingers": detector_lingers}))
    monkeypatch.setattr(module, "_alsa_card", lambda *args, **kwargs: "stand-in")
    monkeypatch.setattr(module, "transcribe", transcribe)
    try:
        listener._run()
    finally:
        for name, handler in handlers.items():
            module.bus.off(name, handler)
        if whisper_thread:
            listener._whisper.shutdown(wait=True)
        if beside_thread:
            listener._beside.shutdown(wait=True)
    assert len(asked_of_the_wake_word) == len(set(asked_of_the_wake_word)), \
        "a frame was given to the wake word's model twice: it has a memory, and does not hear the phrase the second time"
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


# --- What follows the wake phrase goes to the wake word too ----------------------
#
# The log's score of a wake is the first at or over the threshold. So that it can say what the score
# went on to, the wake word is given the microphone's frames for a moment after the phrase, whatever the
# listener does with them meanwhile: waits, records, or hears her greet.

@pytest.mark.parametrize("question_at", [41, 44, 120])
def test_after_the_phrase_the_wake_word_is_given_every_frame_once_whatever_is_recorded(listener_module, monkeypatch, question_at):
    """In one breath (the recording begins inside those frames), a moment later, and after a pause."""
    after, with_it, without = [], [], []
    question = frames_between(question_at, question_at + 60)
    for wake_goes_on, whole in ((20, with_it), (0, without)):
        run(listener_module, monkeypatch, frames=300, wake_at={40}, speech=frames_between(28, 40) | question,
            wake_goes_on=wake_goes_on, given_after_wakes=after, whole=whole)
    assert after == [list(range(41, 61))], "the twenty frames after the phrase, each once, none missing"
    assert with_it == without and len(with_it) == 1, "and what is recorded is what it was"


def test_locked_the_wake_word_is_given_what_follows_the_phrase_and_not_asked(listener_module, monkeypatch):
    """Locked, the listener goes on waiting for the phrase after it has heard it: it does not ask for
    it again in the frames that follow the wake (the stand-in fails if it is asked then)."""
    after, emitted = [], []
    run(listener_module, monkeypatch, frames=120, wake_at={40}, speech=frames_between(28, 40), wake_goes_on=20,
        given_after_wakes=after, said_on_the_bus=[(0, "lock.locked", {"locked": True})], emitted=emitted,
        events=("listener.wake",))
    assert after == [list(range(41, 61))] and emitted == [("listener.wake", None)]


def test_asleep_the_wake_word_still_gets_them_while_she_greets(listener_module, monkeypatch):
    after = []
    run(listener_module, monkeypatch, frames=200, wake_at={40}, speech=frames_between(28, 40), wake_goes_on=20,
        given_after_wakes=after, she_says=[(43, 90, False)])
    assert after == [list(range(41, 61))]


# --- The wake phrase's own end ---------------------------------------------------
#
# The Orin NX, 14 December: five recordings began two frames after the phrase was reported, on a sound a
# thirtieth as loud as his voice or fainter, and ended in the pause he made before his question. They
# held the phrase's last syllable and its dying away, Whisper wrote "this." and "service." for "(Hey
# Jar)vis", and she answered that. The detector's memory is what began them: the frame the phrase is
# reported in is loud, and it calls the two after it speech as well.

PHRASE = frames_between(28, 40)             # the phrase's last 0.4 s, reported in its last frame
DYING_AWAY = frames_between(41, 46)         # what is left of it in the room, which the detector still calls speech


def test_the_wake_phrases_own_end_does_not_begin_a_recording(listener_module, monkeypatch, capsys):
    question = frames_between(110, 170)                     # after a pause of two seconds
    whole = []
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={40}, speech=PHRASE | question,
                      faint=DYING_AWAY, detector_lingers=6, whole=whole)
    assert question <= set(recording)
    assert min(recording) > max(DYING_AWAY), "the question's recording has nothing of the phrase in it"
    assert len(whole) == 1, "and nothing else was recorded"
    said = [line for line in capsys.readouterr().out.splitlines() if "own end is not taken for speech" in line]
    assert len(said) == 1, "the log says it once for a phrase"
    assert "Rejected" not in "".join(said)


def test_without_that_the_phrases_end_is_recorded_and_given_to_whisper_as_it_was_on_the_board(listener_module, monkeypatch):
    """The same sound with the rule switched off: what the board did, so the test above is of that."""
    monkeypatch.setattr(listener_module, "FAINTER_THAN_PHRASE", 0.0)
    question = frames_between(110, 170)
    recordings = run(listener_module, monkeypatch, frames=300, wake_at={40}, speech=PHRASE | question,
                     faint=DYING_AWAY, detector_lingers=6)
    assert len(recordings) == 2
    assert recordings[0][0] == 40 - listener_module.WAKE_LEAD_FRAMES, "from the phrase's last syllable"
    assert max(recordings[0]) < 110, "and over before the question"


def test_a_silence_the_detector_still_calls_speech_does_not_begin_one_either(listener_module, monkeypatch):
    """The simulation, where the room is silent after the phrase: a recording began on a sound at 0.0015."""
    question = frames_between(110, 170)
    whole = []
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={40}, speech=PHRASE | question,
                      detector_lingers=3, whole=whole)
    assert question <= set(recording) and min(recording) > 43 and len(whole) == 1


@pytest.mark.parametrize("lingers", [0, 6])
def test_a_question_in_one_breath_is_recorded_from_the_phrases_end_whatever_the_detector_remembers(
        listener_module, monkeypatch, lingers):
    lead = listener_module.WAKE_LEAD_FRAMES
    question = frames_between(41, 100)
    [recording] = run(listener_module, monkeypatch, frames=200, wake_at={40}, speech=PHRASE | question,
                      detector_lingers=lingers)
    assert recording[0] == 40 - lead
    assert recording == list(range(recording[0], recording[-1] + 1)), "no frame missing or repeated"


def test_a_question_in_one_breath_much_fainter_than_the_phrase_is_still_whole(listener_module, monkeypatch):
    """It does not count while the phrase may be dying away, a third of a second; the recording that
    begins when that is over reaches back to the phrase's report."""
    module = listener_module
    assert module.PHRASE_DIES_AWAY_S <= (module.PRE_ROLL_FRAMES - module.VAD_CONFIRM_FRAMES) * FRAME / 16000
    question = frames_between(41, 100)
    [recording] = run(module, monkeypatch, frames=200, wake_at={40}, speech=PHRASE, faint=question, detector_lingers=100)
    assert recording[0] <= 41 and question <= set(recording)


def test_half_a_second_after_the_phrase_a_faint_voice_begins_a_recording_as_anywhere(listener_module, monkeypatch):
    """The rule is for the phrase's dying away and nothing else: somebody who says the phrase loudly and
    the question softly, after a breath, is recorded."""
    question = frames_between(60, 120)
    [recording] = run(listener_module, monkeypatch, frames=250, wake_at={40}, speech=PHRASE | {60}, faint=question - {60},
                      detector_lingers=100)
    assert recording[0] <= 60 and question <= set(recording)


def test_leaving_the_report_page_listens_for_the_wake_phrase_again(listener_module, monkeypatch):
    """The report opens a listen with no wake phrase. Closing the page ends it, and what is said after is not answered."""
    said = []
    recordings = run(listener_module, monkeypatch, frames=150, speech=frames_between(40, 100),
                     report_at=5, cancel_at=20, emitted=said, events=("listener.state", "transcript.ready"))
    states = [state for name, state in said if name == "listener.state"]
    assert recordings == []
    assert "listening" in states and states[-1] == "waiting"
    assert not any(name == "transcript.ready" for name, _state in said)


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
    first, second = frames_between(20, 80), frames_between(120, 180)
    whole = []
    run(listener_module, monkeypatch, frames=300, wake_word_on=False, speech=first | second, whole=whole)
    one, two = whole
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


def test_a_recording_cut_off_by_muting_is_not_picked_up_again_when_the_mute_ends(listener_module, monkeypatch):
    """Two loud frames after the mute are not a recording of their own, and not the rest of the old one."""
    assert run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(21, 58) | {63, 64},
               muted=frames_between(60, 62)) == []


def test_a_short_pause_inside_a_question_does_not_end_the_recording(listener_module, monkeypatch):
    module = listener_module
    pause = int(module.SILENCE_TIMEOUT * 16000 / FRAME) - 3              # frames; just under the limit
    first, second = frames_between(100, 120), frames_between(121 + pause, 160 + pause)
    [recording] = run(module, monkeypatch, frames=400, wake_at={20}, speech=first | second)
    assert first | second <= set(recording)
    # ... and each pause is counted on its own: three of them, together well over the limit
    third = frames_between(max(second) + 1 + pause, max(second) + 30 + pause)
    fourth = frames_between(max(third) + 1 + pause, max(third) + 30 + pause)
    [recording] = run(module, monkeypatch, frames=500, wake_at={20}, speech=first | second | third | fourth)
    assert first | second | third | fourth <= set(recording)


def test_a_recording_ends_a_second_after_the_last_word(listener_module, monkeypatch):
    """Long enough for a pause inside a question. Whisper does not wait for it (below)."""
    module = listener_module
    assert module.SILENCE_TIMEOUT == 1.0
    question, said_later = frames_between(100, 160), frames_between(200, 260)
    whole = []
    run(module, monkeypatch, frames=400, wake_at={20}, speech=question | said_later, whole=whole)
    recording, later = whole
    assert 1.0 <= (recording[-1] - 160) * FRAME / 16000 <= 1.1
    assert said_later <= set(later), "said over a second later: a recording of its own"


def test_a_pause_of_seven_tenths_of_a_second_inside_a_question_does_not_cut_it_in_two(listener_module, monkeypatch):
    """Nor one the speech detector takes for longer than it was said: a word's last sound dies away under
    its threshold, and the 0.7 s were 0.6 to 0.8 s of silence to it in the simulation."""
    first_half, second_half = frames_between(100, 130), frames_between(153, 190)      # 22 frames between: 0.7 s
    [recording] = run(listener_module, monkeypatch, frames=400, wake_at={20}, speech=first_half | second_half)
    assert first_half | second_half <= set(recording)
    first_half, second_half = frames_between(100, 130), frames_between(158, 190)      # 27 frames: 0.86 s
    [recording] = run(listener_module, monkeypatch, frames=400, wake_at={20}, speech=first_half | second_half)
    assert first_half | second_half <= set(recording)


def test_the_length_of_a_sound_is_counted_without_the_silence_that_ends_its_recording(listener_module, monkeypatch, capsys):
    """Or a longer wait for silence would let every click through as long enough."""
    module = listener_module
    click = frames_between(100, 103)
    for timeout in (0.5, 1.0, 1.5):
        monkeypatch.setattr(module, "SILENCE_TIMEOUT", timeout)
        assert run(module, monkeypatch, frames=300, wake_at={20}, speech=click) == []
        assert "Rejected (too short): 0.06s of sound" in capsys.readouterr().out


def test_the_log_says_for_how_long_a_voice_was_heard_in_a_recording_and_how_loud(listener_module, monkeypatch, capsys):
    """How a recording began is one frame's score and level. What it held is what tells a reply from a
    noise afterwards, at the log of a puck in somebody's room: nothing of the sound is kept."""
    module = listener_module

    def held(**how):
        capsys.readouterr()
        run(module, monkeypatch, frames=400, wake_at={20}, **how)
        [line] = [line for line in capsys.readouterr().out.splitlines() if "the speech detector heard a voice" in line]
        found = re.fullmatch(r"\[listener\] In it the speech detector heard a voice for ([\d.]+) s of ([\d.]+) s "
                             r"\(vad ([\d.]+) at the most\), at rms ([\d.]+) \(the loudest frame ([\d.]+)\); "
                             r"the rest was at rms ([\d.]+)", line)
        assert found, line
        return [float(number) for number in found.groups()]

    voice_s, of_s, most, level, loudest, rest = held(speech=frames_between(100, 160))
    assert 1.8 <= voice_s <= 1.95 and 2.8 <= of_s <= 3.0, "sixty frames of a voice, and the second of silence that ended it"
    assert most == 0.9 and level == pytest.approx(LOUD / 32768, rel=0.02) == loudest and rest < 0.001
    # Three frames of a sound begin a recording as sixty do, and then the line says how little it was;
    # with a faint sound round it, how loud that was.
    voice_s, of_s, most, level, loudest, rest = held(speech=frames_between(100, 105), faint=frames_between(106, 125),
                                                     detector_lingers=20)
    assert voice_s <= 0.9 and of_s >= 1.6 and most == 0.9
    assert level < loudest == pytest.approx(LOUD / 32768, rel=0.02), "the frames the detector still called speech were faint"
    assert rest < 0.001
    # A recording that came to nothing (the microphone was muted) has no such line.
    capsys.readouterr()
    run(module, monkeypatch, frames=400, wake_at={20}, speech=frames_between(100, 160), muted=frames_between(130, 400))
    assert "the speech detector heard a voice" not in capsys.readouterr().out


def test_a_recording_is_cut_off_at_the_encoders_window(listener_module, monkeypatch):
    """Fifteen until 23 December, when a turn with a voice for 12 of its 15 s was cut while the user spoke;
    24 s is as much as Whisper's encoder is given at once (whisper_engine.ENCODER_WINDOW_S)."""
    module = listener_module
    assert module.MAX_RECORD_S == 24.0
    forty_seconds = frames_between(100, 100 + 40 * 16000 // FRAME)
    recording = run(module, monkeypatch, frames=1700, wake_at={20}, speech=forty_seconds)[0]
    assert 23.9 <= (recording[-1] - 100) * FRAME / 16000 <= 24.2


# ── Whisper is begun before the recording is over ─────────────────────────────

def test_whisper_is_begun_three_tenths_of_a_second_into_the_silence_and_the_recording_goes_on(listener_module, monkeypatch):
    """The answer comes sooner by the rest of the wait for silence, seven tenths of a second, and a pause
    inside a question is waited out as before."""
    module = listener_module
    assert (module.WHISPER_BEGINS_AFTER_S, module.SILENCE_TIMEOUT) == (0.3, 1.0)
    question = frames_between(100, 160)
    begun, whole, emitted = [], [], []
    captured = []
    module.bus.on("audio.captured", keep := lambda audio, **_: captured.append(frame_numbers(audio, module.MIC_GAIN)))
    try:
        [transcribed] = run(module, monkeypatch, frames=400, wake_at={20}, speech=question, begun=begun, whole=whole,
                            whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted)
    finally:
        module.bus.off("audio.captured", keep)
    assert begun == [transcribed], "the transcript is of what Whisper was begun on, and Whisper is not run again"
    assert question <= set(transcribed) and transcribed[0] == whole[0][0]
    assert 0.3 <= (transcribed[-1] - 160) * FRAME / 16000 <= 0.4
    assert 0.65 <= (whole[0][-1] - transcribed[-1]) * FRAME / 16000 <= 0.75, "begun 0.7 s before the recording ends"
    assert ("transcript.ready", "Who is the plumber?") in emitted
    assert captured == whole, "what is kept of the recording is all of it"


def test_whisper_works_while_the_microphone_is_read_on(listener_module, monkeypatch):
    """On a thread of its own. Here it is not done until the microphone has been read to the recording's
    end: a listener that waited for it where it began it would wait for ever."""
    question = frames_between(100, 160)
    whole, emitted = [], []
    [transcribed] = run(listener_module, monkeypatch, frames=400, wake_at={20}, speech=question, whole=whole,
                        whisper_thread=True, whisper_works_until_frame=185,
                        whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted)
    assert transcribed[-1] < 175 < 185 <= whole[0][-1]
    assert emitted == [("transcript.heard", "Who is the plumber?"), ("transcript.ready", "Who is the plumber?")]


def test_when_the_speaker_goes_on_what_whisper_was_begun_on_is_dropped(listener_module, monkeypatch, capsys):
    """A pause of half a second inside a question: Whisper is begun in it, the speaker goes on, and the
    transcript that is passed on is of the whole question, begun in the silence after it."""
    first_half, second_half = frames_between(100, 130), frames_between(147, 190)      # 16 frames between: 0.5 s
    begun, emitted = [], []
    [transcribed] = run(listener_module, monkeypatch, frames=400, wake_at={20}, speech=first_half | second_half,
                        begun=begun, emitted=emitted, whisper_says=[("What is the deductible on my home insurance?", -0.2, 0.0)])
    in_the_pause, after_the_question = begun
    assert first_half <= set(in_the_pause) and not second_half & set(in_the_pause)
    assert after_the_question == transcribed and first_half | second_half <= set(transcribed)
    assert emitted == [("transcript.heard", "What is the deductible on my home insurance?"),
                       ("transcript.ready", "What is the deductible on my home insurance?")]
    assert capsys.readouterr().out.count("[listener] The speaker went on after 0.5 s of silence") == 1


def test_a_transcript_whisper_finishes_after_the_speaker_went_on_is_not_passed_on(listener_module, monkeypatch):
    """With Whisper's real thread: it cannot be stopped at its work, so it writes down the first half as
    well, and only what it makes of the whole question is answered."""
    first_half, second_half = frames_between(100, 130), frames_between(147, 190)
    emitted = []
    of_the_half, of_the_whole = run(
        listener_module, monkeypatch, frames=400, wake_at={20}, speech=first_half | second_half, whisper_thread=True,
        whisper_says=[("What is the deductible?", -0.2, 0.0), ("What is the deductible on my home insurance?", -0.2, 0.0)],
        emitted=emitted)
    assert not second_half & set(of_the_half) and second_half <= set(of_the_whole)
    assert emitted == [("transcript.heard", "What is the deductible on my home insurance?"),
                       ("transcript.ready", "What is the deductible on my home insurance?")]


def test_a_pause_shorter_than_three_tenths_of_a_second_does_not_begin_whisper(listener_module, monkeypatch):
    """Between two words there is often a fifth of a second; Whisper is busy for over a second once begun."""
    first_half, second_half = frames_between(100, 130), frames_between(139, 190)       # 8 frames between: 0.26 s
    begun = []
    [transcribed] = run(listener_module, monkeypatch, frames=400, wake_at={20}, speech=first_half | second_half, begun=begun)
    assert begun == [transcribed] and first_half | second_half <= set(transcribed)


def test_whisper_is_not_begun_on_a_sound_too_short_to_be_a_word(listener_module, monkeypatch, capsys):
    """What would be rejected when the recording is over does not keep Whisper busy before."""
    begun = []
    assert run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 103), begun=begun) == []
    assert begun == []
    assert "Rejected (too short)" in capsys.readouterr().out


def test_a_recording_cut_off_at_the_longest_is_given_to_whisper_then(listener_module, monkeypatch):
    """No silence in it for Whisper to be begun in."""
    begun, most = [], listener_module.MAX_RECORD_S
    [recording] = run(listener_module, monkeypatch, frames=int((most + 8) * 16000 / FRAME) + 100, wake_at={20}, begun=begun,
                      speech=frames_between(100, 100 + int((most + 5) * 16000) // FRAME))
    assert begun == [] and most - 0.1 <= (recording[-1] - 100) * FRAME / 16000 <= most + 0.2


def test_muting_after_whisper_was_begun_throws_the_recording_away(listener_module, monkeypatch):
    emitted, begun = [], []
    assert run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160), begun=begun,
               muted=frames_between(175, 200), whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted) == []
    assert len(begun) == 1 and emitted == []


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


def test_more_is_asked_of_the_transcript_of_a_reply_with_no_wake_phrase(listener_module):
    """The Orin NX, 15 December: the three transcripts Whisper was least sure of that day, at -0.87, -0.79
    and -0.75, were replies with no wake phrase, and none was what anybody had said to her; the next was at
    -0.55. Only her having just spoken says that a reply is meant for her."""
    module = listener_module
    assert module.WHISPER_MIN_LOG_PROB < module.REPLY_MIN_LOG_PROB == -0.7
    for unsure in (-0.87, -0.79, -0.75):
        why = module.why_not_answered("Vegas, Pickups.", unsure, 0.05, a_reply=True)
        assert why == f"Whisper was not sure enough of a reply with no wake phrase: log_prob={unsure:.2f}, under -0.7"
        assert module.why_not_answered("What time is it?", unsure, 0.05) is None, "after the wake phrase it is answered as ever"
    for sure in (-0.7, -0.55, -0.2):
        assert module.why_not_answered("And the electrician?", sure, 0.02, a_reply=True) is None


def test_a_reply_can_be_held_to_the_same_as_what_follows_the_wake_phrase_as_it_was(listener_module, monkeypatch):
    monkeypatch.setattr(listener_module, "REPLY_MIN_LOG_PROB", None)
    assert listener_module.why_not_answered("Vegas, Pickups.", -0.87, 0.05, a_reply=True) is None


def voice_like(level, seconds=1.0):
    """A hum with overtones, as a voice has: float samples with `level` as their loudest."""
    time = np.arange(int(seconds * 16000)) / 16000
    sound = sum(np.sin(2 * np.pi * 150 * overtone * time) / overtone for overtone in range(1, 20))
    return (sound / np.abs(sound).max() * level).astype(np.float32)


class Whisper:
    def __init__(self):
        self.given = []

    def transcribe(self, audio, rate):
        self.given.append(audio)
        return "Yes.", -0.4, 0.02


def test_whisper_gets_a_voice_at_one_level_however_loud_it_was(listener_module, monkeypatch):
    whisper = Whisper()
    monkeypatch.setattr(listener_module, "whisper_engine", whisper)
    for level in (0.9, 0.2, 0.05):
        assert listener_module.transcribe(voice_like(level)) == ("Yes.", -0.4, 0.02)
    levels = [float(np.sqrt(np.mean(audio ** 2))) for audio in whisper.given]
    assert all(abs(level - 0.1) < 0.005 for level in levels), levels
    # A very faint one is raised forty-five times what the microphone gave and no more: what it was
    # raised when the app put a gain of 3 on it first and Whisper's level fifteen times after that.
    faint = voice_like(0.0013)
    listener_module.transcribe(faint)
    assert np.abs(whisper.given[-1]).max() / np.abs(faint).max() == pytest.approx(45.0, rel=0.001)
    monkeypatch.setattr(listener_module, "MIC_GAIN", 3.0)
    listener_module.transcribe(faint * 3.0)
    assert np.allclose(whisper.given[-1], whisper.given[-2], atol=1e-6), "with a gain, Whisper hears the same"


def test_the_app_puts_no_gain_on_the_microphone_and_cuts_nothing_off(listener_module, monkeypatch, capsys):
    """Since 15 December. With a gain of 3 a voice near the puck, which the microphone hands over at up to
    its full scale, was cut off for the wake word, the speech detector and the lock: the Orin NX in its
    enclosure heard the wake phrase in 14 of 26 takes of the Mac's voices so, and in 26 with none."""
    module = listener_module
    assert module.MIC_GAIN == 1.0
    monkeypatch.setattr(module, "whisper_engine", Whisper())
    as_the_microphone_gave_it = (voice_like(0.9) * 32767).astype(np.int16)
    frames = np.stack([as_the_microphone_gave_it, np.zeros_like(as_the_microphone_gave_it)], axis=1)
    given = as_the_microphone_gave_it / 32768
    assert np.allclose(module._voice(frames), given), "the wake word, the speech detector and the lock: as it came"
    assert np.allclose(module._loud(frames), given), "Whisper: as it came"
    module.transcribe(module._loud(frames))
    said = capsys.readouterr().out
    assert "beyond full scale" not in said and "at its full scale" not in said


def test_the_log_says_when_the_microphone_itself_was_at_its_full_scale(listener_module, monkeypatch, capsys):
    """Its own gain is then too high for that voice at that distance (boot/tune_xvf3800.py), which is to be
    known from the log of a puck in somebody's room. A sample here and there at the top is not said."""
    module = listener_module
    monkeypatch.setattr(module, "whisper_engine", Whisper())

    def recording(too_loud_by):
        samples = np.clip(voice_like(0.9) * too_loud_by * 32767, -32768, 32767).astype(np.int16)
        return np.stack([samples, samples], axis=1)

    module.transcribe(module._loud(recording(1.0)))
    assert "at its full scale" not in capsys.readouterr().out
    module.transcribe(module._loud(recording(1.3)))
    said = capsys.readouterr().out
    [line] = [line for line in said.splitlines() if "at its full scale" in line]
    share = float(line.split("handed ")[1].split("%")[0])
    assert line.startswith("[listener] The microphone itself handed ") and 2 < share < 20, line
    assert "beyond full scale" not in said, "that is the app's gain, and there is none"


def test_with_a_gain_whisper_gets_a_loud_voice_whole_not_cut_off_at_full_scale(listener_module, monkeypatch, capsys):
    """A gain over 1, as the app had until 15 December (3), takes a loud voice beyond full scale. Cut off
    there it is a square wave, and Whisper hears other words in it; it is brought to one level for Whisper
    anyway. Held for a board whose microphone is so quiet that the app is given a gain again."""
    module = listener_module
    monkeypatch.setattr(module, "MIC_GAIN", 3.0)
    whisper = Whisper()
    monkeypatch.setattr(module, "whisper_engine", whisper)
    as_the_microphone_gave_it = (voice_like(0.9) * 32767).astype(np.int16)
    frames = np.stack([as_the_microphone_gave_it, as_the_microphone_gave_it], axis=1)
    assert np.abs(module._voice(frames)).max() == 1.0, "the wake word and the speech detector hear it cut off"
    assert np.abs(module._loud(frames)).max() == pytest.approx(0.9 * module.MIC_GAIN, rel=0.01)

    module.transcribe(module._loud(frames))
    module.transcribe(voice_like(0.2))
    loud, quiet = whisper.given
    assert np.allclose(loud, quiet, atol=0.002), "the same voice, loud or not, is the same sound for Whisper"
    module.transcribe(module._voice(frames))
    assert not np.allclose(whisper.given[-1], quiet, atol=0.02), "cut off, it is another sound"

    said = capsys.readouterr().out
    assert said.count("beyond full scale; Whisper is given it whole") == 1, "said for the loud one only"
    assert "the microphone's own loudest sample was 0.90 of 1" in said


def test_the_listener_gives_whisper_the_recording_whole_and_the_household_the_one_cut_off(listener_module, monkeypatch):
    module = listener_module
    monkeypatch.setattr(module, "MIC_GAIN", 3.0)        # with a gain, there is something to cut off
    given, captured = [], []
    monkeypatch.setattr(module, "transcribe", lambda audio, sr=16000: (given.append(audio), ("Yes.", -0.4, 0.02))[1])
    monkeypatch.setattr(module, "state", types.SimpleNamespace(playing=False))
    module.bus.on("audio.captured", keep := lambda audio, **_: captured.append(audio))
    try:
        listener = module.Listener()
        frames = [np.full((FRAME, 2), 20000, np.int16)] * 10
        assert listener._transcript(frames, 0.3) == "Yes."
        begun = listener._begin_whisper(frames, 0.3)
        assert begun.result() == ("Yes.", -0.4, 0.02)
    finally:
        module.bus.off("audio.captured", keep)
        listener._whisper.shutdown(wait=True)
    assert [float(audio.max()) for audio in given] == pytest.approx([20000 / 32768 * module.MIC_GAIN] * 2)
    assert float(captured[0].max()) == 1.0


def test_a_recording_that_does_not_sound_like_a_voice_is_not_given_to_whisper(listener_module, monkeypatch, capsys):
    whisper = Whisper()
    monkeypatch.setattr(listener_module, "whisper_engine", whisper)
    hiss = np.random.default_rng(1).normal(0, 0.1, 16000).astype(np.float32)
    assert listener_module.transcribe(hiss) == ("", -1.0, 1.0)
    assert listener_module.transcribe(np.zeros(16000, np.float32)) == ("", -1.0, 1.0)
    assert whisper.given == []
    assert capsys.readouterr().out.count("[listener] Rejected: ") == 2


def test_a_recording_whisper_finds_nothing_in_is_not_logged_as_a_rejected_transcript(listener_module, monkeypatch, capsys):
    emitted = []
    recordings = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160),
                     whisper_says=[("", -1.0, 1.0)], emitted=emitted)
    assert len(recordings) == 1 and emitted == []
    assert "Rejected" not in capsys.readouterr().out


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


# ── The states the screen shows, speaking over Aura, and the wake word's model ──

def test_the_screen_is_told_each_step_from_the_wake_phrase_to_the_transcript(listener_module, monkeypatch):
    emitted = []
    run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160),
        whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted, events=EVENTS)
    assert emitted == [
        ("listener.state", "waiting"),
        ("listener.state", "listening"),                # the wake phrase
        ("listener.state", "listening"), ("listener.vad", True),
        ("listener.vad", False), ("listener.state", "transcribing"),
        ("transcript.heard", "Who is the plumber?"), ("transcript.ready", "Who is the plumber?"),
        ("listener.state", "waiting"),
    ]


def test_while_the_first_setup_is_on_the_screen_the_wake_phrase_is_not_heard(listener_module, monkeypatch):
    """The names are typed. What the room says meanwhile is not a question, and the phrase is not one either."""
    emitted = []
    transcribed = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160),
                      whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted, in_setup=True,
                      events=("listener.state", "listener.wake", "transcript.ready"))
    assert transcribed == []
    assert ("listener.wake", None) not in emitted
    assert not any(name == "transcript.ready" for name, _ in emitted)


def test_once_the_first_setup_is_done_the_wake_phrase_is_heard_again(listener_module, monkeypatch):
    emitted = []
    transcribed = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160),
                      whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted, in_setup=True,
                      said_on_the_bus=[(0, "setup.done", {})],
                      events=("listener.wake", "transcript.ready"))
    assert transcribed and ("listener.wake", None) in emitted
    assert ("transcript.ready", "Who is the plumber?") in emitted


def test_while_the_first_setup_is_on_the_screen_the_lock_still_hears_a_sentence(listener_module, monkeypatch):
    """Learning a voice is in that setup: the lock asks for a sentence, and that is still recorded."""
    said = frames_between(40, 100)
    transcribed, given, _events = for_the_lock(
        listener_module, monkeypatch, frames=250, speech=said, in_setup=True,
        said_on_the_bus=[(5, "lock.listen", {"on": True})])
    assert transcribed == [] and len(given) == 1 and said <= set(given[0])


def test_the_wake_phrase_is_said_on_the_bus_at_the_moment_it_is_heard(listener_module, monkeypatch):
    """Whatever follows it, and nothing need: asleep, it is the phrase that wakes her (dialog/conversation.py),
    not the transcript of what was said after it, a second or two later."""
    heard = ("listener.state", "listener.wake", "listener.vad", "transcript.ready")
    emitted = []
    run(listener_module, monkeypatch, frames=100, wake_at={20}, speech=(), emitted=emitted, events=heard)
    assert emitted == [("listener.state", "waiting"), ("listener.state", "listening"), ("listener.wake", None)]
    emitted = []
    run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160),
        whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted, events=heard)
    assert emitted[1:4] == [("listener.state", "listening"), ("listener.wake", None), ("listener.state", "listening")]
    assert [name for name, _ in emitted].count("listener.wake") == 1
    emitted = []
    run(listener_module, monkeypatch, frames=300, speech=frames_between(100, 160), emitted=emitted, events=heard)
    assert emitted == [("listener.state", "waiting")], "speech without the phrase is not the phrase"


def test_when_she_begins_to_speak_what_the_wake_phrase_opened_is_over(listener_module, monkeypatch):
    """The phrase woke her and she greets, or the screen was tapped just after it. Her voice is not
    listened to, and the eight seconds do not run on behind it: what is said after her needs the phrase
    again, or the five seconds that follow an answer and the greeting."""
    emitted = []
    said_after_her = frames_between(70, 130)                # 1.6 s after the phrase, well inside its eight seconds
    assert run(listener_module, monkeypatch, frames=250, wake_at={20}, aura_speaks=frames_between(22, 60),
               speech=said_after_her, emitted=emitted, events=("listener.state",)) == []
    assert emitted == [("listener.state", "waiting"), ("listener.state", "listening"), ("listener.state", "waiting")]
    # ... and with the phrase said again after her, it is heard as ever
    [recording] = run(listener_module, monkeypatch, frames=250, wake_at={20, 66}, aura_speaks=frames_between(22, 60),
                      speech=said_after_her)
    assert said_after_her <= set(recording)


def test_after_a_noise_the_screen_shows_listening_for_as_long_as_the_question_may_still_come(listener_module, monkeypatch):
    """The wake window goes on after a recording that was not answered; the screen has to say so, and to say
    when it is over. (It was told "waiting" at once, and showed nothing while the question was said.)"""
    for noise, whisper_says in ((frames_between(100, 103), []), (frames_between(100, 115), [("you", -0.3, 0.16)])):
        emitted = []
        run(listener_module, monkeypatch, frames=200, wake_at={20}, speech=noise, whisper_says=whisper_says,
            emitted=emitted, events=EVENTS)
        assert emitted[3:5] == [("listener.vad", True), ("listener.vad", False)]
        assert emitted[-1] == ("listener.state", "listening") and ("listener.state", "waiting") not in emitted[1:]
        emitted = []
        run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=noise, whisper_says=whisper_says,
            emitted=emitted, events=EVENTS)
        assert emitted[-2:] == [("listener.state", "listening"), ("listener.state", "waiting")]


def test_with_the_wake_word_off_the_screen_is_told_waiting_after_every_recording(listener_module, monkeypatch):
    emitted = []
    run(listener_module, monkeypatch, frames=200, wake_word_on=False, speech=frames_between(100, 103), emitted=emitted,
        events=EVENTS)
    assert emitted[-1] == ("listener.state", "waiting")


def test_while_aura_speaks_nothing_heard_stops_her(listener_module, monkeypatch):
    """Stopping her by speaking over her is switched off: on the board her own voice did it."""
    assert listener_module.BARGEIN_ENABLED is False
    said = dict(frames=100, wake_word_on=False, speech=frames_between(40, 46), aura_speaks=frames_between(30, 60),
                events=EVENTS)
    emitted = []
    assert run(listener_module, monkeypatch, **said, user_over_aura=frames_between(40, 46), emitted=emitted) == []
    assert "bargein" not in [name for name, _ in emitted]


def test_switched_on_the_user_speaking_over_aura_stops_her_and_her_own_voice_does_not(listener_module, monkeypatch):
    """The microphone takes Aura's voice out of the speech channel; the user's is louder there than on the other."""
    monkeypatch.setattr(listener_module, "BARGEIN_ENABLED", True)
    said = dict(frames=100, wake_word_on=False, speech=frames_between(40, 46), aura_speaks=frames_between(30, 60),
                events=EVENTS)
    emitted = []
    assert run(listener_module, monkeypatch, **said, user_over_aura=frames_between(40, 46), emitted=emitted) == []
    assert [name for name, _ in emitted].count("bargein") == 1
    emitted = []
    assert run(listener_module, monkeypatch, **said, emitted=emitted) == []
    assert "bargein" not in [name for name, _ in emitted]


def test_aura_starting_to_speak_during_a_recording_is_stopped_once_and_the_recording_goes_on(listener_module, monkeypatch):
    emitted = []
    question = frames_between(100, 160)
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=question,
                      aura_speaks=frames_between(120, 130), emitted=emitted, events=EVENTS)
    assert question <= set(recording)
    assert [name for name, _ in emitted].count("bargein") == 1


def test_a_recording_that_ends_while_aura_speaks_is_not_transcribed(listener_module, monkeypatch):
    assert run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160),
               aura_speaks=frames_between(150, 250)) == []


def test_after_aura_asks_something_the_answer_needs_no_wake_phrase(listener_module, monkeypatch):
    answer = frames_between(100, 130)
    [recording] = run(listener_module, monkeypatch, frames=300, speech=answer, conversation_until_frame=250)
    assert answer <= set(recording)


def test_a_question_from_aura_that_nobody_answers_does_not_leave_the_recorder_open(listener_module, monkeypatch):
    """Once the time for an answer is over, nothing is recorded without the wake phrase."""
    assert run(listener_module, monkeypatch, frames=300, speech=frames_between(100, 160), conversation_until_frame=50) == []


def test_after_a_recording_one_loud_frame_does_not_start_the_next(listener_module, monkeypatch):
    """Each recording needs the speech detector to be sure again."""
    said = dict(frames=300, wake_word_on=False)
    whole = []
    [first] = run(listener_module, monkeypatch, **said, speech=frames_between(20, 80), whole=whole)
    click, emitted = {whole[0][-1] + 1}, []
    assert run(listener_module, monkeypatch, **said, speech=frames_between(20, 80) | click, emitted=emitted,
               events=EVENTS) == [first]
    assert emitted.count(("listener.vad", True)) == 1


def test_a_microphone_that_cannot_be_read_is_reported_once_and_tried_again(listener_module, monkeypatch, capsys):
    question = frames_between(100, 160)
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={80}, speech=question,
                      unreadable=frames_between(10, 40) | {60})
    assert question <= set(recording)
    assert capsys.readouterr().out.count("[listener] The microphone cannot be read: No such device") == 2


def test_a_microphone_that_drops_off_usb_is_opened_again(listener_module, monkeypatch, capsys):
    """On 23 December the XVF3800 dropped off USB and was back a second later; the handle the app held
    failed at every read from then on, and she was deaf until she was started again."""
    question = frames_between(150, 210)
    [recording] = run(listener_module, monkeypatch, frames=320, wake_at={130}, speech=question, gone_at=60)
    assert question <= set(recording)
    out = capsys.readouterr().out
    assert out.count("[listener] The microphone cannot be read: File descriptor in bad state") == 1
    assert out.count("it is closed and opened again") == 1 and out.count("[listener] Listening again") == 1


def test_without_its_model_the_listener_stops_and_says_why(listener_module, monkeypatch, capsys):
    """Carrying on without the wake word would leave the app recording nothing, silently."""
    def no_model():
        raise FileNotFoundError("assets/wake_word/hey_aura.onnx")

    assert run(listener_module, monkeypatch, frames=100, speech=frames_between(20, 60), wake_word=no_model) == []
    log = capsys.readouterr().out
    assert "cannot listen" in log and "hey_aura.onnx" in log
    assert "[listener] Listening" not in log


def test_an_error_from_the_wake_word_is_not_hidden(listener_module, monkeypatch, capsys):
    class Broken:
        def heard(self, mono):
            raise RuntimeError("the model returned nothing")

    with pytest.raises(RuntimeError, match="returned nothing"):
        run(listener_module, monkeypatch, frames=100, speech=(), wake_word=Broken)
    assert "[listener] Stopped" in capsys.readouterr().out, "the microphone was not closed"


def test_the_listeners_thread_runs_nothing_but_listening(listener_module, monkeypatch):
    """Whatever hears an event runs on the thread that sent it. While nobody speaks the listener sends
    the microphone's level and nothing else, so no other part of the app can hold up the microphone.
    (It used to send the room's noise level, and the speaker set the volume from it: 0.2 s without a read.)"""
    sent = []
    plain_emit = listener_module.bus.emit
    monkeypatch.setattr(listener_module.bus, "emit", lambda name, **values: sent.append(name) or plain_emit(name, **values))
    run(listener_module, monkeypatch, frames=600, wake_word_on=False, speech=())
    assert set(sent) == {"listener.state", "mic.level"}


# ----- After an answer and after her greeting: what is said in the next five seconds needs no wake phrase -----

FOLLOW_UP = ("listener.state", "listener.follow_up", "listener.wake", "listener.vad", "transcript.ready")
ANSWER = (40, 80, True)             # she says something that may be replied to, to its end, in these frames
SHE_STOPS = ANSWER[1] + 1           # the frame "tts.finished" comes with


def frames_of(seconds):
    return seconds / (FRAME / 16000)


def first_heard_after_her(module):
    """The first frame the listener takes again: ECHO_HOLDOFF_S after she stopped."""
    return SHE_STOPS + int(np.ceil(frames_of(module.ECHO_HOLDOFF_S)))


def last_inside_the_window(module):
    """The last frame read less than FOLLOW_UP_S after she stopped."""
    return SHE_STOPS + int(np.ceil(frames_of(module.FOLLOW_UP_S))) - 1


def test_what_is_said_after_an_answer_is_recorded_with_no_wake_phrase(listener_module, monkeypatch):
    """The user's word of 12 December: the microphone stays open after she has answered, so a conversation
    is not broken by the wake phrase at every turn. The face is told that she listens ("listener.follow_up"),
    and that a question is being heard only once somebody speaks: the answer stays on it until then."""
    said = frames_between(first_heard_after_her(listener_module) + 20, first_heard_after_her(listener_module) + 70)
    emitted = []
    [recording] = run(listener_module, monkeypatch, frames=400, speech=said, she_says=[ANSWER],
                      whisper_says=[("And the electrician?", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP)
    assert said <= set(recording)
    assert emitted == [
        ("listener.state", "waiting"),
        ("listener.follow_up", True),
        ("listener.state", "listening"), ("listener.vad", True), ("listener.vad", False),
        ("listener.state", "transcribing"),
        ("listener.follow_up", False), ("transcript.ready", "And the electrician?"),
        ("listener.state", "waiting"),
    ]


def test_what_is_said_after_anything_else_she_says_needs_the_wake_phrase(listener_module, monkeypatch):
    """ "Going to sleep.", "Shutdown cancelled.", "Got it, I'll keep quiet.": the conversation does not say
    to listen on, and the listener does not."""
    said = frames_between(first_heard_after_her(listener_module) + 20, first_heard_after_her(listener_module) + 70)
    emitted = []
    assert run(listener_module, monkeypatch, frames=400, speech=said, she_says=[ANSWER[:2] + (False,)],
               emitted=emitted, events=FOLLOW_UP) == []
    assert emitted == [("listener.state", "waiting")]


def test_the_five_seconds_are_counted_from_her_last_sound_and_then_it_takes_the_wake_phrase(listener_module, monkeypatch):
    module = listener_module
    assert module.FOLLOW_UP_S == 5.0, "the user's five seconds"
    last = last_inside_the_window(module)
    emitted = []
    too_late = frames_between(last + 1, last + 60)
    assert run(module, monkeypatch, frames=500, speech=too_late, she_says=[ANSWER], emitted=emitted, events=FOLLOW_UP) == []
    assert emitted == [("listener.state", "waiting"), ("listener.follow_up", True),
                       ("listener.follow_up", False), ("listener.state", "waiting")]
    # ... and a question begun just inside them is recorded to its end, however long it goes on
    just_in_time = frames_between(last - FRAMES_TO_BE_SURE, last + 120)
    [recording] = run(module, monkeypatch, frames=500, speech=just_in_time, she_says=[ANSWER])
    assert just_in_time <= set(recording)
    # ... and after them the wake phrase opens its own eight seconds, as ever
    [recording] = run(module, monkeypatch, frames=600, wake_at={last + 30}, speech=frames_between(last + 60, last + 110),
                      she_says=[ANSWER])
    assert frames_between(last + 60, last + 110) <= set(recording)


def test_a_reply_begun_in_the_wait_after_her_is_whole_and_has_nothing_from_while_she_spoke(listener_module, monkeypatch):
    """The microphone has her voice while she speaks, and the room may have it for ECHO_HOLDOFF_S more:
    nothing begins a recording until then. What is heard in that wait is kept, so somebody who replies a
    fifth of a second after her last word (people do) is heard from the reply's first sound."""
    module = listener_module
    assert module.ECHO_HOLDOFF_S <= 0.3, "longer than the frames a recording starts with reach back, and a quick reply is cut"
    at_once = frames_between(SHE_STOPS + 3, SHE_STOPS + 60)             # 0.1 s after she stopped
    [recording] = run(module, monkeypatch, frames=400, speech=at_once, she_says=[ANSWER])
    assert at_once <= set(recording) and recording[0] == SHE_STOPS
    # ... and somebody who began while she was still speaking is heard from where she stopped
    over_her_end = frames_between(ANSWER[1] - 5, SHE_STOPS + 60)
    [recording] = run(module, monkeypatch, frames=400, speech=over_her_end, she_says=[ANSWER])
    assert recording[0] == SHE_STOPS
    assert frames_between(SHE_STOPS, SHE_STOPS + 60) <= set(recording)


def test_with_a_wait_of_a_second_a_reply_begun_at_once_loses_its_beginning(listener_module, monkeypatch):
    """What it was until 12 December. A recording starts with the half second before the speech detector
    was sure, and that reaches no further back than half way into such a wait."""
    module = listener_module
    monkeypatch.setattr(module, "ECHO_HOLDOFF_S", 1.0)
    at_once = frames_between(SHE_STOPS + 3, SHE_STOPS + 80)
    [recording] = run(module, monkeypatch, frames=400, speech=at_once, she_says=[ANSWER])
    sure_at = first_heard_after_her(module) + FRAMES_TO_BE_SURE - 1
    assert recording[0] == sure_at - (module.PRE_ROLL_FRAMES - 1) > SHE_STOPS + 3


def test_nothing_begins_a_recording_in_the_wait_after_each_time_she_stops(listener_module, monkeypatch):
    """The wait is counted from "tts.finished", each one. (A thread used to sleep it out and then open the
    microphone: after two ends close together, as when the model is slower than the voice, the first end's
    thread opened it before the second end's wait was over.)"""
    module = listener_module
    wait = int(np.ceil(frames_of(module.ECHO_HOLDOFF_S)))
    second = (ANSWER[1] + 6, ANSWER[1] + 10, True)                  # a second sentence, a fifth of a second after the first
    her_echo = frames_between(second[1] + 1, second[1] + wait)      # the room sounds on for the whole of the wait
    emitted = []
    assert run(module, monkeypatch, frames=400, speech=her_echo, she_says=[ANSWER[:2] + (False,), second],
               emitted=emitted, events=FOLLOW_UP) == []
    assert ("listener.vad", True) not in emitted and ("listener.follow_up", True) in emitted


def test_she_speaks_again_and_the_listening_is_over(listener_module, monkeypatch):
    """A second sentence of the answer, or anything else she says: what was open is closed, and her voice
    is not recorded as the reply to herself."""
    module = listener_module
    open_at = first_heard_after_her(module)
    again = (open_at + 10, open_at + 40, False)
    emitted = []
    assert run(module, monkeypatch, frames=400, speech=frames_between(again[0], again[1]) | frames_between(again[1] + 60, 399),
               she_says=[ANSWER, again], emitted=emitted, events=FOLLOW_UP) == []
    assert emitted == [("listener.state", "waiting"), ("listener.follow_up", True),
                       ("listener.follow_up", False), ("listener.state", "waiting")]


def test_muted_nothing_is_listened_for_after_she_has_spoken(listener_module, monkeypatch):
    module = listener_module
    open_at = first_heard_after_her(module)
    said = frames_between(open_at + 40, open_at + 90)
    # muted before she had finished: nothing opens, and nothing does when the mute is taken off
    emitted = []
    assert run(module, monkeypatch, frames=400, speech=said, she_says=[ANSWER], muted=frames_between(60, open_at + 20),
               emitted=emitted, events=FOLLOW_UP) == []
    assert emitted == [("listener.state", "waiting")]
    # muted while she listened: that is the end of it
    emitted = []
    assert run(module, monkeypatch, frames=400, speech=said, she_says=[ANSWER], muted=frames_between(open_at + 10, open_at + 20),
               emitted=emitted, events=FOLLOW_UP) == []
    assert emitted == [("listener.state", "waiting"), ("listener.follow_up", True),
                       ("listener.follow_up", False), ("listener.state", "waiting")]


def test_a_noise_after_her_answer_leaves_the_five_seconds_running(listener_module, monkeypatch):
    """As after the wake phrase: a door closing before the reply does not cost the reply. When the five
    seconds are over the face is told, whether or not there was a noise in them."""
    module = listener_module
    open_at = first_heard_after_her(module)
    noise, reply = frames_between(open_at + 10, open_at + 25), frames_between(open_at + 80, open_at + 130)
    emitted = []
    recordings = run(module, monkeypatch, frames=500, speech=noise | reply, she_says=[ANSWER],
                     whisper_says=[("you", -0.3, 0.16), ("What about Friday?", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP)
    assert len(recordings) == 2 and reply <= set(recordings[1])
    assert [event for event in emitted if event[0] in ("listener.follow_up", "transcript.ready")] == [
        ("listener.follow_up", True), ("listener.follow_up", False), ("transcript.ready", "What about Friday?")]
    # ... and with the noise alone
    emitted = []
    run(module, monkeypatch, frames=500, speech=noise, she_says=[ANSWER], whisper_says=[("you", -0.3, 0.16)],
        emitted=emitted, events=("listener.follow_up", "listener.state"))
    assert emitted[-2:] == [("listener.follow_up", False), ("listener.state", "waiting")]
    assert emitted.count(("listener.follow_up", False)) == 1


@pytest.mark.parametrize("pause", [0, 12, 40])
def test_the_wake_phrase_said_where_none_was_needed_is_not_part_of_the_question(listener_module, monkeypatch, pause):
    """People say it from habit, a moment after her answer. The speech detector has begun a recording on the
    phrase by the time the wake word reports it: that recording is dropped, and what follows the phrase is
    recorded as after the phrase anywhere, in one breath with it or after a pause, with its eight seconds."""
    module = listener_module
    open_at = first_heard_after_her(module)
    phrase = frames_between(open_at + 20, open_at + 45)
    reported = open_at + 46
    question = frames_between(reported + 1 + pause, reported + 1 + pause + 60)
    emitted, whole = [], []
    [recording] = run(module, monkeypatch, frames=500, speech=phrase | question, wake_at={reported}, she_says=[ANSWER],
                      whisper_says=[("Who is the plumber?", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP, whole=whole)
    assert question <= set(recording)
    assert whole[0][0] > reported - module.WAKE_LEAD_FRAMES - 1, "more of the phrase than after the phrase anywhere"
    assert emitted == [
        ("listener.state", "waiting"),
        ("listener.follow_up", True),
        ("listener.state", "listening"), ("listener.vad", True), ("listener.vad", False),      # the phrase
        ("listener.follow_up", False), ("listener.state", "listening"), ("listener.wake", None),
        ("listener.state", "listening"), ("listener.vad", True), ("listener.vad", False),      # the question
        ("listener.state", "transcribing"), ("transcript.ready", "Who is the plumber?"),
        ("listener.state", "waiting"),
    ]


def test_the_end_of_a_wake_phrase_said_where_none_was_needed_does_not_begin_a_recording(listener_module, monkeypatch):
    """As after the phrase anywhere: what is left of it, and what the detector remembers of it, is not
    the question."""
    module = listener_module
    open_at = first_heard_after_her(module)
    phrase = frames_between(open_at + 20, open_at + 46)
    reported = open_at + 46
    dying_away = frames_between(reported + 1, reported + 6)
    question = frames_between(reported + 70, reported + 130)
    whole = []
    [recording] = run(module, monkeypatch, frames=500, speech=phrase | question, faint=dying_away, detector_lingers=6,
                      wake_at={reported}, she_says=[ANSWER], whisper_says=[("Who is the plumber?", -0.2, 0.0)], whole=whole)
    assert question <= set(recording) and min(recording) > max(dying_away)
    assert len(whole) == 1


def test_the_wake_phrase_in_the_five_seconds_opens_its_own_eight(listener_module, monkeypatch):
    """Reported before the speech detector was sure of anything (a phrase said softly), or in a recording:
    either way the question may come eight seconds after it, which is past the five."""
    module = listener_module
    open_at = first_heard_after_her(module)
    late = last_inside_the_window(module) + 40
    for phrase in (set(), frames_between(open_at + 20, open_at + 45)):
        emitted = []
        [recording] = run(module, monkeypatch, frames=600, speech=phrase | frames_between(late, late + 50),
                          wake_at={open_at + 46}, she_says=[ANSWER], emitted=emitted, events=("listener.wake", "listener.follow_up"))
        assert frames_between(late, late + 50) <= set(recording)
        assert emitted == [("listener.follow_up", True), ("listener.follow_up", False), ("listener.wake", None)]


def test_with_the_wake_word_switched_off_nothing_changes(listener_module, monkeypatch):
    """Everything is listened to then, and there is nothing to open."""
    emitted = []
    run(listener_module, monkeypatch, frames=400, wake_word_on=False, speech=(), she_says=[ANSWER], emitted=emitted,
        events=FOLLOW_UP)
    assert emitted == [("listener.state", "waiting")]


def test_the_report_page_takes_over_what_was_open_after_her_answer(listener_module, monkeypatch):
    """What is said then is the report, and is not answered."""
    module = listener_module
    open_at = first_heard_after_her(module)
    said = frames_between(open_at + 40, open_at + 90)
    emitted = []
    run(module, monkeypatch, frames=400, speech=said, she_says=[ANSWER], report_at=open_at + 10,
        whisper_says=[("The screen flickers.", -0.2, 0.0)], emitted=emitted,
        events=("listener.follow_up", "transcript.ready", "report.heard"))
    assert emitted == [("listener.follow_up", True), ("listener.follow_up", False), ("report.heard", "The screen flickers.")]


def test_a_microphone_plugged_in_after_the_start_is_waited_for(listener_module, monkeypatch):
    """Ten looks and then deaf was what a late plug did. She waits, and opens it when it is there."""
    looks = {"n": 0}

    def look(name="Array"):
        looks["n"] += 1
        return None if looks["n"] < 3 else "hw:2,0"

    monkeypatch.setattr(listener_module, "_alsa_card", look)

    class AlsaMic:
        def __init__(self, device, rate, period_size):
            self.device = device

    fake = types.ModuleType("speech.alsa_mic")
    fake.AlsaMic = AlsaMic
    monkeypatch.setitem(sys.modules, "speech.alsa_mic", fake)
    listener = listener_module.Listener()
    listener._stop.wait = lambda timeout=None: False
    try:
        stream = listener._open_microphone()
    finally:
        listener._whisper.shutdown(wait=False)
        listener.stop()
    assert stream.device == "hw:2,0" and looks["n"] == 3


def test_a_card_that_will_not_open_is_tried_again_and_the_reason_is_logged_once(listener_module, monkeypatch, capsys):
    """It used to give up after fifteen opens. It keeps trying, and does not
    say so on every try."""
    opens = {"n": 0}

    class AlsaMic:
        def __init__(self, device, rate, period_size):
            opens["n"] += 1
            if opens["n"] < 3:
                raise OSError("Device or resource busy")
            self.device = device

    fake = types.ModuleType("speech.alsa_mic")
    fake.AlsaMic = AlsaMic
    monkeypatch.setitem(sys.modules, "speech.alsa_mic", fake)
    monkeypatch.setattr(listener_module, "_alsa_card", lambda name="Array": "hw:1,0")
    listener = listener_module.Listener()
    listener._stop.wait = lambda timeout=None: False
    try:
        stream = listener._open_microphone()
    finally:
        listener._whisper.shutdown(wait=False)
        listener.stop()
    lines = [line for line in capsys.readouterr().out.splitlines() if "Cannot open" in line]
    assert stream.device == "hw:1,0" and opens["n"] == 3 and lines == [
        "[listener] Cannot open mic stream (hw:1,0): Device or resource busy"]


# --- Locked (aura/boot/lock.py): what is recorded is the lock's, as sound ---------------------

def for_the_lock(module, monkeypatch, begun=None, **how):
    """Run the listener; returns (what Whisper was given, what the lock was given as frame numbers, the events).
    `begun` is given what Whisper was begun on before a recording was over."""
    given, events, begun = [], [], [] if begun is None else begun

    def heard(audio=None, sr=0, **_kw):
        assert sr == 16000
        given.append(frame_numbers(audio, module.MIC_GAIN))

    module.bus.on("lock.heard", heard)
    try:
        transcribed = run(module, monkeypatch, emitted=events, begun=begun,
                          events=("transcript.ready", "transcript.heard", "listener.state", "listener.wake", "listener.follow_up"),
                          **how)
    finally:
        module.bus.off("lock.heard", heard)
    return transcribed, given, events


LOCKED = (0, "lock.state", {"locked": True})


def test_locked_the_wake_phrase_is_said_on_the_bus_and_nothing_that_follows_it_is_recorded(listener_module, monkeypatch, capsys):
    """Locked, the phrase is a sign of somebody and no more: the lock's page comes up at it and she asks for
    what opens her (aura/boot/lock.py). Until 14 December what followed the phrase was recorded and given to
    the lock: on the Orin NX the phrase's end and two seconds of the room were compared with the user's
    voice and refused, before she had asked for anything."""
    said = frames_between(21, 120)          # in the same breath as the phrase, and on
    begun = []
    transcribed, given, events = for_the_lock(listener_module, monkeypatch, frames=400, wake_at={20}, speech=said, begun=begun,
                                              said_on_the_bus=[LOCKED], whisper_says=[("Unlock yourself.", -0.2, 0.1)])
    assert transcribed == [] and begun == [], "nothing said to her locked is written down, or begun on in its silence"
    assert given == [], "and nothing is the lock's until it listens"
    assert events.count(("listener.wake", None)) == 1, "the wake phrase is said on the bus: it brings the lock's page up"
    assert ("listener.state", "listening") not in events and "Recording started" not in capsys.readouterr().out


def test_locked_what_is_said_once_the_lock_listens_goes_to_it_and_is_not_transcribed(listener_module, monkeypatch, capsys):
    said = frames_between(60, 120)
    begun = []
    transcribed, given, events = for_the_lock(listener_module, monkeypatch, frames=250, speech=said, begun=begun,
                                              said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})],
                                              whisper_says=[("Unlock yourself.", -0.2, 0.1)])
    assert transcribed == [] and begun == [], "nothing said to her locked is written down, or begun on in its silence"
    assert len(given) == 1 and said <= set(given[0]), "the lock is given the recording whole"
    assert not any(name.startswith("transcript.") for name, _ in events), "and nothing is answered or shown"
    assert "[listener] The recording goes to the lock, and is not transcribed" in capsys.readouterr().out


def test_opened_by_the_passcode_while_a_recording_for_the_lock_is_made_her_greeting_is_not_stopped(
        listener_module, monkeypatch, capsys):
    """The Orin NX, 26 December, 15:18: the lock asked for a sentence, a quiet recording began while the
    passcode was typed, the passcode opened her, and her greeting was stopped 24 ms in as a barge-in."""
    said = frames_between(60, 200)
    emitted, given = [], []
    module = listener_module
    def heard(audio=None, **_kw):
        given.append(frame_numbers(audio, module.MIC_GAIN))

    module.bus.on("lock.heard", heard)
    try:
        run(module, monkeypatch, frames=300, speech=said, emitted=emitted, events=EVENTS,
            said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True}),
                             (100, "lock.listen", {"on": False}), (100, "lock.state", {"locked": False})],
            she_says=[(101, 140, True)])
    finally:
        module.bus.off("lock.heard", heard)
    assert "bargein" not in [name for name, _ in emitted], "her greeting is not stopped"
    assert given == [], "what was recorded for the lock is nobody's once she is open"
    assert "She was opened while a recording for the lock was made" in capsys.readouterr().out


def test_a_recording_for_the_lock_while_she_stays_locked_still_stops_what_she_says(listener_module, monkeypatch):
    """Locked, a line of hers that begins over the user is stopped, as before."""
    emitted = []
    run(listener_module, monkeypatch, frames=300, speech=frames_between(60, 200), emitted=emitted, events=EVENTS,
        said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})], she_says=[(101, 140, False)])
    assert [name for name, _ in emitted].count("bargein") == 1


def test_with_the_lock_the_wake_phrase_wakes_her_she_asks_and_only_what_is_said_after_that_is_compared(
        listener_module, monkeypatch, tmp_path, capsys):
    """The listener and the lock (aura/boot/lock.py) on one bus, in the order the Orin NX's log had on
    14 December, 19:00: told to sleep, locked; the wake phrase; and the user going on in the same breath.
    Then: she asks, and the sentence said after her asking opens her."""
    module = listener_module
    for name in ("boot.lock", "boot.passcode", "boot.reset"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    locks = importlib.import_module("boot.lock")
    engine = sys.modules["boot.conversation_engine"]
    assert locks.bus is module.bus
    with module.bus._lock:          # the lock asks the bus for a dozen things: they are taken off it again below
        asked_before = {event: list(handlers) for event, handlers in module.bus._subs.items()}
    monkeypatch.setattr(locks, "LOOKS_EVERY_S", 3600.0)
    monkeypatch.setattr(locks, "state", types.SimpleNamespace(active_user_name=""))
    same_breath, sentence = frames_between(41, 90), frames_between(200, 280)
    compared = []

    class Voices:
        """Stands in for the voice she learned: what is said after she has asked is her owner's."""
        is_first_boot = staticmethod(lambda: False)
        warm_up = staticmethod(lambda: 0.1)

        @staticmethod
        def compare(audio, rate=16000):
            compared.append(frame_numbers(audio, module.MIC_GAIN))
            hers = min(compared[-1]) > 130
            return types.SimpleNamespace(user_id="u1" if hers else None, score=0.91 if hers else 0.65, speech_s=len(audio) / rate)

    class Speaker:
        """Says on the bus that she speaks as the app's speaker does: before enqueue() returns."""
        said = []

        def enqueue(self, text):
            self.said.append(text)
            module.bus.emit("tts.started")

        is_playing = staticmethod(lambda: False)
        interrupt = staticmethod(lambda: None)

    passcode = sys.modules["boot.passcode"].Passcode(tmp_path / "passcode.json", rounds=1000)
    passcode.set("271828")
    kept = locks.Kept(tmp_path / "lock.json")
    kept.enabled = True
    reset = sys.modules["boot.reset"].Reset(tmp_path, types.SimpleNamespace(), restart=lambda: None)
    lock = locks.Lock(Voices(), passcode, kept, reset)
    module.bus.on("the app has started", lambda **_kw: lock.start(Speaker()))
    try:
        transcribed, given, events = for_the_lock(
            module, monkeypatch, frames=400, wake_at={40}, speech=same_breath | sentence,
            said_on_the_bus=[(0, "the app has started", {}),            # locked, and she asks at once (the start's lock)
                             (2, "security.code", {"code": "271828"}),  # opened
                             (3, "tts.finished", {}),
                             (5, "sleep.begin", {}),                    # told to sleep: locked, the page down
                             (130, "tts.finished", {})])                # what she says at the phrase (frame 40) is said
        out = capsys.readouterr().out
        assert [text in engine.WOKEN_ASKS for text in Speaker.said] == [False, True], "she asked at the phrase, once"
        assert len(compared) == 1 and sentence <= set(compared[0]) and min(compared[0]) > 130, \
            "only what was said after she had asked: neither the phrase nor what was said in the same breath"
        assert given == compared and transcribed == []
        assert not lock.locked and "Not the voice she learned" not in out
        assert out.index("[lock] She says (woken_ask)") < out.index("[lock] Opened by her voice")
        assert events.count(("listener.wake", None)) == 1
    finally:
        lock.stop()
        with module.bus._lock:
            module.bus._subs.clear()
            module.bus._subs.update(asked_before)


def test_locked_without_the_wake_phrase_nothing_is_recorded_until_the_lock_listens(listener_module, monkeypatch):
    assert for_the_lock(listener_module, monkeypatch, frames=200, speech=frames_between(20, 80),
                        said_on_the_bus=[LOCKED])[1] == []


def test_while_the_lock_listens_what_is_said_needs_no_wake_phrase(listener_module, monkeypatch):
    first, second = frames_between(40, 100), frames_between(600, 660)
    transcribed, given, events = for_the_lock(
        listener_module, monkeypatch, frames=800, speech=first | second,
        said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})])
    assert transcribed == [] and len(given) == 2, "for as long as it listens: the second came 16 s after the first"
    assert first <= set(given[0]) and second <= set(given[1])
    assert ("listener.wake", None) not in events


def test_when_the_lock_no_longer_listens_it_takes_the_wake_phrase_again(listener_module, monkeypatch):
    """The lock's page went down with nobody there: what is said in the room is nobody's."""
    transcribed, given, events = for_the_lock(
        listener_module, monkeypatch, frames=400, speech=frames_between(40, 100) | frames_between(250, 310),
        said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True}), (150, "lock.listen", {"on": False})])
    assert len(given) == 1 and min(given[0]) < 100
    assert [state for name, state in events if name == "listener.state"][-1] == "waiting"


def test_opened_what_is_said_is_transcribed_and_answered_again(listener_module, monkeypatch):
    question = frames_between(300, 360)
    transcribed, given, events = for_the_lock(
        listener_module, monkeypatch, frames=500, wake_at={280}, speech=frames_between(40, 100) | question,
        said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True}),
                         (150, "lock.listen", {"on": False}), (150, "lock.state", {"locked": False})],
        whisper_says=[("Who is the plumber?", -0.2, 0.1)])
    assert len(given) == 1 and len(transcribed) == 1 and question <= set(transcribed[0])
    assert ("transcript.ready", "Who is the plumber?") in events


def test_the_sentence_that_opens_her_is_not_left_for_whisper(listener_module, monkeypatch):
    """The lock opens her from inside "lock.heard", so she is open by the time the recording would be
    transcribed: it was the key, and is not answered."""
    module = listener_module
    opens = lambda **_kw: (module.bus.emit("lock.listen", on=False), module.bus.emit("lock.state", locked=False))
    module.bus.on("lock.heard", opens)
    try:
        transcribed, given, events = for_the_lock(module, monkeypatch, frames=300, speech=frames_between(40, 100),
                                                  said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})],
                                                  whisper_says=[("It's me, open up.", -0.2, 0.1)])
    finally:
        module.bus.off("lock.heard", opens)
    assert len(given) == 1 and transcribed == []
    assert not any(name.startswith("transcript.") for name, _ in events)


def test_her_own_voice_is_not_given_to_the_lock(listener_module, monkeypatch):
    """She says what opens her while the lock listens already."""
    asks = (10, 80, False)
    transcribed, given, events = for_the_lock(
        listener_module, monkeypatch, frames=400, speech=frames_between(10, 80) | frames_between(200, 260),
        she_says=[asks], said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})])
    assert len(given) == 1 and min(given[0]) > 80, "only what was said after her"
    assert frames_between(200, 260) <= set(given[0])


def test_a_noise_too_short_to_be_a_word_is_not_given_to_the_lock(listener_module, monkeypatch):
    assert for_the_lock(listener_module, monkeypatch, frames=200, speech=frames_between(40, 44),
                        said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})])[1] == []


def test_locked_what_she_said_last_is_not_replied_to(listener_module, monkeypatch):
    """She says that she goes to sleep, and is locked: the five seconds after an answer are not open."""
    transcribed, given, events = for_the_lock(
        listener_module, monkeypatch, frames=400, speech=frames_between(120, 180),
        she_says=[(10, 80, True)], said_on_the_bus=[(85, "lock.state", {"locked": True})])
    assert transcribed == [] and given == [] and ("listener.follow_up", True) not in events


def test_muted_nothing_is_given_to_the_lock(listener_module, monkeypatch):
    assert for_the_lock(listener_module, monkeypatch, frames=200, speech=frames_between(40, 100), muted=frames_between(0, 199),
                        said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})])[1] == []


def test_once_the_lock_has_ended_the_mute_what_is_said_is_given_to_it(listener_module, monkeypatch):
    """A device that fell asleep muted: at a tap the lock says that the mute is over, and then that it
    listens (aura/boot/lock.py, "Somebody at the lock ends the mute"). What was said before is not kept."""
    before, after = frames_between(10, 30), frames_between(70, 130)
    transcribed, given, _ = for_the_lock(
        listener_module, monkeypatch, frames=300, speech=before | after, muted=frames_between(0, 49),
        said_on_the_bus=[LOCKED, (50, "mute.toggled", {"muted": False}), (50, "lock.listen", {"on": True})])
    assert transcribed == [] and len(given) == 1
    assert after <= set(given[0]) and not before & set(given[0])


def test_the_lock_can_listen_while_she_is_open_to_learn_a_voice(listener_module, monkeypatch):
    """The Security page: what is told her to learn the voice from needs no wake phrase and is not answered."""
    transcribed, given, events = for_the_lock(
        listener_module, monkeypatch, frames=300, speech=frames_between(40, 100),
        said_on_the_bus=[(5, "lock.listen", {"on": True})], whisper_says=[("I had porridge.", -0.2, 0.1)])
    assert transcribed == [] and len(given) == 1


def test_while_a_voice_is_learned_what_is_short_is_written_down_for_the_lock_and_for_nobody_else(listener_module, monkeypatch, capsys):
    """So that "can you repeat that" is not taken for something told her. A longer recording is a
    sample of the voice and is not transcribed: on the board that is 1.7 s the next ask does not wait."""
    module = listener_module
    words = []
    module.bus.on("lock.heard", lambda text="", **_kw: words.append(text))
    try:
        short, long = frames_between(40, 90), frames_between(300, 500)      # 1.6 s and 6.4 s
        begun = []
        transcribed, given, events = for_the_lock(
            module, monkeypatch, frames=700, speech=short | long, begun=begun,
            said_on_the_bus=[(5, "lock.listen", {"on": True, "words": True})],
            whisper_says=[("Can you repeat that?", -0.2, 0.1)])
    finally:
        module.bus.clear("lock.heard")
    assert len(given) == 2 and words == ["Can you repeat that?", ""]
    assert len(transcribed) == 1 and short <= set(transcribed[0]), "Whisper was given the short one, whole, and not the long one"
    assert begun == [], "and was begun on neither in its silence: it is not known then how long a recording will be"
    assert not any(name.startswith("transcript.") for name, _ in events), "nobody but the lock is told, and nothing is answered"
    log = capsys.readouterr().out
    assert "repeat that" not in log and "[listener] The recording goes to the lock, with its words" in log


def test_locked_nothing_is_written_down_even_when_the_lock_asked_for_words(listener_module, monkeypatch):
    transcribed, given, _ = for_the_lock(
        listener_module, monkeypatch, frames=300, speech=frames_between(40, 90),
        said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True, "words": True})],
        whisper_says=[("Open up.", -0.2, 0.1)])
    assert transcribed == [] and len(given) == 1


# --- A reply with no wake phrase is answered only in her owner's voice -------------------------
#
# The user, 15 December: friends talking in the room were recorded in the five seconds after her
# answer and answered, each answer opening the next five, for minutes. With a voice learned, the lock
# says whose a reply is before it is written down (aura/boot/lock.py, `is_hers("reply", ...)`): it is asked
# in the silence that may be the reply's end, where Whisper is begun otherwise, and Whisper follows it.

class Owner:
    """Stands in for the lock: whether she has learned a voice, which things said are held to it
    ("wake", "question", "reply"), and what it says of each of those in turn (True: his; False: another's;
    None: too little speech to tell). `asked` has what it was given of them, as frame numbers, and `of`
    which thing each was; `beside` has what it was asked of the others, for the log alone."""

    gain = 1.0          # the app's, with which the frames' numbers are read back

    def __init__(self, learned=True, says=(True,), holds=("reply",)):
        self.learned, self.says, self.held = learned, list(says), set(holds)
        self.asked, self.of, self.beside = [], [], []

    def tells_voices_apart(self):
        return self.learned

    def holds(self, what):
        return self.learned and what in self.held

    def is_hers(self, what, audio, sr):
        assert sr == 16000
        if what not in self.held:
            self.beside.append((what, frame_numbers(audio, self.gain)))
            return True
        self.of.append(what)
        self.asked.append(frame_numbers(audio, self.gain))
        said = self.says.pop(0)
        if isinstance(said, Exception):
            raise said
        return said


def the_reply(module):
    open_at = first_heard_after_her(module)
    return frames_between(open_at + 20, open_at + 70)


def test_a_reply_whisper_is_unsure_of_is_not_answered_and_the_reply_may_still_come(listener_module, monkeypatch, capsys):
    """As a noise in the five seconds: it is not passed on, and what he says after it still is. After the
    wake phrase the same transcript is answered."""
    module = listener_module
    open_at = first_heard_after_her(module)
    noise, reply = frames_between(open_at + 10, open_at + 25), frames_between(open_at + 80, open_at + 130)
    emitted = []
    recordings = run(module, monkeypatch, frames=500, speech=noise | reply, she_says=[ANSWER],
                     whisper_says=[("Vegas, Pickups.", -0.87, 0.05), ("The tall one.", -0.3, 0.02)], emitted=emitted,
                     events=FOLLOW_UP)
    assert len(recordings) == 2
    assert [event for event in emitted if event[0] in ("listener.follow_up", "transcript.ready")] == [
        ("listener.follow_up", True), ("listener.follow_up", False), ("transcript.ready", "The tall one.")]
    assert "[listener] Rejected (Whisper was not sure enough of a reply with no wake phrase: log_prob=-0.87, under -0.7)" \
        in capsys.readouterr().out
    # ... and after the wake phrase
    emitted = []
    run(module, monkeypatch, frames=200, speech=frames_between(40, 80), wake_at=[20],
        whisper_says=[("Vegas, Pickups.", -0.87, 0.05)], emitted=emitted)
    assert ("transcript.ready", "Vegas, Pickups.") in emitted


@pytest.mark.parametrize("says", [True, None])
def test_a_reply_in_her_owners_voice_that_whisper_is_unsure_of_is_not_answered_either(listener_module, monkeypatch, says):
    """With a voice learned (the lock is asked first) and with none: the bar is of the transcript."""
    module, emitted = listener_module, []
    run(module, monkeypatch, frames=400, speech=the_reply(module), she_says=[ANSWER],
        her_owner=Owner(says=[True]) if says else None, whisper_says=[("Can you make oil free key?", -0.75, 0.02)],
        emitted=emitted, events=FOLLOW_UP)
    assert not [event for event in emitted if event[0] == "transcript.ready"]


def test_a_reply_in_her_owners_voice_is_answered_as_before(listener_module, monkeypatch):
    module, owner, emitted, begun = listener_module, Owner(says=[True]), [], []
    assert module.MIC_GAIN == Owner.gain, "the stand-in reads the frames' numbers back with it"
    [recording] = run(module, monkeypatch, frames=400, speech=the_reply(module), she_says=[ANSWER], her_owner=owner,
                      whisper_says=[("And the electrician?", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP, begun=begun)
    assert the_reply(module) <= set(recording)
    assert owner.asked == [recording], "the lock is given the recording Whisper is then given, once"
    assert begun == [recording] and recording[-1] - max(the_reply(module)) < 0.5 * 16000 / FRAME, \
        "and is asked in the silence that may be its end, as Whisper is begun otherwise: his reply waits for that and no more"
    assert emitted == [
        ("listener.state", "waiting"),
        ("listener.follow_up", True),
        ("listener.state", "listening"), ("listener.vad", True), ("listener.vad", False),
        ("listener.state", "transcribing"),
        ("listener.follow_up", False), ("transcript.ready", "And the electrician?"),
        ("listener.state", "waiting"),
    ]


def test_a_reply_in_another_voice_is_not_written_down_or_answered_and_the_wake_phrase_is_needed_again(
        listener_module, monkeypatch, capsys):
    module, owner, emitted, begun = listener_module, Owner(says=[False]), [], []
    open_at = first_heard_after_her(module)
    theirs, and_more = frames_between(open_at + 10, open_at + 50), frames_between(open_at + 90, open_at + 130)
    assert max(and_more) < last_inside_the_window(module), "the second thing is said inside her five seconds too"
    assert run(module, monkeypatch, frames=500, speech=theirs | and_more, she_says=[ANSWER], her_owner=owner,
               whisper_says=[("We are done with the show.", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP, begun=begun) == []
    assert len(begun) == 1, "the lock was asked in its silence; Whisper was given nothing of it, at any moment"
    assert len(owner.asked) == 1 and theirs <= set(owner.asked[0]), "and what the room said next was not recorded"
    assert emitted == [
        ("listener.state", "waiting"),
        ("listener.follow_up", True),
        ("listener.state", "listening"), ("listener.vad", True), ("listener.vad", False),
        ("listener.state", "transcribing"),
        ("listener.follow_up", False),
        ("listener.state", "waiting"),
    ]
    log = capsys.readouterr().out
    assert "[listener] The reply is not transcribed and not answered, and from here the wake phrase is needed" in log
    assert "show" not in log
    # ... and the wake phrase is anybody's: what follows it is answered, and nobody is asked whose it is
    owner = Owner(says=[False])
    question = frames_between(open_at + 120, open_at + 170)
    recordings = run(module, monkeypatch, frames=600, speech=theirs | question, wake_at={open_at + 100}, she_says=[ANSWER],
                     her_owner=owner, whisper_says=[("What time is it?", -0.2, 0.0)])
    assert len(recordings) == 1 and question <= set(recordings[0]) and len(owner.asked) == 1


def test_too_little_speech_to_tell_is_not_answered_and_the_reply_may_still_come(listener_module, monkeypatch, capsys):
    """A word, a door: the lock cannot say whose it was. As after a noise, the five seconds run on."""
    module, owner, emitted = listener_module, Owner(says=[None, True]), []
    open_at = first_heard_after_her(module)
    a_word, reply = frames_between(open_at + 10, open_at + 25), frames_between(open_at + 80, open_at + 130)
    [recording] = run(module, monkeypatch, frames=500, speech=a_word | reply, she_says=[ANSWER], her_owner=owner,
                      whisper_says=[("What about Friday?", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP)
    assert reply <= set(recording) and len(owner.asked) == 2
    assert [event for event in emitted if event[0] in ("listener.follow_up", "transcript.ready")] == [
        ("listener.follow_up", True), ("listener.follow_up", False), ("transcript.ready", "What about Friday?")]
    assert "[listener] The reply is not transcribed and not answered; one that holds more speech still may be" \
        in capsys.readouterr().out


def test_a_reply_with_a_pause_in_it_is_asked_about_whole(listener_module, monkeypatch, capsys):
    """What the lock makes of the first half is dropped, as what Whisper makes of it is: the reply went on.
    (The stand-in for Whisper's thread does nothing with work that is dropped.)"""
    module = listener_module
    open_at = first_heard_after_her(module)
    pause = int(0.6 * 16000 / FRAME)                # longer than Whisper waits, shorter than ends a recording
    first, second = frames_between(open_at + 20, open_at + 50), frames_between(open_at + 51 + pause, open_at + 100)
    for his in (True, False):
        owner, begun = Owner(says=[his]), []
        recordings = run(module, monkeypatch, frames=500, speech=first | second, she_says=[ANSWER], her_owner=owner,
                         whisper_says=[("And the electrician?", -0.2, 0.0)], begun=begun)
        assert len(begun) == 2 and not second & set(begun[0]), "begun in the pause, and again in the silence at its end"
        assert owner.asked == [begun[1]] and first | second <= set(begun[1]), "it is the whole reply that is his or is not"
        assert recordings == ([begun[1]] if his else [])
        assert "[listener] The speaker went on after" in capsys.readouterr().out


def test_the_lock_is_asked_on_whispers_thread_and_the_microphone_is_read_meanwhile(listener_module, monkeypatch):
    module, emitted = listener_module, []
    on = []

    class OnWhichThread(Owner):
        def is_hers(self, what, audio, sr):
            on.append(threading.current_thread().name)
            return super().is_hers(what, audio, sr)

    reply = the_reply(module)
    [recording] = run(module, monkeypatch, frames=400, speech=reply, she_says=[ANSWER], her_owner=OnWhichThread(says=[True]),
                      whisper_says=[("And the electrician?", -0.2, 0.0)], emitted=emitted, events=("transcript.ready",),
                      whisper_thread=True, whisper_works_until_frame=max(reply) + 20)
    assert len(on) == 1 and on[0].startswith("listener-whisper") and reply <= set(recording)
    assert emitted == [("transcript.ready", "And the electrician?")]


def test_a_reply_cut_off_at_the_longest_a_recording_may_be_is_asked_about_then(listener_module, monkeypatch):
    """No silence in it, so nothing was begun: the lock is asked when the recording is over."""
    module, owner, begun = listener_module, Owner(says=[False]), []
    open_at = first_heard_after_her(module)
    most = module.MAX_RECORD_S
    long = frames_between(open_at + 20, open_at + 20 + int((most + 1) * 16000 / FRAME))
    assert run(module, monkeypatch, frames=open_at + int((most + 7) * 16000 / FRAME), speech=long, she_says=[ANSWER],
               her_owner=owner, begun=begun, whisper_says=[("On and on.", -0.2, 0.0)]) == []
    assert begun == [] and len(owner.asked) == 1 and len(owner.asked[0]) >= most * 16000 / FRAME - 1


def test_a_device_that_has_learned_no_voice_takes_anybodys_reply(listener_module, monkeypatch):
    module, owner, begun = listener_module, Owner(learned=False), []
    [recording] = run(module, monkeypatch, frames=400, speech=the_reply(module), she_says=[ANSWER], her_owner=owner,
                      whisper_says=[("And the electrician?", -0.2, 0.0)], begun=begun)
    assert the_reply(module) <= set(recording) and owner.asked == []
    assert len(begun) == 1, "and Whisper is begun on it in its silence, as it was"


def test_where_only_a_reply_is_held_to_his_voice_the_wake_phrase_is_anybodys(listener_module, monkeypatch):
    owner = Owner(says=[])
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(60, 110), her_owner=owner)
    assert frames_between(60, 110) <= set(recording) and owner.asked == []


def test_what_is_no_speech_at_all_is_not_asked_about(listener_module, monkeypatch, capsys):
    """Three frames of sound: too short for Whisper, and nothing to compare a voice with."""
    module, owner = listener_module, Owner(says=[True])
    open_at = first_heard_after_her(module)
    click, reply = frames_between(open_at + 10, open_at + 12), frames_between(open_at + 80, open_at + 130)
    [recording] = run(module, monkeypatch, frames=500, speech=click | reply, she_says=[ANSWER], her_owner=owner)
    assert reply <= set(recording) and len(owner.asked) == 1 and reply <= set(owner.asked[0])
    assert "[listener] Rejected (too short)" in capsys.readouterr().out


def test_a_reply_that_cannot_be_asked_about_is_not_answered(listener_module, monkeypatch, capsys):
    owner = Owner(says=[RuntimeError("no model")])
    assert run(listener_module, monkeypatch, frames=400, speech=the_reply(listener_module), she_says=[ANSWER],
               her_owner=owner, whisper_says=[("And the electrician?", -0.2, 0.0)]) == []
    assert "[listener] Whose voice a reply was could not be asked: RuntimeError: no model" in capsys.readouterr().out


def test_locked_a_recording_is_the_locks_and_is_not_asked_about_as_a_reply(listener_module, monkeypatch):
    owner = Owner(says=[])
    transcribed, given, _ = for_the_lock(listener_module, monkeypatch, frames=300, speech=frames_between(40, 90),
                                         said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})], her_owner=owner)
    assert transcribed == [] and len(given) == 1 and owner.asked == []


# --- The wake phrase and what follows it, held to her owner's voice or noted for the log -------
#
# The user, 15 December: a television's "hey mark" was taken for the phrase, the lock's page came up
# and she spoke. So the lock is asked of the phrase itself and of what follows it, as it is of a reply
# (aura/boot/lock.py, `is_hers`), each with a switch there. Not held, it is asked all the same, beside,
# and nothing waits for it: the log then has the score of everything said to her.

WAKE = 60                                       # the frame the wake word reports the phrase in
THE_PHRASE = frames_between(35, 57)             # said, as loud frames
QUESTION = frames_between(100, 150)             # a second and a half later


def the_phrase_as_given(module, reported=WAKE):
    """The frames the lock is given for the phrase: the last PHRASE_FRAMES up to the report."""
    return list(range(reported - module.PHRASE_FRAMES + 1, reported + 1))


def test_not_held_the_lock_is_asked_of_the_phrase_and_the_question_and_everything_is_as_it_was(listener_module, monkeypatch):
    module = listener_module
    how = dict(frames=300, wake_at={WAKE}, speech=THE_PHRASE | QUESTION, whisper_says=[("Who is the plumber?", -0.2, 0.0)],
               events=FOLLOW_UP)
    without, emitted, begun_without, begun = [], [], [], []
    plain = run(module, monkeypatch, emitted=without, begun=begun_without, **how)
    owner = Owner(says=[], holds=())
    [recording] = run(module, monkeypatch, emitted=emitted, begun=begun, her_owner=owner, **how)
    assert [recording] == plain and emitted == without and begun == begun_without == [recording], \
        "what is recorded, written down, said on the bus and begun in the silence is what it is with no lock to ask"
    assert owner.asked == [] and [what for what, _ in owner.beside] == ["wake", "question"]
    assert owner.beside[0][1] == the_phrase_as_given(module), "the phrase: what was heard up to its report"
    whole = owner.beside[1][1]
    assert whole == sorted(set(whole)), "the question with the phrase before it, and no frame twice"
    assert set(the_phrase_as_given(module)) | QUESTION <= set(whole)
    assert set(recording) <= set(whole) and min(recording) > min(whole), "Whisper is given the question alone"


def test_not_held_a_reply_is_noted_too_and_whisper_does_not_wait_for_it(listener_module, monkeypatch):
    module, owner, begun = listener_module, Owner(says=[], holds=()), []
    [recording] = run(module, monkeypatch, frames=400, speech=the_reply(module), she_says=[ANSWER], her_owner=owner,
                      whisper_says=[("And the electrician?", -0.2, 0.0)], begun=begun)
    assert begun == [recording], "Whisper is begun on it in its silence, with nobody asked first"
    assert [what for what, _ in owner.beside] == ["reply"] and the_reply(module) <= set(owner.beside[0][1])


def test_what_is_noted_is_asked_on_a_thread_of_its_own_and_nothing_waits_for_the_answer(listener_module, monkeypatch):
    module, emitted, on = listener_module, [], []
    answered = threading.Event()
    module.bus.on("transcript.ready", lambda **_kw: answered.set())

    class Slow(Owner):
        def is_hers(self, what, audio, sr):
            # The lock is slow: it says nothing until the question has gone on to be answered.
            on.append((what, threading.current_thread().name, answered.wait(timeout=5)))
            return super().is_hers(what, audio, sr)

    try:
        [recording] = run(module, monkeypatch, frames=300, wake_at={WAKE}, speech=THE_PHRASE | QUESTION, emitted=emitted,
                          her_owner=Slow(says=[], holds=()), whisper_says=[("Who is the plumber?", -0.2, 0.0)],
                          events=("listener.wake", "transcript.ready"), beside_thread=True)
    finally:
        module.bus.clear("transcript.ready")
    assert emitted == [("listener.wake", None), ("transcript.ready", "Who is the plumber?")]
    assert [what for what, _, _ in on] == ["wake", "question"]
    assert all(thread.startswith("listener-voice") and waited_out for _, thread, waited_out in on), \
        "the wake and the answer did not wait for the lock"


def test_a_device_that_has_learned_no_voice_asks_nothing_of_the_phrase_or_the_question(listener_module, monkeypatch):
    owner = Owner(learned=False, says=[], holds=("wake", "question", "reply"))
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={WAKE}, speech=THE_PHRASE | QUESTION, her_owner=owner)
    assert QUESTION <= set(recording) and owner.asked == [] and owner.beside == []


def test_held_the_phrase_in_his_voice_wakes_her_as_it_did(listener_module, monkeypatch):
    module, emitted, on = listener_module, [], []

    class OnWhichThread(Owner):
        def is_hers(self, what, audio, sr):
            on.append((what, threading.current_thread().name))
            return super().is_hers(what, audio, sr)

    owner = OnWhichThread(says=[True], holds=("wake",))
    [recording] = run(module, monkeypatch, frames=300, wake_at={WAKE}, speech=THE_PHRASE | QUESTION, her_owner=owner,
                      whisper_says=[("Who is the plumber?", -0.2, 0.0)], emitted=emitted,
                      events=("listener.wake", "transcript.ready"))
    assert QUESTION <= set(recording)
    assert emitted == [("listener.wake", None), ("transcript.ready", "Who is the plumber?")]
    assert owner.of == ["wake"] and owner.asked == [the_phrase_as_given(module)]
    assert on[0] == ("wake", threading.current_thread().name), "asked where the microphone is read: the wake waits for it"
    assert [what for what, _ in owner.beside] == ["question"]


def test_held_the_phrase_in_another_voice_comes_to_nothing_and_his_next_one_wakes_her(listener_module, monkeypatch, capsys):
    """The television's: no wake on the bus, so nobody is woken, greeted or shown a lit ring, and what
    is said after it is not recorded. Then his."""
    module, emitted = listener_module, []
    theirs, his = frames_between(70, 120), frames_between(300, 350)
    owner = Owner(says=[False, True], holds=("wake",))
    recordings = run(module, monkeypatch, frames=500, wake_at={WAKE, 280}, speech=THE_PHRASE | theirs | his, her_owner=owner,
                     whisper_says=[("Who is the plumber?", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP)
    assert len(recordings) == 1 and his <= set(recordings[0]) and not theirs & set(recordings[0])
    assert emitted == [
        ("listener.state", "waiting"),
        ("listener.state", "listening"), ("listener.wake", None),
        ("listener.state", "listening"), ("listener.vad", True), ("listener.vad", False),
        ("listener.state", "transcribing"), ("transcript.ready", "Who is the plumber?"),
        ("listener.state", "waiting"),
    ]
    assert owner.asked == [the_phrase_as_given(module), the_phrase_as_given(module, 280)]
    assert capsys.readouterr().out.count("[listener] The wake phrase was not said in her owner's voice: nothing comes of it") == 1


@pytest.mark.parametrize("says, why", [(None, "too little speech to tell by"), (RuntimeError("no model"), "the lock cannot say")])
def test_held_a_phrase_the_lock_cannot_tell_of_wakes_her_all_the_same(listener_module, monkeypatch, capsys, says, why):
    """A fault of the model costs the gate and not her hearing: the wake word heard the phrase."""
    owner, emitted = Owner(says=[says], holds=("wake",)), []
    [recording] = run(listener_module, monkeypatch, frames=300, wake_at={WAKE}, speech=THE_PHRASE | QUESTION, her_owner=owner,
                      emitted=emitted, events=("listener.wake",))
    assert QUESTION <= set(recording) and emitted == [("listener.wake", None)], why
    assert ("[listener] Whose voice the wake phrase was could not be asked: RuntimeError: no model"
            in capsys.readouterr().out) is isinstance(says, Exception)


@pytest.mark.parametrize("his", [True, False])
def test_held_locked_the_phrase_brings_the_locks_page_up_only_in_his_voice(listener_module, monkeypatch, his):
    owner = Owner(says=[his], holds=("wake",))
    transcribed, given, events = for_the_lock(listener_module, monkeypatch, frames=300, wake_at={WAKE},
                                              speech=THE_PHRASE | QUESTION, said_on_the_bus=[LOCKED], her_owner=owner)
    assert transcribed == [] and given == [] and owner.of == ["wake"]
    assert events.count(("listener.wake", None)) == (1 if his else 0)


def test_her_own_voice_is_not_in_what_the_lock_is_given_for_the_phrase(listener_module, monkeypatch):
    """A phrase said as soon as she has stopped: the lock gets what was heard since, and nothing of her."""
    module = listener_module
    heard_again = first_heard_after_her(module)
    reported = heard_again + 20
    owner = Owner(says=[True], holds=("wake",))
    run(module, monkeypatch, frames=300, wake_at={reported}, speech=frames_between(ANSWER[0], ANSWER[1]) | frames_between(
        heard_again, reported - 2), she_says=[(ANSWER[0], ANSWER[1], False)], her_owner=owner)
    assert owner.asked == [list(range(heard_again, reported + 1))]


def test_held_the_phrase_in_another_voice_where_none_was_needed_does_not_end_his_five_seconds(listener_module, monkeypatch):
    """Reported before anything was recorded (said softly), and in the middle of a recording: either way
    it opens nothing, and his reply after it is still answered with no phrase."""
    module = listener_module
    open_at = first_heard_after_her(module)
    reported = open_at + 46
    reply = frames_between(reported + 30, reported + 80)
    assert max(reply) < last_inside_the_window(module)
    for phrase in (set(), frames_between(open_at + 20, open_at + 45)):
        owner, emitted = Owner(says=[False, True], holds=("wake", "reply")), []
        recordings = run(module, monkeypatch, frames=500, speech=phrase | reply, wake_at={reported}, she_says=[ANSWER],
                         her_owner=owner, whisper_says=[("And the electrician?", -0.2, 0.0)], emitted=emitted,
                         events=("listener.wake", "listener.follow_up", "transcript.ready"))
        assert owner.of == ["wake", "reply"] and len(recordings) == 1 and reply <= set(recordings[0])
        assert not phrase & set(recordings[0]), "what was being recorded when the phrase came is dropped with it"
        assert emitted == [("listener.follow_up", True), ("listener.follow_up", False),
                           ("transcript.ready", "And the electrician?")]


def test_held_a_question_in_his_voice_is_answered_and_the_lock_is_asked_before_whisper(listener_module, monkeypatch):
    module, owner, emitted, begun = listener_module, Owner(says=[True], holds=("question",)), [], []
    [recording] = run(module, monkeypatch, frames=300, wake_at={WAKE}, speech=THE_PHRASE | QUESTION, her_owner=owner,
                      whisper_says=[("Who is the plumber?", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP, begun=begun)
    assert QUESTION <= set(recording) and begun == [recording], "asked in the silence that may be its end, as a reply is"
    [given] = owner.asked
    assert owner.of == ["question"] and given == sorted(set(given)), "no frame twice"
    assert set(the_phrase_as_given(module)) | set(recording) == set(given), "the phrase and the question, to tell by"
    assert min(recording) > min(given), "and Whisper the question alone"
    assert emitted == [
        ("listener.state", "waiting"),
        ("listener.state", "listening"), ("listener.wake", None),
        ("listener.state", "listening"), ("listener.vad", True), ("listener.vad", False),
        ("listener.state", "transcribing"), ("transcript.ready", "Who is the plumber?"),
        ("listener.state", "waiting"),
    ]


def test_held_a_question_in_one_breath_with_the_phrase_has_no_frame_of_it_twice(listener_module, monkeypatch):
    module, owner = listener_module, Owner(says=[True], holds=("question",))
    [recording] = run(module, monkeypatch, frames=300, wake_at={WAKE}, speech=frames_between(35, 130), her_owner=owner)
    [given] = owner.asked
    assert given == sorted(set(given)) and set(the_phrase_as_given(module)) | set(recording) == set(given)
    assert set(the_phrase_as_given(module)) & set(recording), "the recording reaches back into the phrase's last frames"


def test_held_a_question_in_another_voice_is_not_written_down_or_answered_and_it_takes_the_phrase_again(
        listener_module, monkeypatch, capsys):
    module, owner, emitted, begun = listener_module, Owner(says=[False], holds=("question",)), [], []
    and_more = frames_between(200, 250)
    assert max(and_more) < WAKE + module.WAKE_WINDOW_S * 16000 / FRAME, "the second thing is said inside the phrase's eight seconds"
    assert run(module, monkeypatch, frames=400, wake_at={WAKE}, speech=THE_PHRASE | QUESTION | and_more, her_owner=owner,
               whisper_says=[("We are done with the show.", -0.2, 0.0)], emitted=emitted, events=FOLLOW_UP, begun=begun) == []
    assert len(begun) == 1 and len(owner.asked) == 1, "the lock was asked once; Whisper was given nothing, at any moment"
    assert emitted == [
        ("listener.state", "waiting"),
        ("listener.state", "listening"), ("listener.wake", None),
        ("listener.state", "listening"), ("listener.vad", True), ("listener.vad", False),
        ("listener.state", "transcribing"),
        ("listener.state", "waiting"),
    ]
    log = capsys.readouterr().out
    assert ("[listener] What followed the wake phrase was not said in her owner's voice: "
            "it is not transcribed and not answered") in log
    assert "show" not in log


@pytest.mark.parametrize("says", [None, RuntimeError("no model")])
def test_held_a_question_the_lock_cannot_tell_of_is_answered(listener_module, monkeypatch, says):
    """"Stop.": too little to tell by. The wake word heard the phrase, and that stands."""
    owner, emitted = Owner(says=[says], holds=("question",)), []
    run(listener_module, monkeypatch, frames=300, wake_at={WAKE}, speech=THE_PHRASE | QUESTION, her_owner=owner,
        whisper_says=[("Who is the plumber?", -0.2, 0.0)], emitted=emitted)
    assert ("transcript.ready", "Who is the plumber?") in emitted


def test_held_or_not_what_no_wake_phrase_opened_is_not_asked_about_as_a_question(listener_module, monkeypatch):
    """The report's page, a question of hers, the wake word switched off: none of them followed the phrase."""
    said = frames_between(40, 100)
    for how in (dict(report_at=10), dict(conversation_until_frame=120), dict(wake_word_on=False)):
        owner = Owner(says=[], holds=("question",))
        run(listener_module, monkeypatch, frames=250, speech=said, her_owner=owner, **how)
        assert owner.asked == [] and owner.beside == [], how


# --- A thing said in another voice, where it is held to his, is said on the bus ------------------
#
# She says nothing to whoever it was, and nothing is shown that was not shown before (the room's talk is
# what the setting is there to end). "listener.not_his" is there for a sign on the face, should one be wanted.

def not_his(module, monkeypatch, **how):
    said = []
    module.bus.on("listener.not_his", lambda what=None, **_kw: said.append(what))
    try:
        run(module, monkeypatch, **how)
    finally:
        module.bus.clear("listener.not_his")
    return said


def test_held_what_is_said_in_another_voice_is_said_on_the_bus_and_what_is_his_or_cannot_be_told_is_not(
        listener_module, monkeypatch):
    module = listener_module
    after_the_phrase = dict(frames=300, wake_at={WAKE}, speech=THE_PHRASE | QUESTION)
    a_reply = dict(frames=400, speech=the_reply(module), she_says=[ANSWER])
    for holds, how, says, said in ((("wake",), after_the_phrase, False, ["wake"]),
                                   (("question",), after_the_phrase, False, ["question"]),
                                   (("reply",), a_reply, False, ["reply"]),
                                   (("wake",), after_the_phrase, True, []), (("wake",), after_the_phrase, None, []),
                                   (("question",), after_the_phrase, True, []), (("question",), after_the_phrase, None, []),
                                   (("reply",), a_reply, True, []), (("reply",), a_reply, None, []),
                                   ((), after_the_phrase, False, []), ((), a_reply, False, [])):
        owner = Owner(says=[says], holds=holds)
        assert not_his(module, monkeypatch, her_owner=owner, whisper_says=[("Who is the plumber?", -0.2, 0.0)], **how) == said, \
            (holds, says)


# --- A finger on the puck is nobody trying to open her (aura/boot/lock.py) ----------------------
#
# The user at the Orin NX, 17 December, 08:07: he tapped the dark screen to unlock her, and the first thing he
# heard was that it had been too short. The puck is touched where the microphone is: the knock began a
# recording, a tenth of a second of "voice" in 1.2 s, and the lock was given it.

KNOCK = 8           # frames a finger on the puck is loud for: a recording begins at the third of them


def test_the_lock_is_told_for_how_long_a_voice_was_heard_in_what_it_is_given(listener_module, monkeypatch, capsys):
    module, told = listener_module, []
    knock, sentence = frames_between(40, 40 + KNOCK - 1), frames_between(200, 260)
    loud = []
    module.bus.on("lock.heard", lambda voiced_s=None, **_kw: told.append(voiced_s))
    module.bus.on("lock.heard", lambda loudest=None, **_kw: loud.append(loudest))
    try:
        given = for_the_lock(module, monkeypatch, frames=400, speech=knock | sentence,
                             said_on_the_bus=[LOCKED, (5, "lock.listen", {"on": True})])[1]
    finally:
        module.bus.clear("lock.heard")
    assert len(given) == 2 and knock <= set(given[0]) and sentence <= set(given[1])
    confirmed = module.VAD_CONFIRM_FRAMES           # the frames a recording begins with are not counted, as in the log
    assert told == pytest.approx([(len(knock) - confirmed) * FRAME / 16000, (len(sentence) - confirmed) * FRAME / 16000])
    assert told[0] < 0.2 < told[1]
    log = capsys.readouterr().out
    assert f"In it the speech detector heard a voice for {told[0]:.1f} s of" in log, "the same figure as the log's own line"
    assert f"In it the speech detector heard a voice for {told[1]:.1f} s of" in log
    # And how loud its loudest frame was, which is what tells a room's talk from somebody speaking to her.
    assert [f"{level:.4f}" for level in loud] == re.findall(r"\(the loudest frame ([\d.]+)\)", log) and min(loud) > 0


@contextlib.contextmanager
def her_lock(module, monkeypatch, tmp_path, his):
    """The lock (aura/boot/lock.py) on the listener's bus, with a voice learned and a passcode. `his`
    says whether a recording, as frame numbers, is in her owner's voice. Gives the lock, what she said, and
    what was compared; what the lock asked of the bus is taken off it again."""
    for name in ("boot.lock", "boot.passcode", "boot.reset"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    locks = importlib.import_module("boot.lock")
    assert locks.bus is module.bus
    with module.bus._lock:
        asked_before = {event: list(handlers) for event, handlers in module.bus._subs.items()}
    monkeypatch.setattr(locks, "LOOKS_EVERY_S", 3600.0)
    monkeypatch.setattr(locks, "state", types.SimpleNamespace(active_user_name=""))
    compared, said = [], []

    class Voices:
        is_first_boot = staticmethod(lambda: False)
        warm_up = staticmethod(lambda: 0.1)

        @staticmethod
        def compare(audio, rate=16000):
            compared.append(frame_numbers(audio, module.MIC_GAIN))
            hers = his(compared[-1])
            return types.SimpleNamespace(user_id="u1" if hers else None, score=0.91 if hers else 0.2, speech_s=len(audio) / rate)

    class Speaker:
        """Says on the bus that she speaks as the app's speaker does: before enqueue() returns."""

        @staticmethod
        def enqueue(text):
            said.append(text)
            module.bus.emit("tts.started")

        is_playing = staticmethod(lambda: False)
        interrupt = staticmethod(lambda: None)

    passcode = sys.modules["boot.passcode"].Passcode(tmp_path / "passcode.json", rounds=1000)
    passcode.set("271828")
    kept = locks.Kept(tmp_path / "lock.json")
    kept.enabled = True
    reset = sys.modules["boot.reset"].Reset(tmp_path, types.SimpleNamespace(), restart=lambda: None)
    lock = locks.Lock(Voices(), passcode, kept, reset)
    module.bus.on("the app has started", lambda **_kw: lock.start(Speaker()))
    try:
        yield lock, said, compared
    finally:
        lock.stop()
        with module.bus._lock:
            module.bus._subs.clear()
            module.bus._subs.update(asked_before)


ASLEEP = [(0, "the app has started", {}),            # locked, and she asks at once (the start's lock)
          (2, "security.code", {"code": "271828"}),  # opened
          (3, "tts.finished", {}),
          (5, "sleep.begin", {})]                    # told to sleep: locked, the page down


def test_with_the_lock_a_tap_is_answered_at_once_its_knock_is_not_recorded_and_what_is_said_after_opens_her(
        listener_module, monkeypatch, tmp_path, capsys):
    """The listener and the lock on one bus, as on the Orin NX on 17 December at 08:05: asleep and locked,
    a finger on the dark screen. She says that she is locked and what opens her as the tap is said, the
    listener is shut from then, and the knock is in no recording."""
    module, engine = listener_module, None
    tap = 40
    knock, sentence = frames_between(tap, tap + KNOCK - 1), frames_between(200, 280)
    with her_lock(module, monkeypatch, tmp_path, his=lambda frames: True) as (lock, said, compared):
        engine = sys.modules["boot.conversation_engine"]
        transcribed, given, events = for_the_lock(
            module, monkeypatch, frames=400, speech=knock | sentence,
            said_on_the_bus=ASLEEP + [(tap, "screen.touched", {}), (tap, "sleep.wake", {}),     # as the screen says a tap
                                      (130, "tts.finished", {})])                               # her line is said
        out = capsys.readouterr().out
        assert [text in engine.WOKEN_EITHER for text in said] == [False, True], "she said what opens her at the tap, once"
        assert len(compared) == 1 and sentence <= set(compared[0]) and min(compared[0]) > 130, \
            "only what was said after she had asked: nothing of the knock"
        assert given == compared and transcribed == []
        assert not lock.locked and "too little to tell" not in out and "(too_short)" not in out
        assert out.index("[lock] She says (woken_either)") < out.index("[lock] Opened by her voice")


def test_with_the_lock_fingers_on_the_keypad_are_no_try_and_the_passcode_opens_her(
        listener_module, monkeypatch, tmp_path, capsys):
    """08:07 that morning: twenty-five seconds after she had asked he keyed the passcode, the fingers on the
    glass were recorded, and she said "I need a little more. Say a sentence or two." The recordings reach
    the lock as before; the lock takes them for nobody trying."""
    module = listener_module
    first, second = frames_between(160, 160 + KNOCK - 1), frames_between(240, 240 + KNOCK - 1)
    with her_lock(module, monkeypatch, tmp_path, his=lambda frames: False) as (lock, said, compared):
        transcribed, given, events = for_the_lock(
            module, monkeypatch, frames=400, speech=first | second,
            said_on_the_bus=ASLEEP + [(40, "listener.wake", {}), (130, "tts.finished", {}),
                                      (330, "security.code", {"code": "271828"})])
        out = capsys.readouterr().out
        assert len(given) == 2 and compared == [] and transcribed == [], "given to the lock, and not compared"
        assert out.count("nobody trying, and nothing is said to it") == 2 and len(said) == 2, \
            "she asked at the start and at the phrase, and said nothing to the fingers"
        assert not lock.locked and "[lock] Opened by the passcode" in out


def test_while_the_wifi_page_is_open_the_wake_phrase_is_not_heard(listener_module, monkeypatch):
    """The lead, 24 December: a new board on no network opened the Wi-Fi page by itself, and while the
    network was typed in she listened and answered. The screen says the page is open (wifi.typing)."""
    emitted = []
    transcribed = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160),
                      whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted,
                      said_on_the_bus=[(0, "wifi.typing", {"on": True})],
                      events=("listener.state", "listener.wake", "transcript.ready"))
    assert transcribed == []
    assert ("listener.wake", None) not in emitted
    assert not any(name == "transcript.ready" for name, _ in emitted)


def test_once_the_wifi_page_is_left_the_wake_phrase_is_heard_again(listener_module, monkeypatch):
    emitted = []
    transcribed = run(listener_module, monkeypatch, frames=300, wake_at={20}, speech=frames_between(100, 160),
                      whisper_says=[("Who is the plumber?", -0.24, 0.0)], emitted=emitted,
                      said_on_the_bus=[(0, "wifi.typing", {"on": True}), (5, "wifi.typing", {"on": False})],
                      events=("listener.wake", "transcript.ready"))
    assert transcribed and ("listener.wake", None) in emitted
    assert ("transcript.ready", "Who is the plumber?") in emitted
