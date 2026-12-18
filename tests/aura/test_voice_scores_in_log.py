"""tools/voice/scores_in_log.py: what the lock made of everything said to her open, counted from the log.

The lines it reads are written here by the lock itself (aura/boot/lock.py, `is_hers`), with a stand-in
for the voice she learned, so the tool cannot fall behind what the lock prints.
"""
import importlib
import importlib.util
import sys
import types
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
RATE = 16000


@pytest.fixture
def tool():
    spec = importlib.util.spec_from_file_location("voice_scores_in_log", REPO / "tools" / "voice" / "scores_in_log.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Voices:
    """Stands in for the voice she learned: a recording's first sample is its score; of -1, it cannot be compared."""
    is_first_boot = staticmethod(lambda: False)
    warm_up = staticmethod(lambda: 0.1)

    @staticmethod
    def compare(audio, rate=RATE, enough_s=None):
        seconds = len(audio) / rate
        if audio[0] < 0:
            raise RuntimeError("no model")
        return types.SimpleNamespace(user_id=None, score=None if seconds < enough_s else float(audio[0]), speech_s=seconds)


@pytest.fixture
def lock(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("boot.lock", "boot.passcode", "boot.reset", "core.bus", "core.state"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    module = importlib.import_module("boot.lock")
    monkeypatch.setattr(module, "LOOKS_EVERY_S", 3600.0)
    passcode = sys.modules["boot.passcode"].Passcode(tmp_path / "passcode.json", rounds=1000)
    passcode.set("271828")
    reset = sys.modules["boot.reset"].Reset(tmp_path, types.SimpleNamespace(), restart=lambda: None)
    lock = module.Lock(Voices(), passcode, module.Kept(tmp_path / "lock.json"), reset)
    yield types.SimpleNamespace(module=module, is_hers=lock.is_hers,
                                says=lambda event, **said: module.bus.emit(event, **said))
    lock.stop()


def said(score, seconds):
    sound = np.zeros(int(seconds * RATE), np.float32)
    sound[0] = score
    return sound


def test_it_counts_the_locks_own_lines_by_what_was_said_and_how_much_speech_there_was(tool, lock, capsys, monkeypatch):
    for score in (0.12, 0.18, 0.22, 0.41, 0.48, 0.55):
        lock.is_hers("wake", said(score, 0.7))
    lock.is_hers("wake", said(0.5, 0.2))                    # too little speech
    lock.is_hers("wake", said(-1, 0.7))                     # could not be compared
    for score, seconds in ((0.33, 1.5), (0.62, 1.5), (0.21, 3.0), (0.71, 3.0), (0.74, 4.2)):
        lock.is_hers("question", said(score, seconds))
    lock.says("security.owner_only", on=True)               # General's row: held to his voice from here
    lock.is_hers("reply", said(0.66, 2.5))
    log = capsys.readouterr().out + "[mic] \"The wake phrase: the voice she learned (score 0.99\" (conf=-0.20)\n"
    found = tool.read(log.splitlines())
    assert [len(found[thing]["told"]) for thing in tool.THINGS] == [6, 5, 1]
    assert found["The wake phrase"]["too little"] == 1 and found["The wake phrase"]["not told"] == 1
    assert found["A reply with no wake phrase"]["told"] == [(0.66, 0.40, 2.5, 0.0, True)], "held, as its line says"
    report = tool.report(found, needs=0.35)
    assert "The wake phrase: 6 told of, 1 with too little speech to tell by, 1 that could not be told" in report
    assert "  held to his voice when it was said: 0 of 6;" in report
    assert ("  under 1 s of speech: 6, scores 0.12 to 0.55; taken for his voice with 0.22 needed: 4; with 0.35: 3\n"
            "    at each tenth  0.1: 2  0.2: 1  0.4: 2  0.5: 1") in report
    assert "  1 to 2 s: 2, scores 0.33 to 0.62; taken for his voice with 0.40 needed: 1; with 0.35: 1" in report
    assert "  2 s and more: 3, scores 0.21 to 0.74; taken for his voice with 0.40 needed: 2; with 0.35: 2" in report
    assert "A reply with no wake phrase: 1 told of, 0 with too little speech to tell by, 0 that could not be told" in report
    assert "  held to his voice when it was said: 1 of 1;" in report


def test_it_reads_nothing_but_the_locks_lines_of_the_three_and_prints_no_word_that_was_said(tool, capsys, tmp_path):
    log = tmp_path / "log"
    log.write_text("Dec 16 15:00:01 ubuntu start_aura.sh[113078]: [lock] The wake phrase: not the voice she learned "
                   "(score 0.21, 0.30 needed; 0.6 s of speech, compared in 0.07 s); nothing is held to it\n"
                   "Dec 16 15:00:04 ubuntu start_aura.sh[113078]: [mic] \"Who is the plumber?\" (conf=-0.20, nsp=0.00)\n"
                   "Dec 16 15:00:04 ubuntu start_aura.sh[113078]: [lock] The Security page: the voice she learned (score 0.80)\n"
                   "Dec 16 15:00:05 ubuntu start_aura.sh[113078]: [lock] Opened by her voice (score 0.71, 0.50 needed)\n")
    tool.main([str(log)])
    out = capsys.readouterr().out
    assert "The wake phrase: 1 told of" in out and "What followed the wake phrase: 0 told of" in out
    assert "plumber" not in out and "0.80" not in out and "0.71" not in out
    source = (REPO / "tools" / "voice" / "scores_in_log.py").read_text()
    assert [line.split()[1] for line in source.splitlines() if line.startswith(("import ", "from "))] == ["argparse", "re", "sys"], \
        "it needs nothing but Python: it is run where the log is read, which has not the app's environment"
