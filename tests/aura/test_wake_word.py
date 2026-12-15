"""The wake word: how the app feeds its model, and that there is one engine and no way round it.

aura/speech/wake_word.py is run here for real, with numpy, against a stand-in
for onnxruntime whose "model" is simple enough to predict: the score of a
frame is the frame's first sample, and its memory counts the frames it has
seen. What the real model makes of real speech is not tested here; the board's
`setup/install_board.sh --check` runs the real file.
"""

import importlib
import re
import sys
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
LISTENER_FRAME = 512        # samples the listener reads from the microphone at a time


class Entry:
    def __init__(self, name, shape, type_):
        self.name, self.shape, self.type = name, shape, type_


class StandInSession:
    """Has the interface of the real model: audio in "chunk", the rest is memory.
    Its outputs are deliberately not in the order of its inputs."""

    def __init__(self, path, sess_options, providers):
        if not Path(path).is_file():
            raise RuntimeError(f"NO_SUCHFILE : Load model from {path} failed")
        self.options, self.providers = sess_options, providers
        self.frames = []            # every frame of audio it was given
        self.memory_seen = []       # the memory that came with each frame

    def get_inputs(self):
        return [Entry("chunk", [1, 1280], "tensor(float)"), Entry("ctx", [1, 3], "tensor(float)"),
                Entry("step", [1], "tensor(int64)")]

    def get_outputs(self):
        return [Entry("score", [1], "tensor(float)"), Entry("step_out", [1], "tensor(int64)"),
                Entry("ctx_out", [1, 3], "tensor(float)")]

    def get_modelmeta(self):
        return types.SimpleNamespace(custom_metadata_map={"wake_word": "hey stand-in"})

    def run(self, output_names, inputs):
        assert output_names is None and set(inputs) == {"chunk", "ctx", "step"}
        chunk, ctx, step = inputs["chunk"], inputs["ctx"], inputs["step"]
        assert chunk.shape == (1, 1280) and chunk.dtype == np.float32
        assert ctx.shape == (1, 3) and ctx.dtype == np.float32
        assert step.shape == (1,) and step.dtype == np.int64
        self.frames.append(chunk[0].copy())
        self.memory_seen.append((int(step[0]), ctx[0].tolist()))
        score = chunk[0, :1]
        # ctx remembers the scores of the last three frames.
        return [score, step + 1, np.append(ctx[0, 1:], score).reshape(1, 3).astype(np.float32)]


@pytest.fixture
def wake_word(monkeypatch, tmp_path):
    """The app's module, loaded with the stand-in for onnxruntime, and a model file that exists."""
    monkeypatch.setitem(sys.modules, "onnxruntime", types.SimpleNamespace(
        InferenceSession=StandInSession, SessionOptions=lambda: types.SimpleNamespace(intra_op_num_threads=0)))
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "speech.wake_word", raising=False)
    module = importlib.import_module("speech.wake_word")      # not the copy another test may have loaded
    (tmp_path / "model.onnx").write_bytes(b"stand-in")
    module.TEST_MODEL = tmp_path / "model.onnx"
    yield module
    sys.modules.pop("speech.wake_word", None)


def feed(detector, audio, piece=LISTENER_FRAME):
    """As the listener does. Returns the number of the piece on which each wake was reported."""
    return [number for number, start in enumerate(range(0, len(audio), piece))
            if detector.heard(audio[start:start + piece])]


def audio_with_scores(*scores):
    """Audio whose 80 ms frames get these scores from the stand-in, in order."""
    audio = np.full(1280 * len(scores), 0.01, np.float32)
    audio[::1280] = scores
    return audio


def test_the_model_is_run_on_one_thread(wake_word):
    """Left to itself (0) onnxruntime starts a thread for every core but one
    and keeps them turning: on an earlier board they took a whole core at rest."""
    assert wake_word.WakeWord(wake_word.TEST_MODEL)._session.options.intra_op_num_threads == 1


