"""The upload page is encrypted, needs the device's password, and saves only whole documents.

These tests run the real server (aura/device/upload.py) on this machine, on
a free port and in a temporary folder, and talk to it over HTTPS. The client
trusts one certificate only, the device's, so every request also checks that
the server presents it. The certificates are made by the server's own code,
which needs the openssl program.

What became of each document is told by the real ingest and index
(aura/rag/), with a stand-in for the embedding model. The user's name is kept
by a stand-in for the app's settings, and in one test by the settings
themselves (aura/core/state.py). The page's script is not run here: no test
opens the page in a browser.
"""

import ast
import base64
import http.client
import json
import os
import re
import socket
import ssl
import stat
import subprocess
import sys
import threading
import time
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
    return module


@pytest.fixture
def data(tmp_path):
    """The puck's data folder. It is the only thing in tmp_path, so a file
    written anywhere else under tmp_path has escaped it."""
    (tmp_path / "data" / "input").mkdir(parents=True)
    return tmp_path / "data"


def new_certificate(folder: Path) -> Path:
    """A certificate and key made by the app's code; returns the certificate's path."""
    sys.path.insert(0, str(REPO / "aura"))
    try:
        from device import upload as module
        module.create_certificate(folder / "upload_cert.pem", folder / "upload_key.pem")
    finally:
        sys.path.remove(str(REPO / "aura"))
    return folder / "upload_cert.pem"


@pytest.fixture(scope="module")
def certificate(tmp_path_factory):
    """The device's certificate, kept outside the folders the tests look into."""
    return new_certificate(tmp_path_factory.mktemp("device"))


@pytest.fixture(scope="module")
def another_devices_certificate(tmp_path_factory):
    return new_certificate(tmp_path_factory.mktemp("other-device"))


@pytest.fixture
def server(upload, data, certificate):
    tls = upload.tls_settings(certificate, certificate.with_name("upload_key.pem"))
    from rag.index import listing
    running = upload.UploadServer(("127.0.0.1", 0), PASSWORD, data / "input", data, tls, lambda: listing(data),
                                  types.SimpleNamespace(active_user_name=None))
    running.certificate = certificate
    thread = threading.Thread(target=running.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield running
    running.shutdown()
    running.server_close()
    thread.join(timeout=5)


def encrypted(server, trusted: Path | None = None) -> ssl.SSLSocket:
    """A TLS connection to the server that accepts one certificate only (by default the device's)."""
    rules = ssl.create_default_context(cafile=trusted or server.certificate)
    rules.check_hostname = False                        # the tests connect by address; the certificate names the machine
    rules.options |= ssl.OP_IGNORE_UNEXPECTED_EOF       # the server ends a connection by closing it
    plain = socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10)
    try:
        return rules.wrap_socket(plain)
    except BaseException:
        plain.close()
        raise


def everything_from(connection) -> bytes:
    answer = b""
    while chunk := connection.recv(65536):
        answer += chunk
    return answer


def raw_request(server, text: bytes) -> bytes:
    """Send bytes as they are, inside TLS, and return whatever the server answers."""
    with encrypted(server) as connection:
        connection.sendall(text)
        return everything_from(connection)


def unencrypted_request(server, text: bytes) -> bytes:
    """Send bytes with no TLS, as http:// would, and return whatever comes back."""
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10) as connection:
        connection.sendall(text)
        try:
            return everything_from(connection)
        except ConnectionResetError:
            return b""


LOGIN = "Authorization: Basic " + base64.b64encode(f"anyone:{PASSWORD}".encode()).decode()


def request(server, method, path, body=None, password=PASSWORD, headers=None):
    """One HTTP request; returns (status, headers, body)."""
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


def files_under(folder: Path) -> list[str]:
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())


# --- encryption -------------------------------------------------------------------

def test_the_port_does_not_answer_plain_http(server, tmp_path, capfd):
    page = unencrypted_request(server, f"GET / HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n\r\n".encode())
    assert b"HTTP/1." not in page and b"Drop files" not in page
    sent = unencrypted_request(server, (f"POST /upload?name=notes.txt HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n"
                                        f"Content-Length: 5\r\n\r\nhello").encode())
    assert b"HTTP/1." not in sent
    assert files_under(tmp_path) == []
    # Still running, and each refused connection is one line in the log, not a traceback.
    assert request(server, "GET", "/")[0] == 200
    log = capfd.readouterr()
    assert log.out.count("[upload] connection from 127.0.0.1 ended: ") == 2
    assert "Traceback" not in log.out + log.err


