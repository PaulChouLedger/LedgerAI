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
                           log_of_the_start_that_failed, token_in,
                           without_what_was_said)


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
    made = Reporter(token="123:abc", queue=tmp_path, post=_posts(sent), put_back=tmp_path / "update_put_back")
    made._start()
    made.close()
    assert sent == []


def test_a_pack_that_is_proven_is_said_once_without_a_word_about_a_log(tmp_path, monkeypatch):
    """Not at the start from it, as until 14 December: a pack that started and was put back a
    quarter of an hour later had by then been called installed."""
    monkeypatch.setattr("device.report._stamp", lambda: "commit: 4f2a9c1\nbranch: HEAD\n")
    monkeypatch.setattr("device.report.own_name", lambda: "aura-k7m2.local")
    sent = []
    made = Reporter(token="123:abc", queue=tmp_path / "queue", post=_posts(sent), put_back=tmp_path / "update_put_back")
    made._start()
    assert sent == [], "a start from a pack says nothing yet"
    bus.emit("update.installed", commit="4f2a9c1")
    made._flush()
    made._start()
    made.close()
    bus.emit("update.installed", commit="4f2a9c1")
    assert sent == [("sendMessage", f"From aura-k7m2\ncommit: 4f2a9c1\n\n{INSTALLED}")]
    assert list((tmp_path / "queue").glob("*.json")) == []