def test_a_new_model_first_hears_two_seconds_of_silence(wake_word):
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    session = detector._session
    assert session.providers == ["CPUExecutionProvider"]
    assert len(session.frames) == 25 and not any(frame.any() for frame in session.frames)
    # The memory starts at zero and is carried from each step to the next.
    assert session.memory_seen[0] == (0, [0.0, 0.0, 0.0])
    assert [step for step, _ctx in session.memory_seen] == list(range(25))


def test_audio_reaches_the_model_in_whole_frames_with_nothing_lost(wake_word):
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    session = detector._session
    del session.frames[:]
    # A ramp, so that every sample is different; small enough never to wake.
    audio = (np.arange(1280 * 7 + 300, dtype=np.float32) / 1e6).astype(np.float32)
    assert feed(detector, audio) == []
    assert len(session.frames) == 7
    assert np.array_equal(np.concatenate(session.frames), audio[:1280 * 7])
    # The 300 samples short of a frame wait for the audio that follows.
    assert feed(detector, np.zeros(980, np.float32)) == []
    assert len(session.frames) == 8
    assert np.array_equal(session.frames[7][:300], audio[1280 * 7:])


@pytest.mark.parametrize("piece", [1, 512, 1280, 1281, 5000])
def test_the_size_of_the_pieces_does_not_matter(wake_word, piece):
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    session = detector._session
    del session.frames[:]
    audio = (np.arange(1280 * 3, dtype=np.float32) / 1e6).astype(np.float32)
    feed(detector, audio, piece)
    assert np.array_equal(np.concatenate(session.frames), audio)


def test_each_step_gets_the_memory_the_last_step_left(wake_word):
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    session = detector._session
    del session.memory_seen[:]
    feed(detector, audio_with_scores(0.125, 0.25, 0.375, 0.0625))
    # Matched by name: the stand-in returns "step_out" before "ctx_out".
    assert session.memory_seen == [
        (25, [0.0, 0.0, 0.0]),
        (26, [0.0, 0.0, 0.125]),
        (27, [0.0, 0.125, 0.25]),
        (28, [0.125, 0.25, 0.375]),
    ]


def test_it_wakes_at_the_threshold_and_not_below(wake_word, capsys):
    assert wake_word.THRESHOLD == 0.54, "the user's word of 15 December, from eleven sayings of his at the puck"
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    assert 'Listening for "hey stand-in" (model.onnx, threshold 0.54)' in capsys.readouterr().out

    at_it = np.float32(0.54)                        # the least a float32 can be and not be under 0.54
    assert at_it >= wake_word.THRESHOLD > np.nextafter(at_it, np.float32(0))
    just_below = np.nextafter(at_it, np.float32(0))
    assert feed(detector, audio_with_scores(0.0, 0.3, 0.5, 0.53, just_below, 0.2), piece=1280) == []
    assert "Heard" not in capsys.readouterr().out

    assert feed(detector, audio_with_scores(0.0, at_it, 0.0), piece=1280) == [1]
    assert "Heard the wake phrase (score 0.54, level 0.54)" in capsys.readouterr().out

    # The saying the threshold was set by reached 0.546: it is heard, and 0.55 would not have heard it.
    assert feed(wake_word.WakeWord(wake_word.TEST_MODEL), audio_with_scores(0.0, 0.546, 0.0), piece=1280) == [1]
    assert np.float32(0.546) < 0.55


def lines_logged(capsys):
    return [line for line in capsys.readouterr().out.splitlines() if line.startswith("[wake_word]")]


def test_a_near_miss_is_logged_once_with_its_best_score(wake_word, capsys):
    """What the threshold is set by on the device: how close the phrase, and other sounds, came."""
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    capsys.readouterr()
    assert wake_word.LOG_FROM == 0.2
    feed(detector, audio_with_scores(0.0, 0.25, 0.4, 0.3), piece=1280)
    assert lines_logged(capsys) == [], "not while the score is still up"
    feed(detector, audio_with_scores(0.0), piece=1280)
    assert lines_logged(capsys) == ["[wake_word] Close to the wake phrase, under the threshold (score 0.40, level 0.40)"]
    feed(detector, audio_with_scores(0.0, 0.0), piece=1280)
    assert lines_logged(capsys) == []