def test_what_crosses_the_network_is_encrypted(server, certificate):
    """A go-between that passes the bytes along sees neither the password nor the document."""
    seen = bytearray()
    listener = socket.create_server(("127.0.0.1", 0))

    def pass_along(source, destination):
        try:
            while chunk := source.recv(65536):
                seen.extend(chunk)
                destination.sendall(chunk)
            destination.shutdown(socket.SHUT_WR)
        except OSError:
            pass

    def relay():
        client, _address = listener.accept()
        upstream = socket.create_connection(("127.0.0.1", server.server_address[1]))
        back = threading.Thread(target=pass_along, args=(upstream, client), daemon=True)
        back.start()
        pass_along(client, upstream)
        back.join(timeout=5)
        client.close()
        upstream.close()

    thread = threading.Thread(target=relay, daemon=True)
    thread.start()
    through_relay = type("Relay", (), {"server_address": listener.getsockname(), "certificate": certificate})
    document = b"The lease ends on the first of March. " * 50
    assert request(through_relay, "POST", "/upload?name=lease.txt", body=document)[0] == 200
    thread.join(timeout=5)
    listener.close()
    assert len(seen) > len(document)
    assert b"The lease ends" not in seen
    assert PASSWORD.encode() not in seen and LOGIN.split()[-1].encode() not in seen
    assert b"lease.txt" not in seen and b"Authorization" not in seen


def test_the_server_proves_it_is_this_device(server, another_devices_certificate):
    """A browser that trusts the device's certificate does not accept another machine in its place."""
    with encrypted(server) as connection:
        assert connection.version() in ("TLSv1.2", "TLSv1.3")
    with pytest.raises(ssl.SSLCertVerificationError):
        encrypted(server, trusted=another_devices_certificate)


def test_the_certificate_is_made_once_names_the_device_and_keeps_its_key_private(upload, server, tmp_path):
    folder = tmp_path / "data"
    cert, key = folder / "upload_cert.pem", folder / "upload_key.pem"
    upload.tls_settings(cert, key)
    assert sorted(path.name for path in folder.iterdir()) == ["input", "upload_cert.pem", "upload_key.pem"]
    assert stat.S_IMODE(key.stat().st_mode) == 0o600
    assert "PRIVATE KEY" in key.read_text() and "PRIVATE KEY" not in cert.read_text()
    made = cert.read_bytes(), key.read_bytes()
    upload.tls_settings(cert, key)
    assert (cert.read_bytes(), key.read_bytes()) == made, "a second start made a new certificate"
    # What a client is shown.
    with encrypted(server) as connection:
        shown = connection.getpeercert()
    lifetime = ssl.cert_time_to_seconds(shown["notAfter"]) - ssl.cert_time_to_seconds(shown["notBefore"])
    assert lifetime == upload.CERT_DAYS * 24 * 3600


