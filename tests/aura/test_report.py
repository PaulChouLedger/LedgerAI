"""A spoken report is sent to the household's Telegram group, or kept until it can be.

The group is learned from the scan that adds the reports bot. The token is
read from a file. Nothing here is taken from the environment, and the tests
stand in for the network.
"""

import io
import sys
import urllib.error
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from typing import Optional                       # noqa: E402

from core.bus import bus                          # noqa: E402
from device.qr import modules, write_qr           # noqa: E402
from device.report import (Reporter,              # noqa: E402
                           chat_in, group_id, report_token, token_in, without_what_was_said)

GROUP = "-10055"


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
    made = Reporter(token="123:abc", chat_id=GROUP, queue=tmp_path, post=lambda *a, **k: {"ok": True})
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


def test_a_report_is_sent_to_the_one_chat_with_the_log(reporter):
    sent = []
    heard = []

    def post(url, fields, filename="", file_bytes=b""):
        sent.append((url, fields, filename, file_bytes))
        return {"ok": True}

    def on_sent(**_kw):
        heard.append("sent")

    reporter._post = post
    bus.on("report.sent", on_sent)
    reporter._send("She stopped halfway.")
    bus.off("report.sent", on_sent)
    assert heard == ["sent"]
    assert sent[0][0].endswith("/sendMessage") and "123:abc" in sent[0][0]
    assert sent[0][1]["chat_id"] == GROUP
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

    made = Reporter(token="123:abc", chat_id=GROUP, queue=tmp_path, post=post)
    heard = []

    def on_saved(**_kw):
        heard.append("saved")

    bus.on("report.saved", on_saved)
    made._send("Send this later.")
    bus.off("report.saved", on_saved)
    made.close()
    assert heard == ["saved"] and len(list(tmp_path.glob("*.json"))) == 1
    made._flush()
    assert list(tmp_path.glob("*.json")) == [] and calls["n"] == 2


def test_a_report_with_no_group_is_kept_and_not_sent_elsewhere(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report.recent_log", lambda: "")
    posted = []
    made = Reporter(token="123:abc", queue=tmp_path, chat_file=tmp_path / "chat", post=lambda *a, **k: posted.append(a))
    made._send("Nowhere to send this.")
    made.close()
    assert posted == [] and len(list(tmp_path.glob("*.json"))) == 1


def test_the_reports_token_and_the_group_are_read_from_their_files(tmp_path):
    token = tmp_path / "token"
    chat = tmp_path / "chat"
    assert report_token(token) == "" and chat_in(chat) == ""
    token.write_text("your_telegram_bot_token\n")
    assert report_token(token) == ""
    token.write_text("123:abc\n")
    chat.write_text("-10055\n")
    assert report_token(token) == "123:abc" and chat_in(chat) == "-10055"
    chat.write_text("not a chat\n")
    assert chat_in(chat) == ""


def test_only_the_group_from_this_scan_counts():
    code = "puck-test"
    updates = [
        {"message": {"text": "/start puck-old", "chat": {"id": -1, "type": "group"}}},
        {"message": {"text": "/start puck-test", "chat": {"id": 42, "type": "private"}}},
        {"message": {"text": "/start@AuraReportsBot puck-test", "chat": {"id": -10055, "type": "supergroup"}}},
    ]
    assert group_id(updates, code) == "-10055"
    assert group_id(updates, "puck-other") == ""


def test_the_code_is_a_qr_picture(tmp_path):
    url = "https://t.me/AuraReportsBot?startgroup=puck-test"
    rows = modules(url)
    finder = ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"]
    assert ["".join("1" if dark else "0" for dark in row[:7]) for row in rows[:7]] == finder
    picture = tmp_path / "qr.png"
    write_qr(picture, url)
    header = picture.read_bytes()[:24]
    assert header.startswith(b"\x89PNG\r\n\x1a\n")
    side = (len(rows) + 8) * 10
    assert int.from_bytes(header[16:20], "big") == side


def _reports(tmp_path, ask):
    made = Reporter(token="123:abc", queue=tmp_path, chat_file=tmp_path / "chat",
                    token_file=tmp_path / "missing", ask=ask)
    made._code = lambda: "puck-test"
    made._listen = 1
    return made


def test_scanning_saves_the_group_and_ignores_any_other(tmp_path, monkeypatch):
    calls = {"updates": 0}

    def ask(token, method, fields=None, timeout=30):
        assert token == "123:abc"
        if method == "getMe":
            return {"ok": True, "result": {"username": "AuraReportsBot"}}
        calls["updates"] += 1
        if calls["updates"] == 1:
            assert "offset" not in fields
            return {"ok": True, "result": [
                {"update_id": 4, "message": {"text": "/start puck-old", "chat": {"id": -1, "type": "group"}}},
            ]}
        assert fields["offset"] == 5
        return {"ok": True, "result": [
            {"update_id": 6, "message": {"text": "/start@AuraReportsBot puck-test",
                                         "chat": {"id": -10055, "type": "supergroup"}}},
        ]}

    urls = []
    real = write_qr

    def wrapped(path, url):
        urls.append(url)
        real(path, url)

    monkeypatch.setattr("device.report.write_qr", wrapped)
    (tmp_path / "puck-old.png").write_bytes(b"old")
    heard = []

    def on_linked(**_kw):
        heard.append("linked")

    bus.on("report.linked", on_linked)
    made = _reports(tmp_path, ask)
    try:
        made._wait_for_the_group(1)
    finally:
        bus.off("report.linked", on_linked)
        made.close()
    assert heard == ["linked"]
    assert urls == ["https://t.me/AuraReportsBot?startgroup=puck-test"]
    assert (tmp_path / "chat").read_text() == "-10055\n"
    assert not (tmp_path / "puck-old.png").exists()
    assert (tmp_path / "puck-test.png").read_bytes().startswith(b"\x89PNG")


def test_leaving_the_page_does_not_save_a_group_that_arrives_after(tmp_path):
    def ask(token, method, fields=None, timeout=30):
        if method == "getMe":
            return {"ok": True, "result": {"username": "AuraReportsBot"}}
        made._listen += 1
        return {"ok": True, "result": [
            {"update_id": 1, "message": {"text": "/start puck-test", "chat": {"id": -10055, "type": "group"}}},
        ]}

    made = _reports(tmp_path, ask)
    made._wait_for_the_group(1)
    made.close()
    assert not (tmp_path / "chat").exists()


def test_a_bot_already_being_listened_to_is_said_so(tmp_path):
    def ask(token, method, fields=None, timeout=30):
        if method == "getMe":
            return {"ok": True, "result": {"username": "AuraReportsBot"}}
        raise urllib.error.HTTPError("https://example/getUpdates", 409, "Conflict", None, io.BytesIO(b""))

    heard = []

    def on_failed(**_kw):
        heard.append("failed")

    bus.on("report.failed", on_failed)
    made = _reports(tmp_path, ask)
    try:
        made._wait_for_the_group(1)
    finally:
        bus.off("report.failed", on_failed)
        made.close()
    assert heard == ["failed"] and not (tmp_path / "chat").exists()


def test_a_page_with_no_bot_does_not_ask_telegram(tmp_path):
    def ask(*_a, **_kw):
        raise AssertionError("asked")

    heard = []

    def on_unset(**_kw):
        heard.append("unset")

    made = Reporter(queue=tmp_path, chat_file=tmp_path / "chat", token_file=tmp_path / "missing", ask=ask)
    bus.on("report.unset", on_unset)
    try:
        made._on_link()
    finally:
        bus.off("report.unset", on_unset)
        made.close()
    assert heard == ["unset"]
