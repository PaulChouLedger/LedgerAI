"""The reset on the device (aura/boot/reset.py): everything of the user's is erased, and she
starts again as a new device. The way back when the passcode is forgotten and the voice is not
recognised, for whoever is at the screen.

Run for real: the erasing, on a folder of the test's filled as a used device's data/ is (the
real passcode and lock files, the real settings), and the count, on the real bus. Stood in
for: the speaker, the screen (a test says what it says), the upload page (what it is told is
noted) and the end of the app (noted, not done).

Limit: nothing here ends an app or sees one start again; that the unit starts it again is
read from the unit's file. Not run on a board.
"""

import importlib
import json
import re
import sys
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
NAME = "Elena Marsh"
THEIRS = "The boiler was serviced by Dev Okafor on the fourth of March."
HANDLE = "@elena_marsh"
CODE = "418205"

# What a used device has in data/ that a reset erases, and what it leaves.
ERASED = ("input", "embeddings", "voice_profiles", "passcode.json", "lock.json", "upload_sessions.json",
          "upload_password.txt", "reports", "household_profiles.json", "parsed", "models", ".upload-9f2c.part",
          "passcode.json.new", "lock.json.new", "upload_sessions.json.new", ".DS_Store",
          # Which packs of the update were put back here, and how many of them the group was told
          # (device/update.py, device/report.py): after a reset such a pack may be tried once more.
          "update_put_back", "update_put_back.told",
          # What he told her of himself, a file a section (llm/told.py): his, and erased.
          "told",
          # The summary reports she wrote of his documents (llm/digest.py): what the documents say.
          "digests",
          # The browsers let in to the dashboard's chat by her passcode (device/upload.py, ChatStays).
          "chat_stays.json", "chat_stays.json.new")
LEFT = ("app_settings.json", "upload_cert.pem", "upload_key.pem", "update_url", "kept_sounds", "voicelines")
# After it: what is left, and the folder the documents arrive in, with nothing in it.
AFTER = sorted(LEFT + ("input",))


class Speaker:
    def __init__(self):
        self.said, self.playing, self.interrupted = [], False, 0

    def enqueue(self, text):
        self.said.append(text)

    def is_playing(self):
        return self.playing

    def interrupt(self):
        self.interrupted += 1