@pytest.mark.parametrize("machine_name", ["puck-a1b2c3", "puck-a1b2c3.local"])
def test_the_certificate_is_for_the_devices_name_with_and_without_local(upload, tmp_path, monkeypatch, machine_name):
    """Browsers reach the puck as puck-a1b2c3 or puck-a1b2c3.local, whichever way the machine reports its name."""
    monkeypatch.setattr(socket, "gethostname", lambda: machine_name)
    upload.tls_settings(tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem")
    text = subprocess.run(["openssl", "x509", "-noout", "-text", "-in", str(tmp_path / "upload_cert.pem")],
                          capture_output=True, text=True, check=True).stdout
    assert re.findall(r"DNS:([^,\s]+)", text) == ["puck-a1b2c3", "puck-a1b2c3.local"]
    assert re.search(r"Subject: CN ?= ?puck-a1b2c3\n", text)


def test_each_device_gets_its_own_key(certificate, another_devices_certificate):
    assert certificate.read_bytes() != another_devices_certificate.read_bytes()
    assert (certificate.with_name("upload_key.pem").read_bytes()
            != another_devices_certificate.with_name("upload_key.pem").read_bytes())


def test_the_fingerprint_in_the_log_is_the_one_a_browser_shows(upload, server, certificate):
    with encrypted(server) as connection:
        presented = connection.getpeercert(binary_form=True)
    import hashlib
    digest = hashlib.sha256(presented).hexdigest().upper()
    assert upload.certificate_fingerprint(certificate) == ":".join(digest[i:i + 2] for i in range(0, 64, 2))
    told = subprocess.run(["openssl", "x509", "-noout", "-fingerprint", "-sha256", "-in", str(certificate)],
                          capture_output=True, text=True, check=True).stdout
    assert told.strip().split("=")[1] == upload.certificate_fingerprint(certificate)


def test_a_key_left_without_its_certificate_is_replaced(upload, tmp_path):
    """The app was stopped between making the key and the certificate."""
    cert, key = tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem"
    key.write_text("left over from a start that did not finish\n")
    key.chmod(0o644)
    upload.tls_settings(cert, key)
    assert "PRIVATE KEY" in key.read_text()
    assert stat.S_IMODE(key.stat().st_mode) == 0o600


def test_a_certificate_without_its_key_is_an_error(upload, tmp_path, certificate):
    cert, key = tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem"
    cert.write_bytes(certificate.read_bytes())
    with pytest.raises(OSError):
        upload.tls_settings(cert, key)
    assert not key.exists() and cert.read_bytes() == certificate.read_bytes()


def test_a_certificate_with_another_devices_key_is_an_error(upload, tmp_path, certificate, another_devices_certificate):
    cert, key = tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem"
    cert.write_bytes(certificate.read_bytes())
    key.write_bytes(another_devices_certificate.with_name("upload_key.pem").read_bytes())
    with pytest.raises(ssl.SSLError):
        upload.tls_settings(cert, key)


def fake_openssl(folder: Path, script: str) -> str:
    folder.mkdir()
    (folder / "openssl").write_text("#!/bin/sh\n" + script)
    (folder / "openssl").chmod(0o755)
    return str(folder)


def test_when_openssl_fails_there_is_no_certificate_and_the_reason_is_given(upload, tmp_path, monkeypatch):
    monkeypatch.setenv("PATH", fake_openssl(tmp_path / "bin", 'echo "no entropy today" >&2\nexit 1\n'))
    cert, key = tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem"
    with pytest.raises(RuntimeError, match="openssl genpkey failed: no entropy today"):
        upload.tls_settings(cert, key)
    assert not cert.exists()


def test_a_certificate_is_never_left_half_made(upload, tmp_path, monkeypatch):
    """The key is made, then making the certificate fails: the next start begins again."""
    real = subprocess.run(["sh", "-c", "command -v openssl"], capture_output=True, text=True).stdout.strip()
    monkeypatch.setenv("PATH", fake_openssl(
        tmp_path / "bin", f'if [ "$1" = req ]; then echo "disk full" >&2; exit 1; fi\nexec {real} "$@"\n'))
    cert, key = tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem"
    with pytest.raises(RuntimeError, match="openssl req failed: disk full"):
        upload.tls_settings(cert, key)
    assert not cert.exists()
    monkeypatch.setenv("PATH", str(Path(real).parent))
    upload.tls_settings(cert, key)
    assert cert.exists()


def test_without_openssl_the_page_does_not_start(upload, tmp_path, monkeypatch):
    (tmp_path / "empty").mkdir()
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    with pytest.raises(FileNotFoundError):
        upload.tls_settings(tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem")
    assert not (tmp_path / "upload_cert.pem").exists()


def test_the_board_install_includes_openssl():
    script = (REPO / "setup" / "install_board.sh").read_text()
    packages = re.search(r'^APT_PACKAGES="(.*?)"', script, re.M | re.S).group(1).split()
    assert "openssl" in packages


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


@pytest.mark.parametrize("goodbye", [True, False])
def test_an_upload_that_stops_half_way_leaves_nothing_behind(server, data, tmp_path, capfd, goodbye):
    """The browser ends the connection, with or without TLS's closing message."""
    connection = encrypted(server)
    connection.sendall((f"POST /upload?name=half.pdf HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n"
                        f"Content-Length: 100000\r\n\r\n").encode() + b"only the first part")
    deadline = time.monotonic() + 5
    while not files_under(data) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert [name[:8] for name in files_under(data)] == [".upload-"]
    if goodbye:
        try:
            connection.unwrap()
        except OSError:
            pass                    # the server closed without answering the closing message
    connection.close()
    deadline = time.monotonic() + 5
    while files_under(tmp_path) and time.monotonic() < deadline:
        time.sleep(0.01)
    assert files_under(tmp_path) == []
    # The server is still running and answers the next request.
    assert request(server, "GET", "/")[0] == 200
    log = capfd.readouterr()
    assert "[upload] connection from 127.0.0.1 ended: " in log.out
    if goodbye:
        assert "the upload stopped before the end of the file" in log.out
    assert "Traceback" not in log.out + log.err


def test_the_ingest_folder_never_holds_part_of_a_document(server, data):
    """The ingest service reads whatever appears in data/input/, at once."""
    with encrypted(server) as connection:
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
    """Browsers open connections ahead of use and leave them idle, before or after the TLS handshake."""
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10), encrypted(server):
        started = time.monotonic()
        assert request(server, "POST", "/upload?name=notes.txt", body=b"hello")[0] == 200
        assert time.monotonic() - started < 2
    assert (data / "input" / "notes.txt").read_bytes() == b"hello"


def test_a_connection_that_never_speaks_is_dropped(server, upload, monkeypatch, capfd):
    monkeypatch.setattr(upload._Handler, "timeout", 0.3)
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10) as connection:
        started = time.monotonic()
        assert connection.recv(65536) == b""
        assert 0.25 < time.monotonic() - started < 3
    assert "Traceback" not in "".join(capfd.readouterr())


