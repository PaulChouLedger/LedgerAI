#!/usr/bin/env python3
"""Sound kept at the puck, gone through again: another gain, and other models that tell voices apart.

tools/voice/measure_on_board.py --keep DIR keeps each try as the microphone gave it. This reads such a
folder, with nobody at the puck and without the microphone, and says for each of the app's gains and each
model how his voice stands against every other voice heard there: the lock's own model (resemblyzer, by
the lock's own code) and, when their files are there, WeSpeaker's CAM++ and ResNet34 (tools/voice/models.py).

A voice is learned here as the lock learns one, from three long sentences said near the puck, and every
other try is held against it: his own, near and across the room, and everybody else's. It is learned
from each three of his that there are (twenty of them at the most), and a try it was learned from is not
held against it. What the board itself has learned is neither read nor written.

On the board, from the tree, while the app runs or not (it takes no microphone; two cores for some minutes):

  ~/aura-env/bin/python tools/voice/score_kept.py ~/voice_kept --models ~/voice_models

The two models' files are fetched once, by hand, into the folder --models names (they are not in the
install: neither is chosen yet); without them the lock's model alone is gone through:

  mkdir -p ~/voice_models && cd ~/voice_models
  curl -LO https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_CAM++.onnx
  curl -LO https://github.com/k2-fsa/sherpa-onnx/releases/download/speaker-recongition-models/wespeaker_en_voxceleb_resnet34_LM.onnx

Which try is whose it reads from the file's name: `..._07_hl1_mic2.wav` is try 7, her owner (h), a long
sentence (l), near (1), the microphone's own gain at 2, as --keep names them. A folder that has tries
kept at two gains of the microphone's is gone through one gain at a time (--mic 2, then --mic 1): a voice
learned at the one and heard at the other is a third thing, and nothing a board does. A sound file named
`v70_Daniel.wav` or `mac_100_Karen.wav` is a made voice at one of the Mac's volumes; each such voice is
taken for her owner in turn.

What it writes: the table, and with --out FILE a line a try for each gain and model, with numbers only.
No sound, and nothing of a voice's own numbers: those are in memory while it runs and nowhere after.
"""
from __future__ import annotations

import argparse
import csv
import itertools
import re
import sys
import time
import wave
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(REPO / "aura"))

RATE = 16000
LEARNS_FROM = 3                 # recordings, as the lock learns a voice from three answers
LEARNS_FROM_S = 2.0             # of speech in each, at the least
PROFILES_AT_MOST = 20
ENOUGH_S = 0.2
WHAT = {"w": "the wake phrase alone", "n": "a name or one word", "s": "a short sentence", "l": "a long sentence"}
RANGE = {"1": "near", "2": "across the room", "3": "far"}
KEPT_NAME = re.compile(r"_(\d+)_([hom])([wnsl])([123])(?:_mic([0-9.]+?))?\.wav$")
MADE_NAME = re.compile(r"^(?:v|mac_)(\d+)_([A-Za-z]+)\.wav$")
FIELDS = ["file", "voice", "what", "where", "mic_gain", "app_gain", "model", "speech_s",
          "mic_peak", "mic_rail_pct", "app_cut_pct", "as_his", "as_anothers"]


def named(path) -> dict | None:
    """Whose try a file is, what was said and where, from its name; None for a file that is no try."""
    name = Path(path).name
    kept = KEPT_NAME.search(name)
    if kept:
        _, who, what, where, mic = kept.groups()
        return {"voice": who, "what": what, "where": where, "mic_gain": float(mic) if mic else None, "kept": True}
    made = MADE_NAME.match(name)
    if made:
        return {"voice": made.group(2), "what": "l", "where": made.group(1), "mic_gain": None, "kept": False}
    return None


def given(path, channel: int = 0) -> np.ndarray:
    """One channel of a sound file, as the microphone gave it (16-bit samples)."""
    with wave.open(str(path)) as file:
        if file.getframerate() != RATE or file.getsampwidth() != 2:
            raise ValueError(f"{Path(path).name} is not 16-bit sound at 16 kHz")
        sound = np.frombuffer(file.readframes(file.getnframes()), dtype="<i2").reshape(-1, file.getnchannels())
    return sound[:, min(channel, sound.shape[1] - 1)]