class Device:
    """A used device's data/, the reset, and what it said on the bus."""

    def __init__(self, monkeypatch, tmp_path, started=True, ends_as_in_the_app=False):
        monkeypatch.syspath_prepend(str(REPO / "aura"))
        for name in ("boot.reset", "boot.lock", "boot.passcode", "core.bus", "core.state"):
            monkeypatch.delitem(sys.modules, name, raising=False)
        self.module = module = importlib.import_module("boot.reset")
        self.bus = module.bus
        self.data = data = tmp_path / "data"
        self.passcodes = importlib.import_module("boot.passcode")
        self.locks = importlib.import_module("boot.lock")

        # The user's
        (data / "input").mkdir(parents=True)
        (data / "input" / "Elena's boiler.txt").write_text(THEIRS)
        (data / "input" / "passport.pdf").write_bytes(b"%PDF " + NAME.encode())
        (data / "input" / ".upload-half").write_text(THEIRS)        # hidden: the ingest does not count it
        (data / "input" / "scans").mkdir()
        (data / "input" / "scans" / "letter.png").write_bytes(b"a picture of a letter to " + NAME.encode())
        (data / "embeddings").mkdir()
        (data / "embeddings" / "index.npz").write_bytes(THEIRS.encode())
        (data / "voice_profiles" / "u1_samples").mkdir(parents=True)
        (data / "voice_profiles" / "u1_samples" / "sample_0.wav").write_bytes(b"RIFF her voice")
        (data / "voice_profiles" / "u1_embedding.npy").write_bytes(b"her voice, as numbers")
        (data / "voice_profiles" / "profiles.json").write_text(json.dumps({"u1": {"name": NAME}}))
        self.passcodes.Passcode(data / "passcode.json", rounds=1000).set(CODE)
        kept = self.locks.Kept(data / "lock.json")
        kept.enabled, kept.unlocks = True, "voice"
        kept.save()
        (data / "upload_sessions.json").write_text(json.dumps({"a-phone-that-was-let-in": 1.0}))
        (data / "upload_password.txt").write_text("the page's password")
        (data / "reports").mkdir()
        (data / "reports" / "1.json").write_text(json.dumps({"handle": HANDLE, "text": THEIRS}))
        (data / "household_profiles.json").write_text(json.dumps({"people": [NAME]}))
        (data / "parsed").mkdir()                   # left by code that is gone; the Orin NX has one
        (data / "parsed" / "old.txt").write_text(THEIRS)
        (data / "models" / "wake_words").mkdir(parents=True)
        (data / ".upload-9f2c.part").write_text(THEIRS)     # an upload that was on its way
        for half_written in ("passcode.json.new", "lock.json.new", "upload_sessions.json.new", ".DS_Store"):
            (data / half_written).write_text(NAME)
        (data / "update_put_back").write_text("9f2c\t1a2b3c4d\t5e6f7a8b\t2026-12-14T03:10:00Z\tit did not finish starting\n")
        (data / "update_put_back.told").write_text("1")
        (data / "told").mkdir()
        (data / "told" / "health.json").write_text(json.dumps([{"id": 1, "said": THEIRS, "line": THEIRS}]))
        (data / "digests" / "2026-12-20_0114").mkdir(parents=True)
        (data / "digests" / "2026-12-20_0114" / "digest.json").write_text(json.dumps({"sections": [{"text": THEIRS}]}))
        (data / "chat_stays.json").write_text(json.dumps({"0" * 64: {"since": 1, "used": 1, "mark": "ab"}}))
        (data / "chat_stays.json.new").write_text("{}")
        # The device's
        (data / "upload_cert.pem").write_text("the device's certificate")
        (data / "upload_key.pem").write_text("the device's key")
        (data / "update_url").write_text("https://updates.example/aura")
        (data / "kept_sounds").mkdir()
        (data / "kept_sounds" / "boot_intro_0123456789abcdef.wav").write_bytes(b"RIFF her first line")
        (data / "voicelines").mkdir()
        (data / "voicelines" / "manifest.json").write_text("{}")
        (data / "app_settings.json").write_text(json.dumps({
            "active_user_name": NAME, "active_user_id": "u1", "boot_enrollment_done": True, "setup_done": True,
            "volume": 40, "puck_name": "kitchen", "face_turned": 90, "wake_word_enabled": False,
            "keeps_what_she_is_told": False,        # he had switched the keeping of what he tells her off
            "digest_on": True, "digest_from": 22, "digest_to": 5}))     # and the summary report on, at his hours
        assert sorted(entry.name for entry in data.iterdir()) == sorted(ERASED + LEFT)

        states = importlib.import_module("core.state")
        monkeypatch.setattr(states, "SETTINGS_FILE", data / "app_settings.json")
        self.settings = states._State()
        self.settings.load()

        monkeypatch.setattr(module, "SECOND_S", 0.02)
        self.speaker, self.ended, self.events = Speaker(), [], []
        for event in ("reset.tick", "reset.called_off", "reset.done", "files.forget"):
            self.bus.on(event, lambda event=event, **said: self.events.append((event, said)))
        if ends_as_in_the_app:
            # What the reset does last, for real, but for ending this process: a hearer of "restart.execute"
            # stands for aura.py, and what would end the app is kept.
            self.asked_to_restart, self.app_ended = [], []
            self.bus.on("restart.execute", lambda **said: (self.events.append(("restart.execute", said)),
                                                           self.asked_to_restart.append(self.there())))
            monkeypatch.setattr(module, "_end_the_app", lambda: self.app_ended.append(self.there()))
            monkeypatch.setattr(module, "ENDED_WITHIN_S", 0.3)
            self.reset = module.Reset(data, self.settings)
        else:
            self.reset = module.Reset(data, self.settings, restart=lambda: self.ended.append(self.there()))
        if started:
            self.reset.speaker = self.speaker

    def says(self, event, **values):
        self.bus.emit(event, **values)
        return self

    def there(self):
        return sorted(entry.name for entry in self.data.iterdir())

    def names(self):
        return [name for name, _ in self.events]

    def until(self, happened, wait=5.0):
        deadline = time.monotonic() + wait
        while time.monotonic() < deadline and not happened():
            time.sleep(0.005)
        return bool(happened())

    def counted_out(self):
        assert self.until(lambda: self.ended), "the count came to its end and the app was ended"
        return self

    def kept_settings(self):
        return json.loads((self.data / "app_settings.json").read_text())

    def everything_readable(self) -> bytes:
        """Every byte of every file that is in data/, and every name there."""
        found = b""
        for path in sorted(self.data.rglob("*")):
            found += path.name.encode() + b"\n"
            if path.is_file():
                found += path.read_bytes() + b"\n"
        return found


