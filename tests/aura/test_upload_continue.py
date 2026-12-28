"""An upload that did not end goes on where it stopped, and the reading that was put off is asked to go on.

The lead's task of 28 December, 11:45, for the dashboard of the new board: an upload sent with the SHA-256 of
the whole file is written to a part of its own (data/.upload-part-<sha256>), which a cut connection leaves for
a day; GET /upload/kept says how much of it Aura has, and POST /upload with `from` sends the rest. And
POST /reading/go_on has the reading through of the documents that was left until she is asleep begin now
(bus event `reading.go_on`, llm/reads.py's to act on). These run the real server over HTTPS, as
tests/aura/test_upload_page.py does and with its fixtures.
"""

import hashlib
import json
import os
import time

import pytest

from test_upload_page import (certificate, data, documents, encrypted, files_under,  # noqa: F401
                              request, server, upload, LOGIN)

CONTENT = b"Chapter one. The gearbox has six speeds and a reverse. " * 2000      # 110 kB
SHA = hashlib.sha256(CONTENT).hexdigest()


@pytest.fixture
def quick_drops(upload, monkeypatch):
    monkeypatch.setattr(upload, "DROP_ENDS_S", 0.3)


def send(server, content, sha256=SHA, start=None, name="manual.txt"):
    query = f"/upload?name={name}&sha256={sha256}" + ("" if start is None else f"&from={start}")
    status, _headers, body = request(server, "POST", query, body=content)
    return status, json.loads(body)


def kept(server, sha256=SHA):
    status, _headers, body = request(server, "GET", f"/upload/kept?sha256={sha256}")
    return status, json.loads(body)


def cut(server, data, sent, sha256=SHA, start=None, length=len(CONTENT)):
    """Sends the head of an upload's body and drops the connection, and waits until the server has let go of it."""
    query = f"/upload?name=manual.txt&sha256={sha256}" + ("" if start is None else f"&from={start}")
    part, whole = data / f".upload-part-{sha256}", (start or 0) + len(sent)
    with encrypted(server) as connection:
        connection.sendall(f"POST {query} HTTP/1.1\r\nHost: x\r\n{LOGIN}\r\n"
                           f"Content-Length: {length}\r\n\r\n".encode() + sent)
        deadline = time.monotonic() + 5         # cut once it has arrived: a reset may take what is unread with it
        while time.monotonic() < deadline and (not part.exists() or part.stat().st_size < whole):
            time.sleep(0.02)
    while sha256 in server.parts._busy and time.monotonic() < deadline:
        time.sleep(0.02)
    assert sha256 not in server.parts._busy and part.stat().st_size == whole


def test_a_cut_upload_goes_on_where_it_stopped_and_the_file_is_whole(server, data, quick_drops):
    cut(server, data, CONTENT[:40000])
    assert files_under(data / "input") == [], "no half document among the documents"
    assert kept(server) == (200, {"bytes": 40000})
    assert kept(server, SHA.upper())[1] == {"bytes": 40000}, "the SHA-256 in capitals is the same file"
    status, answer = send(server, CONTENT[40000:], start=40000)
    assert status == 200 and answer == {"ok": True, "file": "manual.txt", "bytes": len(CONTENT), "sha256": SHA}
    assert (data / "input" / "manual.txt").read_bytes() == CONTENT
    assert not list(data.glob(".upload-*")) and kept(server)[1] == {"bytes": 0}
    same = json.loads(request(server, "POST", "/check", body=json.dumps(
        {"files": [{"path": "manual.txt", "size": len(CONTENT), "sha256": SHA}], "bytes": 0}))[2])["same"]
    assert same == ["manual.txt"], "and it is known to be the same file at the next drop"


def test_cut_twice_it_still_goes_on(server, data, quick_drops):
    cut(server, data, CONTENT[:10000])
    cut(server, data, CONTENT[10000:70000], start=10000, length=len(CONTENT) - 10000)
    assert kept(server)[1] == {"bytes": 70000}
    assert send(server, CONTENT[70000:], start=70000)[0] == 200
    assert (data / "input" / "manual.txt").read_bytes() == CONTENT


def test_a_whole_upload_with_its_sha256_is_kept_at_once(server, data, quick_drops):
    status, answer = send(server, CONTENT)
    assert status == 200 and answer["bytes"] == len(CONTENT)
    assert (data / "input" / "manual.txt").read_bytes() == CONTENT and not list(data.glob(".upload-*"))


def test_from_the_start_again_the_part_is_written_anew(server, data, quick_drops):
    cut(server, data, b"something else altogether " * 100)
    assert send(server, CONTENT)[0] == 200
    assert (data / "input" / "manual.txt").read_bytes() == CONTENT


