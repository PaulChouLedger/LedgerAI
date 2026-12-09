"""The upload page needs the device's password, and saves only whole documents.

These tests run the real server (aura/services/upload.py) on this machine, on
a free port and in a temporary folder, and talk to it over HTTP.
"""

import ast
import base64
import http.client
import json
import os
import re
import socket
import stat
import subprocess
import threading
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
PASSWORD = "correct-horse-battery"


@pytest.fixture
def upload(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from services import upload as module

    monkeypatch.setattr(module, "FAILED_LOGIN_DELAY_S", 0.0)
    return module


@pytest.fixture
def data(tmp_path):
    """The puck's data folder. It is the only thing in tmp_path, so a file
    written anywhere else under tmp_path has escaped it."""
    (tmp_path / "data" / "input").mkdir(parents=True)
    return tmp_path / "data"


@pytest.fixture
def server(upload, data):
    running = upload.UploadServer(("127.0.0.1", 0), PASSWORD, data / "input", data)
    thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield running
    running.shutdown()
    running.server_close()
    thread.join(timeout=5)


def raw_request(server, text: bytes) -> bytes:
    """Send bytes as they are and return whatever the server answers."""
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10) as connection:
        connection.sendall(text)
        connection.shutdown(socket.SHUT_WR)
        answer = b""
        while chunk := connection.recv(65536):
            answer += chunk
        return answer


LOGIN = "Authorization: Basic " + base64.b64encode(f"anyone:{PASSWORD}".encode()).decode()


def request(server, method, path, body=None, password=PASSWORD, headers=None):
    """One HTTP request; returns (status, headers, body)."""
    headers = dict(headers or {})
    if password is not None:
        headers["Authorization"] = "Basic " + base64.b64encode(f"anyone:{password}".encode()).decode()
    connection = http.client.HTTPConnection("127.0.0.1", server.server_address[1], timeout=10)
    try:
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        return response.status, dict(response.getheaders()), response.read()
    finally:
        connection.close()


def files_under(folder: Path) -> list[str]:
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())


# --- the password ---------------------------------------------------------------

def test_the_page_is_refused_without_the_password(server):
    status, headers, body = request(server, "GET", "/", password=None)
    assert status == 401
    assert headers["WWW-Authenticate"].startswith('Basic realm="Aura"')
    assert b"Drop files" not in body


@pytest.mark.parametrize("given", ["", "wrong", PASSWORD + "x", PASSWORD[:-1], PASSWORD.upper()])
def test_the_page_is_refused_with_a_wrong_password(server, given):
    status, _headers, body = request(server, "GET", "/", password=given)
    assert status == 401
    assert b"Drop files" not in body


@pytest.mark.parametrize("header", ["Bearer " + PASSWORD, "Basic not-base64!", "Basic " + PASSWORD, "Basic"])
def test_the_page_is_refused_with_a_malformed_login(server, header):
    status, _headers, _body = request(server, "GET", "/", password=None, headers={"Authorization": header})
    assert status == 401


def test_the_page_is_served_with_the_password(server):
    status, headers, body = request(server, "GET", "/")
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert b"Drop files for Aura" in body


def test_an_upload_without_the_password_saves_nothing(server, tmp_path):
    for password in (None, "wrong"):
        status, _headers, _body = request(server, "POST", "/upload?name=notes.txt", body=b"secret plans",
                                          password=password)
        assert status == 401
    assert files_under(tmp_path) == []


def test_a_wrong_password_is_answered_slowly_and_logged(server, upload, monkeypatch, capsys):
    monkeypatch.setattr(upload, "FAILED_LOGIN_DELAY_S", 0.4)
    started = time.monotonic()
    assert request(server, "GET", "/", password="wrong-guess")[0] == 401
    assert time.monotonic() - started >= 0.4
    log = capsys.readouterr().out
    assert log == "[upload] wrong password from 127.0.0.1\n"
    # Asking for the page with no login at all, as a browser first does, is not slowed.
    started = time.monotonic()
    assert request(server, "GET", "/", password=None)[0] == 401
    assert time.monotonic() - started < 0.3


# --- uploading -------------------------------------------------------------------

def test_a_document_arrives_byte_for_byte(server, tmp_path):
    # Bytes that trip up text handling: every byte value, line endings, a multipart-style boundary.
    content = bytes(range(256)) * 40 + b"\r\n--boundary\r\n\n\r\x00" + os.urandom(300_000)
    status, _headers, body = request(server, "POST", "/upload?name=Annual%20report%202026.PDF", body=content)
    assert status == 200, body
    assert json.loads(body) == {"ok": True, "file": "Annual report 2026.PDF", "bytes": len(content)}
    assert files_under(tmp_path) == ["data/input/Annual report 2026.PDF"]
    assert (tmp_path / "data" / "input" / "Annual report 2026.PDF").read_bytes() == content


