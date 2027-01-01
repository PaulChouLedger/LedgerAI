"""A spoken report is sent to one Telegram chat, with the handle the user typed.

The token is read from a file. Nothing here is taken from the environment,
and the tests stand in for the network.
"""

import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from typing import Optional                       # noqa: E402

from core.bus import bus                          # noqa: E402
from device.report import (BACKUP_CHAT_ID, CHAT_ID, INSTALLED, Reporter, deliver,     # noqa: E402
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


PUCK_NAME = sys.modules["device.report"].puck_name


@pytest.fixture(autouse=True)
def no_puck_name(monkeypatch):
    """What the settings of the machine the tests run on call the puck is not in what these tests send."""
    monkeypatch.setattr("device.report.puck_name", lambda: "")


@pytest.fixture(autouse=True)
def no_voice_numbers(monkeypatch):
    """The voice's numbers are a file of their own, tested by themselves: here no journal is read for them."""
    monkeypatch.setattr("device.report.recent_voice", lambda: "")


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
    monkeypatch.setattr("device.report.token_in", lambda *_: "")
    kept = tmp_path / "update_put_back"
    kept.write_text(put_back_line("it did not finish starting"))
    made = Reporter(queue=tmp_path / "queue", post=_posts([]), put_back=kept, failed_log=lambda: "")
    made._start()
    made.close()
    assert len(list((tmp_path / "queue").glob("*.json"))) == 1 and (tmp_path / "update_put_back.told").is_file()


# --- two bots ------------------------------------------------------------------------------
# The user, 24 December: "if one bot is lost or down another is there for back up". Everything is sent by
# both, each to its own chat.

MAIN, BACKUP = ("111:main", "-1001"), ("222:backup", "-1002")


def _two_bots(tmp_path, post, **more):
    return Reporter(token=MAIN[0], chat_id=MAIN[1], backup_token=BACKUP[0], backup_chat_id=BACKUP[1],
                    queue=tmp_path / "queue", post=post, put_back=tmp_path / "update_put_back", **more)


def _by_bot(sent, down=(), refuses=None):
    """A post that notes (bot, kind, chat, text); the bots in `down` cannot be reached, and `refuses` is
    (bot, how): how Telegram refuses that one for good."""
    import io
    import urllib.error

    def post(url, fields, filename="", file_bytes=b""):
        bot = "main" if MAIN[0] in url else "backup"
        if bot in down:
            raise OSError("offline")
        if refuses and refuses[0] == bot:
            if refuses[1] == "status":
                raise urllib.error.HTTPError(url, 401, "Unauthorized", {}, io.BytesIO(b'{"ok":false}'))
            return {"ok": False, "error_code": 403, "description": "Forbidden: bot was kicked"}
        sent.append((bot, url.rsplit("/", 1)[1], fields.get("chat_id"), fields.get("text", "")))
        return {"ok": True}
    return post


def test_a_report_is_sent_by_both_bots_each_to_its_own_chat(tmp_path, monkeypatch, capsys):
    monkeypatch.setattr("device.report.recent_log", lambda: "boot ok")
    sent, heard = [], []
    made = _two_bots(tmp_path, _by_bot(sent))
    bus.on("report.sent", on := (lambda **_: heard.append("sent")))
    made._send("She stopped halfway.", "Elena_Marsh")
    bus.off("report.sent", on)
    made.close()
    assert [(bot, kind, chat) for bot, kind, chat, _ in sent] == [
        ("main", "sendMessage", MAIN[1]), ("main", "sendDocument", MAIN[1]),
        ("backup", "sendMessage", BACKUP[1]), ("backup", "sendDocument", BACKUP[1])]
    assert sent[0][3] == sent[2][3] and "She stopped halfway." in sent[0][3]
    assert heard == ["sent"] and not (tmp_path / "queue").exists()
    log = capsys.readouterr().out
    assert "by the main and the backup bot" in log and MAIN[0] not in log and BACKUP[0] not in log


@pytest.mark.parametrize("down", ["main", "backup"])
def test_with_one_bot_down_the_other_sends_and_the_one_that_was_down_sends_it_later(tmp_path, monkeypatch, down):
    monkeypatch.setattr("device.report.recent_log", lambda: "")
    sent, heard = [], []
    made = _two_bots(tmp_path, _by_bot(sent, down=(down,)))
    bus.on("report.sent", on := (lambda **_: heard.append("sent")))
    made._send("First.", "")
    bus.off("report.sent", on)
    up = "backup" if down == "main" else "main"
    assert heard == ["sent"], "either bot is enough to call it sent"
    assert [bot for bot, *_ in sent] == [up]
    [kept] = (tmp_path / "queue").glob("*.json")
    assert json.loads(kept.read_text())["owed"] == [down]
    made._send("Second.", "")
    assert [text.split("\n\n")[1] for bot, _, _, text in sent] == ["First.", "Second."], "the other is not held back"
    made._post = _by_bot(sent)
    made._flush()
    made.close()
    assert [(bot, text.split("\n\n")[1]) for bot, _, _, text in sent[2:]] == [(down, "First."), (down, "Second.")], \
        "in their order, and only by the bot that owed them"
    assert list((tmp_path / "queue").glob("*.json")) == []


def test_with_both_bots_down_it_is_kept_and_both_send_it_later(tmp_path, monkeypatch):
    monkeypatch.setattr("device.report.recent_log", lambda: "")
    sent, heard = [], []
    made = _two_bots(tmp_path, _by_bot(sent, down=("main", "backup")))
    bus.on("report.saved", on := (lambda **_: heard.append("saved")))
    made._send("Later.", "")
    bus.off("report.saved", on)
    assert heard == ["saved"] and sent == []
    made._post = _by_bot(sent)
    made._flush()
    made.close()
    assert [bot for bot, *_ in sent] == ["main", "backup"]
    assert list((tmp_path / "queue").glob("*.json")) == []


@pytest.mark.parametrize("how", ["status", "answer"])
def test_a_bot_telegram_refuses_for_good_owes_nothing(tmp_path, monkeypatch, capsys, how):
    """A revoked token, or a bot put out of its chat, would otherwise have every message kept for ever."""
    monkeypatch.setattr("device.report.recent_log", lambda: "")
    sent = []
    made = _two_bots(tmp_path, _by_bot(sent, refuses=("backup", how)))
    made._send("Only the main bot can send this.", "")
    made._keep("A line of the device's own.", "", "", "", report=False)
    made._flush()
    made.close()
    assert [bot for bot, *_ in sent] == ["main", "main"]
    assert list((tmp_path / "queue").glob("*.json")) == []
    assert "[report] Telegram refuses the backup bot" in capsys.readouterr().out


def test_what_was_kept_before_there_were_two_bots_is_sent_by_both(tmp_path):
    (tmp_path / "queue").mkdir()
    (tmp_path / "queue" / "1.000000-aaaaaaaa.json").write_text(json.dumps(
        {"text": "Kept by the code of before.", "log": "", "stamp": "", "handle": "", "report": False}))
    sent = []
    made = _two_bots(tmp_path, _by_bot(sent))
    made._flush()
    made.close()
    assert [bot for bot, *_ in sent] == ["main", "backup"]


def test_both_tokens_are_read_from_the_env_file_and_a_board_with_one_says_so(tmp_path, monkeypatch, capsys):
    env = tmp_path / ".env"
    env.write_text("TELEGRAM_BOT_TOKEN=111:main\nTELEGRAM_BACKUP_BOT_TOKEN='222:backup'\n")
    monkeypatch.setattr("device.report.ENV_FILE", env)
    monkeypatch.setattr("device.report.BACKUP_CHAT_ID", "-1002")
    made = Reporter(queue=tmp_path / "queue", post=_by_bot([]), put_back=tmp_path / "update_put_back")
    assert made.bots() == {"main": ("111:main", CHAT_ID), "backup": ("222:backup", "-1002")}
    env.write_text("TELEGRAM_BOT_TOKEN=111:main\nTELEGRAM_BACKUP_BOT_TOKEN=your_telegram_bot_token\n")
    assert list(made.bots()) == ["main"]
    made._start()
    made.close()
    assert "[report] Only the main bot can send: there is no second one to fall back on" in capsys.readouterr().out
    assert list(Reporter(token="1:given", queue=tmp_path / "q").bots()) == ["main"], "tokens given: .env is not read"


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


@pytest.mark.parametrize("given, first", [("kitchen", "Report from aura-4eed (kitchen)"), (None, "Report from aura-4eed"),
                                          ("", "Report from aura-4eed"), ("  ", "Report from aura-4eed"),
                                          ("two\nlines", "Report from aura-4eed (two lines)")])
def test_the_name_the_user_gave_the_puck_follows_the_boards_in_parentheses(monkeypatch, given, first):
    """The user, 1 January, 16:02: "Append puck name to board name", as `aura-4eed (puck name)`. Read from the
    app's settings, where the face keeps it."""
    from core.state import state
    monkeypatch.setattr("device.report.own_name", lambda: "aura-4eed.local")
    monkeypatch.setattr("device.report.puck_name", PUCK_NAME)
    monkeypatch.setattr(type(state), "puck_name", property(lambda self: given))
    sent = []
    assert deliver("The clock is wrong.", "a log", "123:abc", post=_posts(sent))
    assert sent[0][1].splitlines()[0] == first


def test_settings_that_cannot_be_read_leave_the_boards_name_alone(monkeypatch):
    from core.state import state

    def fails(self):
        raise OSError("unreadable")
    monkeypatch.setattr("device.report.own_name", lambda: "aura-4eed.local")
    monkeypatch.setattr("device.report.puck_name", PUCK_NAME)
    monkeypatch.setattr(type(state), "puck_name", property(fails))
    sent = []
    assert deliver("The clock is wrong.", "", "123:abc", post=_posts(sent))
    assert sent[0][1].splitlines()[0] == "Report from aura-4eed"


def test_a_line_kept_while_there_was_no_network_has_the_name_of_when_it_is_sent(tmp_path, monkeypatch):
    """The lead's choice, 1 January: as the name is when the line goes, so one kept overnight says which puck
    it is from now."""
    monkeypatch.setattr("device.report.own_name", lambda: "aura-4eed.local")
    names = ["kitchen"]
    monkeypatch.setattr("device.report.puck_name", lambda: names[0])

    def offline(url, fields, filename="", file_bytes=b""):
        raise OSError("offline")
    made = Reporter(token="123:abc", queue=tmp_path / "queue", post=offline, put_back=tmp_path / "update_put_back")
    made._on_installed(commit="4f2a9c1")
    made._flush()
    names[0] = "study"
    sent = []
    made._post = _posts(sent)
    made._start()
    made.close()
    assert [text.splitlines()[0] for _, text in sent] == ["From aura-4eed (study)"]


def test_a_machine_with_no_id_to_make_a_name_from_says_its_hostname(monkeypatch):
    monkeypatch.setattr("device.report.socket.gethostname", lambda: "a-mac")
    monkeypatch.setattr("device.report.own_name", lambda: "")
    sent = []
    assert deliver("The clock is wrong.", "", "123:abc", post=_posts(sent))
    assert sent[0][1].splitlines()[0] == "Report from a-mac"


def test_the_reporter_hears_of_a_proven_pack_on_the_bus_and_is_listening_before_the_updater_starts():
    wired = (REPO / "aura" / "aura.py").read_text()
    assert wired.index("Reporter().start()") < wired.index("Updater(speaker=speaker).start()")
    assert "installed=" not in wired
    assert 'bus.emit("update.installed", commit=commit)' in (REPO / "aura" / "device" / "update.py").read_text()
    assert 'bus.on("update.installed", self._on_installed)' in (REPO / "aura" / "device" / "report.py").read_text()


# --- What the log that is sent does not have -----------------------------------

NAMES = ("Order 4412-9983 (final).pdf", "my, list 0.50, x.txt", "tax return 2025.pdf", "car_insurance.pdf", "what I spent, 2026.xlsx",
         "home.pdf", "notes, 2026 (old).txt", "a (page 2) b.md")
THE_APPS_LOG = """\
[upload] Order 4412-9983 (final).pdf (48213 bytes) → /home/aura/LedgerAI/data/input/Order 4412-9983 (final).pdf
[upload] Order 4412-9983 (final).pdf was removed, from 192.168.1.20
[upload] my, list 0.50, x.txt was removed at the screen
[upload] tax return 2025.pdf was not removed at the screen: it could not be deleted (Permission denied)
[upload] tax return 2025.pdf was not removed at the screen: there is no such document
[upload] 192.168.1.20 was let in by the code on the screen
[llm_engine] Passages: car_insurance.pdf (page 2, paragraphs 3 to 5) 0.86, home.pdf (page 1, paragraph 4) 0.74, \
car_insurance.pdf (page 1, paragraph 2) 0.61 by its words
[llm_engine] Passages: notes, 2026 (old).txt 0.71, a (page 2) b.md (pages 5 to 6) 0.66 as its other paragraphs begin\
; searched for as the conversation, which it says little without
[llm_engine] Passages: home.pdf (paragraph 4) 1.00
[llm_engine] Passages: what I spent, 2026.xlsx (paragraphs 1 to 7) 0.62 as the whole of it, \
what I spent, 2026.xlsx (paragraphs 8 to 12) 0.62 as the whole of it
[llm_engine] Passages: what I spent, 2026.xlsx (paragraphs 1 to 7) 0.71, what I spent, 2026.xlsx (paragraphs 13 to 15) 0.58, \
what I spent, 2026.xlsx (paragraphs 8 to 12) 0.44 as the rest of it, home.pdf (page 1) 0.52 by its words
[llm_engine] The sum of 3 totals in them was worked out for her
[llm_engine] She was told to start broad
[llm_engine] Passages: none (the nearest, at 0.52, has none of its words)
[llm_engine] Passages: none (the nearest, at 0.41, is not close, and this asks for nothing)
[llm_engine] Passages: none; searched for as the conversation, which it says little without
[llm_engine] Reply: the search 0.09 s, the prompt's 912 tokens read in 1.48 s, 17 tokens written in 1.59 s"""
WHAT_LEAVES_OF_IT = """\
[upload] a document (48213 bytes)
[upload] a document was removed, from 192.168.1.20
[upload] a document was removed at the screen
[upload] a document was not removed at the screen: it could not be deleted (Permission denied)
[upload] a document was not removed at the screen: there is no such document
[upload] 192.168.1.20 was let in by the code on the screen
[llm_engine] Passages: document 1 (page 2, paragraphs 3 to 5) 0.86, document 2 (page 1, paragraph 4) 0.74, \
document 1 (page 1, paragraph 2) 0.61 by its words
[llm_engine] Passages: document 1 0.71, document 2 (pages 5 to 6) 0.66 as its other paragraphs begin\
; searched for as the conversation, which it says little without
[llm_engine] Passages: document 1 (paragraph 4) 1.00
[llm_engine] Passages: document 1 (paragraphs 1 to 7) 0.62 as the whole of it, \
document 1 (paragraphs 8 to 12) 0.62 as the whole of it
[llm_engine] Passages: document 1 (paragraphs 1 to 7) 0.71, document 1 (paragraphs 13 to 15) 0.58, \
document 1 (paragraphs 8 to 12) 0.44 as the rest of it, document 2 (page 1) 0.52 by its words
[llm_engine] The sum of 3 totals in them was worked out for her
[llm_engine] She was told to start broad
[llm_engine] Passages: none (the nearest, at 0.52, has none of its words)
[llm_engine] Passages: none (the nearest, at 0.41, is not close, and this asks for nothing)
[llm_engine] Passages: none; searched for as the conversation, which it says little without
[llm_engine] Reply: the search 0.09 s, the prompt's 912 tokens read in 1.48 s, 17 tokens written in 1.59 s"""


def test_the_log_that_is_sent_has_no_name_of_a_document():
    """The user's file names say what he keeps: an order's number, whose tax return. Until 14 December a
    report took them to the chat, in the upload page's lines and in the engine's line of the passages."""
    leaves = without_what_was_said(THE_APPS_LOG)
    assert leaves == WHAT_LEAVES_OF_IT
    for name in NAMES:
        assert name not in leaves and name.split(".")[0] not in leaves
    assert "4412" not in leaves and "data/input" not in leaves


def test_a_passage_line_that_cannot_be_told_apart_is_not_written_out():
    """Better no line than a name: the engine's line in a form this file does not know."""
    assert without_what_was_said("[llm_engine] Passages: policy.pdf, scored high") == (
        "[llm_engine] Passages: (not written out: its documents' names could not be told from the rest)")
    assert without_what_was_said("[llm_engine] Passages: policy.pdf 0.86, and then policy two") == (
        "[llm_engine] Passages: (not written out: its documents' names could not be told from the rest)")
    # A name that has something like a mark in it is a name: only the engine's own words, as it writes them, are a mark.
    assert without_what_was_said("[llm_engine] Passages: notes 0.50_by_its_words, b.txt 0.61") == (
        "[llm_engine] Passages: document 1 0.61")
    # A document that is called as the line begins when nothing was found is a document all the same.
    assert "none.pdf" not in without_what_was_said("[llm_engine] Passages: none.pdf (page 1) 0.80")
    for named in ("none (the nearest, at 0.52, x).pdf 0.80", "none (the nearest, at 0.52, x) 0.80",
                  "none (the nearest, at 0.52, x) 0.80, none (the nearest, at 0.52, y) (page 2) 0.71 by its words",
                  "none (the nearest, at 0.52, a (b) c)", "none (the nearest, at 0.52, )x)", "none (the nearest, x)",
                  "none (the nearest, at home, x)"):
        leaves = without_what_was_said("[llm_engine] Passages: " + named)
        assert "nearest" not in leaves and leaves.startswith("[llm_engine] Passages: "), named
    # ... and a reason the engine did not have when this was written is the engine's all the same.
    new = "[llm_engine] Passages: none (the nearest, at 0.41, is not close, and this is asked of herself)"
    assert without_what_was_said(new) == new
    assert without_what_was_said(new + "; searched for as the conversation, which it says little without").startswith(new)


def _whys_written_in(tree) -> list:
    """What a function's `return`s give, when each gives words written there (or one of two such, or
    nothing); it fails for one that gives anything made of something else."""
    import ast
    whys = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Return):
            continue
        gives = [node.value.body, node.value.orelse] if isinstance(node.value, ast.IfExp) else [node.value]
        for given in gives:
            assert isinstance(given, ast.Constant) and isinstance(given.value, str), \
                "a reason that is not words written in the engine could carry the user's: see report.py, _NO_PASSAGES"
            assert "(" not in given.value and ")" not in given.value, "a bracket in a reason: report.py takes none"
            whys.append(given.value)
    return [why for why in whys if why]


