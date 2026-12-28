"""tools/voice/written.py: how many words Whisper gets wrong of a session's kept sentences, by the
microphone's own gain, with numbers only written."""
import importlib.util
import sys
from pathlib import Path

import numpy as np

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "tools" / "voice"))
spec = importlib.util.spec_from_file_location("voice_written", REPO / "tools" / "voice" / "written.py")
written = importlib.util.module_from_spec(spec)
spec.loader.exec_module(written)


def test_words_wrong_are_counted_whatever_the_case_and_the_stops():
    assert written.wrong("What time is it?", "what time is it") == 0
    assert written.wrong("What do you know about the game?", "Who do you know about the game's?") == 2
    assert written.wrong("Tell me more.", "") == 3


def test_whisper_is_given_the_recording_as_the_listener_gives_it():
    given = np.zeros((16000 * 5, 2), np.int16)
    assert len(written.recording(given, 16000)) == 16000 * 4 - int(0.7 * 16000)
    listener = (REPO / "aura" / "speech" / "listener.py").read_text()
    assert f"WHISPER_BEGINS_AFTER_S = {written.BEGINS_AFTER_S}\n" in listener
    assert "_diag_rejected(\"(audio)\", reason)" in listener and "def why_not_answered(text: str, avg_log_prob: float, no_speech_prob: float" in listener


def test_only_numbers_are_kept_and_the_table_holds_the_gains_side_by_side():
    session = written.session
    asked = session.WORDS["t"][0]
    rows = [{"n": 1.0, "who": "h", "what": "t", "range": "1", "line": 0.0, "begins": 0.0, "mic_gain": 2.0, "rec_rail_pct": 1.0},
            {"n": 2.0, "who": "h", "what": "t", "range": "1", "line": 0.0, "begins": 0.0, "mic_gain": 1.0, "rec_rail_pct": 0.0},
            {"n": 3.0, "who": "h", "what": "w", "range": "1", "line": 0.0, "begins": 0.0},
            {"n": 4.0, "who": "h", "what": "l", "range": "1", "line": None, "begins": 0.0}]
    rows = written.counted(rows)
    assert len(rows) == 2
    given = np.zeros((16000 * 4, 2), np.int16)
    done = [written.one(rows[0], given, lambda sound: ("Who " + asked.split(" ", 1)[1], -0.2, 0.0), lambda *_: None),
            written.one(rows[1], given, lambda sound: (asked, -0.1, 0.0), lambda *_: None)]
    assert [row["wrong"] for row in done] == [1, 0] and set(done[0]) == set(written.FIELDS)
    table = "\n".join(written.table(done))
    assert "0 of 1 to the letter" in table and "1 of 1 to the letter" in table
    assert "weekend" not in table + repr(done)