def test_scores_under_the_logging_floor_are_not_logged(wake_word, capsys):
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    capsys.readouterr()
    feed(detector, audio_with_scores(0.05, 0.19, 0.0, 0.15, 0.0), piece=1280)
    assert lines_logged(capsys) == []
    feed(detector, audio_with_scores(0.21, 0.0), piece=1280)
    assert lines_logged(capsys) == ["[wake_word] Close to the wake phrase, under the threshold (score 0.21, level 0.21)"]


def test_a_wake_is_not_also_logged_as_a_near_miss(wake_word, capsys):
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    capsys.readouterr()
    assert feed(detector, audio_with_scores(0.3, 0.6, 0.0, 0.0), piece=1280) == [1]
    assert lines_logged(capsys) == ["[wake_word] Heard the wake phrase (score 0.60, level 0.60)"]
    # And what comes after a wake, once the model has been run on past it, is judged on its own.
    feed(detector, audio_with_scores(*[0.0] * (wake_word.WENT_ON_FRAMES - 2)), piece=1280)
    assert lines_logged(capsys) == ["[wake_word] Its score went no higher in the 0.64 s after it was heard"]
    feed(detector, audio_with_scores(0.25, 0.0), piece=1280)
    assert lines_logged(capsys) == ["[wake_word] Close to the wake phrase, under the threshold (score 0.25, level 0.25)"]


def test_the_level_logged_is_the_loudest_sample_of_the_last_second_and_a_half(wake_word, capsys):
    """The phrase is over by the time its score is in, so the level of the last frame alone would say little."""
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    capsys.readouterr()
    spoken = audio_with_scores(0.0, 0.0, 0.0, 0.3, 0.0)
    spoken[1280 + 600] = -0.8                               # the loud part, two frames before the score
    feed(detector, spoken, piece=1280)
    assert lines_logged(capsys) == ["[wake_word] Close to the wake phrase, under the threshold (score 0.30, level 0.80)"]
    # Audio older than LEVEL_FRAMES no longer counts.
    feed(detector, audio_with_scores(*[0.0] * wake_word.LEVEL_FRAMES, 0.25, 0.0), piece=1280)
    assert lines_logged(capsys) == ["[wake_word] Close to the wake phrase, under the threshold (score 0.25, level 0.25)"]


def test_after_a_wake_the_model_starts_again_from_silence(wake_word):
    """Otherwise the words that woke it are still in its memory when it listens next."""
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    session = detector._session
    # One piece holding a waking frame, a second waking frame and part of a third.
    piece = np.concatenate([audio_with_scores(0.9, 0.9), np.full(700, 0.9, np.float32)])
    assert detector.heard(piece) is True
    frames_so_far = len(session.frames)
    assert frames_so_far == 26                       # it stopped at the first waking frame

    # For WENT_ON_FRAMES steps the model is run on, on what is left of that piece and what follows it,
    # and nothing of that is the phrase again, whatever it scores.
    assert detector.follows_a_wake
    assert feed(detector, np.full(1280 * wake_word.WENT_ON_FRAMES - 1280 - 700, 0.9, np.float32)) == []
    assert not detector.follows_a_wake and len(session.frames) == frames_so_far + wake_word.WENT_ON_FRAMES

    del session.memory_seen[:]
    # Then what is left over is gone: the next frame is the next audio, from its first sample.
    assert detector.heard(audio_with_scores(0.25)) is False
    assert session.frames[-1][0] == 0.25 and len(session.frames) == frames_so_far + wake_word.WENT_ON_FRAMES + 1
    # And the memory is what it was after the opening silence, not what the waking frames left.
    assert session.memory_seen == [(25, [0.0, 0.0, 0.0])]

    # It can wake again.
    assert detector.heard(audio_with_scores(0.7)) is True