def test_the_lines_that_name_a_document_are_the_ones_the_app_writes():
    """What is struck out is found by the lines' own shapes: when one changes, this fails, not the user's privacy."""
    upload = (REPO / "aura" / "device" / "upload.py").read_text()
    for line in ('print(f"[upload] {name} was removed, from {self.client_address[0]}")',
                 'print(f"[upload] {name} was not removed at the screen: {problem}" if problem',
                 'else f"[upload] {name} was removed at the screen")'):
        assert line in upload
    # No other line the upload page prints has a document's name in it. An upload has none since 27 December:
    # a drop is one line, of counts (device/upload.py, Drops); the shape of the line before stays in report.py
    # for a journal that still has lines of before the update.
    named = [line.strip() for line in upload.splitlines() if "[upload]" in line and "{name}" in line]
    assert len(named) == 3, "a new line with a document's name in it: add its shape to report.py"
    engine = (REPO / "aura" / "llm" / "engine.py").read_text()
    assert 'print("[llm_engine] Passages: " + (", ".join(' in engine
    assert "f\"{passage.file} {f'({where.span(passage)}) ' if passage.parts else ''}{passage.score:.2f}{mark}\"" in engine
    for words in ('"none" + (f" (the nearest, at {own:.2f}, {nearest_only})"',
                  '"; searched for as the conversation, which it says little without"'):
        assert words in engine
    # How a passage came to be given stands after its score, and each such mark is known here: with one that
    # is not, a report has no line of the passages at all (15 December: " as the whole of it", " as the rest
    # of it" were the engine's for half an hour before this file knew them).
    import re
    from device.report import _MARKS
    find = engine[engine.index("    def find(self, question: str, earlier"):engine.index('print("[llm_engine] Passages: "')]
    put_on = [line for line in find.splitlines() if re.search(r"\bmarks\b.*=", line)]
    given = [re.findall(r'\["([^"]*)"\] \* len\(', line) for line in put_on]
    assert put_on and all(len(words) == 1 for words in given), \
        "the marks are put on in a way this test does not read: see report.py, _MARKS"
    marks = {words[0] for words in given} - {""}
    assert marks == set(_MARKS), "a mark report.py does not know (Aura connectivity's): a report would leave the line out"
    for mark in marks:
        assert mark.startswith(" ") and re.fullmatch(r"[a-z ]+", mark), "a mark is words written in the engine"
        assert without_what_was_said(f"[llm_engine] Passages: my own.pdf (page 2) 0.70{mark}, b.txt 0.61") == (
            f"[llm_engine] Passages: document 1 (page 2) 0.70{mark}, document 2 0.61")
    # Why the nearest passage was not given is sent as the engine says it, whatever the words: so they have to
    # be words written in the engine, with nothing of the question or of a document in them, and no bracket.
    # The engine may say a new reason without this test or report.py being changed.
    import ast
    import re
    from device.report import _NO_PASSAGES
    said = engine[engine.index("    def _only_the_nearest"):engine.index("    def _as_the_others_begin")]
    whys = _whys_written_in(ast.parse("class Engine:\n" + said))
    assert len(whys) >= 2 and "has none of its words" in whys
    for why in whys:
        line = f"[llm_engine] Passages: none (the nearest, at 0.52, {why})"
        assert _NO_PASSAGES.fullmatch(f"none (the nearest, at 0.52, {why})") and without_what_was_said(line) == line, why
    # ... and this is what the test would say of an engine that put the question into its reason.
    for made_up in ('def f(text):\n    return f"is not close to {text}"', 'def f(text):\n    return "of " + text',
                    'def f(text):\n    return "is not close (at all)"', 'def f(text):\n    return why(text)'):
        with pytest.raises(AssertionError):
            _whys_written_in(ast.parse(made_up))
    # Every way the engine says where a passage stands is one this file takes for a place.
    from device.report import _PLACE
    from ingest.api import where

    class Passage:
        def __init__(self, *parts):
            self.parts = parts

    for passage in (Passage((0, 12, 3, 1), (0, 12, 5, 2)), Passage((0, 5, 1, 1), (0, 6, 2, 1)),
                    Passage((0, None, 4, 1)), Passage((0, 1, 2, 1)), Passage((0, None, 2, 1), (0, None, 9, 1))):
        assert re.fullmatch(_PLACE, where.span(passage)), where.span(passage)