def as_the_lock_is_given(sound: np.ndarray, gain: float) -> np.ndarray:
    """The listener's `_voice`: the app's gain on it, and what is beyond full scale cut off."""
    return np.clip(sound.astype(np.float32) / 32768.0 * gain, -1.0, 1.0)


def levels(sound: np.ndarray, gain: float) -> dict:
    """As measure_on_board.levels: the microphone's loudest sample, how much stood at its full scale, and
    how much the app's gain takes beyond it."""
    if not len(sound):
        return {"mic_peak": 0.0, "mic_rail_pct": 0.0, "app_cut_pct": 0.0}
    size = np.abs(sound.astype(np.int32))
    return {"mic_peak": round(float(size.max()) / 32768.0, 3),
            "mic_rail_pct": round(100.0 * float(np.mean(size >= 32767)), 2),
            "app_cut_pct": round(100.0 * float(np.mean(size * gain > 32768.0)), 2)}


def at_the_microphones(tries: list, mic_gain: float | None) -> list:
    """The tries kept with the microphone's own gain at `mic_gain`; all of them when none is asked for.
    A try whose name does not say is not among them."""
    if mic_gain is None:
        return tries
    return [a_try for a_try in tries if a_try["mic_gain"] is not None and abs(a_try["mic_gain"] - mic_gain) < 1e-3]


def held_against(numbers: list, tries: list, his: str, learn_where=None, learned_from=None) -> tuple[dict, dict, int]:
    """Every try held against the voice `his`, learned from each three of its long sentences in turn.

    `numbers[i]` is try i's numbers (length 1) or None; `tries[i]` has its voice, what, where and
    speech_s. `learned_from` is the tries' numbers the voice is learned from, when those are not the
    ones held against it (the same sound at another gain). Returns, by try, its scores as his own voice
    (for his tries) and as another's (for the rest), one score a profile, and how many profiles there
    were. A try a profile was learned from is not held against that profile."""
    learned_from = numbers if learned_from is None else learned_from
    learnable = [i for i, a_try in enumerate(tries)
                 if a_try["voice"] == his and learned_from[i] is not None and a_try["what"] == "l"
                 and a_try["speech_s"] >= LEARNS_FROM_S and (learn_where is None or a_try["where"] in learn_where)]
    threes = list(itertools.combinations(learnable, LEARNS_FROM))
    if len(threes) > PROFILES_AT_MOST:
        chosen = np.random.default_rng(0).choice(len(threes), PROFILES_AT_MOST, replace=False)
        threes = [threes[i] for i in sorted(chosen)]
    own, others = {}, {}
    for three in threes:
        profile = np.mean([learned_from[i] for i in three], axis=0)
        profile = profile / (np.linalg.norm(profile) + 1e-8)
        for i, a_try in enumerate(tries):
            if numbers[i] is None or i in three:
                continue
            (own if a_try["voice"] == his else others).setdefault(i, []).append(float(numbers[i] @ profile))
    return own, others, len(threes)


def _spread(scores) -> str:
    scores = sorted(scores)
    return f"{scores[0]:.2f} / {scores[len(scores) // 2]:.2f} / {scores[-1]:.2f}"


def table(own: list, others: list, passes_at=None) -> list:
    """The lines for one gain and one model: by what was said, his scores at each range, the others', and
    how many of his are over every other voice's that said as much. `own` and `others` are (try, its
    scores) pairs: his tries, and everybody else's held against his voice. `passes_at` is the number the
    lock lets a voice in at, for the lock's own model: how many of each are let in at it is said too."""
    lines = []
    for what, name in WHAT.items():
        his_at = {}
        for a_try, scores in own:
            if a_try["what"] == what:
                his_at.setdefault(a_try["where"], []).append(scores)
        theirs = [scores for a_try, scores in others if a_try["what"] == what]
        if not his_at and not theirs:
            continue
        kept = all(a_try["kept"] for a_try, _ in own)
        lines.append(f"    {name}")
        needed = max(score for scores in theirs for score in scores) + 0.01 if theirs else None
        for where in sorted(his_at, key=lambda where: (len(where), where)):
            pooled = [score for scores in his_at[where] for score in scores]
            text = f"      his, {(RANGE[where] if kept else 'at ' + where):16} n {len(his_at[where]):3}: {_spread(pooled)}"
            if needed is not None:
                text += f"   over every other ({needed:.2f}): {100 * np.mean(np.array(pooled) >= needed):3.0f} %"
            if passes_at is not None:
                text += f"   let in at {passes_at:g}: {100 * np.mean(np.array(pooled) >= passes_at):3.0f} %"
            lines.append(text)
        if theirs:
            pooled = [score for scores in theirs for score in scores]
            lines.append(f"      {'others':21} n {len(theirs):3}: {_spread(pooled)}"
                         + (f"{'':33}let in at {passes_at:g}: {100 * np.mean(np.array(pooled) >= passes_at):3.0f} %"
                            if passes_at is not None else ""))
    return lines