@pytest.fixture
def device(monkeypatch, tmp_path):
    made = []

    def make(**how) -> Device:
        made.append(Device(monkeypatch, tmp_path / f"device_{len(made)}", **how))
        return made[-1]

    yield make
    for one in made:
        one.says("reset.abort")
        one.bus.clear()
    # A count that is still at its end is waited for: what stands in for ending the app is taken away
    # when the test is over, and the real thing would end the tests.
    for thread in threading.enumerate():
        if thread.name == "reset":
            thread.join(30)
            assert not thread.is_alive(), "a reset was still running when its test was over"


# --- What is erased ------------------------------------------------------------------------

@pytest.mark.parametrize("name", ERASED)
def test_each_thing_of_the_users_is_erased(device, name):
    a = device()
    assert (a.data / name).exists()
    assert a.module.erase(a.data, a.settings) == []
    if name == "input":
        assert list((a.data / name).iterdir()) == [], "emptied, and left where it is for the ingest and the upload page"
    else:
        assert not (a.data / name).exists()


@pytest.mark.parametrize("name", LEFT)
def test_what_is_the_devices_own_is_left(device, name):
    a = device()
    before = (a.data / name).read_bytes() if (a.data / name).is_file() else sorted(p.name for p in (a.data / name).iterdir())
    a.module.erase(a.data, a.settings)
    if name == "app_settings.json":
        return      # the user's settings are taken out of it: the next test
    assert ((a.data / name).read_bytes() if (a.data / name).is_file()
            else sorted(p.name for p in (a.data / name).iterdir())) == before


def test_both_names_and_that_she_was_set_up_go_and_the_devices_settings_stay(device):
    """The user, 25 December: "Resetting device should reset name fields": the puck's name goes too."""
    a = device()
    a.module.erase(a.data, a.settings)
    assert a.kept_settings() == {"boot_enrollment_done": False, "setup_done": False,
                                 "keeps_what_she_is_told": True,        # on, as on a new device (llm/told.py)
                                 "digest_on": False, "digest_from": 1, "digest_to": 6,     # off, overnight (llm/digest.py)
                                 "asleep_after_min": 15,               # asleep, and locked, after fifteen minutes (the Security page)
                                 "volume": 40, "face_turned": 90, "wake_word_enabled": False}
    assert a.settings.active_user_name is None and a.settings.active_user_id is None
    assert a.settings.puck_name is None, "so the setup's keys for it begin empty"
    assert a.settings.setup_done is False, "so the screen shows the setup of a new device at her next start"


