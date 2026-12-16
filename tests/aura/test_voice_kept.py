"""tools/voice/models.py and tools/voice/score_kept.py: newer models that tell voices apart, and sound
kept at the puck gone through again with them and with another gain.

The models' features are held to numbers made by Kaldi's own code (kaldi-native-fbank 1.22, as sherpa-onnx
sets it up) for a made sound; the models themselves and the lock's are stood in for.
"""
import importlib.util
import sys
import types
import wave
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
RATE = 16000


def loaded(name):
    spec = importlib.util.spec_from_file_location(f"voice_{name}", REPO / "tools" / "voice" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def models():
    return loaded("models")


@pytest.fixture(scope="module")
def tool():
    return loaded("score_kept")


def a_made_sound():
    """Half a second: a tone that rises, a tone that stays and a hiss. Made of whole numbers and sines, so
    it is the same sound on every machine."""
    n = np.arange(8000)
    t = n / RATE
    return (0.3 * np.sin(2 * np.pi * (200.0 + 1500.0 * t) * t) + 0.1 * np.sin(2 * np.pi * 3100.0 * t)
            + 0.02 * np.sin(0.37 * (n % 1009) ** 2)).astype(np.float32)


# What Kaldi's own code makes of that sound: (frame, band) -> the band's log energy, and a frame's sum.
KALDIS = {(0, 0): 16.7108, (0, 40): 17.1717, (0, 79): 20.9953, (25, 10): 12.5398, (25, 33): 15.0376,
          (25, 60): 20.1949, (49, 0): 13.5867, (49, 55): 24.4504, (49, 79): 21.3094}
KALDIS_SUMS = {0: 1507.929, 12: 1381.557, 25: 1376.001, 37: 1335.853, 49: 1569.420}


def test_the_features_are_kaldis(models):
    made = models.features(a_made_sound())
    assert made.shape == (50, 80) and made.dtype == np.float32, "a frame every 10 ms, the ends mirrored, 80 bands"
    for (frame, band), kaldis in KALDIS.items():
        assert made[frame, band] == pytest.approx(kaldis, abs=0.002), (frame, band)
    for frame, kaldis in KALDIS_SUMS.items():
        assert float(made[frame].sum()) == pytest.approx(kaldis, abs=0.02), frame
    assert float(made.mean()) == pytest.approx(17.3288, abs=0.001)


def test_a_short_sound_and_no_sound_have_their_frames(models):
    assert models.features(a_made_sound()[:int(0.26 * RATE)]).shape == (26, 80)
    assert models.features(a_made_sound()[:100]).shape == (1, 80), "shorter than a frame: mirrored to one"
    assert models.features(np.zeros(0, np.float32)).shape == (0, 80)
    assert np.isfinite(models.features(np.zeros(RATE, np.float32))).all(), "silence has a floor, not minus infinity"


def test_the_sound_is_counted_as_a_sound_file_counts_it(models):
    """The models were trained on 16-bit samples: twice as loud is 2 ln 2 more in every band."""
    sound = a_made_sound()
    assert np.allclose(models.features(sound * 0.5), models.features(sound) - 2 * np.log(2), atol=0.001)


class Session:
    """Stands in for onnxruntime's: gives back the sum of each band's first half of the frames, so the
    features it was given can be told from what comes out."""
    said = {"normalize_samples": "0", "feature_normalize_type": "global-mean"}
    given = []

    def __init__(self, path, sess_options=None, providers=None):
        self.providers = providers

    def get_modelmeta(self):
        return types.SimpleNamespace(custom_metadata_map=dict(self.said))

    def get_inputs(self):
        return [types.SimpleNamespace(name="feats")]

    def run(self, _, feeds):
        Session.given.append(feeds["feats"])
        return [feeds["feats"][:, :feeds["feats"].shape[1] // 2, :].sum(axis=1)]


@pytest.fixture
def onnxruntime(monkeypatch):
    module = types.SimpleNamespace(InferenceSession=Session, SessionOptions=lambda: types.SimpleNamespace())
    monkeypatch.setitem(sys.modules, "onnxruntime", module)
    monkeypatch.setattr(Session, "said", dict(Session.said))
    monkeypatch.setattr(Session, "given", [])
    return module


def test_a_model_is_given_the_features_with_each_bands_mean_taken_off_and_runs_on_the_cpu(models, onnxruntime):
    model = models.Model("a_model.onnx")
    assert model._session.providers == ["CPUExecutionProvider"], "beside the app, not on its GPU"
    numbers = model.numbers(a_made_sound())
    given = Session.given[0]
    assert given.shape == (1, 50, 80) and given.dtype == np.float32
    assert np.abs(given[0].mean(axis=0)).max() < 1e-4, "the mean over the recording is taken off each band"
    assert np.allclose(given[0], models.features(a_made_sound()) - models.features(a_made_sound()).mean(axis=0), atol=1e-4)
    assert np.linalg.norm(numbers) == pytest.approx(1.0, abs=1e-6), "a voice's numbers have the length 1"
    assert model.numbers(a_made_sound()[:int(0.19 * RATE)]) is None, "next to nothing is no voice"


def test_a_file_that_wants_other_features_is_refused(models, onnxruntime):
    Session.said["normalize_samples"] = "1"
    with pytest.raises(ValueError, match="other features"):
        models.Model("another.onnx")


def test_only_a_file_with_its_checksum_is_taken_for_a_model(models, tmp_path, monkeypatch):
    import hashlib
    monkeypatch.setattr(models, "FILES", {"one": ("one.onnx", hashlib.sha256(b"one").hexdigest()),
                                          "two": ("two.onnx", hashlib.sha256(b"two").hexdigest()),
                                          "three": ("three.onnx", hashlib.sha256(b"three").hexdigest())})
    (tmp_path / "one.onnx").write_bytes(b"one")
    (tmp_path / "two.onnx").write_bytes(b"half of two")
    assert models.found(tmp_path) == {"one": tmp_path / "one.onnx"}


def test_the_two_models_are_named_with_where_they_come_from_and_their_checksums(models):
    assert set(models.FILES) == {"cam++", "resnet34"}
    for file, checksum in models.FILES.values():
        assert file.endswith(".onnx") and len(checksum) == 64 and int(checksum, 16) >= 0
    assert models.RELEASE.startswith("https://github.com/k2-fsa/sherpa-onnx/releases/download/")
    tool_says = (REPO / "tools" / "voice" / "score_kept.py").read_text()
    for file, _ in models.FILES.values():
        assert models.RELEASE + file in tool_says, "the tool's own words say where to fetch each from"


# --- the kept sound ---------------------------------------------------------------------------------

def test_whose_try_a_file_is_stands_in_its_name(tool):
    assert tool.named("20261215-141203_07_hl1_mic2.wav") == \
        {"voice": "h", "what": "l", "where": "1", "mic_gain": 2.0, "kept": True}
    assert tool.named("20261215-141203_12_mw2.wav") == \
        {"voice": "m", "what": "w", "where": "2", "mic_gain": None, "kept": True}
    assert tool.named("/somewhere/20261215-141203_03_os3_mic1.5.wav")["mic_gain"] == 1.5
    assert tool.named("v70_Daniel.wav") == {"voice": "Daniel", "what": "l", "where": "70", "mic_gain": None, "kept": False}
    assert tool.named("mac_100_Karen.wav")["voice"] == "Karen" and tool.named("mac_100_Karen.wav")["where"] == "100"
    for other in ("room_before.wav", "q3.wav", "mac_100.wav", "20261215-141203_07_xl1.wav"):
        assert tool.named(other) is None, other


def test_a_folder_kept_at_two_gains_of_the_microphones_is_gone_through_one_at_a_time(tool):
    tries = [{"mic_gain": 2.0, "n": 1}, {"mic_gain": 1.0, "n": 2}, {"mic_gain": None, "n": 3}, {"mic_gain": 2.0, "n": 4}]
    assert [a_try["n"] for a_try in tool.at_the_microphones(tries, 2.0)] == [1, 4]
    assert [a_try["n"] for a_try in tool.at_the_microphones(tries, 1.0)] == [2], "a try whose name does not say is not taken"
    assert tool.at_the_microphones(tries, None) == tries
    source = (REPO / "tools" / "voice" / "score_kept.py").read_text()
    assert "tries = at_the_microphones(tries, options.mic)" in source
    assert "kept at more than one gain of the microphone's" in source, "and it says so when they are gone through together"


def test_the_kept_names_are_the_measuring_tools(tool):
    """The file names are made in measure_on_board.py; what they are made of has to be what is read here."""
    source = (REPO / "tools" / "voice" / "measure_on_board.py").read_text()
    assert """name = (f"{stamp}_{row['n']:02d}_{row['who']}{row['what']}{row['range']}\"""" in source
    assert """(f"_mic{mic_gain:g}" if mic_gain is not None else "") + ".wav")""" in source
    measure = loaded("measure_on_board")
    assert set(measure.WHO) == {"h", "o", "m"} and measure.WHAT == tool.WHAT and measure.RANGE == tool.RANGE


def test_a_try_is_read_as_the_microphone_gave_it_and_given_on_as_the_listener_gives_it(tool, tmp_path):
    two = np.stack([np.array([0, 16384, -32768, 20000], "<i2"), np.array([1, 2, 3, 4], "<i2")], axis=1)
    with wave.open(str(tmp_path / "a.wav"), "wb") as file:
        file.setnchannels(2), file.setsampwidth(2), file.setframerate(RATE)
        file.writeframes(two.tobytes())
    assert tool.given(tmp_path / "a.wav").tolist() == [0, 16384, -32768, 20000], "the app's channel is the first"
    assert tool.given(tmp_path / "a.wav", channel=1).tolist() == [1, 2, 3, 4]
    sound = tool.given(tmp_path / "a.wav")
    assert tool.as_the_lock_is_given(sound, 1.0).tolist() == pytest.approx([0, 0.5, -1.0, 20000 / 32768])
    assert tool.as_the_lock_is_given(sound, 3.0).tolist() == pytest.approx([0, 1.0, -1.0, 1.0]), \
        "with a gain, what is beyond full scale is cut off, as the listener's _voice does"
    assert tool.levels(sound, 3.0) == {"mic_peak": 1.0, "mic_rail_pct": 25.0, "app_cut_pct": 75.0}
    assert tool.levels(sound, 1.0)["app_cut_pct"] == 0.0


def of(angle):
    return np.array([np.cos(angle), np.sin(angle)])


def tries_of(*tags):
    return [{"voice": voice, "what": what, "where": where, "speech_s": speech_s, "kept": True}
            for voice, what, where, speech_s in tags]


def test_a_voice_is_learned_from_three_long_sentences_and_a_try_it_was_learned_from_is_not_held_against_it(tool):
    tries = tries_of(("h", "l", "1", 3.0), ("h", "l", "1", 3.0), ("h", "l", "1", 3.0), ("h", "l", "1", 3.0),
                     ("h", "s", "2", 1.0), ("m", "l", "1", 3.0), ("h", "l", "1", 1.5), ("o", "w", "2", 0.6))
    numbers = [of(0.0), of(0.1), of(-0.1), of(0.05), of(0.3), of(1.2), of(0.0), None]
    own, others, profiles = tool.held_against(numbers, tries, "h", {"1"})
    assert profiles == 4, "each three of the four long sentences near that have two seconds of speech"
    assert sorted(own) == [0, 1, 2, 3, 4, 6] and sorted(others) == [5], "a try with no numbers is held against nothing"
    assert [len(own[i]) for i in (0, 1, 2, 3)] == [1, 1, 1, 1], "each long one only against the profile it is not in"
    assert len(own[4]) == 4 and len(own[6]) == 4 and len(others[5]) == 4
    assert min(own[0] + own[1] + own[2] + own[3]) > 0.98 and max(others[5]) < 0.45


def test_with_fewer_than_three_to_learn_from_nothing_is_learned(tool):
    tries = tries_of(("h", "l", "1", 3.0), ("h", "l", "1", 3.0), ("h", "l", "2", 3.0), ("h", "s", "1", 3.0))
    numbers = [of(0.0)] * 4
    assert tool.held_against(numbers, tries, "h", {"1"}) == ({}, {}, 0), "across the room and short are not learned from"
    assert tool.held_against(numbers, tries, "h", None)[2] == 1


def test_many_long_sentences_make_twenty_profiles_and_the_same_ones_every_run(tool):
    tries = tries_of(*[("h", "l", "1", 3.0)] * 9)
    numbers = [of(0.01 * i) for i in range(9)]
    first = tool.held_against(numbers, tries, "h")
    assert first[2] == tool.PROFILES_AT_MOST == 20 and first == tool.held_against(numbers, tries, "h")


def test_a_voice_can_be_learned_from_the_sound_at_one_gain_and_held_against_it_at_another(tool):
    tries = tries_of(*[("h", "l", "1", 3.0)] * 4)
    whole, cut = [of(0.0)] * 4, [of(0.5)] * 4
    own, _, _ = tool.held_against(whole, tries, "h", None, learned_from=cut)
    assert own[0] == [pytest.approx(np.cos(0.5))]


def test_the_table_says_his_by_range_the_others_and_how_many_of_his_are_over_every_other(tool):
    his_near, his_far, another, phrase = tries_of(("h", "l", "1", 3.0), ("h", "l", "2", 3.0), ("m", "l", "1", 3.0),
                                                  ("m", "w", "1", 0.6))
    lines = tool.table([(his_near, [0.9, 0.8]), (his_far, [0.7, 0.5])], [(another, [0.3, 0.59]), (phrase, [0.95])],
                       passes_at=0.75)
    text = "\n".join(lines)
    assert "the wake phrase alone" in lines[0] and "a long sentence" in lines[2], "in the order of the checklist"
    near = next(line for line in lines if "his, near" in line)
    far = next(line for line in lines if "his, across the room" in line)
    assert "0.80 / 0.90 / 0.90" in near and "over every other (0.60): 100 %" in near and "let in at 0.75: 100 %" in near
    assert "over every other (0.60):  50 %" in far and "let in at 0.75:   0 %" in far, \
        "over every other long sentence: the phrase's score is the phrase's"
    assert "0.30 / 0.59 / 0.59" in text and "the wake phrase alone" in text
    assert "let in at" not in "\n".join(tool.table([(his_near, [0.9])], [(another, [0.3])]))


def speech_of(voice):
    return voice[np.abs(voice) > 0.01]


def numbers_of(speech):
    """Stands in for a model: a voice is its level, and one that is cut off at full scale is another."""
    level = float(np.abs(speech).mean())
    return of(1.4) if level > 0.95 else of(level)


def said(level, seconds=3.0):
    return np.concatenate([np.zeros(RATE // 2, "<i2"), np.full(int(seconds * RATE), int(level * 32768), "<i2")])


def test_every_try_is_gone_through_at_each_gain_by_each_model_and_what_is_written_is_numbers(tool):
    tries = [dict(a_try, file=f"t_{i:02d}.wav", mic_gain=2.0, sound=sound) for i, (a_try, sound) in enumerate(zip(
        tries_of(("h", "l", "1", 0), ("h", "l", "1", 0), ("h", "l", "1", 0), ("h", "l", "1", 0), ("h", "l", "2", 0),
                 ("m", "l", "1", 0), ("m", "w", "1", 0)),
        [said(0.40), said(0.42), said(0.38), said(0.41), said(0.30), said(0.10), said(0.10, 0.1)]))]
    heard = []
    rows = tool.gone_through(tries, {"one": (speech_of, numbers_of), "two": (speech_of, numbers_of)}, [1.0, 3.0],
                             say=heard.append, passes_at={"one": 0.99})
    assert len(rows) == 7 * 2 * 2 and all(list(row) == tool.FIELDS for row in rows)
    for row in rows:
        for name, value in row.items():
            assert value is None or isinstance(value, (int, float, str)), "numbers and tags: nothing of a voice's own numbers"
            assert name in ("file", "voice", "what", "where", "model") or not isinstance(value, str)
    by = {(row["file"], row["app_gain"], row["model"]): row for row in rows}
    near, across, another, short = (by[(f"t_{i:02d}.wav", 1.0, "one")] for i in (0, 4, 5, 6))
    assert near["as_his"] > 0.99 and near["as_anothers"] is None and near["speech_s"] == 3.0 and near["app_cut_pct"] == 0.0
    assert across["as_his"] == pytest.approx(np.cos(0.1), abs=0.01)
    assert another["as_his"] is None and another["as_anothers"] == pytest.approx(np.cos(0.3), abs=0.02)
    assert short["as_his"] is None and short["as_anothers"] is None and short["speech_s"] == 0.1, "too little to tell a voice by"
    # With the app's gain at 3 his near sentences are beyond full scale and cut off: another voice to this model.
    cut = by[("t_04.wav", 3.0, "one")]
    assert by[("t_00.wav", 3.0, "one")]["app_cut_pct"] > 80 and cut["as_his"] == pytest.approx(np.cos(1.4 - 0.9), abs=0.01)
    text = "\n".join(heard)
    assert "The app's gain 1: of 7 tries, 0 with" in text and "The app's gain 3: of 7 tries, 4 with" in text
    assert text.count("let in at 0.99") == 6, "only the model that has a number says who it lets in: his twice and the others, a gain"


def test_a_voice_learned_at_another_gain_is_said_so(tool):
    tries = [dict(a_try, file=f"t_{i}.wav", mic_gain=None, sound=said(0.4)) for i, a_try in enumerate(
        tries_of(*[("h", "l", "1", 0)] * 4))]
    heard = []
    rows = tool.gone_through(tries, {"one": (speech_of, numbers_of)}, [1.0], learn_gain=3.0, say=heard.append)
    assert "(the voice learned at the gain 3)" in "\n".join(heard)
    assert rows[0]["as_his"] == pytest.approx(np.cos(1.4 - 0.4), abs=0.01), "learned cut off, heard whole"


def test_made_voices_are_each_taken_for_her_owner_in_turn(tool):
    tags = [(voice, "l", where, 0) for voice in ("Daniel", "Karen") for where in ("60", "70", "85", "100")]
    tries = [dict(a_try, kept=False, file=f"v{a_try['where']}_{a_try['voice']}.wav", mic_gain=None,
                  sound=said(0.2 if a_try["voice"] == "Daniel" else 0.6)) for a_try in tries_of(*tags)]
    heard = []
    rows = tool.gone_through(tries, {"one": (speech_of, numbers_of)}, [1.0], learn_where={"60", "70", "85"}, say=heard.append)
    text = "\n".join(heard)
    assert "(each of 2 voices as her owner in turn, together)" in text and "his, at 100" in text
    assert all(row["as_his"] is not None or row["where"] != "100" for row in rows)
    assert all(row["as_anothers"] == pytest.approx(np.cos(0.4), abs=0.01) for row in rows)


def test_a_folder_with_no_voice_to_learn_says_so(tool):
    tries = [dict(a_try, file="t.wav", mic_gain=None, sound=said(0.4)) for a_try in tries_of(("h", "l", "1", 0), ("m", "l", "1", 0))]
    heard = []
    tool.gone_through(tries, {"one": (speech_of, numbers_of)}, [1.0], learn_where={"1"}, say=heard.append)
    assert "no voice here has 3 long sentences of 2 s of speech to learn it from (at 1)" in "\n".join(heard)


def test_the_tool_writes_nothing_of_a_voice_and_touches_nothing_of_the_boards(tool):
    source = (REPO / "tools" / "voice" / "score_kept.py").read_text()
    for writes in ("np.save", "savez", ".enroll(", "_save_profiles", "deepen_profile", "wave.open(str(path), \"w", "alsaaudio",
                   "subprocess", "xvf_host"):
        assert writes not in source, writes
    assert source.count("open(options.out, \"w\"") == 1 and "writer.writerows(rows)" in source
    assert source.index("import torch") < source.index("from boot.enrollment import"), \
        "torch before resemblyzer: imported after it on the board, torch fails"


def numbers_by_length(speech):
    """Stands in for a model that knows a voice the better the more of it there is: a voice is its level,
    and a second of it is 0.3 off, two seconds 0.15."""
    return of(float(np.abs(speech).mean()) + 0.3 / max(len(speech) / RATE, 1.0))


def test_each_try_is_also_held_against_the_voice_by_its_first_seconds_of_speech(tool):
    """Whatever was said: so a long sentence of another voice says what a short one of it would score."""
    tries = [dict(a_try, file=f"t_{i:02d}.wav", mic_gain=2.0, sound=sound) for i, (a_try, sound) in enumerate(zip(
        tries_of(("h", "l", "1", 0), ("h", "l", "1", 0), ("h", "l", "1", 0), ("h", "l", "1", 0), ("h", "l", "2", 0),
                 ("m", "l", "2", 0), ("m", "w", "2", 0), ("h", "s", "1", 0)),
        [said(0.40), said(0.40), said(0.40), said(0.40), said(0.30), said(0.10), said(0.10, 0.6), said(0.40, 1.5)]))]
    heard = []
    rows = tool.gone_through(tries, {"one": (speech_of, numbers_by_length)}, [1.0], learn_where={"1"}, say=heard.append,
                             firsts=[1.0, 2.0, 5.0])
    assert len(rows) == 8 and all(list(row) == tool.FIELDS for row in rows), "the file is as it was: the whole tries"
    text = "\n".join(heard)
    assert "by how much speech, whatever was said (the voice learned from whole long sentences, as above)" in text
    one, two, five = (text[text.index(f"the first {seconds} s of speech"):].split("the first")[1] for seconds in ("1", "2", "5"))
    # The voice was learned from three whole sentences (0.4 + 0.1); a second of his is at 0.4 + 0.3.
    his = f"{np.cos(0.2):.2f}"
    assert f"his, near             n   5: {his} / {his} / {his}" in one, "his four long ones and the short one, which has a second"
    assert "his, across the room  n   1" in one and f"{np.cos(0.1):.2f}" in one
    assert f"others                n   1: {np.cos(0.1):.2f}" in one, "the phrase of 0.6 s has not a second of speech"
    assert "over every other" in one
    assert f"his, near             n   4: {np.cos(0.05):.2f}" in two, "the short one has not two seconds"
    assert f"others                n   1: {np.cos(0.25):.2f}" in two
    assert "no try has that much speech" in five
    quiet = []
    tool.gone_through(tries, {"one": (speech_of, numbers_by_length)}, [1.0], say=quiet.append)
    assert "by how much speech" not in "\n".join(quiet), "only when it is asked for"


def test_a_try_a_voice_was_learned_from_is_not_held_against_it_by_its_first_seconds_either(tool):
    tries = tries_of(*[("h", "l", "1", 3.0)] * 4)
    whole, cut = [of(0.0)] * 4, [of(0.5)] * 4
    own, _, profiles = tool.held_against(cut, tries, "h", None, learned_from=whole)
    assert profiles == 4 and all(len(scores) == 1 for scores in own.values()), "each only against the three it is not among"


def test_how_much_of_the_room_a_try_has_before_its_speech(tool):
    room = lambda seconds: np.full(int(seconds * RATE), 0.001, np.float32)
    spoken = np.full(int(0.8 * RATE), 0.3, np.float32)
    assert tool.before_the_speech(np.concatenate([room(1.5), spoken, room(1.0)])) == pytest.approx(1.5, abs=0.05)
    assert tool.before_the_speech(np.concatenate([room(0.1), spoken, room(1.0)])) == pytest.approx(0.1, abs=0.05)
    assert tool.before_the_speech(np.concatenate([spoken, room(1.0)])) == 0.0
    assert tool.before_the_speech(np.zeros(RATE, np.float32)) == 0.0 and tool.before_the_speech(np.zeros(0, np.float32)) == 0.0


STEP = 1280


def wake_scores_of(sound):
    """Stands in for the wake word, from silence: it scores the phrase (a level of 0.3) 0.9 when it has
    heard ten steps of the room before it and 0.4 when it has not, and anything else next to nothing."""
    scores, room = [], 0
    for start in range(0, len(sound) - STEP + 1, STEP):
        loudest = float(np.abs(sound[start:start + STEP]).max())
        if loudest > 0.2:
            scores.append(0.9 if room >= 10 else 0.4)
        else:
            scores.append(0.01)
            room += 1 if loudest > 0 else 0
    return scores


def a_saying(before_s):
    level = lambda seconds, size: np.full(int(seconds * RATE), int(size * 32768), "<i2")
    return np.concatenate([level(before_s, 0.001), level(0.8, 0.3), level(1.0, 0.001)])


def test_the_wake_word_is_put_to_each_saying_as_kept_and_with_its_own_room_before_it(tool):
    """Said again at once, a phrase has next to nothing of the room before it in its try, and the wake word
    scores it low from silence: with the try's own last second given first it scores as a listener's would."""
    tries = [dict(a_try, file=f"t_{i:02d}.wav", mic_gain=2.0, sound=sound) for i, (a_try, sound) in enumerate(zip(
        tries_of(("h", "w", "1", 0), ("h", "w", "1", 0), ("m", "w", "2", 0), ("h", "l", "1", 0)),
        [a_saying(1.5), a_saying(0.1), a_saying(0.1), a_saying(1.5)]))]
    heard = []
    rows = tool.the_wake_word(tries, wake_scores_of, STEP, 0.54, say=heard.append)
    assert [row["file"] for row in rows] == ["t_00.wav", "t_01.wav", "t_02.wav"], "the sayings of the phrase alone"
    waited, at_once, _ = rows
    assert waited["before_s"] == pytest.approx(1.5, abs=0.05) and at_once["before_s"] == pytest.approx(0.1, abs=0.05)
    assert waited["kept"] == [0.9] * 8 and waited["with_room"] == [0.9] * 8 and waited["as_the_tool"] == 0.9
    assert at_once["kept"] == [0.4] * 8 and at_once["as_the_tool"] == 0.4, "as the measuring tool scored it"
    assert at_once["with_room"] == [0.9] * 8, "two times its own last 0.96 s is 24 steps of the room"
    text = "\n".join(heard)
    assert "The wake word on 3 sayings of the phrase alone, at the app's gain 1 (it hears the phrase at 0.54)" in text
    assert "t_01.wav" in text and "as kept 0.40 / 0.40 / 0.40 (the tool's 0.40)   with the room 0.90 / 0.90 / 0.90" in text
    assert "her owner, near, the microphone's gain 2: 2 sayings; heard (the middle of the 8 at 0.54 or over): " \
           "as kept 1, with the room 2; heard every way: as kept 1, with the room 2" in text
    assert "a loudspeaker, across the room, the microphone's gain 2: 1 sayings" in text
    for row in rows:
        for name, value in row.items():
            assert isinstance(value, (int, float, str)) or all(isinstance(score, float) for score in value), name


def test_what_the_wake_word_makes_of_the_room_given_first_is_not_the_sayings_score(tool):
    """Only the steps that have something of the try count: a model that scores whatever it is given
    first highest scores the try's first step as kept, and the room's first step with the room."""
    def first_is_highest(sound):
        scores = wake_scores_of(sound)
        return [0.99] + scores[1:] if scores else scores
    tries = [dict(a_try, file="t.wav", mic_gain=None, sound=a_saying(1.5)) for a_try in tries_of(("h", "w", "1", 0))]
    row, = tool.the_wake_word(tries, first_is_highest, STEP, 0.54, say=lambda line: None)
    assert row["kept"] == [0.99] * 8 and row["with_room"] == [0.9] * 8


def test_the_wake_word_is_scored_with_the_models_steps_falling_on_a_saying_in_eight_ways(tool):
    given = []
    def lengths(sound):
        given.append(len(sound))
        return wake_scores_of(sound)
    tries = [dict(a_try, file="t.wav", mic_gain=None, sound=a_saying(0.5)) for a_try in tries_of(("h", "w", "1", 0))]
    tool.the_wake_word(tries, lengths, STEP, 0.54, say=lambda line: None)
    whole = len(a_saying(0.5))
    assert given[0::2] == [whole + shift for shift in range(0, STEP, 160)], "as kept: silence put before it, 10 ms more each time"
    assert given[1::2] == [whole + 2 * 15360 - shift for shift in range(0, STEP, 160)], "with the room: 10 ms less of it each time"


def test_the_wake_words_run_goes_through_no_model_and_is_the_apps_wake_word(tool):
    source = (REPO / "tools" / "voice" / "score_kept.py").read_text()
    wake = source[source.index("    if options.wake:"):source.index("    import torch")]
    assert "from speech.wake_word import FRAME_SAMPLES, THRESHOLD, WakeWord" in wake and "return 0" in wake
    assert "wake._memory = wake._memory_after_silence" in wake, "each sound from silence, as the measuring tool scored a try"