def gone_through(tries: list, embedders: dict, gains, learn_gain=None, learn_where=None, his=None, say=print,
                 passes_at=None) -> list:
    """The whole of it: each try's numbers by each model at each gain, the tables said, and the lines for
    the file returned. `tries[i]` has "sound" (the channel as the microphone gave it) beside its tags;
    `embedders` is name -> (speech_of(voice), numbers_of(speech)), speech_of being the lock's; `passes_at`
    is name -> the number that model lets a voice in at, for those that have one."""
    passes_at = passes_at or {}
    voices = [his] if his else (["h"] if any(a_try["voice"] == "h" for a_try in tries)
                                else sorted({a_try["voice"] for a_try in tries}))
    rows = []
    for gain in gains:
        loud = [levels(a_try["sound"], gain) for a_try in tries]
        say(f"\nThe app's gain {gain:g}: of {len(tries)} tries, {sum(1 for level in loud if level['app_cut_pct'] >= 0.2)} "
            f"with a fifth of a hundredth and more cut off; at the microphone's own full scale "
            f"{sum(1 for level in loud if level['mic_rail_pct'] >= 0.2)}"
            + (f"   (the voice learned at the gain {learn_gain:g})" if learn_gain not in (None, gain) else ""))
        for name, (speech_of, numbers_of) in embedders.items():
            def numbered(at_gain):
                found, took, spoken = [], 0.0, 0.0
                for a_try in tries:
                    speech = speech_of(as_the_lock_is_given(a_try["sound"], at_gain))
                    began = time.monotonic()
                    found.append((numbers_of(speech) if len(speech) >= ENOUGH_S * RATE else None, len(speech) / RATE))
                    took, spoken = took + time.monotonic() - began, spoken + len(speech) / RATE
                return found, took / max(spoken, 1e-6)
            tested, per_second = numbered(gain)
            learned = tested if learn_gain in (None, gain) else numbered(learn_gain)[0]
            for a_try, (_, speech_s) in zip(tries, tested):
                a_try["speech_s"] = round(speech_s, 2)
            say(f"  {name}   ({1000 * per_second:.0f} ms a second of speech here)")
            as_his, as_anothers, all_own, all_others, learned_voices = {}, {}, [], [], 0
            for voice in voices:
                # Learned from the sound at `learn_gain`, held against the sound at `gain`.
                own, others, profiles = held_against([found for found, _ in tested], tries, voice, learn_where,
                                                     [found for found, _ in learned])
                if not profiles:
                    continue
                learned_voices += 1
                all_own += [(tries[i], scores) for i, scores in own.items()]
                all_others += [(tries[i], scores) for i, scores in others.items()]
                for i, scores in own.items():
                    as_his[i] = float(np.median(scores))
                for i, scores in others.items():
                    as_anothers[i] = max(as_anothers.get(i, -1.0), max(scores))
            if not learned_voices:
                say(f"    no voice here has {LEARNS_FROM} long sentences of {LEARNS_FROM_S:g} s of speech to learn it from"
                    + (f" (at {', '.join(sorted(learn_where))})" if learn_where else ""))
            elif len(voices) > 1:
                say(f"    (each of {learned_voices} voices as her owner in turn, together)")
            for line in table(all_own, all_others, passes_at.get(name)):
                say(line)
            for i, a_try in enumerate(tries):
                rows.append({"file": a_try["file"], "voice": a_try["voice"], "what": a_try["what"], "where": a_try["where"],
                             "mic_gain": a_try["mic_gain"], "app_gain": gain, "model": name, "speech_s": a_try["speech_s"],
                             **loud[i],
                             "as_his": round(as_his[i], 3) if i in as_his else None,
                             "as_anothers": round(as_anothers[i], 3) if i in as_anothers else None})
    return rows


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("folders", metavar="DIR", nargs="+", type=Path, help="where the kept sound is")
    parser.add_argument("--models", metavar="DIR", type=Path, help="where the newer models' files are")
    parser.add_argument("--gains", metavar="N", nargs="+", type=float, default=[1.0, 3.0],
                        help="the app's gains to go through (1 is the app's; 3 is what it was until 15 December)")
    parser.add_argument("--learn-gain", metavar="N", type=float,
                        help="learn the voice from the sound at this gain, whatever gain the tries are held against it at")
    parser.add_argument("--learn-where", metavar="A,B", help="learn it only from tries at these ranges (or volumes); "
                        "kept sound: near (1) when this is not given")
    parser.add_argument("--his", metavar="VOICE", help="the voice to take for her owner's (h, or a made voice's name)")
    parser.add_argument("--mic", metavar="N", type=float, help="only the tries kept with the microphone's own gain at this")
    parser.add_argument("--channel", type=int, default=0, help="the microphone's channel (0 is the app's)")
    parser.add_argument("--out", metavar="FILE", type=Path, help="a line a try for each gain and model, numbers only")
    options = parser.parse_args()

    tries = []
    for folder in options.folders:
        for path in sorted(folder.glob("*.wav")):
            tags = named(path)
            if tags is not None:
                tries.append({**tags, "file": path.name, "sound": given(path, options.channel)})
    kept_at = sorted({a_try["mic_gain"] for a_try in tries if a_try["mic_gain"] is not None})
    tries = at_the_microphones(tries, options.mic)
    if not tries:
        print("No kept try in " + ", ".join(str(folder) for folder in options.folders)
              + (f" with the microphone's gain at {options.mic:g}" if options.mic is not None else ""), file=sys.stderr)
        return 1
    if options.mic is None and len(kept_at) > 1:
        print("These tries were kept at more than one gain of the microphone's ("
              + ", ".join(f"{gain:g}" for gain in kept_at) + "), and are gone through together: say --mic N for one.",
              flush=True)
    learn_where = (set(options.learn_where.split(",")) if options.learn_where
                   else {"1"} if all(a_try["kept"] for a_try in tries) else None)

    import torch  # noqa: F401  before resemblyzer: imported after it on the board, torch fails
    from boot.enrollment import VoiceEnrollment
    import models

    lock = VoiceEnrollment()
    lock.warm_up()

    def speech_of(voice):
        return lock._speech(voice, RATE)

    embedders = {"resemblyzer (the lock's)": (speech_of, lambda speech: _of_length_one(lock._embed(speech)))}
    there = models.found(options.models) if options.models else {}
    for name, path in there.items():
        embedders[f"wespeaker {name}"] = (speech_of, models.Model(path).numbers)
    missing = sorted(set(models.FILES) - set(there))
    print(f"{len(tries)} tries: " + ", ".join(f"{sum(1 for a_try in tries if a_try['voice'] == voice)} of {voice}"
                                              for voice in sorted({a_try['voice'] for a_try in tries}))
          + (f". Not gone through, their files not being in --models: {', '.join(missing)}." if missing else "."), flush=True)

    from core.config import EMBEDDING_MATCH_THRESHOLD
    rows = gone_through(tries, embedders, options.gains, options.learn_gain, learn_where, options.his,
                        say=lambda line: print(line, flush=True),
                        passes_at={"resemblyzer (the lock's)": EMBEDDING_MATCH_THRESHOLD})
    if options.out:
        options.out.parent.mkdir(parents=True, exist_ok=True)
        with open(options.out, "w", newline="") as file:
            writer = csv.DictWriter(file, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
        print(f"\n{options.out}")
    return 0


def _of_length_one(numbers) -> np.ndarray:
    numbers = np.asarray(numbers, dtype=np.float64)
    return numbers / (np.linalg.norm(numbers) + 1e-8)


if __name__ == "__main__":
    sys.exit(main())