def test_nothing_of_the_users_is_left_readable_in_data(device):
    a = device()
    for theirs in (NAME, THEIRS, HANDLE, "Dev Okafor", "her voice", "a-phone-that-was-let-in", "Elena"):
        assert theirs.encode() in a.everything_readable(), f"the test's own device has {theirs!r}"
    a.module.erase(a.data, a.settings)
    assert a.there() == AFTER and a.module.left(a.data) == []
    readable = a.everything_readable()
    for theirs in (NAME, THEIRS, HANDLE, "Dev Okafor", "her voice", "a-phone-that-was-let-in", "Elena", "u1", "passport"):
        assert theirs.encode() not in readable, theirs


def test_after_it_she_has_nothing_to_be_opened_with_and_is_not_locked(device):
    """A lock made on what is left, as at the next start of the app."""
    a = device()
    assert a.passcodes.Passcode(a.data / "passcode.json", rounds=1000).is_set()
    a.module.erase(a.data, a.settings)
    passcode, kept = a.passcodes.Passcode(a.data / "passcode.json", rounds=1000), a.locks.Kept(a.data / "lock.json")
    assert not passcode.is_set() and passcode.opens(CODE) is not True
    assert kept.enabled is None and kept.unlocks is None

    class NoVoice:
        is_first_boot = staticmethod(lambda: True)

    lock = a.locks.Lock(NoVoice(), passcode, kept, a.reset)
    try:
        assert lock.start(a.speaker) is False and not lock.locked and not lock.enabled
        assert a.speaker.said == [], "and she asks for nothing"
    finally:
        lock.stop()


def test_what_opens_her_is_erased_last(device, monkeypatch):
    """A reset the power cuts short leaves her locked, and it can be asked for again."""
    a = device()
    order = []
    remove = a.module._remove
    monkeypatch.setattr(a.module, "_remove", lambda path: (order.append(path.name), remove(path))[1])
    a.module.erase(a.data, a.settings)
    opens_her = [name for name in order if name in a.module.LAST]
    assert sorted(opens_her) == ["lock.json", "lock.json.new", "passcode.json", "passcode.json.new", "voice_profiles"]
    assert order[-len(opens_her):] == opens_her, order

    # Cut short: the power goes as the first of them is to be erased.
    b = device()

    def the_power_goes(path):
        if path.name in b.module.LAST:
            raise KeyboardInterrupt
        remove(path)

    monkeypatch.setattr(b.module, "_remove", the_power_goes)
    with pytest.raises(KeyboardInterrupt):
        b.module.erase(b.data, b.settings)
    assert b.passcodes.Passcode(b.data / "passcode.json", rounds=1000).opens(CODE) is True, "still locked, by the same passcode"
    assert list((b.data / "input").iterdir()) == [] and not (b.data / "embeddings").exists()


def test_something_that_cannot_be_erased_is_said_and_the_rest_is_erased(device, monkeypatch, capsys):
    a = device()
    remove = a.module._remove

    def refuses(path):
        if path.name in ("reports", "parsed", "passport.pdf"):
            raise PermissionError(13, "Permission denied", str(path))
        remove(path)

    monkeypatch.setattr(a.module, "_remove", refuses)
    not_erased = a.module.erase(a.data, a.settings)
    assert not_erased == ["a document: PermissionError", "something in data/: PermissionError", "reports: PermissionError"]
    assert a.there() == sorted(LEFT + ("input", "reports", "parsed"))
    assert a.module.left(a.data) == ["input/passport.pdf", "parsed", "reports"]
    said = capsys.readouterr().out
    assert "NOT erased: a document: PermissionError; something in data/: PermissionError; reports: PermissionError" in said
    assert "passport" not in said, "a document's name is the user's"


def test_the_log_says_how_much_and_no_name(device, capsys):
    a = device()
    a.module.erase(a.data, a.settings)
    said = capsys.readouterr().out
    assert "[reset] Erased: 25 things in data/ (4 documents among them, and what opens her last) and 9 settings" in said
    for theirs in (NAME, "Elena", "boiler", "passport", "kitchen", CODE):
        assert theirs not in said