def test_the_log_says_what_a_wakes_score_went_on_to(wake_word, capsys):
    """The score in a wake's line is that of the first step at or over the threshold, which says nothing
    of a higher threshold: the user's saying at 0.51 and a 3D printer at 0.50 looked alike in the log
    (the Orin NX, 14 December). The model is run on past the wake, and the log has the highest score."""
    assert wake_word.WENT_ON_FRAMES == 8
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    session = detector._session
    capsys.readouterr()
    # His saying: over the threshold at 0.61, and on to 0.93 three steps later.
    saying = audio_with_scores(0.3, 0.61, 0.8, 0.9, 0.93, 0.7, 0.4, 0.1, 0.0, 0.0, 0.0)
    assert feed(detector, saying) == [next(n for n in range(100) if (n + 1) * LISTENER_FRAME >= 2 * 1280)], \
        "reported at the step it always was"
    assert lines_logged(capsys) == ["[wake_word] Heard the wake phrase (score 0.61, level 0.61)",
                                    "[wake_word] Its score went on to 0.93, 0.24 s after it was heard"]
    # The steps past the wake are the model going on: its memory is what the waking step left, and no
    # sample between them is lost.
    steps = [step for step, _ctx in session.memory_seen]
    assert steps[25:25 + 2 + wake_word.WENT_ON_FRAMES] == list(range(25, 25 + 2 + wake_word.WENT_ON_FRAMES))
    assert [float(frame[0]) for frame in session.frames[25:35]] == pytest.approx([0.3, 0.61, 0.8, 0.9, 0.93, 0.7, 0.4, 0.1, 0.0, 0.0])
    assert steps[35:] in ([], [25]), "and then it starts again from silence"

    # The printer: at the threshold for one step, and down again.
    assert feed(detector, audio_with_scores(0.3, 0.6, 0.45, 0.3, 0.1, 0.0, 0.0, 0.0, 0.0, 0.0), piece=1280) == [1]
    assert lines_logged(capsys) == ["[wake_word] Heard the wake phrase (score 0.60, level 0.60)",
                                    "[wake_word] Its score went no higher in the 0.64 s after it was heard"]


def test_what_follows_a_wake_can_be_given_without_asking(wake_word, capsys):
    """The listener does not ask for the phrase while it listens to a question: it gives the wake word
    what the microphone hears all the same, until the steps past the wake are through."""
    detector = wake_word.WakeWord(wake_word.TEST_MODEL)
    capsys.readouterr()
    detector.goes_on(audio_with_scores(0.9))                    # nothing to follow: nothing is done with it
    assert len(detector._session.frames) == 25 and not detector.follows_a_wake
    assert detector.heard(audio_with_scores(0.7)) is True and detector.follows_a_wake
    rest = audio_with_scores(0.75, 0.95, *[0.2] * 6)
    for start in range(0, len(rest), LISTENER_FRAME):
        detector.goes_on(rest[start:start + LISTENER_FRAME])
    assert not detector.follows_a_wake
    assert lines_logged(capsys) == ["[wake_word] Heard the wake phrase (score 0.70, level 0.70)",
                                    "[wake_word] Its score went on to 0.95, 0.16 s after it was heard"]
    assert detector.heard(audio_with_scores(0.8)) is True, "and the phrase is heard again after it"


def test_a_missing_model_file_is_an_error(wake_word, tmp_path):
    with pytest.raises(RuntimeError, match="NO_SUCHFILE"):
        wake_word.WakeWord(tmp_path / "not-there.onnx")


def test_the_model_is_read_from_the_tree_where_git_has_it(wake_word):
    """As her voice is: a deploy and the pucks' own update bring the tree and run no stage of the install, so
    a model in models/, which neither touches, would be the old one for ever, or none."""
    import inspect
    default = inspect.signature(wake_word.WakeWord.__init__).parameters["model_path"].default
    assert default == wake_word.MODEL_PATH == REPO / "assets" / "wake_word" / wake_word.MODEL_FILE
    assert wake_word.MODEL_FILE == "hey_aura.onnx"
    assert default.is_file() and default.stat().st_size > 1_000_000, "the model itself is in git"
    for listed in (".gitignore", "ops/deploy.exclude"):
        patterns = [line.strip() for line in (REPO / listed).read_text().splitlines() if line.strip() and not line.startswith("#")]
        assert not [p for p in patterns if "onnx" in p or p.strip("/") in ("assets", "wake_word", "assets/wake_word")], \
            f"{listed} keeps the model from git or from a puck"


