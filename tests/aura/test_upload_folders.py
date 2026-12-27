"""Folders of documents on the upload page's server: paths, the requests, and a report of one folder.

The server is the real one (aura/device/upload.py), as in test_upload_page.py. Folder names in
these tests are made up. The ingest of this checkout does not walk folders: a file put in a
folder is listed by the server from the disk.
"""

import json
import sys
import threading
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PASSWORD = "correct-horse-battery"


@pytest.fixture
def upload(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from device import upload as module
    monkeypatch.setattr(module, "FAILED_LOGIN_DELAY_S", 0.0)
    monkeypatch.setattr(module, "KEEP_FREE_BYTES", 0)   # the machine's disk is not what is tested here
    return module


@pytest.fixture
def data(tmp_path):
    (tmp_path / "data" / "input").mkdir(parents=True)
    return tmp_path / "data"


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
def server(upload, data, certificate):
    from llm.library import listing
    tls = upload.tls_settings(certificate, certificate.with_name("upload_key.pem"))
    running = upload.UploadServer(("127.0.0.1", 0), PASSWORD, data / "input", data, tls, lambda: listing(data),
                                  types.SimpleNamespace(active_user_name=None,
                                                        get=lambda key, default=None: default,
                                                        set=lambda key, value: None))
    running.certificate = certificate
    thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield running
    running.shutdown()
    running.server_close()
    thread.join(timeout=5)


def request(server, method, path, body=None, password=PASSWORD, headers=None):
    import base64
    import http.client
    import ssl
    headers = dict(headers or {})
    if password is not None:
        headers["Authorization"] = "Basic " + base64.b64encode(f"anyone:{password}".encode()).decode()
    if isinstance(body, (dict, list)):
        body = json.dumps(body)
        headers.setdefault("Content-Type", "application/json")
    rules = ssl.create_default_context(cafile=server.certificate)
    rules.check_hostname = False
    connection = http.client.HTTPSConnection("127.0.0.1", server.server_address[1], timeout=10, context=rules)
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, json.loads(response.read() or b"{}")
    finally:
        connection.close()


def listed(server):
    status, said = request(server, "GET", "/documents")
    assert status == 200
    return said


def test_the_list_has_every_folder_and_each_document_with_its_path(server, data):
    assert listed(server) == {"documents": [], "folders": []}
    assert request(server, "POST", "/folders/make", {"path": "Business"})[0] == 200
    assert request(server, "POST", "/folders/make", {"path": "Business/Tax"})[0] == 200
    (data / "input" / "notes.txt").write_text("a")
    (data / "input" / "Business" / "lease.txt").write_text("b")
    said = listed(server)
    assert said["folders"] == ["Business", "Business/Tax"]
    assert [(d["path"], d["name"]) for d in said["documents"]] == [
        ("Business/lease.txt", "Business/lease.txt"), ("notes.txt", "notes.txt")]


def test_the_same_file_name_in_two_folders_is_two_documents(server, data):
    request(server, "POST", "/folders/make", {"path": "A"})
    request(server, "POST", "/folders/make", {"path": "B"})
    assert request(server, "POST", "/upload?name=notes.txt&folder=A", b"one")[0] == 200
    assert request(server, "POST", "/upload?name=notes.txt&folder=B", b"two")[0] == 200
    paths = [d["path"] for d in listed(server)["documents"]]
    assert paths == ["A/notes.txt", "B/notes.txt"]
    assert (data / "input" / "A" / "notes.txt").read_bytes() == b"one"
    assert (data / "input" / "B" / "notes.txt").read_bytes() == b"two"


@pytest.mark.parametrize("path", [
    "", "..", "../x", "/Business", "Business/", "Business/../Tax", ".hidden", "Business/.x",
    "Business\\Tax", "a" * 256,
])
def test_a_folder_path_that_is_not_one_is_refused(server, data, path):
    assert request(server, "POST", "/folders/make", {"path": path})[0] == 400
    assert list((data / "input").iterdir()) == []


def test_a_folder_is_renamed_in_the_same_place_and_its_documents_go_with_it(server, data):
    request(server, "POST", "/folders/make", {"path": "Old"})
    (data / "input" / "Old" / "a.txt").write_text("a")
    status, said = request(server, "POST", "/folders/rename", {"path": "Old", "to": "New"})
    assert status == 200 and said["path"] == "New"
    assert (data / "input" / "New" / "a.txt").read_text() == "a"
    assert not (data / "input" / "Old").exists()


def test_removing_a_folder_deletes_or_keeps_what_is_in_it(server, data):
    request(server, "POST", "/folders/make", {"path": "Keep"})
    request(server, "POST", "/folders/make", {"path": "Keep/Inner"})
    (data / "input" / "Keep" / "a.txt").write_text("a")
    (data / "input" / "a.txt").write_text("already")
    assert request(server, "POST", "/folders/remove", {"path": "Keep"})[0] == 400
    status, _ = request(server, "POST", "/folders/remove", {"path": "Keep", "documents": "keep"})
    assert status == 200
    assert (data / "input" / "a (2).txt").read_text() == "a"
    assert (data / "input" / "Inner").is_dir()
    assert not (data / "input" / "Keep").exists()
    request(server, "POST", "/folders/make", {"path": "Gone"})
    (data / "input" / "Gone" / "b.txt").write_text("b")
    assert request(server, "POST", "/folders/remove", {"path": "Gone", "documents": "delete"})[0] == 200
    assert not (data / "input" / "Gone").exists()
    request(server, "POST", "/folders/make", {"path": "Empty"})
    assert request(server, "POST", "/folders/remove", {"path": "Empty"})[0] == 200
    assert not (data / "input" / "Empty").exists()


def test_documents_are_moved_into_a_folder_and_back_to_the_top(server, data):
    request(server, "POST", "/folders/make", {"path": "Business"})
    (data / "input" / "lease.txt").write_text("lease")
    status, said = request(server, "POST", "/move", {"paths": ["lease.txt"], "to": "Business"})
    assert status == 200 and said["paths"] == ["Business/lease.txt"]
    assert (data / "input" / "Business" / "lease.txt").read_text() == "lease"
    status, said = request(server, "POST", "/move", {"paths": ["Business/lease.txt"], "to": ""})
    assert status == 200 and said["paths"] == ["lease.txt"]
    (data / "input" / "Business" / "lease.txt").write_text("other")
    assert request(server, "POST", "/move", {"paths": ["lease.txt"], "to": "Business"})[0] == 409


def test_a_document_in_a_folder_can_be_removed_by_its_path(server, data):
    request(server, "POST", "/folders/make", {"path": "Business"})
    (data / "input" / "Business" / "lease.txt").write_text("lease")
    assert request(server, "POST", "/remove?name=Business/lease.txt")[0] == 200
    assert not (data / "input" / "Business" / "lease.txt").exists()


def test_locked_a_folder_is_not_made_renamed_removed_or_moved(server):
    server.pairing.she_is_locked(True)
    assert request(server, "POST", "/folders/make", {"path": "Business"}) == (423, {"error": "locked"})
    assert request(server, "POST", "/folders/rename", {"path": "Business", "to": "Other"})[0] == 423
    assert request(server, "POST", "/folders/remove", {"path": "Business", "documents": "delete"})[0] == 423
    assert request(server, "POST", "/move", {"paths": ["a.txt"], "to": ""})[0] == 423


def test_the_log_has_no_folder_name(server, capsys):
    request(server, "POST", "/folders/make", {"path": "SecretFolder"})
    request(server, "POST", "/folders/rename", {"path": "SecretFolder", "to": "OtherName"})
    request(server, "POST", "/folders/remove", {"path": "OtherName"})
    out = capsys.readouterr().out
    assert "SecretFolder" not in out and "OtherName" not in out
    assert "[upload] A folder was made" in out


def test_there_is_no_request_to_move_a_folder_into_another(server):
    assert request(server, "POST", "/folders/move", {"path": "A", "to": "B"})[0] == 404


def test_a_summary_asked_of_one_folder_is_of_that_folder(server, data):
    from llm import digest
    request(server, "POST", "/folders/make", {"path": "Business"})
    (data / "input" / "notes.txt").write_text("top")
    (data / "input" / "Business" / "lease.txt").write_text("lease")
    names = [d["name"] for d in digest.documents_in(data / "input")]
    assert names == ["Business/lease.txt", "notes.txt"]
    assert [d["name"] for d in digest.documents_in(data / "input", "Business")] == ["Business/lease.txt"]
    status, _ = request(server, "POST", "/digests/now", {"folder": "Business"})
    assert status == 200
    assert server.digests.wanted_folder() == "Business"
    id = server.digests.begin(digest.documents_in(data / "input", "Business"), folder="Business")
    server.digests.update(id, state=digest.READY, made="2026-12-26T04:00")
    status, said = request(server, "GET", "/digests")
    assert status == 200
    row = said["digests"][0]
    assert row["folder"] == "Business" and row["documents"] == 1 and row["changed_since"] is False
    (data / "input" / "notes.txt").write_text("changed at the top")
    row = request(server, "GET", "/digests")[1]["digests"][0]
    assert row["changed_since"] is False, "a change outside the folder is not a change of that report"
    (data / "input" / "Business" / "more.txt").write_text("more")
    row = request(server, "GET", "/digests")[1]["digests"][0]
    assert row["changed_since"] is True
    assert said["asks"] is False, "before a summary of every document, overnight asks nothing"