def test_a_device_with_nothing_on_it_is_erased_without_a_word_of_complaint(device, tmp_path):
    a = device()
    assert a.module.erase(tmp_path / "there is no such folder", a.settings) == []
    a.module.erase(a.data, a.settings)
    assert a.module.erase(a.data, a.settings) == [], "and twice is the same as once"
    assert a.there() == AFTER


def test_settings_that_were_never_read_are_read_first(device, monkeypatch):
    """One setting written alone would have been the whole file: the volume gone."""
    a = device()
    states = sys.modules["core.state"]
    fresh = states._State()
    a.module.erase(a.data, fresh)
    assert a.kept_settings()["volume"] == 40
    assert "active_user_name" not in a.kept_settings() and "puck_name" not in a.kept_settings()


def test_every_file_the_app_keeps_in_data_is_one_the_reset_was_told_about(device):
    """A reset erases whatever it does not keep, so nothing new is left by mistake; what is new is
    listed here so that somebody decides whether it is the user's."""
    a = device()
    found = set()
    for path in (REPO / "aura").rglob("*.py"):
        if path.name == "reset.py":
            continue
        source = path.read_text()
        found |= set(re.findall(r'\bDATA_DIR\)?\s*/\s*"([^"]+)"', source))
        if "ingest" in path.relative_to(REPO / "aura").parts or path.parent.name == "llm":
            found |= set(re.findall(r'Path\(data_dir\)\s*/\s*"([^"]+)"', source))
    assert {"input", "embeddings", "passcode.json", "lock.json", "voice_profiles", "upload_sessions.json"} <= found
    undecided = found - set(ERASED) - set(a.module.KEPT)
    assert not undecided, (f"{sorted(undecided)}: kept in data/ by the app. A reset erases it unless it is in KEPT of "
                           "aura/boot/reset.py: say here which, and in CLAUDE.md (\"The reset\")")
    assert set(LEFT) | {"app_settings.json.new"} == set(a.module.KEPT)
    fields = set(sys.modules["core.state"]._State._FIELDS)
    assert set(a.module.KEPT_SETTINGS) <= fields, "a setting that is kept is one there is"
    assert fields - set(a.module.KEPT_SETTINGS) == {"active_user_id", "active_user_name", "puck_name", "boot_enrollment_done", "setup_done",
                                                    "keeps_what_she_is_told", "digest_on", "digest_from", "digest_to",
                                                    "telegram_handle", "asleep_after_min"}, \
        "a new setting goes back to a new device's at a reset unless it is in KEPT_SETTINGS: say here which it is"


# --- The count -----------------------------------------------------------------------------

def test_asked_for_she_says_so_counts_ten_seconds_erases_and_the_app_ends(device, capsys):
    a = device()
    a.says("reset.begin").counted_out()
    ticks = [said for name, said in a.events if name == "reset.tick"]
    assert ticks == [{"secs_left": left, "of": 10} for left in range(10, -1, -1)]
    assert a.names()[11:] == ["files.forget", "reset.done"], "the upload page forgets who was let in, then it is done"
    assert a.speaker.said == [a.module.BEGINS_WITH, a.module.ENDS_WITH]
    assert a.ended == [AFTER], "the app is ended once, when everything is erased"
    said = capsys.readouterr().out
    assert said.index("[reset] The time is up") < said.index("[reset] Erased:") \
        < said.index("[reset] The board is asked to start again")


def test_nothing_is_erased_before_the_count_is_over(device, monkeypatch):
    a = device()
    monkeypatch.setattr(a.module, "SECOND_S", 0.1)
    a.says("reset.begin")
    assert a.until(lambda: len(a.events) >= 5)
    assert a.there() == sorted(ERASED + LEFT) and a.ended == []
    a.counted_out()
    assert a.there() == AFTER and a.module.left(a.data) == []


