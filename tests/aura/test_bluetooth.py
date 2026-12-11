"""Starting the Bluetooth server beside the app (aura/device/bluetooth.py).

The module is run for real, with a stand-in for the server: a program that writes which process it is where
the real one does, and waits to be ended. What is held is that it is started once, as a program of its own,
and what the log says.

Limit: the real server (ble_server.py) needs BlueZ and is not run here.
"""

import importlib
import os
import signal
import sys
import time
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
SERVER = '''import os, sys, time
from pathlib import Path
here = Path(__file__).parent
with open(here / "started", "a") as kept:
    kept.write(" ".join(sys.argv[1:]) + " in " + os.getcwd() + "\\n")
print("the server's own words", flush=True)
if not (here / "fails").exists():
    (here / "pid").write_text(str(os.getpid()))
    time.sleep(60)
'''


@pytest.fixture
def bluetooth(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    module = importlib.import_module("device.bluetooth")
    (tmp_path / "ble_server.py").write_text(SERVER)
    monkeypatch.setattr(module, "SERVER", tmp_path / "ble_server.py")
    monkeypatch.setattr(module, "PID_FILE", tmp_path / "pid")
    monkeypatch.setattr(module, "LOG_FILE", tmp_path / "log")
    monkeypatch.setattr(module, "STARTS_WITHIN_S", 3.0)
    yield module
    if (tmp_path / "pid").exists():
        try:
            os.kill(int((tmp_path / "pid").read_text()), signal.SIGKILL)
        except OSError:
            pass


def said_after(capsys, words, within=8.0):
    """What the module printed, once `words` are in it."""
    printed, ends = "", time.monotonic() + within
    while words not in printed and time.monotonic() < ends:
        time.sleep(0.05)
        printed += capsys.readouterr().out
    return printed


def test_the_server_is_started_as_a_program_of_its_own_and_the_log_says_so(bluetooth, tmp_path, capsys):
    began = time.monotonic()
    bluetooth.start()
    assert time.monotonic() - began < 0.5, "whoever asks is not kept waiting"
    assert "[bluetooth] The server is started" in said_after(capsys, "is started")
    assert bluetooth.running()
    assert int((tmp_path / "pid").read_text()) != os.getpid()
    assert (tmp_path / "started").read_text() == f"--daemon in {tmp_path.resolve()}\n"
    assert (tmp_path / "log").read_text() == "the server's own words\n", "what it prints is kept"


def test_a_server_that_is_running_is_not_started_again(bluetooth, tmp_path, capsys):
    bluetooth.start()
    said_after(capsys, "is started")
    bluetooth.start()
    assert "[bluetooth] The server is already running" in said_after(capsys, "already")
    assert len((tmp_path / "started").read_text().splitlines()) == 1


def test_a_file_left_by_a_server_that_has_ended_does_not_count_as_one_running(bluetooth, tmp_path, capsys):
    ended = os.fork()
    if ended == 0:
        os._exit(0)
    os.waitpid(ended, 0)
    (tmp_path / "pid").write_text(str(ended))
    assert not bluetooth.running()
    (tmp_path / "pid").write_text("not a number")
    assert not bluetooth.running()
    bluetooth.start()
    assert "[bluetooth] The server is started" in said_after(capsys, "is started")


def test_a_server_that_does_not_start_is_said_in_the_log_with_where_to_look(bluetooth, tmp_path, capsys):
    (tmp_path / "fails").write_text("")
    bluetooth.start()
    printed = said_after(capsys, "did not start")
    assert f"[bluetooth] The server did not start; {tmp_path / 'log'} says why" in printed
    assert not bluetooth.running()