def test_from_where_aura_has_not_got_to_it_is_told_where_it_has(server, data, quick_drops):
    cut(server, data, CONTENT[:40000])
    status, answer = send(server, CONTENT[50000:], start=50000)
    assert (status, answer["bytes"]) == (409, 40000) and answer["error"] == "Aura has another part of it"
    assert kept(server)[1] == {"bytes": 40000}, "what it had is kept"
    assert send(server, CONTENT[40000:], start=40000)[0] == 200


def test_the_rest_of_a_part_nobody_sent_is_told_plainly(server, data, quick_drops):
    """A part that is gone (a day old, a reset, a restart that came between): from where it was is from
    where Aura has nothing, and the page sends the file again from the start."""
    status, answer = send(server, CONTENT[40000:], start=40000)
    assert (status, answer["bytes"]) == (409, 0)
    assert files_under(data / "input") == [] and not list(data.glob(".upload-*"))


def test_what_is_not_the_file_of_its_sha256_is_not_kept(server, data, quick_drops):
    cut(server, data, CONTENT[:40000])
    status, answer = send(server, b"x" * (len(CONTENT) - 40000), start=40000)
    assert status == 422 and answer["error"] == "What arrived is not that file: send it again from the start."
    assert files_under(data / "input") == [] and not list(data.glob(".upload-*")), "nor the part it was added to"
    assert send(server, CONTENT, sha256="0" * 64)[0] == 422


def test_one_file_is_sent_by_one_upload_at_a_time(server, data, quick_drops):
    assert server.parts.take(SHA)          # as if another upload of it were being written
    try:
        status, answer = send(server, CONTENT)
        assert status == 409 and answer["error"] == "it is being sent already"
    finally:
        server.parts.give_back(SHA)
    assert send(server, CONTENT)[0] == 200


@pytest.mark.parametrize("query", [f"sha256={'z' * 64}", "sha256=abc", f"from=10", f"sha256={SHA}&from=ten",
                                   f"sha256={SHA}&from=-1"])
def test_a_part_that_cannot_be_read_is_refused(server, data, query):
    status, _headers, body = request(server, "POST", f"/upload?name=manual.txt&{query}", body=b"some")
    assert status == 400, body
    assert files_under(data / "input") == [] and not list(data.glob(".upload-*"))


def test_how_much_is_kept_is_asked_of_a_sha256(server):
    assert request(server, "GET", "/upload/kept?sha256=abc")[0] == 400
    assert request(server, "GET", "/upload/kept")[0] == 400
    assert request(server, "GET", f"/upload/kept?sha256={SHA}", password=None)[0] == 401


def test_a_part_is_kept_for_a_day_and_then_removed(server, data, upload, quick_drops):
    cut(server, data, CONTENT[:40000])
    part = data / f".upload-part-{SHA}"
    other = hashlib.sha256(b"another file").hexdigest()
    os.utime(part, (time.time() - upload.PART_KEPT_S + 600,) * 2)
    assert send(server, b"another file", sha256=other, name="other.txt")[0] == 200
    assert part.exists(), "less than a day: still there"
    os.utime(part, (time.time() - upload.PART_KEPT_S - 60,) * 2)
    assert send(server, b"another file", sha256=other, name="other2.txt")[0] == 200
    assert not part.exists() and kept(server)[1] == {"bytes": 0}


# --- the reading that was put off ------------------------------------------------------

@pytest.fixture
def heard():
    from core.bus import bus
    said = []
    bus.clear()
    bus.on("reading.go_on", lambda **about: said.append(about))
    yield said
    bus.clear()


def test_the_reading_that_was_put_off_is_asked_to_go_on(server, heard, capfd):
    for _ in range(2):          # asked twice, said twice: what a second ask does is the reading's to say
        status, _headers, body = request(server, "POST", "/reading/go_on")
        assert (status, json.loads(body)) == (200, {"ok": True})
    deadline = time.monotonic() + 5
    while len(heard) < 2 and time.monotonic() < deadline:
        time.sleep(0.01)
    assert heard == [{}, {}]
    assert "[upload] The reading that was put off was asked to go on" in capfd.readouterr().out


def test_locked_or_from_another_site_the_reading_is_not_asked(server, heard):
    status, _headers, _body = request(server, "POST", "/reading/go_on", headers={"Origin": "https://evil.example"})
    assert status == 403
    assert request(server, "POST", "/reading/go_on", password=None)[0] == 401
    server.pairing.she_is_locked(True)
    status, _headers, body = request(server, "POST", "/reading/go_on")
    assert (status, json.loads(body)) == (423, {"error": "locked"})
    time.sleep(0.1)
    assert heard == []
