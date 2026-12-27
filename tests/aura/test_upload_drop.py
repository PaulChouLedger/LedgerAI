"""A whole folder dropped on the upload page: hundreds of documents into nested folders, one after another.

The user, 27 December, 03:41 and 03:44: an entire directory is dropped, and "we should be prepared for
thousands of documents to be dropped". These run the real server (aura/device/upload.py) over HTTPS, as
tests/aura/test_upload_page.py does and with its fixtures. What is asked of the server: that every
document arrives and a cut connection leaves nothing behind, that a drop is one line in the log and names
nothing, that a document or a drop that would leave the disk too little room is refused before its bytes
are kept, and that a browser can ask which of its files are on Aura already with the same content, so a
drop that was cut off goes on instead of beginning again (POST /check).
"""

import hashlib
import json
import shutil
import time

import pytest

from test_upload_page import (certificate, data, documents, encrypted, everything_from, files_under,  # noqa: F401
                              request, server, upload, LOGIN)

FOLDERS = [f"Car/{part}/{sub}" for part in ("Engine", "Transmission", "Brakes")
           for sub in ("Notes", "Manuals", "Old v2")]


def make_folders(server, paths):
    for path in sorted({"/".join(path.split("/")[:n]) for path in paths for n in range(1, path.count("/") + 2)}):
        status, _headers, body = request(server, "POST", "/folders/make", body=json.dumps({"path": path}))
        assert status in (200, 409), body


def send(server, folder, name, content):
    query = f"/upload?name={name.replace(' ', '%20')}&folder={folder.replace(' ', '%20')}"
    return request(server, "POST", query, body=content)


@pytest.fixture
def quick_drops(upload, monkeypatch):
    """A drop is over a third of a second after its last document, not a minute."""
    monkeypatch.setattr(upload, "DROP_ENDS_S", 0.3)


def test_three_hundred_documents_in_nested_folders_arrive_and_the_drop_is_one_line(server, data, upload, quick_drops,
                                                                                   capfd):
    make_folders(server, FOLDERS)
    capfd.readouterr()
    sent = {}
    for n in range(300):
        folder, content = FOLDERS[n % len(FOLDERS)], f"Gear ratio note {n}. ".encode() * (n % 7 + 1)
        status, _headers, body = send(server, folder, f"note {n}.txt", content)
        assert status == 200, body
        assert json.loads(body)["sha256"] == hashlib.sha256(content).hexdigest()
        sent[f"{folder}/note {n}.txt"] = content
    assert all((data / "input" / path).read_bytes() == content for path, content in sent.items())
    assert not list(data.glob(".upload-*")), "no part of an upload is left beside the documents"
    listed = {one["path"]: one["size"] for one in json.loads(request(server, "GET", "/documents")[2])["documents"]}
    assert listed == {path: len(content) for path, content in sent.items()}, "each with its size"
    time.sleep(0.6)
    log = capfd.readouterr().out
    total = upload.spoken_bytes(sum(map(len, sent.values())))
    assert log.count("[upload]") == 1, log[:2000]
    assert log.startswith(f"[upload] 300 document(s), {total}, came from 127.0.0.1 in "), log
    assert log.rstrip().endswith("into 9 folder(s)") and "note" not in log and "Car" not in log


def test_five_thousand_documents_in_one_drop(server, data, upload, quick_drops, capfd):
    """The lead, 27 December, 03:50: "Hold for 5,000 files in one drop". One request each, as the page sends
    them: 4.5 s on the Mac, 0.9 ms a document."""
    make_folders(server, FOLDERS)
    capfd.readouterr()
    for n in range(5000):
        assert send(server, FOLDERS[n % len(FOLDERS)], f"part {n}.md", b"# A part\nIt meshes with the next.")[0] == 200
    began = time.monotonic()
    listed = json.loads(request(server, "GET", "/documents")[2])["documents"]
    assert len(listed) == 5000 and time.monotonic() - began < 3, "the list of 5,000 is asked again and again"
    time.sleep(0.6)
    log = capfd.readouterr().out
    assert log.count("\n") == 1 and log.startswith("[upload] 5000 document(s), "), log[:500]


def test_a_connection_cut_in_the_middle_of_a_document_leaves_nothing_of_it(server, data, quick_drops, capfd):
    make_folders(server, FOLDERS)
    capfd.readouterr()
    with encrypted(server) as connection:
        connection.sendall(f"POST /upload?name=half.txt&folder=Car/Engine/Notes HTTP/1.1\r\nHost: x\r\n{LOGIN}\r\n"
                           f"Content-Length: 100000\r\n\r\n".encode() + b"x" * 30000)
    deadline = time.monotonic() + 5
    while "ended" not in (log := capfd.readouterr().out) and time.monotonic() < deadline:
        time.sleep(0.05)
    assert files_under(data / "input") == [], "no half document"
    assert not list(data.glob(".upload-*")), "and no part of one beside the documents"
    assert send(server, "Car/Engine/Notes", "whole.txt", b"The clutch.")[0] == 200, "and the next one is taken"
    time.sleep(0.6)
    assert "[upload] 1 document(s), 11 bytes" in capfd.readouterr().out