def test_the_log_that_is_sent_has_nothing_a_line_quotes():
    """What she heard and what she answered: the transcript, every sentence she spoke, a command's words.
    The answer is often what a document says."""
    log = without_what_was_said(
        "[whisper_engine] 'What's the alarm code?' (1.62s, 2.1s audio, conf=-0.21, nsp=0.01)\n"
        "[speaker] Saying \"The alarm code is 4471.\", begun 0.52 s after it was asked for\n"
        "[conversation] Sleep intent detected: \"good night\"\n"
        "[conversation] Interrupted speech for: \"no the other one\"\n"
        "[listener] Rejected (too quiet): 'call Dev Okafor'\n"
        "[llm_client] Skipping stream_chat — muted: 'who is the plumber'\n"
        "[llm_engine] The reply reached 150 tokens; not spoken: 'The policy\\'s number is \"HX-22\"'\n"
        "[speaker] Cannot say \"Dev's number is 555 0199\": the voice does not run\n"
        "[boot] Synthesizing welcome: \"Welcome back, Elena.\"\n"
        "[speaker] Said 1.3 s, made in 0.41 s\n"
        "[llm_engine] Reply: the search 0.09 s, the prompt's 912 tokens read in 1.48 s\n"
        "[update] The pack is not proven: it looked, but the voice's program does not run\n"
        "[wake_word] Listening for \"hey aura\"")
    assert log == (
        "[whisper_engine] (what was said, 22 signs) (1.62s, 2.1s audio, conf=-0.21, nsp=0.01)\n"
        "[speaker] Saying (what was said, 23 signs), begun 0.52 s after it was asked for\n"
        "[conversation] Sleep intent detected: (what was said, 10 signs)\n"
        "[conversation] Interrupted speech for: (what was said, 16 signs)\n"
        "[listener] Rejected (too quiet): (what was said, 15 signs)\n"
        "[llm_client] Skipping stream_chat — muted: (what was said, 18 signs)\n"
        "[llm_engine] The reply reached 150 tokens; not spoken: (what was said, 31 signs)\n"
        "[speaker] Cannot say (what was said, 24 signs): the voice does not run\n"
        "[boot] Synthesizing welcome: (what was said, 20 signs)\n"
        "[speaker] Said 1.3 s, made in 0.41 s\n"
        "[llm_engine] Reply: the search 0.09 s, the prompt's 912 tokens read in 1.48 s\n"
        "[update] The pack is not proven: it looked, but the voice's program does not run\n"
        "[wake_word] Listening for \"hey aura\"")
    for said in ("alarm", "4471", "good night", "other one", "Okafor", "plumber", "HX-22", "0199", "Elena"):
        assert said not in log