def test_a_pack_proven_without_a_network_is_said_when_there_is_one(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report.own_name", lambda: "aura-k7m2.local")

    def offline(url, fields, filename="", file_bytes=b""):
        raise OSError("offline")
    made = Reporter(token="123:abc", queue=tmp_path / "queue", post=offline, put_back=tmp_path / "update_put_back")
    made._on_installed(commit="4f2a9c1")
    made._flush()
    assert len(list((tmp_path / "queue").glob("*.json"))) == 1
    sent = []
    made._post = _posts(sent)
    made._start()
    made.close()
    assert [text.splitlines()[0] for _, text in sent] == ["From aura-k7m2"]
    assert INSTALLED in sent[0][1] and "log" not in sent[0][1]
    assert list((tmp_path / "queue").glob("*.json")) == []


# --- a pack that was put back -------------------------------------------------------

PACK, BEFORE = "b" * 40, "a" * 40


def put_back_line(why: str, when: str = "2026-12-14T21:03:00Z") -> str:
    """A line as setup/update_guard.sh writes it."""
    return "\t".join(["c" * 64, PACK, BEFORE, when, why]) + "\n"


def _files_too(sent):
    def post(url, fields, filename="", file_bytes=b""):
        sent.append((url.rsplit("/", 1)[1], fields.get("text", "") or file_bytes.decode()))
        return {"ok": True}
    return post


def test_a_pack_that_was_put_back_is_told_once_with_why_and_the_log_of_the_start_that_failed(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report._stamp", lambda: f"commit: {BEFORE}\n")
    monkeypatch.setattr("device.report.own_name", lambda: "aura-k7m2.local")
    kept = tmp_path / "update_put_back"
    kept.write_text(put_back_line("it did not finish starting"))
    sent = []
    made = Reporter(token="123:abc", queue=tmp_path / "queue", post=_files_too(sent), put_back=kept,
                    failed_log=lambda: "Traceback: the start that failed")
    made._start()
    assert sent == [
        ("sendMessage", f"From aura-k7m2\ncommit: {BEFORE}\n\nThe pack bbbbbbbb was put back: it did not finish "
                        "starting. aaaaaaaa runs again. (2026-12-14T21:03:00Z)"),
        ("sendDocument", "Traceback: the start that failed"),
    ]
    made._start()
    assert len(sent) == 2, "the next start says nothing of it"
    # Another pack, or the same one forgiven, is put back later: that one is told, and only that one.
    with kept.open("a") as out:
        out.write(put_back_line("it could not look for an update", "2026-12-15T03:10:00Z"))
    made._start()
    made.close()
    assert [kind for kind, _ in sent[2:]] == ["sendMessage", "sendDocument"]
    assert "it could not look for an update. aaaaaaaa runs again. (2026-12-15T03:10:00Z)" in sent[2][1]
    assert (tmp_path / "update_put_back.told").read_text() == "2\n"
    assert list((tmp_path / "queue").glob("*.json")) == []


def test_two_packs_put_back_since_the_chat_was_told_are_told_in_their_order_and_the_log_goes_with_the_last(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report.own_name", lambda: "aura-k7m2.local")
    kept = tmp_path / "update_put_back"
    kept.write_text(put_back_line("it could not look for an update", "2026-12-14T21:03:00Z")
                    + put_back_line("it did not finish starting", "2026-12-15T03:10:00Z"))
    asked = []
    sent = []
    made = Reporter(token="123:abc", queue=tmp_path / "queue", post=_files_too(sent), put_back=kept,
                    failed_log=lambda: asked.append(1) or "the log of the last start that failed")
    made._start()
    made.close()
    assert [kind for kind, _ in sent] == ["sendMessage", "sendMessage", "sendDocument"] and asked == [1]
    assert "(2026-12-14T21:03:00Z)" in sent[0][1] and "(2026-12-15T03:10:00Z)" in sent[1][1]
    assert sent[2][1] == "the log of the last start that failed"


def test_what_is_kept_is_sent_oldest_first_also_when_kept_in_the_same_second(tmp_path):
    sent = []
    made = Reporter(token="123:abc", queue=tmp_path, post=_posts(sent))
    for number in range(12):
        made._keep(f"line {number}", "", "", "", report=False)
    made._flush()
    made.close()
    assert [text.splitlines()[-1] for _, text in sent] == [f"line {number}" for number in range(12)]


def test_a_pack_put_back_without_a_network_is_told_when_there_is_one_and_not_twice(tmp_path, monkeypatch):
    """A pack that broke the Wi-Fi is put back with no network to say so on."""
    monkeypatch.setattr("device.report.own_name", lambda: "aura-k7m2.local")
    kept = tmp_path / "update_put_back"
    kept.write_text(put_back_line("it stood still while it started"))

    def offline(url, fields, filename="", file_bytes=b""):
        raise OSError("offline")
    made = Reporter(token="123:abc", queue=tmp_path / "queue", post=offline, put_back=kept, failed_log=lambda: "")
    made._start()
    made._start()
    assert len(list((tmp_path / "queue").glob("*.json"))) == 1
    sent = []
    made._post = _files_too(sent)
    made._start()
    made.close()
    assert [kind for kind, _ in sent] == ["sendMessage"], "no log could be read: the line goes without one"
    assert "was put back: it stood still while it started" in sent[0][1]


def test_a_puck_with_no_token_keeps_the_line_until_it_has_one(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report.token_in", lambda _path: "")
    kept = tmp_path / "update_put_back"
    kept.write_text(put_back_line("it did not finish starting"))
    made = Reporter(queue=tmp_path / "queue", post=_posts([]), put_back=kept, failed_log=lambda: "")
    made._start()
    made.close()
    assert len(list((tmp_path / "queue").glob("*.json"))) == 1 and (tmp_path / "update_put_back.told").is_file()


def test_the_log_that_goes_with_it_ends_at_the_guards_line_and_leaves_out_what_was_said():
    log = ("boot ok\nHEARD: the alarm code\n[update] The pack is in place — restarting\n"
           "Traceback (most recent call last):\nSystemExit: made to fail\n"
           f"[update] The pack {PACK[:8]} is put back: it did not finish starting. {BEFORE[:8]} runs again\n"
           "[boot] Complete (16.7s)\n[mic] \"who is the plumber\"\n")
    assert log_of_the_start_that_failed(log) == (
        "boot ok\n[update] The pack is in place — restarting\n"
        "Traceback (most recent call last):\nSystemExit: made to fail\n"
        f"[update] The pack {PACK[:8]} is put back: it did not finish starting. {BEFORE[:8]} runs again")
    assert log_of_the_start_that_failed("boot ok\n[boot] Complete (16.7s)\n") == "", "the line is no longer in reach"
    # The words are the guard's own.
    guard = (REPO / "setup" / "update_guard.sh").read_text()
    assert 'echo "[update] The pack ${pack:0:8} is put back: $why. ${back:0:8} runs again"' in guard


def test_the_log_is_read_from_the_apps_unit_where_the_guard_writes(monkeypatch):
    import device.report as report
    asked = []

    def run(command, **_kw):
        asked.append(command)
        return type("Done", (), {"returncode": 0, "stdout": "a start\n[update] The pack 1 is put back: why. 2 runs again\nafter\n"})()
    monkeypatch.setattr(report.subprocess, "run", run)
    assert report.log_before_the_pack_was_put_back() == "a start\n[update] The pack 1 is put back: why. 2 runs again"
    assert asked[0][:3] == ["journalctl", "-u", "aura4.service"]
    unit = (REPO / "setup" / "units" / "aura4.service.in").read_text()
    assert "ExecStartPre=-@AURA_GUARD@ start" in unit, "what it prints is in that unit's log"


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


def test_the_reporter_hears_of_a_proven_pack_on_the_bus_and_is_listening_before_the_updater_starts():
    wired = (REPO / "aura" / "aura.py").read_text()
    assert wired.index("Reporter().start()") < wired.index("Updater().start()")
    assert "installed=" not in wired
    assert 'bus.emit("update.installed", commit=commit)' in (REPO / "aura" / "device" / "update.py").read_text()
    assert 'bus.on("update.installed", self._on_installed)' in (REPO / "aura" / "device" / "report.py").read_text()