def test_the_longest_name_the_file_system_takes_is_accepted(server, data):
    name = "x" * 251 + ".txt"
    assert request(server, "POST", f"/upload?name={name}", body=b"content")[0] == 200
    assert (data / "input" / name).read_bytes() == b"content"


def test_uploading_the_same_name_again_replaces_the_document(server, tmp_path):
    assert request(server, "POST", "/upload?name=notes.txt", body=b"first version")[0] == 200
    assert request(server, "POST", "/upload?name=notes.txt", body=b"second")[0] == 200
    assert files_under(tmp_path) == ["data/input/notes.txt"]
    assert (tmp_path / "data" / "input" / "notes.txt").read_bytes() == b"second"


@pytest.mark.parametrize("name", [
    "", "../escape.pdf", "..", "sub/notes.txt", "/etc/cron.d/job.txt",
    ".hidden.pdf", "notes.txt%00.exe", "line%0Abreak.txt", "x" * 252 + ".txt", "%C3%A9" * 126 + ".txt",
])
def test_a_bad_file_name_is_refused_and_saves_nothing(server, tmp_path, name):
    status, _headers, body = request(server, "POST", f"/upload?name={name}", body=b"content")
    assert status == 400, body
    assert files_under(tmp_path) == []


@pytest.mark.parametrize("name", ["program.exe", "script.sh", "page.html", "archive.zip", "noextension", "notes.txt.py"])
def test_a_file_type_the_ingest_does_not_read_is_refused(server, tmp_path, name):
    status, _headers, body = request(server, "POST", f"/upload?name={name}", body=b"content")
    assert status == 400
    assert json.loads(body) == {"error": "file type not accepted"}
    assert files_under(tmp_path) == []


def test_a_file_over_the_size_limit_is_refused_before_it_is_read(server, upload, tmp_path, monkeypatch):
    monkeypatch.setattr(upload, "MAX_UPLOAD_BYTES", 1024 * 1024)
    # Only the headers are sent: the answer comes without the server waiting for the file.
    answer = raw_request(server, (f"POST /upload?name=big.pdf HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n"
                                  f"Content-Length: {1024 * 1024 + 1}\r\n\r\n").encode())
    assert answer.startswith(b"HTTP/1.0 413 "), answer[:80]
    assert b"larger than 1 MB" in answer
    assert files_under(tmp_path) == []
    # A file of exactly the limit is accepted.
    assert request(server, "POST", "/upload?name=fits.pdf", body=b"x" * (1024 * 1024))[0] == 200


@pytest.mark.parametrize("length_header", ["", "Content-Length: many\r\n", "Content-Length: -5\r\n",
                                           "Transfer-Encoding: chunked\r\n"])
def test_an_upload_that_does_not_state_its_size_is_refused(server, tmp_path, length_header):
    answer = raw_request(server, (f"POST /upload?name=notes.txt HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n"
                                  f"{length_header}\r\n").encode() + b"5\r\nhello\r\n0\r\n\r\n")
    assert answer.startswith(b"HTTP/1.0 411 "), answer[:80]
    assert files_under(tmp_path) == []


def test_an_empty_file_is_refused(server, tmp_path):
    assert request(server, "POST", "/upload?name=empty.txt", body=b"")[0] == 400
    assert files_under(tmp_path) == []


def test_an_upload_that_stops_half_way_leaves_nothing_behind(server, tmp_path, capfd):
    answer = raw_request(server, (f"POST /upload?name=half.pdf HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n"
                                  f"Content-Length: 100000\r\n\r\n").encode() + b"only the first part")
    assert answer == b""
    # The server is still running and answers the next request.
    assert request(server, "GET", "/")[0] == 200
    assert files_under(tmp_path) == []
    assert "the upload stopped before the end of the file" in capfd.readouterr().err


def test_the_ingest_folder_never_holds_part_of_a_document(server, data):
    """The ingest service reads whatever appears in data/input/, at once."""
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10) as connection:
        connection.sendall((f"POST /upload?name=slow.pdf HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n"
                            f"Content-Length: 10\r\n\r\n").encode() + b"first")
        deadline = time.monotonic() + 5
        while not files_under(data) and time.monotonic() < deadline:
            time.sleep(0.01)
        in_progress = files_under(data)
        assert len(in_progress) == 1 and in_progress[0].startswith(".upload-"), in_progress
        connection.sendall(b"-last")
        assert connection.recv(65536).startswith(b"HTTP/1.0 200 ")
    assert files_under(data) == ["input/slow.pdf"]
    assert (data / "input" / "slow.pdf").read_bytes() == b"first-last"


def test_an_idle_connection_does_not_hold_up_an_upload(server, data):
    """Browsers open connections ahead of use and leave them idle."""
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10):
        assert request(server, "POST", "/upload?name=notes.txt", body=b"hello")[0] == 200
    assert (data / "input" / "notes.txt").read_bytes() == b"hello"