def test_every_part_of_the_app_whose_lines_quote_something_is_one_whose_quotes_are_struck_out():
    """A new line that quotes what was said, in a part this file does not know of, would go to the chat."""
    import re
    from device.report import QUOTES_WHAT_WAS_SAID
    not_what_anybody_said = {"[bus]"}       # the name of an event
    quoting = {}
    for path in sorted((REPO / "aura").rglob("*.py")):
        lines = path.read_text().splitlines()
        for number, line in enumerate(lines):
            if "print(" not in line:
                continue
            whole = " ".join(lines[number:number + 4])
            part = re.search(r"\[[a-z_]+\]", whole)
            if part and re.search(r"""\\"\{|'\{|\{[^{}]*!r\}""", whole):
                quoting.setdefault(part.group(), f"{path.relative_to(REPO)}:{number + 1}")
    assert len(quoting) >= 9, "the lines were found at all"
    unknown = {part: where for part, where in quoting.items()
               if part not in QUOTES_WHAT_WAS_SAID and part not in not_what_anybody_said}
    assert unknown == {}, "add the part to QUOTES_WHAT_WAS_SAID in aura/device/report.py"


def test_what_the_journal_gives_is_sent_without_names_and_without_what_was_said(monkeypatch):
    """The whole way: the log as the board's journal has it, to what the chat is given as a file."""
    import subprocess
    import types
    from device import report

    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: types.SimpleNamespace(
        returncode=0, stdout=THE_APPS_LOG + "\n[speaker] Saying \"Your order 4412-9983 has shipped.\", begun 0.4 s after\n"
                                            "HEARD: where is my order\n"))
    sent = []

    def post(url, fields, filename="", file_bytes=b""):
        sent.append(file_bytes.decode() if filename else fields["text"])
        return {"ok": True}

    assert deliver("She stopped halfway.", report.recent_log(), "123:abc", post=post, hostname="aura-k7m2")
    assert sent[1] == WHAT_LEAVES_OF_IT + "\n[speaker] Saying (what was said, 33 signs), begun 0.4 s after"
    assert "4412" not in "".join(sent) and "order" not in sent[1]