# --- the board's check ---------------------------------------------------------------

@pytest.fixture
def board_check(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "setup"))
    import check_board_env
    return check_board_env


def test_the_boards_check_runs_the_model_through_the_apps_own_code(wake_word, board_check, monkeypatch, capsys):
    monkeypatch.setattr(wake_word, "MODEL_PATH", wake_word.TEST_MODEL)
    report = board_check.Report()
    board_check.check_wake_word_runs(report, str(wake_word.TEST_MODEL), REPO)
    assert report.missing == 0
    assert capsys.readouterr().out == "ok       wake word model runs\n"


def test_the_boards_check_refuses_a_model_that_is_not_where_the_app_reads_it(wake_word, board_check, capsys):
    """The install names the folder and the app names it again: a check of a file the app does not read
    would say ok of a board that hears nothing."""
    report = board_check.Report()
    board_check.check_wake_word_runs(report, str(wake_word.TEST_MODEL), REPO)
    assert report.missing == 1
    assert capsys.readouterr().out == ("MISSING  wake word model runs: the app looks for the wake word model at "
                                       f"{wake_word.MODEL_PATH}, not at {wake_word.TEST_MODEL}\n")


def test_the_boards_check_fails_for_a_model_the_app_cannot_run(wake_word, board_check, monkeypatch, capsys):
    monkeypatch.setattr(wake_word, "MODEL_PATH", wake_word.TEST_MODEL)
    # A file onnxruntime refuses.
    def refuse(path, sess_options, providers):
        raise RuntimeError("INVALID_PROTOBUF : Load model failed")
    monkeypatch.setattr(sys.modules["onnxruntime"], "InferenceSession", refuse)
    report = board_check.Report()
    board_check.check_wake_word_runs(report, str(wake_word.TEST_MODEL), REPO)
    assert report.missing == 1
    assert "MISSING  wake word model runs: RuntimeError: INVALID_PROTOBUF" in capsys.readouterr().out

    # A model without the memory the app expects (another format).
    class OtherFormat(StandInSession):
        def get_outputs(self):
            return [Entry("score", [1], "tensor(float)")]
    monkeypatch.setattr(sys.modules["onnxruntime"], "InferenceSession", OtherFormat)
    board_check.check_wake_word_runs(report, str(wake_word.TEST_MODEL), REPO)
    assert report.missing == 2

    # A model that hears its phrase in silence.
    class AlwaysHears(StandInSession):
        def run(self, output_names, inputs):
            outputs = super().run(output_names, inputs)
            return [np.array([0.99], np.float32)] + outputs[1:]
    monkeypatch.setattr(sys.modules["onnxruntime"], "InferenceSession", AlwaysHears)
    board_check.check_wake_word_runs(report, str(wake_word.TEST_MODEL), REPO)
    assert report.missing == 3
    assert "it heard the wake phrase in silence" in capsys.readouterr().out


# --- one engine ----------------------------------------------------------------------

def test_openwakeword_is_gone_from_the_code_and_the_install():
    for folder in ("aura", "boot", "setup", "ops", "tools"):
        for path in (REPO / folder).rglob("*"):
            if path.is_file() and path.suffix in (".py", ".sh", ".txt", ".in", ".conf"):
                assert not re.search(r"openwakeword|hey_orah", path.read_text(), re.I), path.relative_to(REPO)


def test_what_was_heard_is_not_matched_against_wake_words_as_text():
    """The model is the only thing that decides the wake phrase was said."""
    assert not list((REPO / "aura").rglob("wake.py"))
    for path in (REPO / "aura").rglob("*.py"):
        assert not re.search(r"WAKE_WORDS|heard_wake|strip_wake|should_respond", path.read_text()), path
