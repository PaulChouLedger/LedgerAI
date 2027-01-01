"""The upload page is encrypted, lets in only what the device's screen or its password let in, and saves only whole documents.

These tests run the real server (aura/device/upload.py) on this machine, on
a free port and in a temporary folder, and talk to it over HTTPS. The client
trusts one certificate only, the device's, so every request also checks that
the server presents it. The certificates are made by the server's own code,
which needs the openssl program.

What became of each document is told by the real ingest (aura/ingest/) and
the listing the app gives the page (llm.library.listing), with a stand-in
for the embedding model, and so is what the ingest keeps of a document that
was removed. The user's name is kept
by a stand-in for the app's settings, and in one test by the settings
themselves (aura/core/state.py). The page's script is not run here, only
read: tests/aura/test_upload_page_in_a_browser.py runs it, in Chrome, where
there is one.
"""

import ast
import base64
import contextlib
import hashlib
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
from urllib.parse import quote

import pytest

REPO = Path(__file__).resolve().parents[2]
PASSWORD = "correct-horse-battery"


@pytest.fixture
def upload(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from device import upload as module

    monkeypatch.setattr(module, "FAILED_LOGIN_DELAY_S", 0.0)
    # The room a document must leave on the disk is the machine's: a test of it says how much it is.
    monkeypatch.setattr(module, "KEEP_FREE_BYTES", 0)
    # How the server tells which phone or computer asks, before any test has one stand for another.
    monkeypatch.setattr(module, "peer_as_it_is", module._Handler._peer, raising=False)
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
def server(upload, data, certificate, monkeypatch):
    tls = upload.tls_settings(certificate, certificate.with_name("upload_key.pem"))
    from llm.library import listing
    running = upload.UploadServer(("127.0.0.1", 0), PASSWORD, data / "input", data, tls, lambda: listing(data),
                                  types.SimpleNamespace(active_user_name=None))
    running.certificate = certificate
    # Every request of a test comes from this machine. Which phone or computer one stands for, a test
    # says (`from_address`); the server takes it from the connection, which two tests of their own hold.
    running.stands_for = None
    monkeypatch.setattr(upload._Handler, "_peer", lambda self: self.server.stands_for or self.client_address[0])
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


@contextlib.contextmanager
def from_address(server, address: str):
    """What is asked meanwhile is asked by the phone or computer at that address on the network."""
    server.stands_for = address
    try:
        yield
    finally:
        server.stands_for = None


def files_under(folder: Path) -> list[str]:
    return sorted(str(path.relative_to(folder)) for path in folder.rglob("*") if path.is_file())


# --- encryption -------------------------------------------------------------------

def test_plain_http_is_answered_with_the_same_address_with_https_and_nothing_else(server, tmp_path, capfd):
    """What a browser sends when the address is typed without "https://"."""
    port = server.server_address[1]
    page = unencrypted_request(server, f"GET /pair?x=1 HTTP/1.1\r\nHost: aura-k7m2.local:{port}\r\n{LOGIN}\r\n\r\n".encode())
    assert page == (f"HTTP/1.1 301 Moved Permanently\r\nLocation: https://aura-k7m2.local:{port}/pair?x=1\r\n"
                    f"Content-Length: 0\r\nConnection: close\r\n\r\n").encode()
    sent = unencrypted_request(server, (f"POST /upload?name=notes.txt HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n{LOGIN}\r\n"
                                        f"Content-Length: 5\r\n\r\nhello").encode())
    assert b"Choose files" not in page + sent and b'"ok"' not in sent
    assert files_under(tmp_path) == [], "what a request without TLS asks for is not done"
    # Still running, and each is one line in the log, not a traceback.
    assert request(server, "GET", "/")[0] == 200
    log = capfd.readouterr()
    assert log.out.count("[upload] 127.0.0.1 asked without https and was sent on to it\n") == 2
    assert "Traceback" not in log.out + log.err


@pytest.mark.parametrize("host_line, path, sent_to", [
    ("Host: 10.0.0.2\r\n", "/", "https://10.0.0.2:{port}/"),                # no port given: this one, not 443
    ("", "/", "https://127.0.0.1:{port}/"),                                 # no Host: the address that was reached
    ("Host: evil.example/\r\nX: y\r\n", "/", "https://127.0.0.1:{port}/"),  # not a host's name
    ("Host: 10.0.0.2:8080\r\n", "/a\tb", "https://10.0.0.2:8080/"),         # not an address a browser asks for
])
def test_the_address_sent_back_is_made_of_nothing_but_a_hosts_name_and_a_path(server, host_line, path, sent_to):
    answer = unencrypted_request(server, f"GET {path} HTTP/1.1\r\n{host_line}\r\n".encode()).decode()
    assert f"\r\nLocation: {sent_to.format(port=server.server_address[1])}\r\n" in answer
    assert answer.count("\r\n") == 5, "four lines and the empty one: nothing of the request became a line of the answer"


@pytest.mark.parametrize("sent", [b"hello\r\n\r\n", b"GET /\r\n\r\n", b"G"])
def test_what_is_neither_tls_nor_a_request_gets_no_answer(server, sent, capfd):
    with socket.create_connection(("127.0.0.1", server.server_address[1]), timeout=10) as connection:
        connection.sendall(sent)
        connection.shutdown(socket.SHUT_WR)
        assert everything_from(connection) == b""
    assert request(server, "GET", "/")[0] == 200
    log = capfd.readouterr()
    assert "Traceback" not in log.out + log.err


def test_a_name_with_no_port_is_sent_to_443_when_that_port_is_open(server):
    """kitchen.local, as the screen shows it. Port 80 sends the browser on to https with no port."""
    server.https_port = 443
    answer = unencrypted_request(server, b"GET /pair HTTP/1.1\r\nHost: kitchen.local\r\n\r\n")
    assert b"Location: https://kitchen.local/pair\r\n" in answer


def test_a_name_with_no_port_is_sent_to_8080_when_443_is_not_open(server):
    server.https_port = 8080
    answer = unencrypted_request(server, b"GET / HTTP/1.1\r\nHost: kitchen.local\r\n\r\n")
    assert b"Location: https://kitchen.local:8080/\r\n" in answer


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


def test_a_new_certificate_is_also_for_the_name_the_device_is_announced_under(upload, tmp_path, monkeypatch):
    """What is typed on a computer (aura/device/local_name.py). One that is there is left as it is: a browser
    that was told to go on to it would warn anew at another."""
    monkeypatch.setattr(socket, "gethostname", lambda: "ubuntu")
    cert, key = tmp_path / "upload_cert.pem", tmp_path / "upload_key.pem"

    def names():
        text = subprocess.run(["openssl", "x509", "-noout", "-text", "-in", str(cert)], capture_output=True, text=True, check=True).stdout
        return re.findall(r"DNS:([^,\s]+)", text)

    upload.tls_settings(cert, key)
    made = cert.read_bytes()
    upload.tls_settings(cert, key, "aura-k7m2.local")
    assert cert.read_bytes() == made and names() == ["ubuntu", "ubuntu.local"]
    cert.unlink()
    upload.tls_settings(cert, key, "aura-k7m2.local")
    assert names() == ["ubuntu", "ubuntu.local", "aura-k7m2.local"]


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


def test_ports_80_and_443_are_opened_for_a_name_with_no_port(upload, capsys, monkeypatch):
    """The real page is on 8080. 80 and 443 are the same page, so kitchen.local
    reaches it. Without the right to bind them, the page on 8080 still starts."""
    def refuse(address, *args, **kwargs):
        raise PermissionError(f"cannot bind {address[1]}")

    stand_in = types.SimpleNamespace(
        server_address=("0.0.0.0", 8080), password="p", input_dir=None, temp_dir=None,
        tls=None, listing=None, settings=None, pairing=None, passcode=None)
    upload.open_named_ports(types.SimpleNamespace(server_address=("0.0.0.0", 59999)))
    assert capsys.readouterr().out == ""
    monkeypatch.setattr(upload, "UploadServer", refuse)
    upload.open_named_ports(stand_in)
    log = capsys.readouterr().out
    assert "Port 443 is not open" in log and "Port 80 is not open" in log


def test_when_443_opens_a_name_with_no_port_is_sent_there(upload, monkeypatch):
    made = []

    class Opened:
        def __init__(self, address, *args, **kwargs):
            self.server_address = address
            made.append(self)

        def serve_forever(self):
            return None

    monkeypatch.setattr(upload, "UploadServer", Opened)
    upload.open_named_ports(types.SimpleNamespace(
        server_address=("0.0.0.0", 8080), password="p", input_dir=None, temp_dir=None,
        tls=None, listing=None, settings=None, pairing=None, contents=None, drops=None, parts=None, chat=None,
        passcode=None, chat_stays=None))
    by_port = {server.server_address[1]: server for server in made}
    assert by_port[443].https_port == 443
    assert by_port[80].https_port == 443


def test_a_port_that_is_taken_is_said_and_the_other_is_opened(upload, server, monkeypatch, capsys):
    """The lead, 27 December, 15:32: socketserver closes a server whose port cannot be bound from within its
    own __init__, and server_close used what __init__ had not set yet: AttributeError, not OSError, and the
    upload page was not started where 443 or 80 is taken."""
    taken = socket.socket()
    taken.bind(("127.0.0.1", 0))
    taken.listen()
    real, made = upload.UploadServer, []

    def opened(address, *args):
        made.append(real(("127.0.0.1", taken.getsockname()[1] if address[1] == 443 else 0), *args))
        return made[-1]

    try:
        with pytest.raises(OSError):
            real(("127.0.0.1", taken.getsockname()[1]), PASSWORD, server.input_dir, server.temp_dir, server.tls,
                 server.listing, server.settings)
        monkeypatch.setattr(upload, "UploadServer", opened)
        upload.open_named_ports(types.SimpleNamespace(
            server_address=("0.0.0.0", 8080), password=PASSWORD, input_dir=server.input_dir, temp_dir=server.temp_dir,
            tls=server.tls, listing=server.listing, settings=server.settings, pairing=server.pairing,
            contents=server.contents, drops=server.drops, parts=server.parts, chat=server.chat,
            passcode=server.passcode, chat_stays=server.chat_stays))
        log = capsys.readouterr().out
        assert "[upload] Port 443 is not open (" in log and "[upload] Listening on port 80, sent on to https" in log
        assert len(made) == 1 and made[0].drops is server.drops and made[0].https_port == 8080
    finally:
        taken.close()
        for extra in made:
            extra.shutdown()
            extra.server_close()


def test_the_board_install_includes_openssl():
    script = (REPO / "setup" / "install_board.sh").read_text()
    packages = re.search(r'^APT_PACKAGES="(.*?)"', script, re.M | re.S).group(1).split()
    assert "openssl" in packages


# --- the password ---------------------------------------------------------------

@pytest.mark.parametrize("path", ["/documents", "/user", "/login", "/anything"])
def test_nothing_is_given_without_the_password(server, path):
    status, headers, body = request(server, "GET", path, password=None)
    assert status == 401
    assert headers["WWW-Authenticate"].startswith('Basic realm="Aura"')
    assert b"Choose files" not in body


def test_a_browser_with_neither_cookie_nor_password_is_given_the_page_which_asks_for_what_it_needs(server):
    """The user, 1 January, 06:51: the dashboard asks for her passcode first, and the room and the code only for
    Documents. The page has nothing of the user's in it; what it asks for answers 401 until it is let in, and
    not with the browser's own password box."""
    status, headers, body = request(server, "GET", "/", password=None)
    assert status == 200 and b"Choose files" in body and "Set-Cookie" not in headers
    assert "WWW-Authenticate" not in headers
    fetched = {"Sec-Fetch-Mode": "cors"}
    status, headers, _body = request(server, "GET", "/documents", password=None, headers=fetched)
    assert (status, headers.get("WWW-Authenticate")) == (401, None)
    status, headers, _body = request(server, "GET", "/", password=None, headers=fetched)
    assert (status, headers["Location"]) == (303, "/pair"), "what the page that asks for the code relies on"


def test_the_browsers_password_box_is_at_login_and_leads_to_the_page(server):
    status, headers, _body = request(server, "GET", "/login")
    assert (status, headers["Location"]) == (303, "/")


@pytest.mark.parametrize("given", ["", "wrong", PASSWORD + "x", PASSWORD[:-1], PASSWORD.upper()])
def test_the_page_is_refused_with_a_wrong_password(server, given):
    status, _headers, body = request(server, "GET", "/", password=given)
    assert status == 401
    assert b"Choose files" not in body


@pytest.mark.parametrize("header", ["Bearer " + PASSWORD, "Basic not-base64!", "Basic " + PASSWORD, "Basic"])
def test_the_page_is_refused_with_a_malformed_login(server, header):
    status, _headers, _body = request(server, "GET", "/", password=None, headers={"Authorization": header})
    assert status == 401


def test_the_page_is_served_with_the_password(server):
    status, headers, body = request(server, "GET", "/")
    assert status == 200
    assert headers["Content-Type"].startswith("text/html")
    assert b"Choose files" in body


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
    # Asking with no login at all, as a browser first does, is not slowed.
    started = time.monotonic()
    assert request(server, "GET", "/login", password=None)[0] == 401
    assert time.monotonic() - started < 0.3


# --- uploading -------------------------------------------------------------------

def test_a_document_arrives_byte_for_byte(server, tmp_path):
    # Bytes that trip up text handling: every byte value, line endings, a multipart-style boundary.
    content = bytes(range(256)) * 40 + b"\r\n--boundary\r\n\n\r\x00" + os.urandom(300_000)
    status, _headers, body = request(server, "POST", "/upload?name=Annual%20report%202026.PDF", body=content)
    assert status == 200, body
    assert json.loads(body) == {"ok": True, "file": "Annual report 2026.PDF", "bytes": len(content),
                                  "sha256": hashlib.sha256(content).hexdigest()}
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


@pytest.mark.parametrize("name", ["order.html", "order.htm", "ORDER.HTML", "Saved%20page.Htm"])
def test_a_web_page_is_taken_by_either_ending(server, data, name):
    """The user, 14 December: "add ability to upload and inhest html files"; and on the 15th, the ingest
    not yet reading them: "html files still not able to be uploaded?"."""
    content = b"<!doctype html><html><head><script>fetch('/remove')</script></head><body><p>The sofa is due 3 March.</p></body></html>"
    status, _headers, body = request(server, "POST", f"/upload?name={name}", body=content)
    kept = name.replace("%20", " ")
    assert status == 200 and json.loads(body) == {"ok": True, "file": kept, "bytes": len(content),
                                                  "sha256": hashlib.sha256(content).hexdigest()}, body
    assert (data / "input" / kept).read_bytes() == content, "as it was sent: what is read of it is the ingest's"


@pytest.mark.parametrize("path", ["/order.html", "/input/order.html", "/data/input/order.html", "/documents/order.html",
                                  "/order.html?download=1"])
def test_a_web_page_that_was_sent_is_never_given_back(server, data, path):
    """The device shows its own two pages and nothing else: a page somebody sent is read by the ingest,
    and no browser is ever given it, where its script would run as the upload page's own."""
    content = b"<html><body><script>document.title = 'ran'</script><p>The sofa is due 3 March.</p></body></html>"
    assert request(server, "POST", "/upload?name=order.html", body=content)[0] == 200
    status, headers, body = request(server, "GET", path)
    assert status == 404 and headers["Content-Type"].startswith("application/json"), (status, headers)
    assert b"sofa" not in body and b"script" not in body


@pytest.mark.parametrize("name", ["note.jpg", "note.jpeg", "note.png", "note.webp", "NOTE.JPG", "Scan.JPEG"])
def test_an_image_of_a_note_is_taken_and_kept(server, data, name):
    """The ingest of 17228d7b reads these four kinds. A file of one of them is kept as a PDF is."""
    content = b"not a real picture: the server keeps the bytes and the ingest reads them"
    status, _headers, body = request(server, "POST", f"/upload?name={name}", body=content)
    assert status == 200 and json.loads(body) == {"ok": True, "file": name, "bytes": len(content),
                                                  "sha256": hashlib.sha256(content).hexdigest()}, body
    assert (data / "input" / name).read_bytes() == content


@pytest.mark.parametrize("name", ["program.exe", "script.sh", "page.mhtml", "page.xhtml", "page.html.exe", "page.php",
                                  "page.webarchive", "html", "archive.zip", "noextension", "notes.txt.py",
                                  "holiday.gif", "scan.tif", "scan.tiff", "photo.heic"])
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
    from ingest import run
    from ingest_stand_ins import Words
    ingest = run.Ingest(data, Words())
    ingest.read = ingest.sync
    yield ingest
    ingest.close()


def held_by(ingest):
    """The documents the ingest has anything of, by name."""
    from ingest import store
    return [document.name for document in store.documents.every(ingest.db)]


def documents(server, password=PASSWORD):
    status, headers, body = request(server, "GET", "/documents", password=password)
    assert status == 200 and headers["Content-Type"] == "application/json"
    said = json.loads(body)
    assert "folders" in said
    for document in said["documents"]:     # each has its size, which the page tells a file it has already by
        assert document.pop("size") == (server.input_dir / document["path"]).stat().st_size, document
    return said["documents"]


def test_before_any_document_the_list_is_empty(server, ingest):
    assert documents(server) == []


def test_a_document_is_listed_as_being_read_and_then_as_ready(server, ingest):
    assert request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n\nThe code is 2749.\n")[0] == 200
    assert documents(server) == [{"name": "notes.txt", "path": "notes.txt"}], "received, and not read yet"
    ingest.read()
    assert documents(server) == [{"name": "notes.txt", "path": "notes.txt", "passages": 1}]


def test_a_document_nothing_can_be_made_of_is_listed_with_the_reason(server, ingest):
    request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n")
    request(server, "POST", "/upload?name=empty.txt", body=b"   \n")
    request(server, "POST", "/upload?name=broken.docx", body=b"this is not a Word file")
    ingest.read()
    assert documents(server) == [
        {"name": "broken.docx", "path": "broken.docx", "error": "it is damaged, or is not a .docx file"},
        {"name": "empty.txt", "path": "empty.txt", "error": "there is no text in it"},
        {"name": "notes.txt", "path": "notes.txt", "passages": 1}]


def test_a_document_sent_again_is_being_read_again_until_the_ingest_has_it(server, ingest):
    request(server, "POST", "/upload?name=notes.txt", body=b"   \n")
    ingest.read()
    assert documents(server) == [{"name": "notes.txt", "path": "notes.txt", "error": "there is no text in it"}]
    request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n")
    assert documents(server) == [{"name": "notes.txt", "path": "notes.txt"}], "what was said of the old file is not said of the new one"
    ingest.read()
    assert documents(server) == [{"name": "notes.txt", "path": "notes.txt", "passages": 1}]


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
    for said in ("'progress' in d ? 'Being read' : 'Waiting to be read'", "'Ready to be asked about'", "'Cannot be used: ' + d.error"):
        assert said in page, said
    # asked when the page opens, after each upload, after one was removed and after several were, after a
    # folder was made, renamed or removed and after documents were moved, and again while a document is being read
    assert page.count("showDocuments();") == 8 - 1 + 2, "after each upload by way of soonDocuments, which asks at once or a while after"
    assert page.count("soonDocuments();") == 2
    # Again while one is read, as often as LISTING_EVERY_MS says for every thousand documents listed: with
    # thousands, the list is long (the lead, 27 December: "prepared for thousands of documents").
    assert page.count("setTimeout(showDocuments, listingEvery())") == 2
    assert f"const listingEvery = () => {upload.LISTING_EVERY_MS} * Math.max(1, Math.ceil(listed.length / 1000));" in page


# --- removing a document ------------------------------------------------------------

def remove(server, name, **how):
    status, _headers, body = request(server, "POST", "/remove?name=" + quote(name), **how)
    return status, json.loads(body)


def test_a_document_is_removed_and_the_ingest_forgets_what_it_said(server, ingest, data, capsys):
    request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n")
    request(server, "POST", "/upload?name=Lisbon%20trip.txt", body=b"The flight leaves at seven.\n")
    ingest.read()
    assert ingest.passages() == 2
    capsys.readouterr()

    assert remove(server, "Lisbon trip.txt") == (200, {"ok": True, "file": "Lisbon trip.txt"})
    assert files_under(data / "input") == ["notes.txt"]
    assert documents(server) == [{"name": "notes.txt", "path": "notes.txt", "passages": 1}], "gone from the list at once"
    assert "[upload] Lisbon trip.txt was removed, from 127.0.0.1\n" in capsys.readouterr().out
    ingest.read()       # the ingest's next look, two seconds later at the most
    assert ingest.passages() == 1 and held_by(ingest) == ["notes.txt"]


def test_a_browser_that_was_let_in_removes_a_document_from_the_page(server, data):
    token = let_in_by_key(server)
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    status, _headers, body = with_cookie(server, "POST", "/remove?name=notes.txt", token)
    assert (status, json.loads(body)) == (200, {"ok": True, "file": "notes.txt"})
    assert files_under(data / "input") == []


def test_a_document_there_is_not_cannot_be_removed(server, data):
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    assert remove(server, "other.txt") == (404, {"error": "there is no such document"})
    assert remove(server, "notes.txt")[0] == 200
    assert remove(server, "notes.txt") == (404, {"error": "there is no such document"}), "removed twice: the second finds none"
    (data / "input" / "folder.txt").mkdir()
    assert remove(server, "folder.txt") == (404, {"error": "there is no such document"})
    assert (data / "input" / "folder.txt").is_dir()


@pytest.mark.parametrize("name", [
    "", "..", "../upload_password.txt", "../input/notes.txt", "/etc/hostname", ".hidden.txt",
    "notes.txt\x00", "line\nbreak.txt", "x" * 256,
])
def test_nothing_but_a_document_can_be_removed(server, data, tmp_path, name):
    """The name is one of a file in the input folder, and never a way to another file."""
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    (data / "input" / ".hidden.txt").write_text("not a document: the ingest and the list pass over it")
    (data / "upload_password.txt").write_text(PASSWORD + "\n")
    before = files_under(tmp_path)
    assert remove(server, name) == (400, {"error": "bad file name"})
    assert files_under(tmp_path) == before


def test_whatever_the_list_shows_can_be_removed(server, ingest, data):
    """A file that was put there another way, of a type the page does not take: it is listed, with the reason."""
    (data / "input" / "program.exe").write_bytes(b"MZ")
    ingest.read()
    assert documents(server) == [{"name": "program.exe", "path": "program.exe", "error": ".exe is not a kind of file that is read"}]
    assert remove(server, "program.exe")[0] == 200
    assert documents(server) == []


def test_a_document_is_not_removed_without_being_let_in(server, data):
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    for password in (None, "wrong"):
        status, _headers, body = request(server, "POST", "/remove?name=notes.txt", password=password)
        assert status == 401 and b"notes.txt" not in body
    assert request(server, "POST", "/remove?name=notes.txt", password=None, headers={"Cookie": "aura=" + "A" * 43})[0] == 401
    assert files_under(data / "input") == ["notes.txt"]


@pytest.mark.parametrize("origin", [None, "https://evil.example", "null", "http://127.0.0.1:{port}"])
def test_another_sites_page_cannot_have_a_document_removed(server, data, origin):
    """As with a document sent: the browser that was let in would send its cookie with the request."""
    token = let_in_by_key(server)
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    origin = origin and origin.format(port=server.server_address[1])
    status, _headers, body = with_cookie(server, "POST", "/remove?name=notes.txt", token, origin=origin)
    assert (status, json.loads(body)) == (403, {"error": "not sent from this page"})
    status, _headers, _body = request(server, "POST", "/remove?name=notes.txt", headers={"Origin": "https://evil.example"})
    assert status == 403, "and with the password"
    assert files_under(data / "input") == ["notes.txt"]


def test_following_a_link_removes_nothing(server, data):
    """Only a request that changes something (POST) removes: an address that is merely opened, or fetched
    as a picture by another page, does not."""
    token = let_in_by_key(server)
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    assert with_cookie(server, "GET", "/remove?name=notes.txt", token, origin=None)[0] == 404
    assert request(server, "GET", "/remove?name=notes.txt")[0] == 404
    assert files_under(data / "input") == ["notes.txt"]


def test_a_document_that_cannot_be_deleted_is_said_so_and_stays_listed(server, upload, data, monkeypatch, capsys):
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")

    def refuses(self, *args, **kwargs):
        raise PermissionError(13, "Permission denied")

    with monkeypatch.context() as for_now:
        for_now.setattr(Path, "unlink", refuses)
        assert remove(server, "notes.txt") == (500, {"error": "it could not be deleted (Permission denied)"})
    assert files_under(data / "input") == ["notes.txt"] and "was removed" not in capsys.readouterr().out


@pytest.mark.parametrize("removed", ["before it is opened", "when it has been read"])
def test_a_document_removed_while_the_ingest_reads_it_is_forgotten_at_the_next_look(server, ingest, data, monkeypatch, capsys, removed):
    """The ingest reads a file for as long as it takes (a scan, minutes). Removed meanwhile, the document
    is in no list from that moment, the ingest goes on, and at its next look it has nothing of it."""
    from ingest import parse as reader
    request(server, "POST", "/upload?name=notes.txt", body=b"The plumber is Dev Okafor.\n")
    request(server, "POST", "/upload?name=other.txt", body=b"The flight leaves at seven.\n")
    read = reader.read

    def read_while_it_is_removed(path, *more):
        if path.name != "notes.txt":
            return read(path, *more)
        if removed == "before it is opened":
            assert remove(server, "notes.txt")[0] == 200
            return read(path, *more)
        found = read(path, *more)
        assert remove(server, "notes.txt")[0] == 200
        return found

    monkeypatch.setattr(reader, "read", read_while_it_is_removed)
    ingest.read()       # the look in which it is removed
    assert documents(server) == [{"name": "other.txt", "path": "other.txt", "passages": 1}], "not listed, whatever the ingest made of it"
    ingest.read()       # the next, two seconds later
    assert ingest.passages() == 1 and ingest.unreadable() == {} and held_by(ingest) == ["other.txt"]
    ingest.read()
    assert documents(server) == [{"name": "other.txt", "path": "other.txt", "passages": 1}]


def test_the_page_has_a_control_on_each_document_that_asks_before_it_removes(upload):
    page = upload.page_html()
    script = page[page.index("<script>"):]
    # The control: the screen's bin, named for somebody who cannot see it.
    assert "const bin = button('', 'remove', () => { asking = d.name; removed = ''; draw(); });" in script
    assert "bin.setAttribute('aria-label', 'Remove ' + lastOf(d.name));" in script
    assert upload._icon("trash") in page and "mask: var(--trash) center / contain no-repeat;" in page
    # Tapped, the row asks, and has the two answers; only "Remove" removes.
    assert "says.textContent = 'Remove?';" in script
    assert "button('Remove', 'err', () => removeIt(d.name))" in script
    assert "button('Keep', '', () => { asking = null; draw(); })" in script
    assert script.count("removeIt(") == 2, "what removes is called from that one place"
    assert "fetch(location.origin + '/remove?name=' + encodeURIComponent(name), { method: 'POST' })" in script
    assert script.count("'/remove") == 1
    # While the puck is asked the row has nothing to tap, and what the puck answered when it was not
    # removed is said in the row.
    assert "asking = null; going = name;\n  draw();" in script and "says.textContent = 'Being removed';" in script
    assert "says.textContent = 'Not removed: ' + failed[d.name];" in script
    # The rows are made anew when something changed, and not every two seconds under a finger.
    assert "const anew = drawnOf() !== drawn;" in script and "if (said || anew) draw();" in script
    # An answer that is no list of documents (the stay is over) is not shown, and nothing is thrown over it:
    # the page asks on for a while after its list changed, so it gets such an answer.
    assert "if (!Array.isArray(found)) return;" in script
    # A name is shown as it is, and never as markup.
    assert "innerHTML" not in script


def test_several_documents_are_chosen_and_removed_with_the_request_the_device_takes_for_one(upload):
    """The user, 14 December: "add a select multiple and detele feature". The device takes one name to a
    request, so those chosen are asked for one after another; run in a browser in
    test_upload_page_in_a_browser.py."""
    page = upload.page_html()
    script = page[page.index("<script>"):]
    assert '<div class="head"><h2 id="here">Files</h2><div class="tools" id="tools"></div></div>' in page
    # "Select" only when there is more than one to choose from, or a folder to move one to.
    assert "if (shown.length > 1 || (shown.length && goesTo().length))" in script
    # It asks how many, and only the answer removes.
    assert "word('Remove ' + picked.size + (picked.size === 1 ? ' document?' : ' documents?'))" in script
    assert "button('Remove', 'err', removeThem), button('Keep', '', () => { sure = false; draw(); })" in script
    assert script.count("removeThem") == 2, "called from that one place"
    assert "const why = await removeOne(names[removing.at]);" in script and script.count("removeOne(") == 3
    # A row that is chosen is a ticked box to somebody who cannot see it, and takes the keys.
    assert "line.setAttribute('role', 'checkbox');" in script and "line.setAttribute('aria-checked', on ? 'true' : 'false');" in script
    assert upload._icon("check") in page


def test_each_file_is_sent_with_a_request_that_tells_how_much_of_it_has_gone(upload):
    """The user, 14 December: "need an overall progress bar for document upload ... as well as progress bar
    per document". `fetch` cannot tell how much of a body has gone."""
    page = upload.page_html()
    script = page[page.index("<script>"):]
    assert "const x = new XMLHttpRequest();" in script
    assert ("x.open('POST', location.origin + '/upload?name=' + encodeURIComponent(f.name) + (folder ? '&folder=' + encodeURIComponent(folder) : '')\n"
            "                   + (sha256 ? '&sha256=' + sha256 : '') + (from ? '&from=' + from : ''));") in script
    assert "x.upload.addEventListener('progress', e => { if (e.lengthComputable && e.total) sent((from + e.loaded) / f.size); });" in script
    assert script.count("/upload?") == 1 and "x.send(from ? f.slice(from) : f);" in script
    assert script.count("/upload/kept?sha256=") == 1, "and how much of a file that was cut short the puck has"
    lot = page.split('<div class="batch" id="batch" hidden>')[1].split("</section>")[0]
    for held in ('<b id="all"></b>', '<div class="bar"><i id="all-far"></i></div>',
                 '<div class="notes" id="notes"></div>', '<div class="each" id="each"></div>'):
        assert held in lot, held
    assert 'id="batch"' not in page.split('id="drop"')[1].split("</div>\n<div")[0], "not in the place that opens the chooser at a tap"
    # Done is read by the puck: the words for it, and what is not ready when the lot is over.
    for said in ("'All ' + n + ' documents are ready'", "'Aura is reading them: ' + done + ' of ' + n + ' done'",
                 "'Sending ' + (1 + batch.findIndex(d => d.state === (sending ? 'sending' : 'waiting'))) + ' of ' + n"):
        assert said in script, said
    assert "if (!['reading', 'through', 'ready'].includes(d.state) || mine <= d.since) continue;" in script, \
        "from an answer asked for after the puck had it"
    # A bar is as long as the file is on its way to being asked about, and full only then (the user, 15
    # December: "progress bars get fully filled before fully read, it should be progressive as ingestion
    # progress is made and filled once ingestion is complete"). tests/aura/test_upload_page_in_a_browser.py runs it.
    assert "const SENT_IS = 0.3, READ_IS_SHORT_OF_READY = 0.97;" in script
    assert "d.state === 'reading' ? Math.min(READ_IS_SHORT_OF_READY, SENT_IS + (1 - SENT_IS) * d.read)" in script
    assert "d.row.children[2].firstChild.style.width = (100 * far(d)) + '%';" in script
    assert "const allFar = rows ? batch.reduce((sum, d) => sum + far(d), 0) / n" in script, "a lot with rows: as far as its files are"
    assert "document.getElementById('all-far').style.width = (100 * Math.min(1, allFar)) + '%';" in script
    assert "d.read = Math.max(d.read, Math.min(1, has.progress)); d.told = true;" in script, "what the puck says, and never back"
    assert "all-sent" not in page and ".reading .bar" not in page, "nothing is full, or dimmed, for having arrived"
    assert script.count("JSON.stringify(listed)") == 0 and script.count("rowsOf(listed)") == 1 and script.count("drawnOf()") == 2, \
        "the rows are not made anew for how far one has been read"
    # A row's words have the bar's own figure, and a file the puck has not begun says that it waits (the
    # user, 16 December). tests/aura/test_upload_page_in_a_browser.py runs both.
    assert "const figure = ', ' + Math.round(100 * far(d)) + '%';" in script
    assert "d.state === 'reading' ? (d.told ? 'Being read' + figure : 'Waiting to be read')" in script
    assert "100 * d.part" not in script and "100 * d.read" not in script, "no figure but the bar's"
    # What is kept in the browser of a lot is the paths of what has not gone, and the SHA-256 of each file whose
    # sending was cut short (it goes on from there), and both are taken away again. What has gone is told by
    # content, by the puck (POST /check), and not by what the browser remembers of paths ('aura.sent').
    assert script.count("localStorage.setItem(") == 2 and "localStorage.setItem(UNSENT, JSON.stringify(unsent));" in script
    assert "localStorage.setItem(CUT, JSON.stringify(cut));" in script and "localStorage.removeItem(CUT);" in script
    assert "sentBefore" not in script
    assert script.count("localStorage.removeItem(UNSENT);") == 3


def test_the_page_has_a_way_out_that_asks_first(upload):
    """The user, 14 December: "also need a sign out or exit button". What forgets the browser is the
    server's (`POST /leave` for her documents, `POST /chat/leave` for the chat); the page asks both (the
    user, 1 January), and then is loaded anew, which asks for her passcode."""
    page = upload.page_html()
    script = page[page.index("<script>"):]
    asks = page.split('<div class="leaving" id="leaving" hidden>')[1].split("</div>")[0]
    assert "<p>Sign out? This browser then needs Aura's passcode again, and the code on her screen for her documents.</p>" in asks
    assert '<button type="button" class="err" id="leave">Sign out</button><button type="button" id="stay">Stay</button>' in asks
    assert "fetch(location.origin + '/leave', { method: 'POST' })" in script and script.count("'/leave'") == 1
    # The chat's stay, let in by her passcode, ends with it (c994d434). Her documents' is asked to end first,
    # whether or not Files was opened here: a puck that refuses keeps both, and the page says why.
    assert "fetch(location.origin + '/chat/leave', { method: 'POST' })" in script and script.count("'/chat/leave'") == 1
    way_out = script[script.index("document.getElementById('leave').addEventListener('click'"):script.index("location.replace('/');")]
    assert way_out.index("'/leave'") < way_out.index("if (why === null) {") < way_out.index("'/chat/leave'") and "filesIn" not in way_out
    assert "if (!r.ok && r.status !== 401) why = String((await r.json()).error);" in way_out, "a stay that is over is as good as ended"
    assert "/pair'" not in script.replace("'/chat/pair'", "").replace("'/documents/pair'", ""), "the page that asks for the code is not gone to"
    assert "if (why !== null) { left.textContent = 'Not signed out: ' + why; return; }" in script
    assert "location.replace('/');            // the page anew, which asks for her passcode" in script
    assert "[hidden] { display: none !important; }" in page


def test_aura_gives_the_page_the_ingests_own_account_of_the_documents():
    source = (REPO / "aura" / "aura.py").read_text()
    assert "from llm.library import listing" in source
    assert '_start_upload(lambda: listing(config.DATA_DIR), state, getattr(lock, "_passcode", None))' in source, \
        "the chat is let in by the lock's own passcode, so wrong ones count together"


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


def test_the_page_is_made_for_a_phone_first(upload):
    """As wide as the screen and no wider than a column, a control a finger finds, type a phone does not
    enlarge the page for (16 px, where something is typed), and nothing that shows only under a pointer."""
    page = upload.page_html()
    style = page.split("<style>")[1].split("</style>")[0]
    phone = style.split("@media (min-width:")[0]            # what holds before a window is called a computer's
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in page
    sheet = phone.split(".sheet {")[1].split("}")[0]
    assert "grid-template-columns: minmax(0, 1fr);" in sheet and '"send" "have" "who"' in sheet, "one column, sending first"
    assert "width: 100%; max-width: 560px;" in sheet
    # Nothing that holds words is a fixed number of pixels wide: the mark, an icon and the bin are.
    fixed = set(re.findall(r"([^{}]+)\{[^{}]*?(?<![-\w])width: \d+px", phone))
    assert {rule.split("*/")[-1].strip() for rule in fixed} <= {
        ".documents .remove", ".documents .remove::before", ".documents .rename", ".documents .rename::before", ".documents .box",
        ".tabs i, .digests .new", ".digests .turns", ".switch", ".switch i", ".reports .locked::before", ".chat .dots i", ".gate .passcode::before"}, fixed
    # a mark, the circle of a report being written, the switch and its knob, an icon
    assert '<button type="button" class="choose lit">Choose files</button>' in page.split('id="drop"')[1].split("</div>")[0]
    assert ".choose { display: block; width: 100%;" in phone, "as wide as the column, for a thumb"
    assert ":hover" not in style
    # Dropping is said only where there is a pointer to drop with.
    assert ".drop .drops { display: none;" in style
    assert "@media (hover: hover) and (pointer: fine) { .drop .drops { display: block; } .drop .folders { display: inline-block; } .drop .choose { margin: 5px; } }" in style
    assert ".drop .folders { display: none; }" in style, "choosing a folder, as dropping, is for a computer"
    # 12 px is a label in capitals, which stand as tall as 16 px of small letters; nothing that is read is under 14.
    sizes = {int(size) for size in re.findall(r"font-size: (\d+)px", style)}
    assert min(sizes) == 12 and re.findall(r"([^{};]+)\{[^{}]*font-size: 12px", style) == ["\n  .label "]
    assert "text-transform: uppercase;" in style.split(".label, button {")[1].split("}")[0]
    assert re.search(r"\.who input \{[^}]*font-size: 16px", style) and re.search(r"\.who \{[^}]*font-size: 16px", style)


def test_the_page_has_a_layout_of_its_own_for_a_computers_window(upload):
    """On a computer the one column was a narrow strip in the middle of the window. From 900 px it is
    laid out side by side: sending, with a wide place to drop on, and beside it what the device has."""
    page = upload.page_html()
    style = page.split("<style>")[1].split("</style>")[0]
    assert style.count("@media (min-width: 900px) {") == 1
    wide = style.split("@media (min-width: 900px) {")[1]
    sheet = wide.split(".sheet {")[1].split("}")[0]
    assert "grid-template-columns: minmax(0, 5fr) minmax(0, 6fr);" in sheet
    assert 'grid-template-areas: "send have" "who have";' in sheet, "the documents beside sending and the name"
    assert "max-width: 1200px;" in sheet
    assert ".choose { display: inline-block; width: auto; }" in wide
    for area in ("send", "have", "who"):
        assert f".{area} {{ grid-area: {area}; }}" in style and f'class="{area}"' in page, area
    # The name across the top stands in line with what is under it, in both.
    assert '<header class="top">\n<div class="line">' + upload._BRAND_HTML + '<button type="button" id="out">Sign out</button></div>' in page
    assert ".top .line, .top .leaving { max-width: 520px; margin: 0 auto; }" in style
    assert ".top .line, .top .leaving { max-width: 1120px; }" in wide
    # And so has the page that asks for the code: what to do on the left, the panel that is worked beside it.
    pair = upload.pair_html("")
    style = pair.split("<style>")[1].split("</style>")[0]
    assert style.count("@media (min-width: 900px) {") == 1
    phone, wide = style.split("@media (min-width: 900px) {")
    assert "grid-template-columns: minmax(0, 1fr);" in phone.split("\n  form {")[1].split("}")[0]
    assert "max-width: 420px;" in phone.split("\n  form {")[1].split("}")[0]
    assert "grid-template-columns: minmax(0, 1fr) minmax(0, 460px);" in wide.split("form {")[1].split("}")[0]
    assert "border: 1px solid var(--ember-deep);" in wide.split(".panel {")[1].split("}")[0]
    said, worked = pair.split('<div class="panel">')
    assert '<div class="say">' in said and "<h1>Connect to Aura</h1>" in said and upload._BRAND_HTML in said
    for held in ('name="code"', 'class="digits"', 'class="track"', 'class="switch"', "<button disabled>Connect</button>", 'class="err"'):
        assert held in worked, held


def test_the_page_shows_the_name_and_sends_a_new_one(upload):
    page = upload.page_html()
    assert '<input type="text" id="name" maxlength="60" autocomplete="off">' in page
    # Asked once this browser is let in to her documents; an answer that is no name (it is not) is not shown.
    assert "fetch(location.origin + '/user').then(r => r.json()).then(j => { if (typeof j.name === 'string') who.value = j.name; }).catch(() => {});" in page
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
    young, old = data / f".upload-part-{'a' * 64}", data / f".upload-part-{'b' * 64}"
    young.write_bytes(b"the first half of a file whose upload can go on")
    old.write_bytes(b"the first half of a file nobody came back for")
    os.utime(old, (time.time() - upload.PART_KEPT_S - 60,) * 2)
    monkeypatch.setattr(upload, "DATA_DIR", data)
    monkeypatch.setattr(upload, "INPUT_DIR", data / "input")
    monkeypatch.setattr(upload, "PASSWORD_FILE", data / "upload_password.txt")
    monkeypatch.setattr(upload, "CERT_FILE", data / "upload_cert.pem")
    monkeypatch.setattr(upload, "KEY_FILE", data / "upload_key.pem")
    monkeypatch.setattr(upload, "SESSIONS_FILE", data / "upload_sessions.json")
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    monkeypatch.setattr(upload, "PORT", port)
    made = []
    real_server = upload.UploadServer
    monkeypatch.setattr(upload, "UploadServer", lambda *args: made.append(real_server(*args)) or made[-1])

    class Name:                 # in place of the one that has avahi announce it
        started = []

        def __init__(self, address):
            self.address = address

        def use(self, called):
            self.called = called

        def start(self):
            self.started.append(self)

        def announced(self):
            return "aura-k7m2.local"

    monkeypatch.setattr(upload, "LocalName", Name)
    monkeypatch.setattr(upload, "own_name", lambda: "aura-k7m2.local")
    monkeypatch.setattr(upload, "own_address", lambda: "192.168.1.20")
    from core.bus import bus
    bus.clear()
    listed = []
    bus.on("files.listed", lambda **about: listed.append(about))

    upload.start(lambda: [{"name": "notes.txt", "passages": 1}], types.SimpleNamespace(active_user_name="Elena Marsh"))
    try:
        assert young.exists() and not old.exists(), "a part of a day or less is kept for the upload to go on"
        young.unlink()
        made[0].certificate = data / "upload_cert.pem"
        password = (data / "upload_password.txt").read_text().strip()
        assert request(made[0], "GET", "/documents", password=None)[0] == 401
        assert request(made[0], "POST", "/upload?name=notes.txt", body=b"hello", password=password)[0] == 200
        assert json.loads(request(made[0], "GET", "/documents", password=password)[2]) == {
            "documents": [{"name": "notes.txt", "path": "notes.txt", "passages": 1, "size": 5}], "folders": []}
        assert json.loads(request(made[0], "GET", "/user", password=password)[2]) == {"name": "Elena Marsh"}
        assert files_under(data) == ["input/notes.txt", "upload_cert.pem", "upload_key.pem", "upload_password.txt"]
        log = capsys.readouterr().out
        assert "upload_password.txt" in log and password not in log
        assert f"Certificate fingerprint (SHA-256): {upload.certificate_fingerprint(data / 'upload_cert.pem')}" in log
        key_lines = (data / "upload_key.pem").read_text().splitlines()[1:-1]
        assert key_lines and not any(line in log for line in key_lines)
        # The device's name: announced at the address the device has, in the new certificate, and told to the screen.
        assert [name.address for name in Name.started] == [upload.own_address]
        names = subprocess.run(["openssl", "x509", "-noout", "-text", "-in", str(data / "upload_cert.pem")],
                               capture_output=True, text=True, check=True).stdout
        assert "DNS:aura-k7m2.local" in names
        bus.emit("files.look")
        give_up = time.monotonic() + 5
        while not listed and time.monotonic() < give_up:
            time.sleep(0.01)
        assert (listed[0]["link"], listed[0]["name"]) == (f"https://192.168.1.20:{port}", "aura-k7m2.local")
        # The name the screen gives the device: not while she is locked, and again once she is opened.
        settings, announcer = made[0].settings, Name.started[0]
        bus.emit("lock.state", locked=True)
        bus.emit("puck.named", name="somebody-elses")
        assert announcer.called == "" and not hasattr(settings, "puck_name")
        assert "[upload] She is locked: the device's name stays as it is" in capsys.readouterr().out
        bus.emit("lock.state", locked=False)
        bus.emit("puck.named", name="kitchen")
        assert (announcer.called, settings.puck_name) == ("kitchen", "kitchen")
    finally:
        bus.clear()
        made[0].shutdown()
        made[0].server_close()


# --- what must stay true in the source ---------------------------------------------

def test_the_page_the_server_and_the_ingest_agree_on_file_types(upload):
    from ingest import parse
    pictures = {".jpg", ".jpeg", ".png", ".webp"}
    if hasattr(parse, "IMAGE_TYPES"):
        assert set(parse.IMAGE_TYPES) == pictures
    assert set(parse.FILE_TYPES).isdisjoint(pictures), "FILE_TYPES stays the kinds that are not pictures"
    assert set(parse.FILE_TYPES) | pictures == upload.ALLOWED_SUFFIXES
    page = upload.page_html()
    accept = re.search(r'accept="([^"]+)"', page).group(1)
    assert set(accept.split(",")) == upload.ALLOWED_SUFFIXES
    assert "<p>docx, html, jpeg, jpg, md, pdf, png, txt, webp, xlsx</p>" in page, "a web page's two endings are said once"
    assert f"const MAX_BYTES = {upload.MAX_UPLOAD_BYTES};" in page
    assert "const TYPES = '.docx,.htm,.html,.jpeg,.jpg,.md,.pdf,.png,.txt,.webp,.xlsx'.split(',');" in page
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
    from llm.library import listing
    said = []
    bus.clear()         # of whatever a test before left listening
    bus.on("files.listed", lambda **about: said.append(about))
    from device.pairing import Pairing
    pairing = Pairing(data / "upload_sessions.json")
    announced = [""]            # the device's name on the network, while it is announced
    upload.tell_the_screen(lambda: listing(data), pairing, data / "input", port=8080, name=lambda: announced[0])
    yield types.SimpleNamespace(bus=bus, said=said, upload=upload, pairing=pairing, announced=announced)
    bus.clear()


def answered(screen, times=1):
    give_up = time.monotonic() + 5
    while len(screen.said) < times and time.monotonic() < give_up:
        time.sleep(0.01)
    assert len(screen.said) == times
    return screen.said[-1]


def asks_again(screen):
    """Asks for the listing until one more answer has come, and gives it. (A question asked in the moment
    the last answer is still being given is dropped, as any question asked meanwhile is.)"""
    had, give_up = len(screen.said), time.monotonic() + 5
    while len(screen.said) == had and time.monotonic() < give_up:
        screen.bus.emit("files.look")
        time.sleep(0.01)
    assert len(screen.said) == had + 1
    return screen.said[-1]


def test_the_screen_is_told_the_address_to_open_and_the_documents_and_not_the_password(screen, data, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    (data / "input" / "Car" / "Old manuals").mkdir(parents=True)      # folders, empty ones too, as the page has them
    screen.bus.emit("files.look")
    assert answered(screen) == {"link": "https://192.168.1.20:8080", "name": "",
                                "documents": [{"name": "notes.txt"}],       # as the upload page lists them
                                "folders": ["Car", "Car/Old manuals"],
                                "qr": [], "code": "", "let_in": "", "paired": 0, "locked": False}, \
        "nothing to be let in with: the page is not open"


def test_on_no_network_the_screen_is_given_no_address(screen, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "")
    screen.announced[0] = "aura-k7m2.local"     # as it may still be said for a moment after the network went
    screen.bus.emit("files.look")
    assert answered(screen) == {"link": "", "name": "", "documents": [], "folders": [],
                                "qr": [], "code": "", "let_in": "", "paired": 0, "locked": False}


def test_the_screen_is_told_the_devices_name_while_it_is_announced_and_the_qr_code_keeps_the_numbers(screen, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.emit("files.opened")
    without = answered(screen)
    screen.announced[0] = "aura-k7m2.local"
    with_it = asks_again(screen)
    assert (without["name"], with_it["name"]) == ("", "aura-k7m2.local")
    assert with_it["link"] == "https://192.168.1.20:8080" and with_it["qr"] == without["qr"] != []
    assert with_it["qr"] == screen.upload.qr.modules("https://192.168.1.20:8080/p/" + screen.pairing.shown()["key"])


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


def test_what_lets_one_in_is_not_in_the_log_when_the_screen_is_told(screen, monkeypatch, capsys):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.on("files.listed", lambda **about: 1 / 0)       # a listener that fails: the bus prints the error
    screen.bus.emit("files.opened")
    assert answered(screen)["code"] and PASSWORD not in str(screen.said), "the screen has the code, and never the password"
    time.sleep(0.1)
    shown, logged = screen.pairing.shown(), capsys.readouterr().out
    assert "ERROR in handler for 'files.listed'" in logged
    assert shown["key"] not in logged and shown["code"] not in logged and PASSWORD not in logged


def test_the_app_starts_the_page_with_the_screen_told(upload):
    source = (REPO / "aura" / "device" / "upload.py").read_text()
    assert "    tell_the_screen(listing, pairing, INPUT_DIR, PORT, announcer.announced)\n" in source.split("def start(")[1]


# --- while she is locked: what the screen is told, and what it can ask for -------------

LOCKED = {"locked": True, "asked": False, "by": "voice", "passcode": True, "voice": True, "text": "", "refused": False}
OPENED = {**LOCKED, "locked": False}


def test_locked_the_screen_is_told_at_once_that_there_is_nothing_to_be_let_in_with_and_no_documents(screen, data, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    (data / "input" / "Car").mkdir()
    screen.bus.emit("files.opened")
    assert answered(screen)["code"] and screen.said[0]["qr"] and screen.said[0]["documents"] and screen.said[0]["folders"]
    screen.bus.emit("lock.state", **LOCKED)             # nobody asked: the page that is up loses its code now
    assert answered(screen, times=2) == {"link": "https://192.168.1.20:8080", "name": "", "documents": [], "folders": [],
                                         "qr": [], "code": "", "let_in": "", "paired": 0, "locked": True}
    assert screen.pairing.shown()["key"] == "" and screen.pairing.shown()["code"] == ""


def test_locked_the_files_page_can_be_opened_and_there_is_still_nothing_to_be_let_in_with(screen, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.emit("lock.state", **LOCKED)
    answered(screen)
    screen.bus.emit("files.opened")
    told = answered(screen, times=2)
    assert (told["qr"], told["code"], told["locked"]) == ([], "", True)
    assert screen.pairing.shown() == {"key": "", "code": "", "let_in": "", "paired": 0}


def test_opened_the_screen_is_told_the_documents_again_and_the_page_opened_anew_has_a_code(screen, data, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    screen.bus.emit("files.opened")
    answered(screen)
    screen.bus.emit("lock.state", **LOCKED)
    answered(screen, times=2)
    screen.bus.emit("lock.state", **OPENED)
    told = answered(screen, times=3)
    assert told["documents"] == [{"name": "notes.txt"}] and told["locked"] is False
    assert (told["qr"], told["code"]) == ([], ""), "what the page showed before she was locked is not good again"
    screen.bus.emit("files.opened")
    told = answered(screen, times=4)
    assert told["qr"] and len(told["code"]) == 6 and screen.pairing.take_code(told["code"])[0]


def test_what_the_lock_says_while_it_is_typed_at_is_not_a_new_answer_each_time(screen, monkeypatch, capsys):
    """The lock says how it stands with every digit typed and every sentence said."""
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.emit("lock.state", **LOCKED)
    answered(screen)
    for typed in ("That is not the passcode.", "", "I did not know that voice."):
        screen.bus.emit("lock.state", **{**LOCKED, "asked": True, "text": typed, "refused": bool(typed)})
    time.sleep(0.3)
    assert len(screen.said) == 1
    screen.bus.emit("lock.state", **OPENED)
    screen.bus.emit("lock.state", **OPENED)
    answered(screen, times=2)
    time.sleep(0.3)
    assert len(screen.said) == 2
    log = capsys.readouterr().out
    assert log.count("[upload] She is locked: no phone or computer is let in until she is opened\n") == 1
    assert log.count("[upload] She is open: a phone or computer can be let in at the screen again\n") == 1


def test_locked_nothing_is_removed_and_nobody_forgotten_at_the_screen_and_opened_both_are(screen, data, monkeypatch, capsys):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    screen.pairing.open()
    token = screen.pairing.take_key(screen.pairing.shown()["key"])
    screen.bus.emit("lock.state", **LOCKED)
    answered(screen)
    screen.bus.emit("files.remove", name="notes.txt")
    screen.bus.emit("files.forget")
    time.sleep(0.3)
    assert files_under(data / "input") == ["notes.txt"] and screen.pairing.knows(token)
    assert len(screen.said) == 1, "and the screen is told nothing new"
    log = capsys.readouterr().out
    assert "[upload] She is locked: no document is removed at the screen\n" in log
    assert "[upload] She is locked: no phone or computer is forgotten at the screen\n" in log

    screen.bus.emit("lock.state", **OPENED)
    answered(screen, times=2)
    screen.bus.emit("files.remove", name="notes.txt")
    assert answered(screen, times=3)["documents"] == [] and files_under(data / "input") == []
    screen.bus.emit("files.forget")
    assert answered(screen, times=4)["paired"] == 0 and not screen.pairing.knows(token)


def test_a_reset_forgets_every_phone_and_computer_though_she_is_locked(screen, data, capsys):
    """A reset is for whoever cannot open her (aura/boot/reset.py). It says "files.forget", which is
    not done while she is locked, erases data/ and says "reset.done". A phone that was still let in
    then would go on listing and sending documents on a device that was just erased."""
    for state in (LOCKED, OPENED):
        screen.bus.emit("lock.state", **OPENED)
        screen.pairing.open()
        token = screen.pairing.take_key(screen.pairing.shown()["key"])
        screen.bus.emit("lock.state", **state)
        screen.bus.emit("files.forget")
        assert screen.pairing.knows(token) == state["locked"]
        capsys.readouterr()
        screen.bus.emit("reset.done")
        assert not screen.pairing.knows(token)
        assert files_under(data) == [], "nothing is written for the reset to erase again"
        there_were = 1 if state["locked"] else 0
        assert f"[upload] A reset: every phone and computer is forgotten ({there_were})\n" in capsys.readouterr().out


def test_the_reset_says_when_it_has_erased_everything(upload):
    """What the page hears is the reset's own word, said after data/ is erased and before the app ends."""
    source = (REPO / "aura" / "device" / "upload.py").read_text()
    assert '    bus.on("reset.done", reset)\n' in source.split("def tell_the_screen(")[1].split("def start(")[0]
    reset = (REPO / "aura" / "boot" / "reset.py").read_text()
    erased, done, ends = (reset.index(said) for said in (
        "        erase(self._data_dir, self._settings)\n", '        bus.emit("reset.done")\n', "        self._restart()\n"))
    assert erased < done < ends


# --- while she is locked: what a browser is given ---------------------------------------

def test_locked_no_browser_is_let_in_by_the_code_or_the_qr_code_and_each_is_told_why(server, capsys):
    server.pairing.open()
    shown = server.pairing.shown()
    server.pairing.she_is_locked(True)

    status, headers, body = request(server, "GET", "/pair", password=None)
    assert status == 200 and b"Aura is locked." in body and b'name="code"' in body

    status, headers, body = request(server, "POST", "/pair", body=f"code={shown['code']}&room=1".encode(), password=None)
    assert status == 403 and "Set-Cookie" not in headers and b"Aura is locked." in body
    status, headers, body = request(server, "POST", "/pair", body=b"code=000000&room=1", password=None)
    assert status == 403 and "Set-Cookie" not in headers and b"Aura is locked." in body

    status, headers, body = request(server, "GET", "/p/" + shown["key"], password=None)
    assert status == 403 and "Set-Cookie" not in headers and b"Aura is locked." in body and b"Choose files" not in body

    status, headers, _body = request(server, "GET", "/documents", password=None, headers={"Sec-Fetch-Mode": "cors"})
    assert status == 401 and "Set-Cookie" not in headers
    assert server.pairing.shown()["paired"] == 0
    log = capsys.readouterr().out
    assert "was let in" not in log and "wrong code" not in log, "a code typed while she is locked is not a wrong one"


def test_locked_a_browser_that_was_let_in_before_goes_on_sending_listing_and_removing(server, data):
    """It was let in by somebody at the open device, and she is locked every time she has slept."""
    token = let_in_by_key(server)
    server.pairing.she_is_locked(True)
    status, headers, body = with_cookie(server, "GET", "/", token, origin=None)
    assert status == 200 and b"Choose files" in body and cookie_of(headers) == token
    assert with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello")[0] == 200
    assert (data / "input" / "notes.txt").read_bytes() == b"hello"
    assert json.loads(with_cookie(server, "GET", "/documents", token, origin=None)[2])["documents"][0]["name"] == "notes.txt"
    assert with_cookie(server, "POST", "/remove?name=notes.txt", token)[0] == 200
    assert files_under(data / "input") == []
    assert request(server, "GET", "/documents")[0] == 200, "and so does a script with the device's password"


def test_opened_a_browser_is_let_in_again_once_the_files_page_is_opened_anew(server):
    server.pairing.open()
    before = server.pairing.shown()
    server.pairing.she_is_locked(True)
    server.pairing.she_is_locked(False)
    status, _headers, body = request(server, "GET", "/pair", password=None)
    assert status == 200 and b"Aura is locked." not in body
    status, headers, body = request(server, "POST", "/pair", body=f"code={before['code']}&room=1".encode(), password=None)
    assert status == 403 and b"There is no code just now" in body
    assert request(server, "GET", "/p/" + before["key"], password=None)[0] == 403
    server.pairing.open()
    code = server.pairing.shown()["code"]
    status, headers, body = request(server, "POST", "/pair", body=f"code={code}&room=1".encode(), password=None)
    assert status == 200 and cookie_of(headers)


def test_the_app_tells_the_page_when_she_is_locked(upload):
    """`lock.state` is the lock's (aura/boot/lock.py), which is made before the boot; the page is started
    at boot.complete, before the lock is, so it hears the first one."""
    source = (REPO / "aura" / "device" / "upload.py").read_text()
    assert '    bus.on("lock.state", lock)\n' in source.split("def tell_the_screen(")[1].split("def start(")[0]
    assert 'bus.emit("lock.state", **said)' in (REPO / "aura" / "boot" / "lock.py").read_text()
    app = (REPO / "aura" / "aura.py").read_text()
    assert app.index("_start_upload(") < app.index("lock.start(speaker)")


# --- being let in at the screen ------------------------------------------------------
#
# The key and the code come from the server's pairing (aura/device/pairing.py,
# which test_pairing.py tests by itself); here it is what a browser is given
# for them over HTTPS, and what its cookie then opens.

def cookie_of(headers) -> str:
    """The token in an answer's Set-Cookie, with what the browser is told about it checked."""
    name_and_token, *rules = headers["Set-Cookie"].split("; ")
    assert rules == ["Max-Age=2592000", "Path=/", "Secure", "HttpOnly", "SameSite=Strict"], \
        "this page's alone; kept longer than any stay lasts, so that a browser whose stay is over is known for one"
    assert name_and_token.startswith("aura=")
    return name_and_token.removeprefix("aura=")


def with_cookie(server, method, path, token, body=None, origin="here", headers=None):
    """A request as a browser that was let in sends it: with its cookie, and saying which page sent it."""
    headers = {"Cookie": f"theme=dark; aura={token}", **(headers or {})}
    if origin == "here":
        origin = f"https://127.0.0.1:{server.server_address[1]}"
    if origin:
        headers["Origin"] = origin
    return request(server, method, path, body=body, password=None, headers=headers)


def let_in_by_key(server, address: str = "") -> str:
    """A phone is let in by the QR code. Each is another phone, at an address of its own, unless one is given."""
    server.phones = getattr(server, "phones", 0) + 1
    server.pairing.open()
    with from_address(server, address or f"192.168.1.{100 + server.phones}"):
        status, headers, _body = request(server, "GET", "/p/" + server.pairing.shown()["key"], password=None)
    assert status == 200
    return cookie_of(headers)


def test_the_address_in_the_qr_code_lets_the_first_browser_in_and_the_next_not(server, data):
    server.pairing.open()
    key = server.pairing.shown()["key"]
    status, headers, body = request(server, "GET", "/p/" + key, password=None)
    assert status == 200
    token = cookie_of(headers)
    assert b"location.replace('/#files')" in body, "it goes on to the page's files, and the key is not kept in the browser's history"
    assert headers["Cache-Control"] == "no-store" and headers["Referrer-Policy"] == "no-referrer"
    assert key.encode() not in body and token.encode() not in body

    status, headers, body = request(server, "GET", "/p/" + key, password=None)
    assert status == 403 and "Set-Cookie" not in headers
    assert b"That QR code has been used" in body and b"Choose files" not in body

    status, headers, body = with_cookie(server, "GET", "/", token, origin=None)
    assert status == 200 and b"Choose files" in body
    assert cookie_of(headers) == token, "given anew with the page"
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 200
    assert with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello")[0] == 200
    assert (data / "input" / "notes.txt").read_bytes() == b"hello"


@pytest.mark.parametrize("opened", [True, False])
def test_a_wrong_key_lets_nobody_in(server, opened):
    if opened:
        server.pairing.open()
    for given in ("", "AAAAAAAAAAAAAAAAAAAAAA", "../", "%00"):
        status, headers, body = request(server, "GET", "/p/" + given, password=None)
        assert status == 403 and "Set-Cookie" not in headers and b"Choose files" not in body


def test_the_page_that_asks_for_the_code_needs_nothing_and_gives_nothing_away(server):
    server.pairing.open()
    shown = server.pairing.shown()
    status, headers, body = request(server, "GET", "/pair", password=None)
    assert status == 200 and headers["Content-Type"].startswith("text/html")
    assert b'<form method="post" action="/pair">' in body and b'name="code"' in body
    # The script writes the six boxes into that one field. Connect stays quiet until all six
    # are typed. It asks the device one thing: whether this browser is let in already, by asking for the
    # page itself, which sends one that is not back here. (Any other address answers one that is not
    # let in with 401 and the browser's password box.)
    script = body[body.index(b"<script>"):body.index(b"</script>")]
    assert body.count(b"<script>") == 1 and b"XMLHttpRequest" not in script
    assert script.count(b"fetch(") == 1 and b'fetch("/", { redirect: "manual", cache: "no-store" })' in script
    assert b'if (r.ok) location.replace("/#files");' in script and b"/user" not in script and b"/documents" not in script
    status, headers, _nothing = request(server, "GET", "/", password=None, headers={"Sec-Fetch-Mode": "cors"})
    assert (status, headers["Location"]) == (303, "/pair") and "WWW-Authenticate" not in headers, "which is what it relies on"
    assert b"code.value.length === boxes.length" in script and b"go.disabled = !(on && full)" in script
    assert shown["code"].encode() not in body and shown["key"].encode() not in body and PASSWORD.encode() not in body
    assert b"__" not in body
    assert body.index(b'name="code"') < body.index(b"Room is secure") < body.index(b'name="room"')
    assert b'type="range"' in body and b'min="0"' in body and b'max="1"' in body and b'value="0"' in body
    assert body.count(b'class="box"') == 6 and b"<button disabled>Connect</button>" in body
    assert b".digits { display: none;" in body and b".digits.on { display: flex; }" in body
    assert b"(pointer: fine)" in body and b'class="switch"' in body


def test_the_code_is_taken_only_after_room_is_secure_has_been_slid_to_the_right(server):
    """The knob starts at the left. Until it is at the right the code stays, and nobody is let in."""
    server.pairing.open()
    code = server.pairing.shown()["code"]
    status, headers, body = request(server, "POST", "/pair", body=f"code={code}&room=0".encode(), password=None)
    assert status == 403 and "Set-Cookie" not in headers and b"Slide Room is secure to the right." in body
    assert server.pairing.shown()["code"] == code
    status, headers, body = request(server, "POST", "/pair", body=f"code={code}".encode(), password=None)
    assert status == 403 and "Set-Cookie" not in headers and server.pairing.shown()["code"] == code
    status, headers, body = request(server, "POST", "/pair", body=f"code={code}&room=1".encode(), password=None)
    assert status == 200 and b"location.replace('/#files')" in body and cookie_of(headers)


@pytest.mark.parametrize("typed", ["{code}", "{a} {b}", " {a}-{b} "])
def test_the_code_lets_a_computer_in_once(server, typed):
    server.pairing.open()
    code = server.pairing.shown()["code"]
    form = "code=" + typed.format(code=code, a=code[:3], b=code[3:]).replace(" ", "+") + "&room=1"
    status, headers, body = request(server, "POST", "/pair", body=form.encode(), password=None)
    assert status == 200 and b"location.replace('/#files')" in body
    token = cookie_of(headers)
    assert with_cookie(server, "GET", "/", token, origin=None)[0] == 200
    status, headers, body = request(server, "POST", "/pair", body=form.encode(), password=None)
    assert status == 403 and "Set-Cookie" not in headers and b"There is no code just now" in body


@pytest.mark.parametrize("form", [b"", b"code=", b"code=12345", b"code=abcdef", b"cod=418205", b"\xff\xfe", b"code=" + b"1" * 300])
def test_what_is_not_the_code_lets_nobody_in(server, form, capsys):
    server.pairing.open()
    status, headers, body = request(server, "POST", "/pair", body=form, password=None)
    assert status == 403 and "Set-Cookie" not in headers
    assert b"That is not the code on Aura&#x27;s screen." in body
    assert capsys.readouterr().out == "[upload] wrong code from 127.0.0.1\n", "who, and not what was typed"


def test_a_wrong_code_is_answered_slowly(server, upload, monkeypatch):
    monkeypatch.setattr(upload, "FAILED_LOGIN_DELAY_S", 0.4)
    server.pairing.open()
    started = time.monotonic()
    assert request(server, "POST", "/pair", body=b"code=", password=None)[0] == 403
    assert time.monotonic() - started >= 0.4


def test_after_five_wrong_codes_not_even_the_new_one_is_taken_at_once(server):
    server.pairing.open()
    for _ in range(5):
        assert request(server, "POST", "/pair", body=b"code=", password=None)[0] == 403
    status, headers, body = request(server, "POST", "/pair", body=b"code=" + server.pairing.shown()["code"].encode(),
                                    password=None)
    assert status == 429 and "Set-Cookie" not in headers and b"Too many wrong codes" in body


@pytest.mark.parametrize("cookie", ["aura=", "aura=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA", "other=1", "aura", ";;=;"])
def test_a_cookie_that_was_not_given_out_here_opens_nothing(server, cookie, tmp_path):
    status, _headers, body = request(server, "GET", "/", password=None, headers={"Cookie": cookie})
    assert status == 200 and b"Choose files" in body, "the page, which has nothing of the user's"
    assert request(server, "GET", "/documents", password=None, headers={"Cookie": cookie})[0] == 401
    assert request(server, "POST", "/upload?name=notes.txt", body=b"hello", password=None,
                   headers={"Cookie": cookie, "Origin": f"https://127.0.0.1:{server.server_address[1]}"})[0] == 401
    assert files_under(tmp_path) == []


def test_a_browser_that_was_forgotten_is_sent_to_the_page_that_asks_for_the_code(server):
    token = let_in_by_key(server)
    assert server.pairing.forget_all() == 1
    status, headers, _body = with_cookie(server, "GET", "/documents", token, origin=None)
    assert status == 401
    assert with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello")[0] == 401


def leave(server, token, **how):
    status, headers, body = with_cookie(server, "POST", "/leave", token, **how)
    return status, headers, json.loads(body)


def test_one_browser_is_let_out_at_its_own_word_and_the_others_stay(server, data, capfd):
    """The user, 14 December: "also need a sign out or exit button". The page asks POST /leave."""
    mine, other = let_in_by_key(server), let_in_by_key(server)
    assert server.pairing.shown()["paired"] == 2
    capfd.readouterr()

    status, headers, said = leave(server, mine)
    assert (status, said) == (200, {"ok": True})
    assert headers["Set-Cookie"] == "aura=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Strict", "the cookie is taken away"
    assert headers["Cache-Control"] == "no-store"
    assert server.pairing.shown()["paired"] == 1, "which is what the screen's files page is told"

    # It is let in again only at the screen: what it had opens nothing, though it be sent all the same.
    status, headers, _body = with_cookie(server, "GET", "/documents", mine, origin=None)
    assert status == 401
    assert with_cookie(server, "GET", "/pair", mine, origin=None)[0] == 200, "the page that asks for the code"
    assert with_cookie(server, "POST", "/upload?name=notes.txt", mine, body=b"hello")[0] == 401
    assert leave(server, mine)[0] == 401, "out twice: the second is nobody's"
    assert with_cookie(server, "GET", "/", other, origin=None)[0] == 200 and server.pairing.shown()["paired"] == 1
    log = capfd.readouterr()
    assert log.out == "[upload] 127.0.0.1 was let out at its own word\n", "once, with the address and nothing of the token"
    assert mine not in log.out + log.err and other not in log.out + log.err


def test_leaving_is_allowed_while_she_is_locked(server):
    token = let_in_by_key(server)
    server.pairing.she_is_locked(True)
    assert leave(server, token)[0] == 200 and server.pairing.shown()["paired"] == 0
    status, _headers, body = with_cookie(server, "GET", "/pair", token, origin=None)
    assert status == 200 and b"locked" in body, "and the page it is sent to says why it asks for no code"


@pytest.mark.parametrize("origin", ["https://evil.example", "http://127.0.0.1", None])
def test_another_sites_page_cannot_have_a_browser_let_out(server, origin):
    token = let_in_by_key(server)
    status, headers, _said = leave(server, token, origin=origin)
    assert status == 403 and "Set-Cookie" not in headers
    assert with_cookie(server, "GET", "/", token, origin=None)[0] == 200 and server.pairing.shown()["paired"] == 1


def test_following_a_link_lets_nobody_out(server):
    token = let_in_by_key(server)
    status, headers, _body = with_cookie(server, "GET", "/leave", token, origin=None)
    assert status == 404 and "Set-Cookie" not in headers
    assert with_cookie(server, "GET", "/", token, origin=None)[0] == 200


def test_what_was_never_let_in_at_the_screen_has_nothing_to_leave(server, capfd):
    token = let_in_by_key(server)
    capfd.readouterr()
    assert request(server, "POST", "/leave", password=None)[0] == 401, "as for anything else"
    status, headers, body = request(server, "POST", "/leave")       # a script, with the password
    assert (status, json.loads(body)) == (400, {"error": "not let in at the screen"}) and "Set-Cookie" not in headers
    assert server.pairing.shown()["paired"] == 1 and with_cookie(server, "GET", "/", token, origin=None)[0] == 200
    assert capfd.readouterr().out == ""


def test_a_browser_that_is_let_in_is_not_asked_for_the_code(server):
    """The user, 14 December, at the Orin NX: "why does file sscreen on puck say 2 phones and computers can send
    docuemnts? I've oly logged in once with mac". His Mac was let in by the code twice, 26 minutes apart, and
    had sent 22 files between. The code is typed at /pair, which is then what a browser has in its history;
    asked for again, /pair showed the boxes to a browser whose cookie was good."""
    token = let_in_by_key(server)
    status, headers, body = with_cookie(server, "GET", "/pair", token, origin=None)
    assert (status, headers["Location"], body) == (303, "/", b"") and "Set-Cookie" not in headers
    assert request(server, "GET", "/pair", password=None)[0] == 200, "one that is not let in is asked"
    assert request(server, "GET", "/pair", password=None, headers={"Cookie": "aura=" + "A" * 43})[0] == 200
    assert request(server, "GET", "/pair")[0] == 200, "and the password is not what lets a browser in"


@pytest.mark.parametrize("how", ["the code", "the QR code"])
def test_a_browser_let_in_again_while_it_has_its_cookie_counts_once(server, data, capfd, how):
    """A page that asks for the code and was still open, or the QR code scanned a second time."""
    first, other = let_in_by_key(server), let_in_by_key(server)
    capfd.readouterr()
    server.pairing.open()
    shown = server.pairing.shown()
    cookie = {"Cookie": f"theme=dark; aura={first}"}
    if how == "the code":
        status, headers, _body = request(server, "POST", "/pair", body=f"code={shown['code']}&room=1".encode(),
                                         password=None, headers=cookie)
    else:
        status, headers, _body = request(server, "GET", "/p/" + shown["key"], password=None, headers=cookie)
    second = cookie_of(headers)
    assert status == 200 and second != first
    assert server.pairing.shown()["paired"] == 2, "it and the other, where there would have been three"
    assert with_cookie(server, "GET", "/", second, origin=None)[0] == 200
    assert with_cookie(server, "GET", "/", other, origin=None)[0] == 200
    assert with_cookie(server, "GET", "/documents", first, origin=None)[0] == 401, "the stay before is ended"
    log = capfd.readouterr()
    assert log.out == (f"[upload] 127.0.0.1 was let in by {how} on the screen\n"
                       "[upload] 127.0.0.1 had been let in before, and counts once\n")
    for token in (first, second, other):
        assert token not in log.out + log.err


def test_a_cookie_nobody_gave_out_ends_no_stay_when_a_browser_is_let_in(server, capfd):
    """Neither does one that is not let in, and whoever is not let in takes nobody's place."""
    other = let_in_by_key(server)
    capfd.readouterr()
    server.pairing.open()
    code = server.pairing.shown()["code"]
    for form in (b"code=", f"code={code}&room=0".encode()):
        assert request(server, "POST", "/pair", body=form, password=None, headers={"Cookie": f"aura={other}"})[0] == 403
    assert server.pairing.shown()["paired"] == 1 and with_cookie(server, "GET", "/", other, origin=None)[0] == 200
    capfd.readouterr()
    status, headers, _body = request(server, "POST", "/pair", body=f"code={code}&room=1".encode(), password=None,
                                     headers={"Cookie": "aura=" + "A" * 43})
    assert status == 200 and cookie_of(headers) and server.pairing.shown()["paired"] == 2
    assert capfd.readouterr().out == "[upload] 127.0.0.1 was let in by the code on the screen\n"


# --- a stay ends by itself ----------------------------------------------------------
#
# The user, 15 December: "computer document dashboard stayed up overnight, I can still access it, see
# documents etc. this needs to be secure. whether computer or phone, file upload dashboard needs to timeout
# and exit back to screen requesting code". A browser was let in for thirty days from its last use.

MINUTE, HOUR = 60, 3600


class Timer:
    def __init__(self):
        self.now = 5000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def timer(server):
    """The server's pairing counts with a clock the test puts on."""
    from device.pairing import Pairing
    told = Timer()
    server.pairing = Pairing(timer=told)
    return told


def let_in_by_code(server, cookie: str = "") -> str:
    """A computer is let in by the six digits, from this machine's own address."""
    server.pairing.open()
    status, headers, _body = request(server, "POST", "/pair", body=f"code={server.pairing.shown()['code']}&room=1".encode(),
                                     password=None, headers={"Cookie": cookie} if cookie else None)
    assert status == 200
    return cookie_of(headers)


@pytest.mark.parametrize("let_in", [let_in_by_key, let_in_by_code], ids=["a phone, by the QR code", "a computer, by the code"])
def test_a_quarter_of_an_hour_after_the_last_thing_done_the_browser_is_asked_for_the_code_again(server, timer, data, capfd, let_in):
    token = let_in(server)
    server.pairing.close()
    assert with_cookie(server, "GET", "/", token, origin=None)[0] == 200
    timer.now += 15 * MINUTE - 1
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 200, "a second short of it"
    timer.now += 1
    capfd.readouterr()

    status, headers, body = with_cookie(server, "GET", "/documents", token, origin=None)
    assert status == 401, "the documents ask for the code again"
    status, _headers, body = with_cookie(server, "GET", "/pair", token, origin=None)
    assert status == 200 and b'name="code"' in body and b"Choose files" not in body
    for method, path in (("GET", "/documents"), ("GET", "/user"), ("POST", "/upload?name=notes.txt"), ("POST", "/user"),
                         ("POST", "/remove?name=notes.txt"), ("POST", "/leave")):
        status, headers, body = with_cookie(server, method, path, token, body=b"{}" if method == "POST" else None)
        assert (status, json.loads(body)) == (401, {"error": "not let in any more"}), path
        assert "WWW-Authenticate" not in headers, "or the browser would put up its own box for the password"
    assert files_under(data / "input") == []
    assert server.pairing.shown()["paired"] == 0, "and the screen's files page counts it no longer"
    log = capfd.readouterr().out
    assert log.endswith(" has to be let in anew: nothing was done from it for 15 minutes\n") and log.count("\n") == 1
    assert token not in log


def test_what_the_page_asks_by_itself_keeps_no_stay_alive(server, timer):
    """How far the documents are, the name, and whether it is still let in: a page left open asks these with
    nobody at it. Neither do the two addresses that only send a browser on to the page."""
    token = let_in_by_code(server)
    for minutes in (5, 5, 4):
        timer.now += minutes * MINUTE
        for path in ("/documents", "/user", "/stay", "/kit/mark.png"):
            assert with_cookie(server, "GET", path, token, origin=None)[0] == 200, path
        for path in ("/pair", "/login"):
            status, headers, _body = with_cookie(server, "GET", path, token, origin=None)
            assert (status, headers["Location"]) == (303, "/"), path
    timer.now += MINUTE
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 401
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 401


@pytest.mark.parametrize("method,path,body", [("GET", "/", None), ("POST", "/upload?name=notes.txt", b"hello"),
                                              ("POST", "/user", b'{"name": "Elena Marsh"}'), ("POST", "/remove?name=notes.txt", None)])
def test_each_thing_done_on_the_page_begins_the_quarter_of_an_hour_again(server, timer, data, method, path, body):
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    token = let_in_by_code(server)
    timer.now += 14 * MINUTE
    assert with_cookie(server, method, path, token, body=body, origin="here" if method == "POST" else None)[0] == 200
    timer.now += 14 * MINUTE
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 200, "28 minutes after it was let in"
    timer.now += MINUTE
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 401


def test_what_another_sites_page_sends_is_nothing_done_with_a_stay(server, timer, data):
    """Refused, as it was; and it does not lengthen the stay of the browser it was sent from."""
    token = let_in_by_code(server)
    timer.now += 14 * MINUTE
    assert with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello", origin="https://evil.example")[0] == 403
    timer.now += MINUTE
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 401
    assert files_under(data / "input") == []


def test_two_hours_after_it_was_let_in_a_browser_is_asked_for_the_code_whatever_it_did(server, timer):
    token = let_in_by_code(server)
    for _ in range(11):
        timer.now += 10 * MINUTE
        assert with_cookie(server, "GET", "/", token, origin=None)[0] == 200
    timer.now += 10 * MINUTE - 1
    assert with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello")[0] == 200
    timer.now += 1
    assert with_cookie(server, "POST", "/upload?name=other.txt", token, body=b"hello")[0] == 401
    status, headers, _body = with_cookie(server, "GET", "/documents", token, origin=None)
    assert status == 401


def test_a_browser_whose_stay_is_over_is_let_in_again_at_the_screen_and_only_there(server, timer):
    token = let_in_by_code(server)
    timer.now += 15 * MINUTE
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 401
    again = let_in_by_code(server, cookie=f"aura={token}")
    assert again != token and with_cookie(server, "GET", "/", again, origin=None)[0] == 200
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 401, "what it had opens nothing, ever"
    assert server.pairing.shown()["paired"] == 1


def test_the_browsers_own_box_for_the_password_comes_only_where_it_is_asked_for(server, timer):
    """A cookie whose stay is over tells the device that this is a browser: the box is at /login, as it was."""
    token = let_in_by_code(server)
    timer.now += 15 * MINUTE
    status, headers, body = with_cookie(server, "GET", "/login", token, origin=None)
    assert (status, json.loads(body)) == (401, {"error": "password required"})
    assert headers["WWW-Authenticate"] == 'Basic realm="Aura", charset="UTF-8"'
    # What shows no cookie is asked for the password, as it was: a script that forgot it.
    status, headers, _body = request(server, "GET", "/documents", password=None)
    assert status == 401 and "WWW-Authenticate" in headers
    # And the password is taken with a cookie that is worth nothing beside it.
    assert request(server, "GET", "/documents", headers={"Cookie": f"aura={token}"})[0] == 200
    status, headers, body = request(server, "GET", "/documents", password="wrong-horse-battery", headers={"Cookie": f"aura={token}"})
    assert (status, json.loads(body)) == (401, {"error": "password required"}) and "WWW-Authenticate" in headers


def stay(server, **how):
    status, headers, body = request(server, "GET", "/stay", **how)
    assert status == 200 and headers["Cache-Control"] == "no-store"
    assert "WWW-Authenticate" not in headers and "Set-Cookie" not in headers
    return json.loads(body)


def test_a_page_is_told_whether_it_is_still_let_in_and_for_how_long(server, timer, upload, monkeypatch, capfd):
    """`GET /stay`, which the page asks every half minute. It needs nothing, and is nothing done."""
    assert stay(server, password=None) == {"let_in": False}
    assert stay(server, password=None, headers={"Cookie": "aura=" + "A" * 43}) == {"let_in": False}
    token = let_in_by_code(server)
    mine = {"password": None, "headers": {"Cookie": f"theme=dark; aura={token}"}}
    assert stay(server, **mine) == {"let_in": True, "ends_in": 900}
    timer.now += 5 * MINUTE
    assert stay(server, **mine) == {"let_in": True, "ends_in": 600}
    assert stay(server, **mine) == {"let_in": True, "ends_in": 600}, "asking did not begin it again"
    assert with_cookie(server, "GET", "/", token, origin=None)[0] == 200
    assert stay(server, **mine) == {"let_in": True, "ends_in": 900}
    for _ in range(10):
        timer.now += 10 * MINUTE
        assert with_cookie(server, "GET", "/", token, origin=None)[0] == 200
    timer.now += 5 * MINUTE
    assert with_cookie(server, "GET", "/", token, origin=None)[0] == 200, "an hour and fifty minutes after it was let in"
    assert stay(server, **mine) == {"let_in": True, "ends_in": 600}, "the two hours, which nothing done puts off"
    timer.now += 10 * MINUTE
    assert stay(server, **mine) == {"let_in": False}
    # A browser that came with the password has no stay, and none that ends.
    assert stay(server) == {"let_in": True}
    slept = []
    monkeypatch.setattr(upload, "FAILED_LOGIN_DELAY_S", 0.25)
    monkeypatch.setattr(upload.time, "sleep", slept.append)
    capfd.readouterr()
    assert stay(server, password="wrong-horse-battery") == {"let_in": False}
    assert slept == [0.25], "a password is not guessed faster here than anywhere else"
    assert capfd.readouterr().out == "[upload] wrong password from 127.0.0.1\n"


def test_the_page_asks_whether_it_is_still_let_in_and_asks_for_the_code_when_it_is_not(upload):
    """The script, by its words; tests/aura/test_upload_page_in_a_browser.py runs it. Since 1 January the page
    stays where it is: Files and Reports ask for the room and the code in the documents' place, and the chat,
    which her passcode opened, is as it was."""
    page = upload.page_html()
    assert upload.STAY_ASKED_EVERY_MS == 30000
    assert "__STAY" not in page and "setInterval(stillLetIn, 30000);" in page
    asks = page[page.index("async function stillLetIn()"):page.index("setInterval(stillLetIn")]
    assert "fetch(location.origin + '/stay', { cache: 'no-store' })" in asks
    assert "if (!entered) return;" in asks, "nothing is asked of her documents before her passcode is given"
    assert "if (filesIn === null && shown().chat) return;" in asks, "nor before Files or Reports is opened"
    assert "const holds = stay.let_in !== false;\n  if (holds === filesIn || !entered) return;\n" in asks
    # A stay that held and is over: the page anew, so that nothing of the documents is left in it. Not gone anywhere else.
    assert "if (filesIn === true) {\n    try { if (chatLine.value) sessionStorage.setItem(WRITTEN, chatLine.value); } catch(e) {}\n    location.reload();\n    return;\n  }" in asks
    assert "filesIn = holds;\n  if (holds) docsBegin();\n  showView();" in asks
    assert "location.replace" not in asks and "onlyChat" not in page and "chatAlone" not in page
    assert "catch(e) {\n    return;" in asks, "a puck that is not reached ends nothing"
    assert "document.addEventListener('visibilitychange', () => { if (!document.hidden) stillLetIn(); });" in page
    assert "window.addEventListener('pageshow', stillLetIn);" in page
    assert "/stay" not in upload.pair_html(), "the page that asks for the code has no stay to ask after"


# --- an address on the network counts once --------------------------------------------

def test_one_computer_let_in_twice_without_its_cookie_counts_once(server, capfd):
    """The user at the Orin NX, 15 December: the files page said "2 phones and computers can send documents",
    and only his Mac ever had. It was let in at 15:58 on the 14th and again at 16:24, at the same address:
    between the two he gave the device a name, and a browser asked for the device by another name shows no
    cookie. So does another browser on the same computer, and a private window."""
    first = let_in_by_code(server)
    capfd.readouterr()
    second = let_in_by_code(server)
    assert second != first
    assert server.pairing.shown()["paired"] == 1
    assert with_cookie(server, "GET", "/", second, origin=None)[0] == 200
    assert with_cookie(server, "GET", "/documents", first, origin=None)[0] == 401, "the stay before is the one that ended"
    log = capfd.readouterr()
    assert log.out == ("[upload] 127.0.0.1 was let in by the code on the screen\n"
                       "[upload] 127.0.0.1 had been let in before, and counts once\n")
    assert first not in log.out + log.err and second not in log.out + log.err


def test_a_second_phone_is_counted_beside_the_computer_and_each_again_takes_its_own_place(server):
    computer = let_in_by_code(server)
    phone = let_in_by_key(server, "192.168.1.31")
    assert server.pairing.shown()["paired"] == 2
    phone_again = let_in_by_key(server, "192.168.1.31")
    assert server.pairing.shown()["paired"] == 2
    assert with_cookie(server, "GET", "/", computer, origin=None)[0] == 200
    assert with_cookie(server, "GET", "/documents", phone, origin=None)[0] == 401
    assert with_cookie(server, "GET", "/", phone_again, origin=None)[0] == 200
    another = let_in_by_key(server, "192.168.1.44")
    assert server.pairing.shown()["paired"] == 3 and with_cookie(server, "GET", "/", another, origin=None)[0] == 200


def test_which_phone_or_computer_asks_is_the_connections_address_and_nothing_a_request_says(server, upload, monkeypatch):
    """A request can say anything of where it comes from. What it says makes nobody a second computer,
    and ends nobody's stay."""
    monkeypatch.setattr(upload._Handler, "_peer", upload.peer_as_it_is)
    source = ast.parse((REPO / "aura" / "device" / "upload.py").read_text())
    peer = next(node for node in ast.walk(source) if isinstance(node, ast.FunctionDef) and node.name == "_peer")
    assert ast.unparse(peer.body[-1]) == "return self.client_address[0]"
    server.pairing.open()
    says = {"X-Forwarded-For": "192.168.1.31", "Forwarded": "for=192.168.1.31", "X-Real-IP": "192.168.1.31",
            "Client-IP": "192.168.1.31", "Via": "1.1 192.168.1.31"}
    first = cookie_of(request(server, "POST", "/pair", body=f"code={server.pairing.shown()['code']}&room=1".encode(),
                              password=None)[1])
    server.pairing.open()
    second = cookie_of(request(server, "POST", "/pair", body=f"code={server.pairing.shown()['code']}&room=1".encode(),
                               password=None, headers=says)[1])
    assert server.pairing.shown()["paired"] == 1, "both came from this machine"
    assert with_cookie(server, "GET", "/documents", first, origin=None)[0] == 401 and with_cookie(server, "GET", "/documents", second, origin=None)[0] == 200


def test_two_addresses_are_two_phones_or_computers(server, upload, monkeypatch):
    """With connections that do come from two addresses, which a Linux machine has (127.0.0.1 and 127.0.0.2)."""
    monkeypatch.setattr(upload._Handler, "_peer", upload.peer_as_it_is)
    rules = ssl.create_default_context(cafile=server.certificate)
    rules.check_hostname = False

    def let_in_from(address: str) -> str:
        server.pairing.open()
        connection = http.client.HTTPSConnection("127.0.0.1", server.server_address[1], timeout=10, context=rules,
                                                 source_address=(address, 0))
        try:
            connection.request("GET", "/p/" + server.pairing.shown()["key"])
            response = connection.getresponse()
            response.read()
            assert response.status == 200
            return cookie_of(dict(response.getheaders()))
        finally:
            connection.close()

    try:
        other = let_in_from("127.0.0.2")
    except OSError:
        pytest.skip("this machine has no second address of its own (a Mac has 127.0.0.1 alone)")
    mine = let_in_from("127.0.0.1")
    assert server.pairing.shown()["paired"] == 2
    again = let_in_from("127.0.0.2")
    assert server.pairing.shown()["paired"] == 2
    assert [with_cookie(server, "GET", "/documents", token, origin=None)[0] for token in (other, mine, again)] == [401, 200, 200]


def test_when_the_files_page_has_closed_what_was_let_in_keeps_the_page_and_nothing_else_gets_in(server, data):
    """Closing the files page ends the key and the code, not what they let in: that holds until its stay
    is over, or until it is forgotten at the screen."""
    server.pairing.open()
    key, code = server.pairing.shown()["key"], server.pairing.shown()["code"]
    status, headers, _body = request(server, "POST", "/pair", body=f"code={code}&room=1".encode(), password=None)
    assert status == 200
    token = cookie_of(headers)
    server.pairing.close()

    status, _headers, body = with_cookie(server, "GET", "/", token, origin=None)
    assert status == 200 and b"Choose files" in body
    assert with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello")[0] == 200
    assert (data / "input" / "notes.txt").read_bytes() == b"hello"

    # Another browser, with what the screen showed a moment ago, and with nothing.
    status, headers, body = request(server, "GET", "/p/" + key, password=None)
    assert status == 403 and "Set-Cookie" not in headers and b"Choose files" not in body
    status, headers, body = request(server, "POST", "/pair", body=f"code={code}".encode(), password=None)
    assert status == 403 and "Set-Cookie" not in headers and b"There is no code just now" in body
    status, headers, _body = request(server, "GET", "/documents", password=None, headers={"Sec-Fetch-Mode": "cors"})
    assert status == 401
    for method, path in (("GET", "/documents"), ("GET", "/user"), ("POST", "/upload?name=other.txt"), ("POST", "/user"),
                         ("POST", "/remove?name=notes.txt")):
        assert request(server, method, path, body=b"{}" if method == "POST" else None, password=None)[0] == 401, path
    assert files_under(data / "input") == ["notes.txt"]


@pytest.mark.parametrize("origin", [None, "https://evil.example", "null", "http://127.0.0.1:{port}", "https://127.0.0.1",
                                    "https://127.0.0.1:{port}.evil.example"])
def test_with_a_cookie_a_request_that_changes_something_must_come_from_the_page_itself(server, data, origin):
    """Another site's page, open in a browser that was let in, can have that
    browser send this device a request, cookie and all. The browser says
    which page it was."""
    token = let_in_by_key(server)
    origin = origin and origin.format(port=server.server_address[1])
    status, _headers, body = with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello", origin=origin)
    assert (status, json.loads(body)) == (403, {"error": "not sent from this page"})
    status, _headers, body = with_cookie(server, "POST", "/user", token, body=b'{"name": "Mallory"}', origin=origin)
    assert status == 403
    assert files_under(data / "input") == [] and server.settings.active_user_name is None


def test_the_page_itself_is_taken_whatever_the_case_of_its_name(server, data):
    token = let_in_by_key(server)
    port = server.server_address[1]
    status, _headers, _body = with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello",
                                          origin=f"https://AURA-k7m2.local:{port}", headers={"Host": f"aura-K7M2.local:{port}"})
    assert status == 200 and files_under(data / "input") == ["notes.txt"]


def test_with_the_password_a_request_from_another_sites_page_is_refused_too(server, data):
    """A browser that was given the password at /login sends it with every request, as it does a cookie."""
    status, _headers, _body = request(server, "POST", "/upload?name=notes.txt", body=b"hello",
                                      headers={"Origin": "https://evil.example"})
    assert status == 403 and files_under(data / "input") == []
    assert request(server, "POST", "/upload?name=notes.txt", body=b"hello")[0] == 200, "a script says nothing, and has the password"


def test_a_key_asked_for_without_tls_is_dead(server):
    """It crossed the network for anybody to read."""
    server.pairing.open()
    key = server.pairing.shown()["key"]
    port = server.server_address[1]
    answer = unencrypted_request(server, f"GET /p/{key} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
    assert answer.startswith(b"HTTP/1.1 301 ") and b"Set-Cookie" not in answer
    assert server.pairing.shown()["key"] == ""
    assert request(server, "GET", "/p/" + key, password=None)[0] == 403
    assert server.pairing.shown()["code"], "the code was not said, and is still good"


def test_what_was_let_in_is_kept_in_no_file(server, data):
    """In the app's memory alone (device/pairing.py): no stay is there after a start of the app."""
    token = let_in_by_key(server)
    assert with_cookie(server, "POST", "/upload?name=notes.txt", token, body=b"hello")[0] == 200
    assert files_under(data) == ["input/notes.txt"]


def test_the_file_of_before_is_removed_when_the_app_starts(upload):
    source = (REPO / "aura" / "device" / "upload.py").read_text()
    assert "    pairing = Pairing(SESSIONS_FILE)\n" in source, "which removes it (tests/aura/test_pairing.py)"
    assert upload.SESSIONS_FILE.name == "upload_sessions.json", "the name the app of before wrote, and the reset erases"


def test_the_log_says_what_was_let_in_and_never_what_with(server, capfd):
    server.pairing.open()
    shown = server.pairing.shown()
    port = server.server_address[1]
    with from_address(server, "192.168.1.31"):          # a phone, and after it a computer
        by_key = cookie_of(request(server, "GET", "/p/" + shown["key"], password=None)[1])
    request(server, "POST", "/pair", body=b"code=000000" if shown["code"] != "000000" else b"code=111111", password=None)
    by_code = cookie_of(request(server, "POST", "/pair", body=b"code=" + shown["code"].encode() + b"&room=1", password=None)[1])
    with_cookie(server, "GET", "/", by_key, origin=None)
    with_cookie(server, "POST", "/upload?name=notes.txt", by_code, body=b"hello", origin="https://evil.example")
    request(server, "GET", "/p/" + shown["key"], password=None)
    unencrypted_request(server, f"GET /p/{shown['key']} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n\r\n".encode())
    log = capfd.readouterr()
    assert log.out == ("[upload] 127.0.0.1 was let in by the QR code on the screen\n"
                       "[upload] wrong code from 127.0.0.1\n"
                       "[upload] 127.0.0.1 was let in by the code on the screen\n"
                       "[upload] 127.0.0.1 asked without https and was sent on to it\n")
    for secret in (shown["key"], shown["code"], by_key, by_code, PASSWORD):
        assert secret not in log.out + log.err


def test_the_password_and_what_was_let_in_can_never_be_committed():
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout")
    assert subprocess.run(["git", "check-ignore", "-q", "data/upload_sessions.json"], cwd=REPO).returncode == 0


# --- what the screen's files page is told to let a browser in with ------------------------

def test_while_the_files_page_is_open_the_screen_is_told_a_qr_code_and_six_digits(screen, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.emit("files.opened")
    told = answered(screen)
    key = screen.pairing.shown()["key"]
    from device import qr
    assert told["qr"] == qr.modules("https://192.168.1.20:8080/p/" + key), "the address a phone's camera opens"
    assert told["code"] == screen.pairing.shown()["code"] and len(told["code"]) == 6
    assert (told["let_in"], told["paired"]) == ("", 0)

    screen.bus.emit("files.closed")
    told = asks_again(screen)
    assert (told["qr"], told["code"]) == ([], ""), "closed, there is nothing to be let in with"
    assert screen.pairing.take_key(key) == ""


def test_the_screen_is_told_when_a_phone_was_let_in_and_its_qr_code_is_gone(screen, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.emit("files.opened")
    answered(screen)
    assert screen.pairing.take_key(screen.pairing.shown()["key"])
    told = asks_again(screen)
    assert (told["qr"], told["let_in"], told["paired"]) == ([], "phone", 1)
    assert told["code"], "a computer can still be let in"


def test_a_page_opened_while_an_answer_is_worked_out_gets_its_qr_code_in_the_answer_after(screen, monkeypatch):
    """Not two seconds later, when the page asks again: the answer under way may have been begun before
    there was a key."""
    def slow():
        time.sleep(0.3)
        return "192.168.1.20"

    monkeypatch.setattr(screen.upload, "own_address", slow)
    screen.bus.emit("files.look")
    time.sleep(0.1)
    screen.bus.emit("files.opened")             # while the first is at work
    screen.bus.emit("files.look")
    answered(screen, times=2)
    time.sleep(0.5)
    assert len(screen.said) == 2, "one more, not one for every question"
    first, second = screen.said
    assert first["qr"] in ([], second["qr"]), "the first may have it or not"
    assert second["qr"] and second["code"] == screen.pairing.shown()["code"]


def test_on_no_network_there_is_no_qr_code(screen, monkeypatch):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "")
    screen.bus.emit("files.opened")
    assert answered(screen)["qr"] == []


def test_forgetting_at_the_screen_takes_every_phone_and_computer_away(screen, monkeypatch, capsys):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.pairing.open()
    token = screen.pairing.take_key(screen.pairing.shown()["key"])
    screen.bus.emit("files.forget")
    assert answered(screen)["paired"] == 0, "and the screen is told at once"
    assert not screen.pairing.knows(token)
    assert "[upload] Every phone and computer was forgotten at the screen (1)\n" in capsys.readouterr().out


def test_a_document_removed_at_the_screen_is_deleted_and_the_screen_is_told_the_rest(screen, data, monkeypatch, capsys):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    (data / "input" / "Lisbon trip.txt").write_text("The flight leaves at seven.")
    screen.bus.emit("files.remove", name="Lisbon trip.txt")
    assert answered(screen)["documents"] == [{"name": "notes.txt"}], "and the screen is told at once"
    assert files_under(data / "input") == ["notes.txt"]
    assert "[upload] Lisbon trip.txt was removed at the screen\n" in capsys.readouterr().out


def test_the_screen_is_not_kept_waiting_while_a_document_is_deleted(screen, data, monkeypatch):
    """Whatever hears the screen is run between two frames."""
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    delete = Path.unlink

    def slowly(self, *args, **kwargs):
        time.sleep(0.4)
        return delete(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", slowly)
    began = time.monotonic()
    screen.bus.emit("files.remove", name="notes.txt")
    assert time.monotonic() - began < 0.2
    assert answered(screen)["documents"] == [] and files_under(data / "input") == []


@pytest.mark.parametrize("name", ["other.txt", "", "../upload_sessions.json", "../input/notes.txt", ".hidden.txt", None, 7,
                                  ["notes.txt"]])
def test_what_is_not_a_document_is_not_removed_at_the_screen(screen, data, monkeypatch, capsys, name):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    (data / "input" / "notes.txt").write_text("The plumber is Dev Okafor.")
    (data / "input" / ".hidden.txt").write_text("not a document")
    screen.pairing.open()
    screen.pairing.take_key(screen.pairing.shown()["key"])
    before = files_under(data)
    screen.bus.emit("files.remove", name=name)
    assert answered(screen)["documents"] == [{"name": "notes.txt"}], "the screen is told what there is"
    assert files_under(data) == before
    log = capsys.readouterr().out
    assert ("[upload] other.txt was not removed at the screen: there is no such document\n" in log if name == "other.txt"
            else "[upload] The screen asked for a document to be removed by a name no document can have\n" in log)


def test_neither_the_key_nor_the_code_is_in_the_log_when_the_screen_is_told(screen, monkeypatch, capsys):
    monkeypatch.setattr(screen.upload, "own_address", lambda: "192.168.1.20")
    screen.bus.on("files.listed", lambda **about: 1 / 0)       # a listener that fails: the bus prints the error
    screen.bus.emit("files.opened")
    answered(screen)
    time.sleep(0.1)
    shown = screen.pairing.shown()
    log = capsys.readouterr().out
    assert shown["key"] and shown["key"] not in log and shown["code"] not in log


def test_the_qr_code_of_an_address_is_33_modules_a_side_with_its_three_corner_marks(upload):
    """Not read back here (nothing on this machine reads one): its size, which
    the screen is laid out for, and the marks a camera finds it by."""
    from device import qr
    rows = qr.modules("https://192.168.100.200:8080/p/" + "A" * 22)       # the longest address there is
    assert len(rows) == 33 and all(len(row) == 33 and set(row) <= {"0", "1"} for row in rows)
    mark = ["1111111", "1000001", "1011101", "1011101", "1011101", "1000001", "1111111"]
    assert [row[:7] for row in rows[:7]] == mark
    assert [row[-7:] for row in rows[:7]] == mark
    assert [row[:7] for row in rows[-7:]] == mark
    assert [row[-7:] for row in rows[-7:]] != mark
    assert qr.modules("https://192.168.100.200:8080/p/" + "B" * 22) != rows


# --- the look: the page is drawn as the device's screen is ----------------------------

KIT = REPO / "aura" / "screen" / "AuraKit"


def the_screens(file: str, name: str) -> str:
    """What one of the screen's files gives a property: a colour, or the list of them."""
    found = re.search(rf"property \w+ {name}: (.+?)(?:\s+//.*)?$", (REPO / "aura" / "screen" / file).read_text(), re.M)
    assert found, f"{file} has no {name}"
    return found.group(1)


def test_a_document_is_said_to_be_what_the_screens_files_page_says_it_is(upload, monkeypatch):
    """Somebody with the phone in one hand and the device before them reads the
    same words on both."""
    monkeypatch.syspath_prepend(str(REPO / "aura" / "screen"))
    import face                 # the module alone: the package's other modules need Qt
    page = upload.page_html()
    assert f"'{face.as_the_page_says({'name': 'a.pdf', 'passages': 3})['says']}'" in page
    assert f"'{face.as_the_page_says({'name': 'a.pdf'})['says']}'" in page
    refused = face.as_the_page_says({"name": "a.pdf", "error": "there is no text in it"})["says"]
    assert refused == "Cannot be used: there is no text in it" and "'Cannot be used: ' + d.error" in page
    files_page = (REPO / "aura" / "screen" / "FilesPage.qml").read_text()
    for words, on_the_page in (("Send documents", "<h1>Send documents</h1>"), ("Files", '<h2 id="here">Files</h2>'),
                               ("No documents yet", "none.textContent = here === '' ? 'No documents yet' :")):
        assert f'"{words}"' in files_page and on_the_page in page, words


def test_both_pages_have_the_screens_colours(upload):
    """AuraVision's, as its website has them and as the screen has them (Look.qml): a near-black ground,
    warm off-white ink, and the ember as the one light."""
    ring = json.loads(the_screens("AuraKit/Halo.qml", "colours"))
    look = {name: json.loads(the_screens("AuraKit/Look.qml", name))
            for name in ("ink", "dim", "light", "dark", "warm", "groundBottom")}
    assert look == {"ink": "#ece6de", "dim": "#a79f93", "light": "#f2a25c", "dark": "#171007", "warm": "#ff8a70",
                    "groundBottom": "#08070a"}, "the website's own, but for what went wrong"
    assert look["light"] in ring and "#c97e3d" in ring, "the ring is of the ember"
    for page in (upload.page_html(), upload.pair_html("code")):
        style = page[page.index("<style>"):page.index("</style>")]
        for name, colour in (("--ground", look["groundBottom"]), ("--ink", look["ink"]), ("--muted", look["dim"]),
                             ("--ember", look["light"]), ("--on-ember", look["dark"]), ("--warm", look["warm"]),
                             ("--panel", "#111017"), ("--rule", "#26232b"), ("--ember-deep", "#c97e3d")):
            assert f"{name}: {colour};" in style, name
        assert f"html {{ background: {look['groundBottom']}; }}" in style
        assert f'<meta name="theme-color" content="{look["groundBottom"]}">' in page
        # Every colour is named once, at the top, and what follows takes it by its name.
        rules = style.split("* { margin: 0;")[1]
        assert set(re.findall(r"#[0-9a-fA-F]{3,8}\b", rules)) == {look["groundBottom"]}, "the ground, said for the html"
        assert re.findall(r"rgba\(([^)]+)\)", style) == ["242,162,92,0.14"], "the ember, faint"
        assert "gradient(" not in style and "box-shadow" not in style and "backdrop-filter" not in style
        # The thing to do next is of the ember, with dark ink.
        assert ".lit { color: var(--on-ember); background: var(--ember); border-color: var(--ember); }" in style
        # the looks before this one: navy and gold; clouds of colour; then black and white with a ring in four colours
        for gone in ("#06091a", "#dac89b", "Helvetica", 'class="field"', "drift", "#3d7bff", 'class="aura"', "#fff", "#000;"):
            assert gone not in page, gone
        assert "__" not in page
    assert ".err { color: var(--warm); }" in upload.pair_html("code")


def test_both_pages_say_auravision_with_its_mark(upload):
    """The product is AuraVision; Aura is who is spoken to. The pages have the first as their name and
    the second in what they tell somebody to do."""
    assert upload._BRAND_HTML == '<div class="brand"><img src="/kit/mark.png" alt=""><span>AURAVISION</span></div>'
    for page in (upload.page_html(), upload.pair_html("")):
        assert "<title>AuraVision</title>" in page and "<title>Aura</title>" not in page
        assert page.count(upload._BRAND_HTML) == 1
        assert '<link rel="icon" href="/kit/mark.png">' in page
    assert "<title>AuraVision</title>" in upload._LET_IN_HTML
    assert "<h1>Connect to Aura</h1>" in upload.pair_html("") and "on Aura's screen" in upload.pair_html("")


def test_while_she_is_locked_the_page_asks_for_no_code_and_says_what_to_do_first(upload):
    """There is no code to type then, so the slide, the boxes and Connect are not shown (they are in the page:
    what is posted is refused by the server, whatever the page shows). It says so where it otherwise says what to do."""
    locked, asking = upload.pair_html("locked"), upload.pair_html("")
    assert '<div class="say locked">' in locked and '<div class="say">' in asking
    assert ".say.locked + .panel { display: none; }" in locked and 'name="code"' in locked
    assert "<p>Aura is locked. Unlock her at the device, then open Files on her screen.</p>" in locked
    assert upload.TO_BE_LET_IN not in locked and f"<p>{upload.TO_BE_LET_IN}</p>" in asking and "Aura is locked" not in asking
    # One thing to tap, which asks for the page again; it is in the other page too, and not shown there.
    assert '<a class="again label" href="/pair">Try again</a>' in locked
    assert ".again { display: none; }" in asking and ".say.locked .again {" in asking
    assert '<p class="err"></p>' in locked, "said once, not under the boxes as well"
    assert "That is not the code" in upload.pair_html("wrong") and '"say locked"' not in upload.pair_html("wrong")
    for page in (locked, asking):
        assert "__" not in page.split("<script>")[0], "nothing is left to be filled in"


def test_what_is_written_on_both_pages_is_in_three_typefaces_and_a_few_sizes(upload):
    """As the website: its name's typeface for the name and for what a page is, the one of its labels,
    in capitals with room between them, for what is tapped and for a small label, and the screen's
    for everything that is read. No more sizes than can be told apart."""
    sizes = set()
    for page in (upload.page_html(), upload.pair_html("code")):
        style = page[page.index("<style>"):page.index("</style>")]
        faces = dict(re.findall(r'@font-face \{\s*font-family: "(\w+)"; font-weight: ([\d ]+);', style))
        assert faces == {"Inter": "100 900", "Michroma": "400", "Orbitron": "400 900"}
        for face in faces:
            assert f'url("/kit/{face.lower()}.ttf") format("truetype")' in style, face
        rules = style.split(":root {")[1]
        assert set(re.findall(r"font-weight: (\d+);", rules)) == {"400", "500", "700"}, "Michroma's one, Inter's two, Orbitron's"
        assert 'body {\n    font-family: "Inter", system-ui, sans-serif;' in style
        assert 'h1, h2 { font-family: "Michroma", "Inter", sans-serif; font-weight: 400; }' in style
        labels = style.split(".label, button {")[1].split("}")[0]
        assert 'font-family: "Orbitron", "Inter", sans-serif; font-weight: 700; letter-spacing: 0.14em;' in labels
        assert set(re.findall(r"letter-spacing: ([^;]+);", style)) <= {"0.14em", "0.52em"}, "the website's two: a label's, and the name's when it stands alone"
        sizes |= set(re.findall(r"font-size: (\d+)px", style))
    assert sizes == {"12", "14", "16", "18", "24", "32", "36"}


def test_the_pages_icons_are_the_screens(upload):
    page = upload.page_html()
    for name in ("upload", "file-text", "file-x", "trash"):
        drawn = " ".join((KIT / "icons" / f"{name}.svg").read_text().split())
        assert drawn.startswith("<svg") and upload._icon(name) in page, name
        assert upload._icon(name) == 'url("data:image/svg+xml,' + upload.quote(drawn, safe="") + '")'
    assert upload._icon("no-such-icon") == 'url("data:image/svg+xml,")', "a page without the icon, not no page"


def test_the_screens_typefaces_and_the_mark_are_given_to_any_browser(server, upload):
    """The page that asks for the six digits is drawn with them, so they are
    given before a browser is let in. They are the screen's own files."""
    for path, file, kind in (("/kit/inter.ttf", KIT / "fonts" / "InterVariable.ttf", "font/ttf"),
                             ("/kit/michroma.ttf", KIT / "fonts" / "Michroma-Regular.ttf", "font/ttf"),
                             ("/kit/orbitron.ttf", KIT / "fonts" / "Orbitron.ttf", "font/ttf"),
                             ("/kit/mark.png", KIT / "AuraVisionMark.png", "image/png")):
        status, headers, body = request(server, "GET", path, password=None)
        assert status == 200 and body == file.read_bytes(), path
        assert headers["Content-Type"] == kind and headers["Content-Length"] == str(len(body))
        assert headers["Cache-Control"] == f"public, max-age={upload.KIT_KEPT_S}"
        assert "Set-Cookie" not in headers
    assert sorted(upload.KIT_FILES) == ["/kit/inter.ttf", "/kit/mark.png", "/kit/michroma.ttf", "/kit/orbitron.ttf"], \
        "these four, and nothing else of the device"
    assert request(server, "GET", "/kit/aura.png", password=None)[0] != 200, "the name as it was drawn before"


@pytest.mark.parametrize("path", ["/kit/", "/kit/icons/upload.svg", "/kit/Halo.qml", "/kit/../../device/upload.py",
                                  "/kit/..%2f..%2f..%2fdata%2fupload_password.txt", "/kit/inter.ttf/..", "/kit/INTER.TTF"])
def test_nothing_else_is_given_under_that_address(server, path):
    status, _headers, body = request(server, "GET", path, password=None)
    assert status != 200 and PASSWORD.encode() not in body
    status, _headers, body = request(server, "GET", path)
    assert status == 404, "and with the password it is an address that is not there"


def test_a_screens_file_that_is_missing_is_not_found_and_the_page_still_opens(server, upload, monkeypatch, tmp_path):
    monkeypatch.setitem(upload.KIT_FILES, "/kit/inter.ttf", (tmp_path / "gone.ttf", "font/ttf"))
    assert request(server, "GET", "/kit/inter.ttf", password=None)[0] == 404
    assert request(server, "GET", "/")[0] == 200


def test_the_page_a_qr_code_opens_is_of_the_grounds_colour_before_it_goes_on(upload):
    assert "html { background: #08070a; }" in upload._LET_IN_HTML and "location.replace('/#files')" in upload._LET_IN_HTML
    assert '<meta http-equiv="refresh" content="1;url=/#files">' in upload._LET_IN_HTML and '<a href="/#files">' in upload._LET_IN_HTML


def test_nothing_on_the_pages_moves_by_itself(upload):
    """The ring that turned at the top is gone with the look it was of. What still moves is what a finger
    moves, and that stops for somebody who asked for less motion; and the circle of a summary report being
    written (the user, 26 December, 14:10: "so that static bar and percentage don't appear as being stuck"),
    which turns slower for him, not not at all: still, it would say what it is there to deny. And for the
    same reason the three dots of the Chat tab while her answer is still to come (31 December)."""
    page = upload.page_html()
    assert re.findall(r"animation[\w-]*: [^;]+;", page) == [
        "animation: turns 0.9s linear infinite;", "animation-duration: 3s;", "animation: dot 1.2s ease-in-out infinite;",
        "animation-delay: 0.15s;", "animation-delay: 0.3s;", "animation-duration: 3.6s;"]
    assert page.count("@keyframes") == 2 and "@keyframes turns { to { transform: rotate(360deg); } }" in page
    assert "@media (prefers-reduced-motion: reduce) { .chat .dots i { animation-duration: 3.6s; } }" in page
    assert "@media (prefers-reduced-motion: reduce) { .digests .turns { animation-duration: 3s; } }" in page
    assert "animation" not in upload.pair_html("") and "@keyframes" not in upload.pair_html("")
    pair = upload.pair_html("")
    assert "transition: left 0.25s var(--settles), opacity 0.25s var(--settles);" in pair
    assert "@media (prefers-reduced-motion: reduce) { label.track b, label.track span { transition: none; } }" in pair


# --- the room and the code, asked by the page when it opens Documents -----------------
#
# The user, 1 January, 06:51: "trying to access dashboard should ask for puck passcode and defeualt to starting in
# chat interface. clking document tab then shows the room secure/code generated by puck in files page screen".

def documents_pair(server, body, headers=None):
    here = {"Origin": f"https://127.0.0.1:{server.server_address[1]}", "Host": f"127.0.0.1:{server.server_address[1]}"}
    status, answer_headers, answer = request(server, "POST", "/documents/pair", body=json.dumps(body) if not isinstance(body, str) else body,
                                             password=None, headers={**here, **(headers or {})})
    return status, answer_headers, json.loads(answer)


def test_the_page_is_let_in_to_the_documents_by_the_room_and_the_code(server, capsys):
    server.pairing.open()
    code = server.pairing.shown()["code"]
    status, headers, answer = documents_pair(server, {"room": True, "code": code})
    assert (status, answer) == (200, {"ok": True})
    token = cookie_of(headers)
    assert "HttpOnly" in headers["Set-Cookie"] and "SameSite=Strict" in headers["Set-Cookie"]
    assert with_cookie(server, "GET", "/documents", token, origin=None)[0] == 200
    assert server.pairing.shown()["paired"] == 1
    log = capsys.readouterr().out
    assert "was let in by the code on the screen" in log and code not in log


@pytest.mark.parametrize("room, code, status, why", [
    (False, "right", 400, "room"), ("yes", "right", 400, "room"), (True, "000000", 403, "wrong"), (True, 418205, 403, "wrong")])
def test_the_page_is_told_why_the_code_did_not_let_it_in(server, upload, room, code, status, why):
    server.pairing.open()
    shown = server.pairing.shown()["code"]
    if shown == "000000":
        pytest.skip("the screen shows the code the test calls wrong")
    answer_status, headers, answer = documents_pair(server, {"room": room, "code": shown if code == "right" else code})
    assert (answer_status, answer) == (status, {"error": upload.NOT_LET_IN[why], "why": why})
    assert "Set-Cookie" not in headers


def test_no_code_shown_or_locked_the_page_is_told_so(server, upload):
    assert documents_pair(server, {"room": True, "code": "418205"})[::2] == (409, {"error": upload.NOT_LET_IN["closed"], "why": "closed"})
    server.pairing.open()
    code = server.pairing.shown()["code"]
    server.pairing.she_is_locked(True)
    assert documents_pair(server, {"room": True, "code": code})[::2] == (423, {"error": upload.NOT_LET_IN["locked"], "why": "locked"})


def test_only_the_page_itself_gives_the_code(server):
    server.pairing.open()
    code = server.pairing.shown()["code"]
    assert documents_pair(server, {"room": True, "code": code}, headers={"Origin": "https://evil.example"})[0] == 403
    assert request(server, "POST", "/documents/pair", body=json.dumps({"room": True, "code": code}), password=None)[0] == 403
    assert server.pairing.shown()["code"] == code, "the code is still there to be given"


@pytest.mark.parametrize("body", ["not json", "[]", "x" * 300])
def test_a_code_that_cannot_be_read_is_refused(server, body):
    server.pairing.open()
    assert documents_pair(server, body)[0] in (400, 413)