def test_the_server_starts_without_looking_up_the_machines_name(upload, data, monkeypatch):
    """A name lookup can take half a minute on a device with no name server."""
    def no_lookups(*args, **kwargs):
        raise AssertionError("name lookup while starting the upload server")
    for function in ("getfqdn", "gethostbyaddr", "gethostbyname", "getaddrinfo"):
        monkeypatch.setattr(socket, function, no_lookups)
    upload.UploadServer(("0.0.0.0", 0), PASSWORD, data / "input", data).server_close()


def test_other_addresses_are_not_found(server, tmp_path):
    assert request(server, "GET", "/upload_password.txt")[0] == 404
    assert request(server, "GET", "/../upload_password.txt")[0] == 404
    assert request(server, "POST", "/somewhere?name=notes.txt", body=b"x")[0] == 404
    assert files_under(tmp_path) == []


# --- where the password comes from -----------------------------------------------

def test_the_password_is_made_once_and_kept_private(upload, tmp_path):
    path = tmp_path / "data" / "upload_password.txt"
    first = upload.load_or_create_password(path)
    assert re.fullmatch(r"[a-z2-9]{4}(-[a-z2-9]{4}){3}", first)
    assert not set(first) & set("lio01")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert path.read_text() == first + "\n"
    assert upload.load_or_create_password(path) == first


def test_each_device_gets_its_own_password(upload):
    assert len({upload.new_password() for _ in range(200)}) == 200


def test_a_password_written_by_hand_is_used(upload, tmp_path):
    path = tmp_path / "upload_password.txt"
    path.write_text("  my own long password \n")
    assert upload.load_or_create_password(path) == "my own long password"


@pytest.mark.parametrize("content", ["", "\n", "short\n"])
def test_an_empty_or_short_password_file_is_an_error_not_an_open_door(upload, tmp_path, content):
    path = tmp_path / "upload_password.txt"
    path.write_text(content)
    with pytest.raises(ValueError, match="shorter than 8"):
        upload.load_or_create_password(path)
    assert path.read_text() == content


def test_start_serves_with_the_devices_password_and_clears_cut_off_uploads(upload, tmp_path, monkeypatch, capsys):
    data = tmp_path / "data"
    data.mkdir()
    (data / ".upload-abc123").write_bytes(b"part of a file from before a restart")
    monkeypatch.setattr(upload, "DATA_DIR", data)
    monkeypatch.setattr(upload, "INPUT_DIR", data / "input")
    monkeypatch.setattr(upload, "PASSWORD_FILE", data / "upload_password.txt")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(upload, "PORT", port)
    made = []
    real_server = upload.UploadServer
    monkeypatch.setattr(upload, "UploadServer", lambda *args: made.append(real_server(*args)) or made[-1])

    upload.start()
    try:
        password = (data / "upload_password.txt").read_text().strip()
        assert request(made[0], "GET", "/", password=None)[0] == 401
        assert request(made[0], "POST", "/upload?name=notes.txt", body=b"hello", password=password)[0] == 200
        assert files_under(data) == ["input/notes.txt", "upload_password.txt"]
        log = capsys.readouterr().out
        assert "upload_password.txt" in log and password not in log
    finally:
        made[0].shutdown()
        made[0].server_close()


# --- what must stay true in the source ---------------------------------------------

def test_the_page_the_server_and_the_ingest_agree_on_file_types(upload):
    ingest = (REPO / "rag" / "cpu_faiss_auto_ingest.py").read_text()
    lists = re.findall(r"supported_extensions = (\[[^\]]+\])", ingest)
    assert lists
    for found in lists:
        assert set(ast.literal_eval(found)) == upload.ALLOWED_SUFFIXES
    page = upload.page_html()
    accept = re.search(r'accept="([^"]+)"', page).group(1)
    assert set(accept.split(",")) == upload.ALLOWED_SUFFIXES
    assert "<p>docx, md, pdf, txt, xls, xlsx</p>" in page
    assert f"const MAX_BYTES = {upload.MAX_UPLOAD_BYTES};" in page
    assert "const TYPES = '.docx,.md,.pdf,.txt,.xls,.xlsx'.split(',');" in page
    assert "__" not in page


def test_the_password_file_can_never_be_committed():
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    ignored = subprocess.run(["git", "check-ignore", "-q", "data/upload_password.txt"], cwd=REPO)
    assert ignored.returncode == 0
    tracked = subprocess.run(["git", "ls-files", "data"], cwd=REPO, capture_output=True, text=True)
    assert tracked.stdout == ""


def test_aura_starts_the_upload_page_without_letting_it_stop_the_app():
    """A failure to start the page is reported; the rest of start-up still runs."""
    tree = ast.parse((REPO / "aura" / "aura.py").read_text())
    calls = [node for node in ast.walk(tree)
             if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id == "_start_upload"]
    assert len(calls) == 1
    guarded = [node for node in ast.walk(tree) if isinstance(node, ast.Try)
               and any(calls[0] in ast.walk(statement) for statement in node.body)]
    assert guarded, "the call is not inside a try"
    handler = guarded[0].handlers[0]
    assert "NOT started" in ast.unparse(handler)