def test_a_tap_calls_it_off_and_nothing_is_erased(device, monkeypatch, capsys):
    a = device()
    monkeypatch.setattr(a.module, "SECOND_S", 0.1)
    a.says("reset.begin")
    assert a.until(lambda: len(a.events) >= 3)
    a.says("reset.abort")
    counted = len(a.events)
    time.sleep(0.4)
    assert a.names()[-1] == "reset.called_off" and len(a.events) == counted, "and nothing is said after it"
    assert a.there() == sorted(ERASED + LEFT) and a.ended == [] and a.settings.active_user_name == NAME
    assert a.speaker.said == [a.module.BEGINS_WITH, a.module.CALLED_OFF] and a.speaker.interrupted == 1
    assert "[reset] Called off: a tap. Nothing was erased" in capsys.readouterr().out
    a.says("reset.abort")
    assert a.names().count("reset.called_off") == 1, "a tap with nothing counted is nothing"


def test_opening_her_calls_it_off(device, monkeypatch, capsys):
    """Whoever can open her does not need it: her owner came back while somebody else had asked for it."""
    a = device()
    monkeypatch.setattr(a.module, "SECOND_S", 0.1)
    a.says("reset.begin")
    assert a.until(lambda: len(a.events) >= 3)
    a.says("lock.opened", by="voice", first=False, score=0.9)
    time.sleep(0.3)
    assert a.names()[-1] == "reset.called_off" and a.there() == sorted(ERASED + LEFT) and a.ended == []
    assert "[reset] Called off: she was opened. Nothing was erased" in capsys.readouterr().out


def test_called_off_it_can_be_asked_for_again_and_asked_for_twice_it_is_counted_once(device):
    a = device()
    a.says("reset.begin").says("reset.begin").says("reset.abort")
    assert a.names().count("reset.tick") == 1 and a.speaker.said == [a.module.BEGINS_WITH, a.module.CALLED_OFF]
    a.says("reset.begin").says("reset.begin").counted_out()
    assert a.names().count("reset.tick") == 12 and a.names().count("reset.done") == 1 and len(a.ended) == 1


def test_a_tap_when_the_count_is_over_is_too_late(device):
    a = device()
    a.says("reset.begin")
    assert a.until(lambda: "reset.done" in a.names())
    a.says("reset.abort")
    a.counted_out()
    assert "reset.called_off" not in a.names() and a.module.CALLED_OFF not in a.speaker.said


def test_the_app_ends_when_she_has_said_that_it_is_erased(device, monkeypatch):
    a = device()
    a.speaker.enqueue = lambda text: (a.speaker.said.append(text), setattr(a.speaker, "playing", text == a.module.ENDS_WITH))
    a.says("reset.begin")
    assert a.until(lambda: "reset.done" in a.names())
    time.sleep(0.6)
    assert a.ended == [], "she is still saying it"
    a.speaker.playing = False
    a.counted_out()


def test_a_voice_that_does_not_end_does_not_hold_the_app(device, monkeypatch):
    a = device()
    monkeypatch.setattr(a.module, "SAID_WITHIN_S", 0.5)
    a.speaker.playing = True
    a.says("reset.begin").counted_out()


def test_what_is_put_in_data_while_she_says_it_is_erased_as_well(device, capsys):
    """The ingest saves the index it had in its memory; an upload was on its way."""
    a = device()

    def said(text):
        a.speaker.said.append(text)
        if text == a.module.ENDS_WITH:
            (a.data / "embeddings").mkdir()
            (a.data / "embeddings" / "index.npz").write_bytes(THEIRS.encode())
            (a.data / "input" / "sent a moment ago.txt").write_text(THEIRS)

    a.speaker.enqueue = said
    a.says("reset.begin").counted_out()
    assert a.ended == [AFTER] and a.module.left(a.data) == []
    assert "[reset] Something was put in data/ since; it is erased as well" in capsys.readouterr().out


def test_before_she_has_started_none_is_begun(device, capsys):
    a = device(started=False)
    a.says("reset.begin")
    time.sleep(0.1)
    assert a.events == [] and a.there() == sorted(ERASED + LEFT)
    assert "[reset] Asked for before she had started: not begun" in capsys.readouterr().out