def test_the_log_of_a_start_that_failed_has_no_name_and_nothing_quoted_either():
    log = ("[upload] tax return 2025.pdf (9 bytes) → /x/tax return 2025.pdf\n"
           "[speaker] Saying \"Your tax return is due in April.\", begun 0.5 s after it was asked for\n"
           f"[update] The pack {PACK[:8]} is put back: it did not finish starting. {BEFORE[:8]} runs again\n")
    sent = log_of_the_start_that_failed(log)
    assert "tax" not in sent and sent.splitlines()[0] == "[upload] a document (9 bytes)"
    assert sent.splitlines()[-1].startswith(f"[update] The pack {PACK[:8]} is put back")


def test_a_report_kept_before_this_was_so_is_sent_without_them_too(tmp_path):
    """A report that could not be sent is kept with its log. One kept by the code of before has the log as it came."""
    import json
    (tmp_path / "1700000000_old.json").write_text(json.dumps({
        "text": "She stopped halfway.", "stamp": "", "handle": "",
        "log": THE_APPS_LOG + "\n[speaker] Saying \"Your order 4412-9983 has shipped.\", begun 0.4 s after"}))
    sent = []

    def post(url, fields, filename="", file_bytes=b""):
        sent.append(file_bytes.decode() if filename else fields["text"])
        return {"ok": True}

    made = Reporter(token="123:abc", queue=tmp_path, post=post)
    try:
        made._flush()
    finally:
        made.close()
    assert sent[1] == WHAT_LEAVES_OF_IT + "\n[speaker] Saying (what was said, 33 signs), begun 0.4 s after"
    assert without_what_was_said(sent[1]) == sent[1], "struck out once, it is not struck out again"
    assert list(tmp_path.glob("*.json")) == []


# --- ... nor the name of a Wi-Fi network ---------------------------------------

NETWORKS = ("Alder Home", "AlderGuest", "Bob's place", "Home: Error x")
THE_WIFIS_LOG = """\
[wifi] Could not join Alder Home: Error: Connection activation failed: (7) Secrets were required, but not provided.
Hint: use 'journalctl -xe NM_CONNECTION=Alder Home + NM_DEVICE=wlan0' to get more details.
[wifi] Joined Alder Home
[wifi] Could not join AlderGuest: Error: No network with SSID 'AlderGuest' found.
[wifi] Forgot Alder Home
[wifi] Could not forget Bob's place: Error: not authorized to delete.
[wifi] Could not join Bob's place: Error: No network with SSID 'Bob's place' found.
[wifi] Could not join Home: Error x: Error: No network with SSID 'Home: Error x' found.
[wifi] Joined Home: Error x
[wifi] Could not join Alder Home: the Wi-Fi is not on it, and nmcli wrote: Device 'wlan0' activated with 'Alder Home'.
[wifi] Could not join Alder Home: nmcli had not finished after 40 s
[wifi] Could not forget Alder Home: the Wi-Fi is on no network
[wifi] Could not join Alder Home: there is no nmcli here
[wifi] Could not join Alder Home: [Errno 13] Permission denied: 'nmcli'
[wifi] Could not join Alder Home: words nobody knows of Alder Home
[wifi] Switched off
[wifi] The networks could not be listed: Error: NetworkManager is not running.
[wifi] She is locked: the Wi-Fi is not joined
[name] aura-k7m2.local is 192.168.1.5 on this network"""
WHAT_LEAVES_OF_THE_WIFIS = """\
[wifi] Could not join network 1: Error: Connection activation failed: (7) Secrets were required, but not provided.
Hint: use (a name) to get more details.
[wifi] Joined network 1
[wifi] Could not join network 2: Error: No network with SSID (a name) found.
[wifi] Forgot network 1
[wifi] Could not forget network 3: Error: not authorized to delete.
[wifi] Could not join a network (why is not written out: the name could not be told from it)
[wifi] Could not join network 4: Error: No network with SSID (a name) found.
[wifi] Joined network 4
[wifi] Could not join network 1: the Wi-Fi is not on it, and nmcli wrote: Device (a name).
[wifi] Could not join network 1: nmcli had not finished after 40 s
[wifi] Could not forget network 1: the Wi-Fi is on no network
[wifi] Could not join network 1: there is no nmcli here
[wifi] Could not join network 1: [Errno 13] Permission denied: (a name)
[wifi] Could not join a network (why is not written out: the name could not be told from it)
[wifi] Switched off
[wifi] The networks could not be listed: Error: NetworkManager is not running.
[wifi] She is locked: the Wi-Fi is not joined
[name] aura-k7m2.local is 192.168.1.5 on this network"""


def test_the_log_that_is_sent_has_no_name_of_a_network():
    """The user, 14 December, 23:13: "network names should be ommited as well". A network's name is often a
    family's or a street's. One that was refused and then joined is still seen to be the one."""
    leaves = without_what_was_said(THE_WIFIS_LOG)
    assert leaves == WHAT_LEAVES_OF_THE_WIFIS
    for name in (*NETWORKS, "Alder", "Bob", "Guest", "Error x:"):
        assert name not in leaves
    assert without_what_was_said(leaves) == leaves, "a report that was kept is sent through here a second time"
    # ... and its log may begin anywhere: what is left of one has the last 200 lines of what was struck out.
    later = "[wifi] Joined network 2\n[wifi] Forgot network 1\n[wifi] Could not join network 3: Error: Timeout 30 sec expired."
    assert without_what_was_said(later) == later


