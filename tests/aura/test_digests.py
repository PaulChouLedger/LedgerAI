"""The summary report: its schedule, where it is kept, and what the upload page's server gives of it.

The store and the hours are aura/llm/digest.py, run as they are. The server is the real one
(aura/device/upload.py) on this machine, over HTTPS with the device's own certificate, as in
test_upload_page.py; the app's settings are a stand-in with their get and set. The writing of a
summary is not built yet: a summary here is one the test kept itself.
"""

import base64
import http.client
import json
import ssl
import sys
import threading
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PASSWORD = "correct-horse-battery"
THEIRS = "The boiler was serviced by Dev Okafor for 240 dollars"
HTML = '<img src=x onerror="alert(1)"> & </script>'


@pytest.fixture
def digest(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from llm import digest as module
    return module


# --- The hours ---------------------------------------------------------------------------

def test_the_hours_may_run_past_midnight(digest):
    assert [h for h in range(24) if digest.in_hours(h, 1, 6)] == [1, 2, 3, 4, 5]
    assert [h for h in range(24) if digest.in_hours(h, 22, 3)] == [0, 1, 2, 22, 23]
    assert all(digest.in_hours(h, 7, 7) for h in range(24)), "the same hour twice is the whole day"


def test_an_hour_is_a_whole_number_of_the_day(digest):
    for good in (0, 6, 23):
        assert digest.hours_problem(good) == ""
    for bad in (-1, 24, 1.5, "1", True, None):
        assert digest.hours_problem(bad), bad


def test_a_new_device_has_it_off_and_overnight(digest, monkeypatch):
    states = __import__("core.state", fromlist=["_State"])
    fields = states._State._FIELDS
    assert fields["digest_on"] is False
    assert (fields["digest_from"], fields["digest_to"]) == (digest.FROM_HOUR, digest.TO_HOUR) == (1, 6)


# --- The keeping -------------------------------------------------------------------------

def documents(tmp_path, **files) -> Path:
    folder = tmp_path / "data" / "input"
    folder.mkdir(parents=True, exist_ok=True)
    for name, text in files.items():
        (folder / name.replace("_", ".")).write_text(text)
    return folder


def test_a_summary_is_kept_whole_and_read_back(digest, tmp_path):
    folder = documents(tmp_path, notes_txt="a", bank_pdf="bb")
    kept = digest.Digests(digest.folder(tmp_path / "data"))
    id = kept.begin(digest.documents_in(folder), datetime(2026, 12, 20, 1, 14))
    assert id == "2026-12-20_0114"
    assert kept.one(id)["state"] == digest.WRITING and kept.writing()["id"] == id
    kept.update(id, state=digest.READY, made="2026-12-20T02:03", sections=[{"title": "In short", "text": THEIRS}])
    assert kept.one(id)["sections"] == [{"title": "In short", "text": THEIRS}]
    assert kept.writing() is None
    assert [d["name"] for d in kept.last_made_of()] == ["bank.pdf", "notes.txt"]
    assert not (digest.folder(tmp_path / "data") / id / "digest.json.new").exists()


def test_two_begun_in_the_same_minute_are_two(digest, tmp_path):
    kept = digest.Digests(tmp_path / "digests")
    at = datetime(2026, 12, 20, 1, 14)
    assert [kept.begin([], at) for _ in range(3)] == ["2026-12-20_0114", "2026-12-20_0114_2", "2026-12-20_0114_3"]


def test_the_ten_newest_finished_are_kept_and_the_one_being_written_never_goes(digest, tmp_path):
    kept = digest.Digests(tmp_path / "digests")
    writing = kept.begin([], datetime(2026, 1, 1, 0, 0))     # the oldest of all, and still being written
    for day in range(1, 13):
        id = kept.begin([], datetime(2026, 2, day, 1, 0))
        kept.update(id, state=digest.READY)
    ids = [one["id"] for one in kept.every()]
    assert len([i for i in ids if i != writing]) == digest.KEPT == 10
    assert ids[0] == "2026-02-12_0100" and "2026-02-02_0100" not in ids
    assert writing in ids


def test_nothing_outside_its_folder_is_read_or_removed(digest, tmp_path):
    kept = digest.Digests(tmp_path / "data" / "digests")
    (tmp_path / "data" / "digests").mkdir(parents=True)
    (tmp_path / "data" / "input").mkdir()
    for id in ("../input", "..", "/etc", "2026-12-20_0114/../../input", ""):
        assert kept.one(id) is None and kept.remove(id) is False
    assert (tmp_path / "data" / "input").is_dir()


def test_whether_the_documents_changed_since(digest, tmp_path):
    folder = documents(tmp_path, notes_txt="a")
    kept = {"documents": digest.documents_in(folder)}
    assert not digest.changed_since(kept, digest.documents_in(folder))
    (folder / "more.txt").write_text("b")
    assert digest.changed_since(kept, digest.documents_in(folder))


def test_documents_in_a_folder_are_named_by_their_path(digest, tmp_path):
    folder = documents(tmp_path, notes_txt="a")
    (folder / "Business").mkdir()
    (folder / "Business" / "lease.txt").write_text("b")
    (folder / ".hidden").mkdir()
    (folder / ".hidden" / "x.txt").write_text("c")
    assert [d["name"] for d in digest.documents_in(folder)] == ["Business/lease.txt", "notes.txt"]
    assert [d["name"] for d in digest.documents_in(folder, "Business")] == ["Business/lease.txt"]


def test_asks_is_of_every_document_and_not_of_a_folders_report(digest, tmp_path):
    folder = documents(tmp_path, notes_txt="a")
    (folder / "Business").mkdir()
    (folder / "Business" / "lease.txt").write_text("b")
    kept = digest.Digests(digest.folder(tmp_path / "data"))
    id = kept.begin(digest.documents_in(folder, "Business"), folder="Business")
    kept.update(id, state=digest.READY)
    assert kept.last_made_of() is None, "a folder's report is not the overnight one"
    assert kept.asks(digest.documents_in(folder)) is False
    id = kept.begin(digest.documents_in(folder))
    kept.update(id, state=digest.READY)
    (folder / "more.txt").write_text("c")
    assert kept.asks(digest.documents_in(folder)) is True


def test_a_row_of_the_list_has_no_word_of_what_she_wrote(digest):
    kept = {"id": "2026-12-20_0114", "state": digest.READY, "documents": [{"name": "notes.txt", "size": 1, "time": 1}],
            "sections": [{"title": "In short", "text": THEIRS}], "findings": [THEIRS]}
    assert THEIRS not in json.dumps(digest.as_row(kept, []))


# --- What the page's server gives --------------------------------------------------------

class Settings:
    """The app's settings as the server uses them."""
    def __init__(self):
        self.active_user_name = None
        self.values = {"digest_on": False, "digest_from": 1, "digest_to": 6}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    folder = tmp_path_factory.mktemp("device")
    sys.path.insert(0, str(REPO / "aura"))
    try:
        from device import upload as module
        module.create_certificate(folder / "upload_cert.pem", folder / "upload_key.pem")
    finally:
        sys.path.remove(str(REPO / "aura"))
    return folder / "upload_cert.pem"


@pytest.fixture
def server(digest, tmp_path, certificate):
    from device import upload
    data = tmp_path / "data"
    (data / "input").mkdir(parents=True)
    tls = upload.tls_settings(certificate, certificate.with_name("upload_key.pem"))
    running = upload.UploadServer(("127.0.0.1", 0), PASSWORD, data / "input", data, tls, lambda: [], Settings())
    running.certificate, running.data = certificate, data
    thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield running
    running.shutdown()
    running.server_close()
    thread.join(timeout=5)


@pytest.fixture
def heard(monkeypatch):
    """What the server says on the app's bus."""
    from core.bus import bus
    said = []
    for event in ("digest.now", "digest.remove", "digest.not_now", "digest.seen"):
        bus.on(event, lambda event=event, **about: said.append((event, about)))
    yield said
    bus.clear()


def request(server, method, path, body=None, password=PASSWORD, headers=None):
    headers = dict(headers or {})
    if password is not None:
        headers["Authorization"] = "Basic " + base64.b64encode(f"anyone:{password}".encode()).decode()
    rules = ssl.create_default_context(cafile=server.certificate)
    rules.check_hostname = False
    connection = http.client.HTTPSConnection("127.0.0.1", server.server_address[1], timeout=10, context=rules)
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def a_ready_summary(server, digest, text=THEIRS) -> str:
    id = server.digests.begin(digest.documents_in(server.input_dir), datetime(2026, 12, 20, 1, 14))
    server.digests.update(id, state=digest.READY, made="2026-12-20T02:03", kind="a small business",
                          title="What your documents say, 20 December",
                          sections=[{"title": "In short", "text": text}], findings=[text])
    return id


def test_the_list_has_the_schedule_and_each_summary_and_is_not_kept_by_the_browser(server, digest):
    (server.input_dir / "notes.txt").write_text("a")
    id = a_ready_summary(server, digest)
    status, headers, body = request(server, "GET", "/digests")
    assert status == 200 and headers["Cache-Control"] == "no-store"
    said = json.loads(body)
    assert {k: said[k] for k in ("locked", "on", "from", "to", "now")} == \
        {"locked": False, "on": False, "from": 1, "to": 6, "now": None}
    assert [(row["id"], row["state"], row["documents"], row["changed_since"]) for row in said["digests"]] == \
        [(id, "ready", 1, False)]
    (server.input_dir / "more.txt").write_text("b")
    assert json.loads(request(server, "GET", "/digests")[2])["digests"][0]["changed_since"] is True


def test_one_is_given_as_plain_text_in_json_and_never_as_a_page(server, digest):
    id = a_ready_summary(server, digest, HTML)
    status, headers, body = request(server, "GET", f"/digests/one?id={id}")
    assert status == 200 and headers["Content-Type"] == "application/json" and headers["Cache-Control"] == "no-store"
    assert json.loads(body)["sections"] == [{"title": "In short", "text": HTML}]
    assert b"<img" not in body, "the page is the one to put it in as text: here it is JSON, escaped"
    assert "findings" not in json.loads(body)


def test_one_that_is_not_there_is_404(server, digest):
    assert request(server, "GET", "/digests/one?id=2026-01-01_0000")[0] == 404
    assert request(server, "GET", "/digests/one?id=../input")[0] == 404


def test_nothing_of_it_without_being_let_in(server, digest):
    id = a_ready_summary(server, digest)
    for method, path in (("GET", "/digests"), ("GET", f"/digests/one?id={id}"), ("POST", "/digests/now"),
                         ("POST", f"/digests/remove?id={id}"), ("POST", "/digests/settings")):
        status, _headers, body = request(server, method, path, body=b"{}", password=None)
        assert status == 401 and THEIRS.encode() not in body
        assert request(server, method, path, body=b"{}", password="wrong")[0] == 401
    assert server.digests.one(id) is not None


def test_a_request_from_another_sites_page_changes_nothing(server, digest):
    id = a_ready_summary(server, digest)
    evil = {"Origin": "https://evil.example", "Content-Type": "application/json"}
    assert request(server, "POST", "/digests/settings", b'{"on": true}', headers=evil)[0] == 403
    assert request(server, "POST", f"/digests/remove?id={id}", headers=evil)[0] == 403
    assert server.settings.values["digest_on"] is False and server.digests.one(id) is not None


def test_the_schedule_is_set_and_kept_in_the_settings(server, digest, capsys):
    status, _headers, body = request(server, "POST", "/digests/settings", json.dumps({"on": True, "from": 22, "to": 5}))
    assert status == 200
    assert {k: json.loads(body)[k] for k in ("on", "from", "to")} == {"on": True, "from": 22, "to": 5}
    assert server.settings.values == {"digest_on": True, "digest_from": 22, "digest_to": 5}
    assert "[upload] The summary report is on, from 22:00 to 5:00" in capsys.readouterr().out
    request(server, "POST", "/digests/settings", json.dumps({"on": False}))
    assert server.settings.values == {"digest_on": False, "digest_from": 22, "digest_to": 5}


@pytest.mark.parametrize("body", ['{"on": "yes"}', '{"from": 24}', '{"to": -1}', '{"from": 1.5}', '{"on": 1}',
                                  '{"at": 3}', "{}", "[]", "not json", '{"from": true}'])
def test_a_schedule_that_is_not_one_changes_nothing(server, digest, body):
    assert request(server, "POST", "/digests/settings", body)[0] == 400
    assert server.settings.values == {"digest_on": False, "digest_from": 1, "digest_to": 6}


def test_a_schedule_too_long_to_be_one_is_not_read(server, digest):
    assert request(server, "POST", "/digests/settings", '{"on": true, "x": "' + "a" * 400 + '"}')[0] == 413


def test_asked_for_now_the_app_is_told(server, digest, heard):
    assert request(server, "POST", "/digests/now")[0] == 200
    assert heard == [("digest.now", {"folder": ""})]


def test_one_is_removed_and_the_job_is_told_first(server, digest, heard):
    id = a_ready_summary(server, digest)
    assert request(server, "POST", f"/digests/remove?id={id}")[0] == 200
    assert heard == [("digest.remove", {"id": id})] and server.digests.one(id) is None
    assert request(server, "POST", f"/digests/remove?id={id}")[0] == 404


def test_while_she_is_locked_nothing_is_listed_shown_set_or_begun(server, digest, heard):
    id = a_ready_summary(server, digest)
    server.pairing.she_is_locked(True)
    status, _headers, body = request(server, "GET", "/digests")
    assert status == 200 and json.loads(body)["locked"] is True and json.loads(body)["digests"] == []
    assert THEIRS.encode() not in body and id.encode() not in body
    assert request(server, "GET", f"/digests/one?id={id}")[0] == 423
    assert request(server, "POST", "/digests/settings", '{"on": true}')[0] == 423
    assert request(server, "POST", "/digests/now")[0] == 423
    assert request(server, "POST", f"/digests/remove?id={id}")[0] == 423
    assert heard == [] and server.settings.values["digest_on"] is False and server.digests.one(id) is not None
    server.pairing.she_is_locked(False)
    assert json.loads(request(server, "GET", "/digests")[2])["digests"][0]["id"] == id


def test_the_log_has_no_word_of_what_she_wrote(server, digest, capsys):
    id = a_ready_summary(server, digest)
    request(server, "GET", f"/digests/one?id={id}")
    request(server, "POST", f"/digests/remove?id={id}")
    assert THEIRS not in capsys.readouterr().out


def asks(server) -> bool:
    return json.loads(request(server, "GET", "/digests")[2])["asks"]


def test_when_the_documents_change_he_is_asked_and_not_now_holds_until_they_change_again(server, digest, capsys):
    """The user, 19 December: a summary is not written again by itself when the documents change."""
    assert asks(server) is False, "before the first summary nothing is asked: the schedule writes it"
    (server.input_dir / "notes.txt").write_text("a")
    a_ready_summary(server, digest)
    assert asks(server) is False, "the documents are as the summary was made of them"
    (server.input_dir / "bank.txt").write_text("b")
    assert asks(server) is True
    assert request(server, "POST", "/digests/not_now")[0] == 200
    assert asks(server) is False
    assert "[upload] No new summary report is wanted of the documents as they are" in capsys.readouterr().out
    (server.input_dir / "lease.txt").write_text("c")
    assert asks(server) is True, "they changed again"


def test_nothing_is_asked_while_one_is_being_written(server, digest):
    (server.input_dir / "notes.txt").write_text("a")
    a_ready_summary(server, digest)
    (server.input_dir / "bank.txt").write_text("b")
    server.digests.begin(digest.documents_in(server.input_dir), datetime(2026, 12, 21, 1, 0))
    assert asks(server) is False


def test_while_she_is_locked_nothing_is_asked(server, digest):
    (server.input_dir / "notes.txt").write_text("a")
    a_ready_summary(server, digest)
    (server.input_dir / "bank.txt").write_text("b")
    server.pairing.she_is_locked(True)
    assert asks(server) is False
    assert request(server, "POST", "/digests/not_now")[0] == 423


def test_a_request_of_the_summaries_that_is_not_one_is_404(server, digest):
    assert request(server, "POST", "/digests/other")[0] == 404
    assert request(server, "GET", "/digests/other")[0] == 404


# --- What the face, the page and her spoken lines are told (Aura UI's and Aura sound's asks, 20 December)

def test_a_ready_summary_is_unread_until_it_is_opened_once(server, digest, heard):
    id = a_ready_summary(server, digest)
    [row] = json.loads(request(server, "GET", "/digests")[2])["digests"]
    assert row["unread"] is True
    assert request(server, "GET", f"/digests/one?id={id}")[0] == 200
    assert heard == [("digest.seen", {"id": id})]
    [row] = json.loads(request(server, "GET", "/digests")[2])["digests"]
    assert "unread" not in row, "a row that is read has nothing to say of it"
    request(server, "GET", f"/digests/one?id={id}")
    assert heard == [("digest.seen", {"id": id})], "opened again, nothing more is said"
    assert server.digests.unopened() is None


def test_a_row_being_written_or_failed_is_never_unread(digest, tmp_path):
    store = digest.Digests(tmp_path)
    writing = store.begin([], datetime(2026, 12, 20, 1, 0))
    failed = store.begin([], datetime(2026, 12, 20, 1, 1))
    store.update(failed, state=digest.FAILED, why="x")
    assert [("unread" in digest.as_row(kept, [])) for kept in store.every()] == [False, False]
    assert store.unopened() is None and writing


def test_asked_for_now_nothing_is_asked_of_him_until_it_is_begun(server, digest):
    (server.input_dir / "notes.txt").write_text("a")
    a_ready_summary(server, digest)
    (server.input_dir / "bank.txt").write_text("b")
    assert asks(server) is True
    assert request(server, "POST", "/digests/now")[0] == 200
    assert asks(server) is False and server.digests.wanted()
    server.digests.unwant()
    assert asks(server) is True


def test_not_now_on_the_page_is_said_on_the_bus_as_a_spoken_no_is(server, digest, heard):
    assert request(server, "POST", "/digests/not_now")[0] == 200
    assert heard == [("digest.not_now", {})]


def test_she_says_a_summary_is_ready_once_and_not_one_he_has_opened(digest, tmp_path):
    store = digest.Digests(tmp_path)
    old = store.begin([], datetime(2026, 12, 19, 1, 0))
    store.update(old, state=digest.READY)
    store.said(old)
    new = store.begin([], datetime(2026, 12, 20, 1, 0))
    assert store.to_say() is None, "the newest is still being written"
    store.update(new, state=digest.READY)
    assert store.to_say() == new and store.unopened() == new
    store.said(new)
    assert store.to_say() is None and store.unopened() == new, "said aloud, the face's light stays until it is opened"
    third = store.begin([], datetime(2026, 12, 21, 1, 0))
    store.update(third, state=digest.READY)
    store.seen(third)
    assert store.to_say() is None, "opened on the page before she said it: nothing to say"


def test_she_asks_aloud_once_for_the_documents_as_they_are(digest, tmp_path):
    store = digest.Digests(tmp_path)
    id = store.begin([{"name": "a.txt", "size": 1, "time": 1}], datetime(2026, 12, 20, 1, 0))
    store.update(id, state=digest.READY)
    now = [{"name": "a.txt", "size": 1, "time": 1}, {"name": "b.txt", "size": 2, "time": 2}]
    assert store.to_ask(now) is True
    store.asked_aloud(now)
    assert store.to_ask(now) is False and store.asks(now) is True, "the page still asks"
    later = now + [{"name": "c.txt", "size": 3, "time": 3}]
    assert store.to_ask(later) is True
    store.not_now(later)
    assert store.to_ask(later) is False