def test_a_speaker_that_fails_does_not_stop_the_reset(device):
    a = device()

    def fails(text):
        raise RuntimeError("the voice's program is gone")

    a.speaker.enqueue = fails
    a.says("reset.begin").counted_out()
    assert a.there() == AFTER and a.module.left(a.data) == []


def test_her_lines_are_plain_and_say_what_happens(device):
    a = device()
    engine = importlib.import_module("boot.conversation_engine")
    for text in (a.module.BEGINS_WITH, a.module.CALLED_OFF, a.module.ENDS_WITH):
        assert engine.plain(text), text
    assert "ten seconds" in a.module.BEGINS_WITH and a.module.SECONDS == 10
    assert "Erasing everything" in a.module.BEGINS_WITH and "Tap the screen to cancel" in a.module.BEGINS_WITH


# --- With the lock, and in the app ----------------------------------------------------------

def test_the_lock_keeps_the_reset_and_gives_it_the_speaker(device):
    a = device(started=False)

    class NoVoice:
        is_first_boot = staticmethod(lambda: False)
        warm_up = staticmethod(lambda: 0.0)

    kept = a.locks.Kept(a.data / "lock.json")
    lock = a.locks.Lock(NoVoice(), a.passcodes.Passcode(a.data / "passcode.json", rounds=1000), kept, a.reset)
    states = []
    a.bus.on("lock.state", lambda **said: states.append((said["locked"], said["asked"])))
    try:
        assert lock.start(a.speaker) is True and a.reset.speaker is a.speaker
        lock._take_the_page_down()
        assert states[-1] == (True, False)
        a.says("reset.begin")
        assert states[-1] == (True, True), "asked for with the page down, the page is up: somebody is there"
        a.counted_out()
        assert a.there() == AFTER and a.module.left(a.data) == [], "locked, by anybody: that is what it is for"
    finally:
        lock.stop()


def test_the_ingest_goes_on_after_it_and_has_nothing_of_the_documents(device, capsys):
    """The ingest (aura/ingest/run.py) is a process of its own and keeps the documents in a database
    in embeddings/: at its next look it has nothing of what is gone, and goes on."""
    pytest.importorskip("numpy")
    from ingest_stand_ins import Words
    a = device()
    runs = importlib.import_module("ingest.run")
    (a.data / "embeddings" / "index.npz").unlink()
    ingest = runs.Ingest(a.data, Words())
    try:
        ingest.sync()
        assert ingest.passages() == 1, "the test's own device: the boiler's note, read"

        a.module.erase(a.data, a.settings)
        ingest.sync()                                                   # its look does not fail
        assert ingest.passages() == 0, "and it has nothing of it"
        assert a.module.left(a.data) == ["embeddings"], "the database it has opened anew"
        readable = a.everything_readable()
        for theirs in (THEIRS, "Dev Okafor", "boiler", "passport", NAME):
            assert theirs.encode() not in readable, theirs
    finally:
        ingest.close()


def test_the_lock_makes_a_reset_of_its_own_when_it_is_given_none():
    source = (REPO / "aura" / "boot" / "lock.py").read_text()
    assert "self._reset = reset or Reset()" in source and "self._speaker = self._reset.speaker = speaker" in source


# --- The board is started again (the user, 14 December: "have the reset restart the whole board
#     instead of just the app, which clears the log") --------------------------------------------

def test_the_last_thing_a_reset_does_is_ask_for_the_boards_restart_when_everything_is_erased_and_said(device, capsys):
    a = device(ends_as_in_the_app=True)
    a.speaker.enqueue = lambda text: (a.speaker.said.append(text), setattr(a.speaker, "playing", text == a.module.ENDS_WITH))
    a.says("reset.begin")
    assert a.until(lambda: "reset.done" in a.names())
    time.sleep(0.4)
    assert a.asked_to_restart == [], "she is still saying that everything is erased"
    a.speaker.playing = False
    assert a.until(lambda: a.asked_to_restart)
    assert a.asked_to_restart == [AFTER], "asked for once, with everything erased"
    assert a.names()[-2:] == ["reset.done", "restart.execute"] and a.events[-1] == ("restart.execute", {}), \
        "without the restart's own ten seconds: the reset has had its count"
    assert a.speaker.said == [a.module.BEGINS_WITH, a.module.ENDS_WITH], "and it says nothing of a restart"
    said = capsys.readouterr().out
    assert said.index("[reset] Erased:") < said.index("[reset] The board is asked to start again, which clears its log")