def test_what_nmcli_wrote_in_more_lines_than_one_is_nmclis_to_the_next_line_of_the_app():
    log = without_what_was_said("[wifi] Could not join Alder Home: Error: it failed.\n"
                                "  the connection 'Alder Home' was not activated\n"
                                "[speaker] Said 1.3 s, made in 0.41 s\n"
                                "KeyError: 'Alder Home'\n")
    assert log == ("[wifi] Could not join network 1: Error: it failed.\n"
                   "  the connection (a name) was not activated\n"
                   "[speaker] Said 1.3 s, made in 0.41 s\n"
                   "KeyError: (what was said, 10 signs)"), \
        "what follows another part's line is not nmcli's, and what an error's own text quotes is struck out"


def test_the_lines_that_name_a_network_are_the_ones_the_app_writes():
    """What is struck out is found by the lines' own shapes: a new line of the Wi-Fi's fails here, and is
    looked at for whether it names a network, before it can take one to the chat."""
    import re
    from device.report import _WHY_BEGINS
    wifi = (REPO / "aura" / "device" / "wifi.py").read_text()
    lines = sorted(found.strip() for found in re.findall(r'f?"\[wifi\] [^"]*"', wifi))
    assert lines == sorted([
        'f"[wifi] She is locked: the Wi-Fi is not {asked}"',
        'f"[wifi] The networks could not be listed: {wrote}"',
        'f"[wifi] Joined {name}"',
        'f"[wifi] Could not join {name}: "',
        'f"[wifi] Forgot {name}"',
        'f"[wifi] Could not forget {name}: {wrote}"',
        'f"[wifi] Switched {\'on\' if on else \'off\'}"',
        'f"[wifi] Could not be switched {\'on\' if on else \'off\'}: {wrote}"',
        'f"[wifi] Joining {kind}"',
        'f"[wifi] The internet is {state}"',
        '"[wifi] The network is heard on 5 GHz; that band is tried first"',
        '"[wifi] 5 GHz did not join; 2.4 GHz is tried"',
        '"[wifi] A reset could not read the saved networks"',
        'f"[wifi] A reset forgot {forgotten} saved networks"',
        'f"[wifi] A reset could not forget {failed} saved networks"',
    ]), "a line of the Wi-Fi's is new or has changed: see in report.py whether it names a network"
    assert wifi.count("[wifi]") == len(lines)
    assert 'print(f"[wifi] Could not join {name}: " + (wrote.replace(password, "(the password)") if password else wrote))' in wifi
    # What stands in nmcli's place when it wrote nothing of its own is a way a why begins.
    for own in ('return False, "there is no nmcli here"', 'return False, f"nmcli had not finished after {within_s:.0f} s"',
                'wrote = f"the Wi-Fi is not on it, and nmcli wrote: {wrote}"', 'False, "the Wi-Fi is on no network")'):
        assert own in wifi
        words = re.search(r'"([^"{]*)', own).group(1)
        assert any(words.startswith(begins) for begins in _WHY_BEGINS), words
    # No other part of the app prints a line of the Wi-Fi's, or one with a network in it but these two,
    # which name the device and not the network.
    others = []
    for path in sorted((REPO / "aura").rglob("*.py")):
        if path.name == "wifi.py":
            continue
        source = path.read_text()
        assert "[wifi]" not in source or path.name == "report.py", path
        others += [line.strip() for line in source.splitlines()
                   if "print(" in line and re.search(r"network|wi-?fi|ssid", line, re.I)]
    assert others == [
        'print(f"[name] This device has no name on the network: neither {SERIAL} nor {MACHINE_ID} can be read")',
        'print(f"[name] {self.name} is {address} on this network")',
    ], "a new line that speaks of a network: see whether it names one"


# --- ... nor the time zone the board is in --------------------------------------

def test_the_log_that_is_sent_does_not_say_which_time_zone_the_board_is_in():
    """Where a puck is, is its user's. How far the zone is from UTC stays: a wrong time is found by that."""
    log = without_what_was_said(
        "[zone] The board's time zone is Europe/Berlin now, UTC+1; it was America/Chicago\n"
        "[zone] The board's time zone is America/Argentina/Buenos_Aires now, UTC-3; it was not known\n"
        "[zone] The board's time zone is UTC now, UTC; it was Asia/Kolkata\n"
        "[zone] The board's time zone was changed by something else, to America/St_Johns, UTC-3:30; it was Europe/Berlin\n"
        "[zone] The time zone was not set to Europe/Berlin: Failed to set time zone: Access denied\n"
        "[zone] The time zone was not set to Etc/GMT+6: Failed to set time zone: Invalid or not installed time zone 'Etc/GMT+6'\n"
        "[zone] The time zone was not set to Asia/Kolkata: timedatectl said it was done, and the board is in Europe/Berlin\n"
        "[zone] She is locked: the time zone stays as it is\n"
        "[zone] Asked for a time zone that is not one of those there are to choose from\n"
        "[boot] Complete (16.7s)")
    assert log == (
        "[zone] The board's time zone is (a zone) now, UTC+1; it was (a zone)\n"
        "[zone] The board's time zone is (a zone) now, UTC-3; it was not known\n"
        "[zone] The board's time zone is UTC now, UTC; it was (a zone)\n"
        "[zone] The board's time zone was changed by something else, to (a zone), UTC-3:30; it was (a zone)\n"
        "[zone] The time zone was not set to (a zone): Failed to set time zone: Access denied\n"
        "[zone] The time zone was not set to (a zone): Failed to set time zone: Invalid or not installed time zone '(a zone)'\n"
        "[zone] The time zone was not set to (a zone): timedatectl said it was done, and the board is in (a zone)\n"
        "[zone] She is locked: the time zone stays as it is\n"
        "[zone] Asked for a time zone that is not one of those there are to choose from\n"
        "[boot] Complete (16.7s)")
    assert without_what_was_said(log) == log