def test_the_server_starts_without_looking_up_the_machines_name(upload, data, tmp_path, monkeypatch):
    """A name lookup can take half a minute on a device with no name server."""
    def no_lookups(*args, **kwargs):
        raise AssertionError("name lookup while starting the upload server")
    for function in ("getfqdn", "gethostbyaddr", "gethostbyname", "getaddrinfo"):
        monkeypatch.setattr(socket, function, no_lookups)
    tls = upload.tls_settings(tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem")     # makes a certificate
    upload.UploadServer(("0.0.0.0", 0), PASSWORD, data / "input", data, tls, list, None).server_close()


def test_other_addresses_are_not_found(server, tmp_path):
    assert request(server, "GET", "/upload_password.txt")[0] == 404
    assert request(server, "GET", "/../upload_password.txt")[0] == 404
    assert request(server, "POST", "/somewhere?name=notes.txt", body=b"x")[0] == 404
    assert files_under(tmp_path) == []


# --- what became of each document --------------------------------------------------

@pytest.fixture
def ingest(data, monkeypatch):
    """The real ingest on the server's data folder, with a stand-in for the
    embedding model. `ingest.read()` is what the service does in the few
    seconds after a file arrives."""
    import numpy
    from rag import ingest as module

    class Embedder:
        def __call__(self, texts):
            return numpy.ones((len(texts), 4), numpy.float32) / 2

    monkeypatch.setattr(module, "Embedder", Embedder)
    ingest = module.Ingest(data)
    ingest.read = lambda: ingest.sync(settled_only=False)
    return ingest


def documents(server, password=PASSWORD):
    status, headers, body = request(server, "GET", "/documents", password=password)
    assert status == 200 and headers["Content-Type"] == "application/json"
    return json.loads(body)["documents"]


def test_before_any_document_the_list_is_empty(server, ingest):
    assert documents(server) == []


def test_a_document_is_listed_as_being_read_and_then_as_ready(server, ingest):
    assert request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n\nThe code is 2749.\n")[0] == 200
    assert documents(server) == [{"name": "notes.txt"}], "received, and not read yet"
    ingest.read()
    assert documents(server) == [{"name": "notes.txt", "passages": 1}]


def test_a_document_nothing_can_be_made_of_is_listed_with_the_reason(server, ingest):
    request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n")
    request(server, "POST", "/upload?name=empty.txt", body=b"   \n")
    request(server, "POST", "/upload?name=broken.docx", body=b"this is not a Word file")
    ingest.read()
    assert documents(server) == [
        {"name": "broken.docx", "error": "it is damaged, or is not a .docx file"},
        {"name": "empty.txt", "error": "there is no text in it"},
        {"name": "notes.txt", "passages": 1}]


def test_a_document_sent_again_is_being_read_again_until_the_ingest_has_it(server, ingest):
    request(server, "POST", "/upload?name=notes.txt", body=b"   \n")
    ingest.read()
    assert documents(server) == [{"name": "notes.txt", "error": "there is no text in it"}]
    request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n")
    assert documents(server) == [{"name": "notes.txt"}], "what was said of the old file is not said of the new one"
    ingest.read()
    assert documents(server) == [{"name": "notes.txt", "passages": 1}]


def test_a_deleted_document_is_no_longer_listed(server, ingest, data):
    request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n")
    ingest.read()
    (data / "input" / "notes.txt").unlink()
    assert documents(server) == [], "gone from the list at once, before the ingest has forgotten it"
    ingest.read()
    assert documents(server) == []


def test_the_list_is_refused_without_the_password(server, ingest):
    request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n")
    for password in (None, "wrong"):
        status, _headers, body = request(server, "GET", "/documents", password=password)
        assert status == 401 and b"notes.txt" not in body


def test_the_page_asks_what_became_of_the_documents_and_says_it(upload):
    page = upload.page_html()
    assert '<div class="documents" id="documents"></div>' in page
    assert "fetch(location.origin + '/documents')" in page
    for said in ("': being read...'", "': ready'", "': cannot be read (' + d.error + ')'"):
        assert said in page, said
    # asked when the page opens, after each upload, and again while a document is being read
    assert page.count("showDocuments();") == 2
    assert page.count(f"setTimeout(showDocuments, {upload.LISTING_EVERY_MS})") == 2


def test_aura_gives_the_page_the_ingests_own_account_of_the_documents():
    source = (REPO / "aura" / "aura.py").read_text()
    assert "from rag.index import listing" in source
    assert "_start_upload(lambda: listing(config.DATA_DIR), state)" in source


# --- the user's name ------------------------------------------------------------------

def name_on_the_page(server, password=PASSWORD):
    status, headers, body = request(server, "GET", "/user", password=password)
    assert status == 200 and headers["Content-Type"] == "application/json"
    return json.loads(body)["name"]


def give_name(server, name, password=PASSWORD):
    """Give the name as the page does; returns the status and the answer."""
    status, _headers, body = request(server, "POST", "/user", body=json.dumps({"name": name}).encode(), password=password)
    return status, json.loads(body)


def test_there_is_no_name_until_one_is_given(server):
    assert name_on_the_page(server) == ""


@pytest.mark.parametrize("name", ["Elena Marsh", "Zoë Müller-Nyström", "O'Neill", "N" * 60])
def test_a_name_given_is_kept_and_shown_again(server, upload, name):
    assert upload.MAX_USER_NAME_CHARS == 60
    assert give_name(server, name) == (200, {"name": name})
    assert server.settings.active_user_name == name
    assert name_on_the_page(server) == name


def test_a_name_is_kept_on_one_line_without_space_around_it(server):
    """It goes into what the model is told, as part of a sentence."""
    assert give_name(server, "  Elena \n\tMarsh \r\n") == (200, {"name": "Elena Marsh"})
    assert server.settings.active_user_name == "Elena Marsh"


@pytest.mark.parametrize("nothing", ["", "   ", "\n"])
def test_an_empty_name_takes_the_name_away(server, nothing):
    give_name(server, "Elena Marsh")
    assert give_name(server, nothing) == (200, {"name": ""})
    assert server.settings.active_user_name is None
    assert name_on_the_page(server) == ""


@pytest.mark.parametrize("body, problem", [
    (b"Elena Marsh", "bad name"),
    (b'["Elena Marsh"]', "bad name"),
    (b'"Elena Marsh"', "bad name"),
    (b'{"nom": "Elena Marsh"}', "bad name"),
    (b'{"name": 5}', "bad name"),
    (b'{"name": null}', "bad name"),
    (b'{"name": ["Elena", "Marsh"]}', "bad name"),
    (b'{"name": "Elena\\u001b[2JMarsh"}', "bad name"),
    (b'{"name": "Elena\\u0000"}', "bad name"),
    (b'{"name": "\xff\xfe"}', "bad name"),
    (b"", "bad name"),
    (json.dumps({"name": "N" * 61}).encode(), "longer than 60 characters"),
])
def test_what_is_not_a_name_is_refused_and_the_name_stays(server, body, problem):
    give_name(server, "Elena Marsh")
    status, _headers, answer = request(server, "POST", "/user", body=body)
    assert (status, json.loads(answer)) == (400, {"error": problem})
    assert server.settings.active_user_name == "Elena Marsh"


def test_a_long_request_for_a_name_is_refused_before_it_is_read(server, upload):
    most = upload.MAX_USER_NAME_BYTES
    padded = lambda size: json.dumps({"name": "Elena Marsh"}).encode().ljust(size)
    assert request(server, "POST", "/user", body=padded(most))[0] == 200
    answer = raw_request(server, (f"POST /user HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n"
                                  f"Content-Length: {most + 1}\r\n\r\n").encode())
    assert answer.startswith(b"HTTP/1.0 413 "), answer[:80]


@pytest.mark.parametrize("length_header", ["", "Content-Length: many\r\n", "Transfer-Encoding: chunked\r\n"])
def test_a_name_that_does_not_state_its_size_is_refused(server, length_header):
    answer = raw_request(server, (f"POST /user HTTP/1.1\r\nHost: puck\r\n{LOGIN}\r\n{length_header}\r\n").encode()
                         + b'{"name": "Elena Marsh"}')
    assert answer.startswith(b"HTTP/1.0 411 "), answer[:80]
    assert server.settings.active_user_name is None


def test_the_name_is_neither_given_nor_taken_without_the_password(server):
    give_name(server, "Elena Marsh")
    for password in (None, "wrong"):
        status, _headers, body = request(server, "GET", "/user", password=password)
        assert status == 401 and b"Elena" not in body
        assert give_name(server, "Somebody Else", password=password)[0] == 401
    assert server.settings.active_user_name == "Elena Marsh"


def test_the_log_says_that_the_name_changed_and_not_the_name(server, capsys):
    give_name(server, "Elena Marsh")
    give_name(server, "")
    assert capsys.readouterr().out == "[upload] The user's name was set\n[upload] The user's name was taken away\n"


def test_the_name_is_kept_in_the_apps_settings(server, tmp_path, monkeypatch):
    """With the app's own settings in place of the stand-in: the name is in
    the settings file, which the app reads when it starts, and is taken out
    of it again."""
    from core import state as module
    monkeypatch.setattr(module, "SETTINGS_FILE", tmp_path / "app_settings.json")
    settings = module._State()
    settings.load()
    server.settings = settings
    assert name_on_the_page(server) == ""

    give_name(server, "Elena Marsh")
    assert json.loads((tmp_path / "app_settings.json").read_text())["active_user_name"] == "Elena Marsh"
    after_a_restart = module._State()
    after_a_restart.load()
    assert after_a_restart.active_user_name == "Elena Marsh"

    give_name(server, "")
    assert "active_user_name" not in json.loads((tmp_path / "app_settings.json").read_text())
    assert name_on_the_page(server) == ""


def test_the_page_shows_the_name_and_sends_a_new_one(upload):
    page = upload.page_html()
    assert '<input type="text" id="name" maxlength="60" autocomplete="off">' in page
    assert "fetch(location.origin + '/user').then(r => r.json()).then(j => { who.value = j.name; });" in page
    assert "fetch(location.origin + '/user', { method: 'POST', body: JSON.stringify({ name: who.value }) })" in page
    assert "__" not in page, "every placeholder was filled in"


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
    monkeypatch.setattr(upload, "CERT_FILE", data / "upload_cert.pem")
    monkeypatch.setattr(upload, "KEY_FILE", data / "upload_key.pem")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(upload, "PORT", port)
    made = []
    real_server = upload.UploadServer
    monkeypatch.setattr(upload, "UploadServer", lambda *args: made.append(real_server(*args)) or made[-1])

    upload.start(lambda: [{"name": "notes.txt", "passages": 1}], types.SimpleNamespace(active_user_name="Elena Marsh"))
    try:
        made[0].certificate = data / "upload_cert.pem"
        password = (data / "upload_password.txt").read_text().strip()
        assert request(made[0], "GET", "/", password=None)[0] == 401
        assert request(made[0], "POST", "/upload?name=notes.txt", body=b"hello", password=password)[0] == 200
        assert json.loads(request(made[0], "GET", "/documents", password=password)[2]) == {
            "documents": [{"name": "notes.txt", "passages": 1}]}
        assert json.loads(request(made[0], "GET", "/user", password=password)[2]) == {"name": "Elena Marsh"}
        assert files_under(data) == ["input/notes.txt", "upload_cert.pem", "upload_key.pem", "upload_password.txt"]
        log = capsys.readouterr().out
        assert "upload_password.txt" in log and password not in log
        assert f"Certificate fingerprint (SHA-256): {upload.certificate_fingerprint(data / 'upload_cert.pem')}" in log
        key_lines = (data / "upload_key.pem").read_text().splitlines()[1:-1]
        assert key_lines and not any(line in log for line in key_lines)
    finally:
        made[0].shutdown()
        made[0].server_close()


# --- what must stay true in the source ---------------------------------------------

def test_the_page_the_server_and_the_ingest_agree_on_file_types(upload):
    from rag import documents
    assert set(documents.FILE_TYPES) == upload.ALLOWED_SUFFIXES
    page = upload.page_html()
    accept = re.search(r'accept="([^"]+)"', page).group(1)
    assert set(accept.split(",")) == upload.ALLOWED_SUFFIXES
    assert "<p>docx, md, pdf, txt, xlsx</p>" in page
    assert f"const MAX_BYTES = {upload.MAX_UPLOAD_BYTES};" in page
    assert "const TYPES = '.docx,.md,.pdf,.txt,.xlsx'.split(',');" in page
    assert "__" not in page


def test_the_password_and_the_key_can_never_be_committed():
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    for name in ("upload_password.txt", "upload_key.pem", "upload_cert.pem"):
        ignored = subprocess.run(["git", "check-ignore", "-q", "data/" + name], cwd=REPO)
        assert ignored.returncode == 0, name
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

# --- What the screen's files page is told -----------------------------------------------

@pytest.fixture
def screen(upload, data):
    """The app's bus with the upload module answering the screen, and what it said."""
    from core.bus import bus
    from rag.index import listing
    said = []
    bus.clear()         # of whatever a test before left listening
    bus.on("files.listed", lambda **about: said.append(about))
    upload.tell_the_screen(lambda: listing(data), PASSWORD, port=8080)
    yield types.SimpleNamespace(bus=bus, said=said, upload=upload)
    bus.clear()


def answered(screen, times=1):
    give_up = time.monotonic() + 5
    while len(screen.said) < times and time.monotonic() < give_up:
        time.sleep(0.01)
    assert len(screen.said) == times
    return screen.said[-1]


def test_the_screen_is_told_the_address_to_open_the_password_and_the_documents(screen, data, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    screen.bus.emit("files.look")
    assert answered(screen) == {"link": "https://192.168.1.20:8080", "password": PASSWORD,
                                "documents": [{"name": "notes.txt"}]}, "as the upload page lists them"


def test_on_no_network_the_screen_is_given_no_address(screen, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "")
    screen.bus.emit("files.look")
    assert answered(screen) == {"link": "", "password": PASSWORD, "documents": []}


def test_whoever_asks_for_the_files_is_not_kept_waiting_and_asking_meanwhile_adds_nothing(screen, monkeypatch):
    def slow():
        time.sleep(0.4)
        return "192.168.1.20"

    monkeypatch.setattr(screen.upload, "own_address", slow)
    began = time.monotonic()
    for _ in range(5):
        screen.bus.emit("files.look")
    assert time.monotonic() - began < 0.2
    answered(screen)
    time.sleep(0.6)
    assert len(screen.said) == 1, "the four asked for while it was at work were one question"
    screen.bus.emit("files.look")
    answered(screen, times=2)


def test_a_listing_that_fails_does_not_stop_the_next(screen, monkeypatch, capsys):
    monkeypatch.setattr(screen.upload, "own_address", lambda: 1 / 0)
    screen.bus.emit("files.look")
    time.sleep(0.3)
    assert "[upload] The screen could not be told the documents: division by zero" in capsys.readouterr().out
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.emit("files.look")
    assert answered(screen)["link"] == "https://192.168.1.20:8080"


def test_the_devices_own_address_is_one_of_this_machines_or_none(upload):
    """Which, depends on the network the tests run on. Nothing is sent to find it."""
    address = upload.own_address()
    assert address == "" or re.fullmatch(r"\d+\.\d+\.\d+\.\d+", address) and not address.startswith("127.")


def test_the_password_is_not_in_the_log_when_the_screen_is_told(screen, monkeypatch, capsys):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.on("files.listed", lambda **about: 1 / 0)       # a listener that fails: the bus prints the error
    screen.bus.emit("files.look")
    answered(screen)
    time.sleep(0.1)
    assert PASSWORD not in capsys.readouterr().out


def test_the_app_starts_the_page_with_the_screen_told(upload):
    source = (REPO / "aura" / "device" / "upload.py").read_text()
    assert "    tell_the_screen(listing, password)\n" in source.split("def start(")[1]