def test_where_nothing_ends_the_app_at_that_the_reset_ends_it_so_she_is_not_left_erased_and_running(device, capsys):
    """In the app aura.py hears "restart.execute" and ends the app, the board restarted or not. Here
    the one that hears it does nothing, as on a tool that has no aura.py."""
    a = device(ends_as_in_the_app=True)
    a.says("reset.begin")
    assert a.until(lambda: a.asked_to_restart)
    assert a.app_ended == [], "aura.py is given the time to end it"
    assert a.until(lambda: a.app_ended) and a.app_ended == [AFTER]
    assert a.names()[-1] == "restart.execute"
    assert "[reset] The app is still running 0 s after the board was asked to start again: it is ended here, " \
           "and its unit starts it again. The board's log is as it was" in capsys.readouterr().out


def test_a_hearer_that_fails_does_not_leave_her_running_either(device, capsys):
    a = device(ends_as_in_the_app=True)
    a.bus.on("restart.execute", lambda **_said: 1 / 0)
    a.says("reset.begin")
    assert a.until(lambda: a.app_ended) and a.app_ended == [AFTER]


def test_on_a_board_without_the_rule_for_it_aura_py_says_so_and_ends_the_app_all_the_same():
    """What aura.py does at "restart.execute" (Aura Latency/quality's, `657ff6a6`): the reset counts on
    its ending the app whether or not the board let itself be restarted, and on the log saying which."""
    source = (REPO / "aura" / "aura.py").read_text()
    handler = source[source.index("def _on_restart_execute"):source.index('bus.on("restart.execute", _on_restart_execute)')]
    assert "refused = restart_the_board()" in handler
    assert 'print(f"[aura] The board was NOT restarted: {refused}. The app ends, and its unit starts it again")' in handler
    lines = [line for line in handler.splitlines() if line.strip()]
    assert lines[-1] == "        _quit()", "ended in both cases: the last line of the handler, under no condition"
    shutdown = (REPO / "aura" / "dialog" / "shutdown.py").read_text()
    assert 'RESTART_COMMAND = ["sudo", "-n", "systemctl", "reboot"]' in shutdown, "-n: no password is waited for"
    assert re.search(r'^APP_SYSTEMCTL_COMMANDS="[^"]*\breboot\b', (REPO / "setup" / "install_board.sh").read_text(), re.M), \
        "the install gives the account the rule"


def test_the_reset_asks_on_the_bus_and_restarts_nothing_itself():
    source = (REPO / "aura" / "boot" / "reset.py").read_text()
    assert source.count('bus.emit("restart.execute")') == 1
    assert "subprocess" not in source and "systemctl" not in source, "aura.py asks systemd, in one place for all who want it"
    assert not re.search(r"^\s*(from|import) dialog\b", source, re.M), "boot may not import dialog (tests/aura/test_structure.py)"
    assert "self._restart = restart or _start_the_board_again" in source


def test_the_unit_starts_the_app_again_when_it_has_ended():
    """Where the board is not restarted the app ends and counts on that, as the pucks' update does."""
    unit = (REPO / "setup" / "units" / "aura4.service.in").read_text()
    assert re.search(r"^Restart=always$", unit, re.M)
    source = (REPO / "aura" / "boot" / "reset.py").read_text()
    assert "os.kill(os.getpid(), signal.SIGTERM)" in source
    assert "time.time()" not in source, "its waits are counted with the clock nothing sets"