def test_a_document_that_would_leave_too_little_room_is_refused_before_it_is_kept(server, data, upload, monkeypatch,
                                                                                 quick_drops, capfd):
    free = shutil.disk_usage(data).free
    # Room for about 4 MB more, whatever the disk: wide enough for what else writes to it meanwhile.
    monkeypatch.setattr(upload, "KEEP_FREE_BYTES", free - 4 * 1024 ** 2)
    content = b"x" * 16 * 1024 ** 2
    status, _headers, body = send(server, "", "manual.pdf", content)
    answer = json.loads(body)
    assert status == 507 and answer["room"]["fits"] is False, body
    assert answer["error"].startswith("There is not room on Aura for 16 MB: it has ") and "Remove some" in answer["error"]
    assert files_under(data / "input") == [] and not list(data.glob(".upload-*"))
    assert send(server, "", "small.txt", b"The brakes.")[0] == 200, "what fits is taken"
    time.sleep(0.6)
    assert "; refused: 1 not room" in capfd.readouterr().out


def test_a_drop_is_asked_whether_it_fits_before_anything_is_sent(server, data, upload, monkeypatch):
    monkeypatch.setattr(upload, "KEEP_FREE_BYTES", shutil.disk_usage(data).free - 10 ** 6)
    fits = json.loads(request(server, "POST", "/check", body=json.dumps({"files": [], "bytes": 1000}))[2])
    assert fits["same"] == [] and fits["room"]["fits"] is True and fits["room"]["error"] is None
    too_much = json.loads(request(server, "POST", "/check", body=json.dumps({"files": [], "bytes": 5 * 10 ** 9}))[2])
    assert too_much["room"]["fits"] is False and too_much["room"]["error"].startswith("There is not room on Aura for")
    assert set(too_much["room"]) == {"fits", "free_bytes", "kept_free_bytes", "error"}


def test_which_files_are_on_aura_already_with_the_same_content(server, data, quick_drops):
    make_folders(server, ["Car/Engine"])
    same, edited = b"Torque peaks at 4,200 rpm.", b"Torque peaks at 4,300 rpm."
    assert send(server, "Car/Engine", "torque.txt", same)[0] == 200
    (data / "input" / "Car" / "Engine" / "by hand.txt").write_bytes(same)     # not uploaded: hashed when asked of
    asked = [{"path": "Car/Engine/torque.txt", "size": len(same), "sha256": hashlib.sha256(same).hexdigest()},
             {"path": "Car/Engine/by hand.txt", "size": len(same), "sha256": hashlib.sha256(same).hexdigest().upper()},
             {"path": "Car/Engine/torque.txt", "size": len(edited), "sha256": hashlib.sha256(edited).hexdigest()},
             {"path": "Car/Engine/missing.txt", "size": 3, "sha256": "0" * 64},
             {"path": "../outside.txt", "size": 3, "sha256": "0" * 64},
             {"path": "Car/Engine", "size": 0, "sha256": "0" * 64},
             "not an entry", {"path": 7}]
    status, _headers, body = request(server, "POST", "/check", body=json.dumps({"files": asked, "bytes": 2 * len(same)}))
    assert status == 200, body
    assert json.loads(body)["same"] == ["Car/Engine/torque.txt", "Car/Engine/by hand.txt"]
    # The same length is not the same content: an edited file of the same size is sent again.
    (data / "input" / "Car" / "Engine" / "torque.txt").write_bytes(edited)
    status, _headers, body = request(server, "POST", "/check", body=json.dumps({"files": asked[:1], "bytes": 0}))
    assert json.loads(body)["same"] == []


def test_a_document_removed_as_soon_as_it_was_kept_is_no_fault(upload, data):
    """Its hash is noted after it was moved in: removed in between, the upload that kept it still answers."""
    contents = upload.Contents(data / "input")
    contents.note("gone.txt", "0" * 64)
    assert contents.of("gone.txt") is None


@pytest.mark.parametrize("body", [b"[]", b"not json", json.dumps({"files": {}}).encode(),
                                  json.dumps({"files": [], "bytes": -1}).encode(),
                                  json.dumps({"files": [], "bytes": True}).encode()])
def test_a_check_that_cannot_be_read_is_refused(server, body):
    assert request(server, "POST", "/check", body=body)[0] == 400


def test_a_check_is_asked_by_the_page_and_not_by_another_site(server):
    status, _headers, _body = request(server, "POST", "/check", body=b'{"files": []}',
                                      headers={"Origin": "https://evil.example"})
    assert status == 403