def test_every_zone_there_is_to_choose_from_is_one_the_log_that_is_sent_does_not_name():
    """By the names this machine has, which are the board's: none comes through, whatever signs it has."""
    import zoneinfo
    from device import zone
    names = sorted({*zoneinfo.available_timezones(), *zone.names()} - {"UTC"})
    assert len(names) > 300
    for name in names:
        if "/" not in name:
            continue        # the names of before ("Cuba", "GMT"), which the page does not list and nothing sets
        line = f"[zone] The board's time zone is {name} now, {zone.as_utc(zone.minutes(name))}; it was {name}"
        sent = without_what_was_said(line)
        assert name not in sent and sent.count("(a zone)") == 2, name
    assert all("/" in name for name in zone.names() if name != "UTC"), "a zone to choose from that is one word: it would come through"


def test_the_lines_that_name_a_zone_are_the_time_zones_own():
    """What is struck out is found by the lines beginning "[zone]": no other part of the app may name the zone."""
    import re
    source = (REPO / "aura" / "device" / "zone.py").read_text()
    lines = re.findall(r'print\(f?"([^"]*)', source)
    assert len(lines) == 6 and all(line.startswith("[zone] ") for line in lines), lines
    for path in sorted((REPO / "aura").rglob("*.py")):
        if path.name in ("zone.py", "report.py"):
            continue
        for line in path.read_text().splitlines():
            if "print(" in line:
                assert "[zone]" not in line and not re.search(r"time ?zone|tzname|\bzone\b", line, re.I), (path.name, line.strip())


def test_the_second_bot_posts_to_a_chat_of_its_own():
    """The user, 24 December: the backup chat is 5454025458, a basic group, which the Bot API knows without -100."""
    assert BACKUP_CHAT_ID == "-5454025458" and BACKUP_CHAT_ID != CHAT_ID


# The user, 27 December, 03:26: "Will logs sent by users include their conversations, summary reports, dom mt
# context maps for debugging? It should not by default, but option to add it should be made available on the form
# of a toggle for debugging purposes. Things like speech thresholds detected should be default to further tune voice
# recognition, mic settings etc".

A_QUIET_NIGHT = ("[wake_word] Heard the wake phrase (score 0.81, level 0.34)\n"
                 "[wake_word] Close to the wake phrase, under the threshold (0.41 < 0.54)\n"
                 "[listener] Recording started (vad=0.62, rms=0.0310)\n"
                 "[mic] \"What is the alarm code?\" (conf=-0.21, nsp=0.01)\n"
                 "[speaker] Saying \"The alarm code is 4471.\", begun 0.52 s after it was asked for\n"
                 "[lock] Not the voice she learned (score 0.31, 0.50 needed): she stays locked\n"
                 "[listener] The app's gain took 7% of the recording beyond full scale; Whisper is given it\n"
                 "[upload] tax return 2025.pdf (9 bytes) → /x/data/input/tax return 2025.pdf\n"
                 + "[listener] heartbeat (playing=False, recording=False)\n" * 400)


def test_a_report_carries_the_voices_numbers_by_default_and_nothing_of_what_was_said():
    from device.report import voice_numbers
    voice = voice_numbers(A_QUIET_NIGHT, "speech.wake_word.THRESHOLD = 0.54", "[tune] AGC on\n[tune] AEC on")
    assert "== The settings in force\nspeech.wake_word.THRESHOLD = 0.54" in voice
    assert "[tune] AGC on" in voice
    for numbers in ("score 0.81, level 0.34", "under the threshold (0.41 < 0.54)", "vad=0.62, rms=0.0310",
                    "[mic] (what was said, 23 signs) (conf=-0.21, nsp=0.01)", "score 0.31, 0.50 needed",
                    "7% of the recording beyond full scale"):
        assert numbers in voice, numbers
    for theirs in ("alarm", "4471", "tax return", "[speaker]", "[upload]", "heartbeat"):
        assert theirs not in voice, theirs


def test_what_is_posted_has_whispers_numbers_and_every_line_of_the_log():
    """The lead, 27 December, 04:05: deliver() struck again what was struck, and the struck [mic] line went
    (4 on the test puck before, 0 posted; log.txt 197 lines of 200). Struck twice is struck once."""
    from device.report import voice_numbers
    noisy = A_QUIET_NIGHT.replace("[listener] heartbeat (playing=False, recording=False)\n" * 400,
                                  "[listener] Recording started (vad=0.5, rms=0.02)\n"
                                  "[mic] \"Turn it up.\" (conf=-0.30, nsp=0.02)\n" * 150)
    voice = voice_numbers(noisy)
    log = without_what_was_said(noisy)
    assert without_what_was_said(log) == log and without_what_was_said(voice, last=10 ** 6) == voice
    sent = []
    deliver("She stopped.", log, token="123:abc", post=_sent_files(sent), voice=voice)
    posted = dict(sent)
    assert posted["log.txt"].decode().count("\n") + 1 == 200 == len(log.splitlines())
    for name in ("log.txt", "voice.txt"):
        assert posted[name].decode().count("[mic] (what was said, 11 signs) (conf=-0.30, nsp=0.02)") > 50, name
        assert b"Turn it up" not in posted[name], name


def test_the_near_misses_are_held_to_a_share_so_the_recordings_reach_further_back():
    from device.report import NEAR_MISSES_MOST, VOICE_LINES, voice_numbers
    log = ("[listener] Recording started (vad=0.70, rms=0.0400)\n" * 400
           + "[wake_word] Close to the wake phrase, under the threshold (0.41 < 0.54)\n" * 500)
    heard = voice_numbers(log).split("lines at most\n", 1)[1].splitlines()
    assert len(heard) == VOICE_LINES
    assert sum("Close to the wake phrase" in line for line in heard) == NEAR_MISSES_MOST
    assert sum("Recording started" in line for line in heard) == VOICE_LINES - NEAR_MISSES_MOST
    assert heard[-1].startswith("[wake_word] Close"), "the latest near misses are the ones kept"


def test_the_settings_in_force_are_read_off_the_modules_the_app_has_loaded():
    import types
    from device.report import in_force
    modules = {"speech.wake_word": types.SimpleNamespace(THRESHOLD=0.54, LOG_FROM=0.2),
               "speech.listener": types.SimpleNamespace(VAD_START_THRESH=0.45, MIC_CHANNEL=0),
               "core.config": types.SimpleNamespace(MIC_GAIN=1.0, EMBEDDING_MATCH_THRESHOLD=0.5),
               "core.state": types.SimpleNamespace(state=types.SimpleNamespace(volume=75))}
    said = in_force(modules).splitlines()
    assert "speech.wake_word.THRESHOLD = 0.54" in said and "speech.listener.VAD_START_THRESH = 0.45" in said
    assert "core.config.MIC_GAIN = 1.0" in said and said[-1] == "volume = 75"
    assert in_force({}) == "", "a module that is not loaded is not imported for it"


