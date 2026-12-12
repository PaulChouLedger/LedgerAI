"""A spoken report is sent to one Telegram chat, with the handle the user typed.

The token is read from a file. Nothing here is taken from the environment,
and the tests stand in for the network.
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from typing import Optional                       # noqa: E402

from core.bus import bus                          # noqa: E402
from device.report import (CHAT_ID, INSTALLED, Reporter, deliver,     # noqa: E402
                           token_in, without_what_was_said)


def _what_a_recording_does(*args):
    """The listener's own function, loaded without importing it: that import
    needs torch, which these tests do not."""
    source = (REPO / "aura" / "speech" / "listener.py").read_text()
    start = source.index("def _what_a_recording_does")
    end = source.index("\n# ---", start)
    namespace: dict = {}
    exec(source[start:end], {"Optional": Optional}, namespace)
    return namespace["_what_a_recording_does"](*args)


@pytest.fixture
def reporter(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report.recent_log", lambda: "boot ok\nerror: the disk timed out")
    made = Reporter(token="123:abc", queue=tmp_path, post=lambda *a, **k: {"ok": True})
    yield made
    made.close()


def test_the_placeholder_is_not_a_token(tmp_path):
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=your_telegram_bot_token\n")
    assert token_in(env) == ""
    env.write_text('# comment\nTELEGRAM_BOT_TOKEN="123:abc"\n')
    assert token_in(env) == "123:abc"
    assert token_in(tmp_path / "missing") == ""


def test_the_log_that_is_sent_leaves_out_what_was_said():
    log = without_what_was_said(
        "boot ok\nHEARD: the alarm code\nSAID [40ms]: good morning\n"
        "[mic] \"what is the code\"\nWoken by: hello\nIgnoring transcript while muted: hi\n"
        "error: the disk timed out")
    assert log == "boot ok\nerror: the disk timed out"


def test_a_recording_for_a_report_is_not_answered():
    assert _what_a_recording_does(0, 0, "Who is the plumber?") == "answer"
    assert _what_a_recording_does(0, 0, "") == "drop"
    assert _what_a_recording_does(3, 3, "She stopped halfway.") == "report"
    assert _what_a_recording_does(3, 0, "She stopped halfway.") == "drop"   # the page was closed
    assert _what_a_recording_does(3, 3, "") == "drop"


def test_a_report_is_sent_to_the_one_chat_with_the_handle_and_the_log(reporter):
    sent = []
    heard = []

    def post(url, fields, filename="", file_bytes=b""):
        sent.append((url, fields, filename, file_bytes))
        return {"ok": True}

    def on_sent(**_kw):
        heard.append("sent")

    reporter._post = post
    bus.on("report.sent", on_sent)
    reporter._send("She stopped halfway.", "Elena_Marsh")
    bus.off("report.sent", on_sent)
    assert heard == ["sent"]
    assert sent[0][0].endswith("/sendMessage") and "123:abc" in sent[0][0]
    assert sent[0][1]["chat_id"] == CHAT_ID
    assert "@Elena_Marsh" in sent[0][1]["text"]
    assert "She stopped halfway." in sent[0][1]["text"]
    assert "The recent log is attached." in sent[0][1]["text"]
    assert sent[1][0].endswith("/sendDocument")
    assert b"error: the disk timed out" in sent[1][3]
    assert b"HEARD" not in sent[1][3]


def test_a_report_that_cannot_be_sent_is_kept_and_sent_later(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report.recent_log", lambda: "")
    calls = {"n": 0}

    def post(url, fields, filename="", file_bytes=b""):
        calls["n"] += 1
        if calls["n"] == 1:
            raise OSError("offline")
        return {"ok": True}

    made = Reporter(token="123:abc", queue=tmp_path, post=post)
    heard = []

    def on_saved(**_kw):
        heard.append("saved")

    bus.on("report.saved", on_saved)
    made._send("Send this later.", "Elena_Marsh")
    bus.off("report.saved", on_saved)
    made.close()
    assert heard == ["saved"] and len(list(tmp_path.glob("*.json"))) == 1
    made._flush()
    assert list(tmp_path.glob("*.json")) == [] and calls["n"] == 2


def _posts(sent):
    def post(url, fields, filename="", file_bytes=b""):
        sent.append((url.rsplit("/", 1)[1], fields.get("text", "")))
        return {"ok": True}
    return post


def test_a_start_says_nothing_to_the_chat(tmp_path):
    """Every start, and so every deploy, posted "Aura is up." to the group."""
    sent = []
    made = Reporter(token="123:abc", queue=tmp_path, post=_posts(sent))
    made._start()
    made.close()
    assert sent == []


def test_the_first_start_from_a_new_pack_is_said_once_without_a_word_about_a_log(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report._stamp", lambda: "commit: 4f2a9c1\nbranch: HEAD\n")
    monkeypatch.setattr("device.report.own_name", lambda: "aura-k7m2.local")
    sent = []
    made = Reporter(token="123:abc", queue=tmp_path, post=_posts(sent))
    made._start(installed=True)
    made._start()
    made.close()
    assert sent == [("sendMessage", f"From aura-k7m2\ncommit: 4f2a9c1\n\n{INSTALLED}")]
    assert list(tmp_path.glob("*.json")) == []


def test_a_pack_installed_without_a_network_is_said_when_there_is_one(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report.own_name", lambda: "aura-k7m2.local")

    def offline(url, fields, filename="", file_bytes=b""):
        raise OSError("offline")
    made = Reporter(token="123:abc", queue=tmp_path, post=offline)
    made._start(installed=True)
    assert len(list(tmp_path.glob("*.json"))) == 1
    sent = []
    made._post = _posts(sent)
    made._start()
    made.close()
    assert [text.splitlines()[0] for _, text in sent] == ["From aura-k7m2"]
    assert INSTALLED in sent[0][1] and "log" not in sent[0][1]
    assert list(tmp_path.glob("*.json")) == []


def test_a_report_says_which_device_it_is_from_by_the_name_the_device_has_on_the_network(monkeypatch):
    """Both boards call themselves "ubuntu", so the group could not tell whose report it had."""
    monkeypatch.setattr("device.report.socket.gethostname", lambda: "ubuntu")
    monkeypatch.setattr("device.report.own_name", lambda: "aura-k7m2.local")
    sent = []
    assert deliver("The clock is wrong.", "a log", "123:abc", post=_posts(sent), handle="rafael")
    assert sent[0][1].splitlines()[:2] == ["Report from aura-k7m2", "@rafael"]


def test_a_machine_with_no_id_to_make_a_name_from_says_its_hostname(monkeypatch):
    monkeypatch.setattr("device.report.socket.gethostname", lambda: "a-mac")
    monkeypatch.setattr("device.report.own_name", lambda: "")
    sent = []
    assert deliver("The clock is wrong.", "", "123:abc", post=_posts(sent))
    assert sent[0][1].splitlines()[0] == "Report from a-mac"


def test_the_app_tells_the_reporter_whether_this_start_is_from_a_new_pack():
    wired = (REPO / "aura" / "aura.py").read_text()
    assert "installed = mark_booted(config.WORKSPACE_ROOT)" in wired
    assert "Reporter().start(installed=installed)" in wired