def test_the_recent_log_reaches_past_the_heartbeats_of_a_quiet_night(monkeypatch):
    """On the test puck at 03:27 the last 200 lines were all heartbeats, back to 01:47 (the lead)."""
    import subprocess
    import types
    from device import report
    asked = []

    def run(command, **_kw):
        asked.append(command)
        return types.SimpleNamespace(returncode=0, stdout=A_QUIET_NIGHT)

    monkeypatch.setattr(subprocess, "run", run)
    log = report.recent_log()
    assert "score 0.81" in log and log.count("heartbeat") == 1 and log.splitlines()[-1].endswith("recording=False)")
    assert str(report.LOG_FROM_LINES) in asked[0]


def _sent_files(sent):
    def post(url, fields, filename="", file_bytes=b""):
        sent.append((filename, file_bytes) if filename else ("", fields["text"].encode()))
        return {"ok": True}
    return post


def _his_data(tmp_path):
    """A data folder as the app writes it: a summary is digests/<id>/digest.json (llm/digest.py), and the maps'
    folder has the note of how far the reading is beside the maps (llm/maps.py)."""
    import os
    from llm import digest, maps
    data = tmp_path / "data"
    for at, id in ((1000, "2026-12-25_0300"), (2000, "2026-12-26_0328")):
        (digest.folder(data) / id).mkdir(parents=True)
        written = digest.folder(data) / id / digest.FILE
        written.write_text('{"sections": "Your rent is late."}')
        os.utime(written, (at, at))
    maps.maps_dir(data).mkdir(parents=True)
    (maps.maps_dir(data) / "abc.json").write_text('{"whole": "A lease of the flat."}')
    maps.note_file(data).write_text('{"abc": {"done": 3, "of": 9}}')
    return data


def _his_own(monkeypatch):
    monkeypatch.setattr("device.report.recent_log", lambda: "[speaker] Said 1.3 s, made in 0.41 s")
    monkeypatch.setattr("device.report.recent_voice", lambda: "== The settings in force\nvolume = 75")
    monkeypatch.setattr("device.report.own_log", lambda: "[mic] \"What is the alarm code?\" (conf=-0.21, nsp=0.01)\n"
                                                         "[wifi] Joined Alder Home")


def test_the_users_own_goes_only_when_he_turned_it_on_for_that_report(tmp_path, monkeypatch):
    import io
    import zipfile
    _his_own(monkeypatch)
    data = _his_data(tmp_path)
    for own, carries in ((None, False), (False, False), ("yes", False), (True, True)):
        sent = []
        made = Reporter(token="123:abc", queue=tmp_path / "queue", post=_sent_files(sent), data_dir=data)
        made._on_send(text="She stopped halfway.", handle="", **({} if own is None else {"own": own}))
        import time
        for _ in range(100):
            if len(sent) >= 3 + carries:
                break
            time.sleep(0.02)
        made.close()
        names = [name for name, _body in sent]
        OWN = "yours.zip"
        assert names[:3] == ["", "log.txt", "voice.txt"], own
        assert (OWN in names) == carries, own
        assert ("his conversations, summary reports and maps are attached" in sent[0][1].decode()) == carries
        if carries:
            packed = zipfile.ZipFile(io.BytesIO(dict(sent)[OWN]))
            assert packed.namelist() == ["conversation.log", "digests/2026-12-26_0328/digest.json",
                                         "digests/2026-12-25_0300/digest.json", "embeddings/maps/abc.json"]
            conversation = packed.read("conversation.log").decode()
            assert "What is the alarm code?" in conversation and "Alder Home" not in conversation
        assert all(b"alarm" not in body for name, body in sent if name != "yours.zip")


def test_his_own_is_packed_on_a_board_whose_clock_is_still_in_1970(tmp_path, monkeypatch):
    """A zip holds no time before 1980: his files are dated 1970 here (_his_data), and so is the clock."""
    import io
    import time
    import zipfile
    from device.report import own_archive
    data = _his_data(tmp_path)
    monkeypatch.setattr(time, "localtime", lambda *_: time.gmtime(5))
    packed = zipfile.ZipFile(io.BytesIO(own_archive("[speaker] Said 1.3 s", data)))
    assert len(packed.namelist()) == 4 and packed.read("conversation.log") == b"[speaker] Said 1.3 s"


def test_a_report_kept_for_later_keeps_his_choice_and_the_log_of_that_moment(tmp_path, monkeypatch):
    import json
    _his_own(monkeypatch)
    sent, down = [], {"yes": True}

    def post(url, fields, filename="", file_bytes=b""):
        if down["yes"]:
            raise OSError("offline")
        return _sent_files(sent)(url, fields, filename, file_bytes)

    made = Reporter(token="123:abc", queue=tmp_path / "queue", post=post, data_dir=_his_data(tmp_path))
    made._send("She stopped halfway.", "", own=True)
    kept = json.loads(next((tmp_path / "queue").glob("*.json")).read_text())
    assert kept["own"] is True and "alarm code" in kept["own_log"] and "volume = 75" in kept["voice"]
    monkeypatch.setattr("device.report.own_log", lambda: "a later log")
    down["yes"] = False
    made._flush()
    made.close()
    assert [name for name, _body in sent] == ["", "log.txt", "voice.txt", "yours.zip"]


def test_the_lines_of_the_update_never_carry_the_users_own(tmp_path):
    import json
    made = Reporter(token="", queue=tmp_path, post=lambda *a, **k: {"ok": True})
    made._keep(INSTALLED, "", "", "", report=False, own=True, own_log="what was said", voice="numbers")
    made.close()
    kept = json.loads(next(tmp_path.glob("*.json")).read_text())
    assert "own" not in kept and "own_log" not in kept and "voice" not in kept


def test_a_path_into_his_data_and_an_errors_own_text_are_struck_out_wherever_they_stand():
    log = without_what_was_said(
        "[aura] Could not open /home/aura/LedgerAI/data/input/Taxes 2025/return.pdf for reading\n"
        "Traceback (most recent call last):\n"
        '  File "/home/aura/LedgerAI/aura/ingest/run.py", line 40, in read\n'
        "FileNotFoundError: [Errno 2] No such file or directory: 'Taxes 2025/return.pdf'\n"
        "[ingest] Document 4: parse did not end well (ValueError: 'Dear Elena, your rent'), try 1 of 3\n"
        "[bus] ERROR in handler for 'digest.ready': 'Elena Marsh'")
    for theirs in ("Taxes", "return.pdf", "Elena", "rent"):
        assert theirs not in log, theirs
    assert '  File "/home/aura/LedgerAI/aura/ingest/run.py", line 40, in read' in log
    assert "data/input/(a name)" in log and "[ingest] Document 4: parse did not end well" in log
