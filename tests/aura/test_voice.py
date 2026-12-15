"""Aura's voice: the program that makes speech, as the app runs it
(aura/speech/voice.py).

The app's code is run for real. The stand-in is the program: a small one
that is started and asked as Kyutai's `pocket-tts` is (`serve`, `/health`,
`/tts`), gives a tone as long as the text in pieces of 80 ms, and keeps
what it was started with and asked for. Whether the real program does as
the stand-in does is seen in the simulation, which runs the real one.
"""

from __future__ import annotations

import json
import os
import re
import signal
import sys
import time
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
RATE = 24000
CHARACTER_S = 0.02              # the stand-in gives this much sound for each character
PIECE_S = 0.08

PROGRAM = r'''
import json, math, os, struct, sys, time
from http.server import BaseHTTPRequestHandler, HTTPServer

HERE = os.getcwd()
how = json.load(open("how.json")) if os.path.exists("how.json") else {}
value = lambda name: sys.argv[sys.argv.index(name) + 1]

with open("started.jsonl", "a") as file:
    file.write(json.dumps({"arguments": sys.argv[1:], "folder": HERE, "pid": os.getpid(),
                           "offline": os.environ.get("HF_HUB_OFFLINE")}) + "\n")
print("INFO loading the model", flush=True)
for line in how.get("writes", []):
    print(line, flush=True)
if "exits" in how:
    sys.exit(how["exits"])
time.sleep(how.get("loads_s", 0.0))


def note(**what):
    with open(os.path.join(HERE, "asked.jsonl"), "a") as file:
        file.write(json.dumps(what) + "\n")


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *_):
        pass

    def do_GET(self):
        self.send_response(200 if self.path == "/health" else 404)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def piece(self, data):
        self.wfile.write(b"%x\r\n" % len(data) + data + b"\r\n")
        self.wfile.flush()

    def do_POST(self):
        how = json.load(open(os.path.join(HERE, "how.json"))) if os.path.exists(os.path.join(HERE, "how.json")) else {}
        body = self.rfile.read(int(self.headers["Content-Length"]))
        boundary = self.headers["Content-Type"].split("boundary=")[1].encode()
        part = body.split(b"--" + boundary)[1]
        heading, _, text = part.partition(b"\r\n\r\n")
        text = text[:-2].decode("utf-8")
        if b'name="text"' not in heading or self.path != "/tts":
            self.send_error(400)
            return
        if "answers" in how:
            self.send_response(how["answers"])
            self.send_header("Content-Length", "13")
            self.end_headers()
            self.wfile.write(b"no such voice")
            return
        self.send_response(200)
        self.send_header("Content-Type", "audio/wav")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()
        rate = how.get("rate", 24000)
        self.piece(b"RIFF" + struct.pack("<I", 0xFFFFFFFF) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, rate, rate * 2, 2, 16)
                   + b"data" + struct.pack("<I", 0xFFFFFFFF))
        samples = [int(8000 * math.sin(2 * math.pi * 220 * at / 24000)) for at in range(int(24000 * 0.02 * len(text)))]
        if how.get("no_sound"):
            samples = []
        given = 0
        try:
            for at in range(0, len(samples), 1920):
                if "silent_after_s" in how and at >= 24000 * how["silent_after_s"]:
                    time.sleep(30)
                if "ends_after_s" in how and at >= 24000 * how["ends_after_s"]:
                    note(text=text, ended=True)
                    os._exit(3)
                time.sleep(how.get("pace", 0.0) * 0.08)
                data = struct.pack("<%dh" % len(samples[at:at + 1920]), *samples[at:at + 1920])
                # in two parts, the first an odd number of bytes: a sample may come in halves
                self.piece(data[:1001])
                self.piece(data[1001:]) if data[1001:] else None
                given += len(data) // 2
            samples = None
            note(text=text, seconds=given / 24000)      # before the end is sent: the test looks as soon as it has the end
            self.piece(b"")
        except OSError:
            if samples is not None:
                note(text=text, given_up_after_s=given / 24000)
            self.close_connection = True


HTTPServer((value("--host"), int(value("--port"))), Handler).serve_forever()
'''


def tone(text: str) -> np.ndarray:
    at = np.arange(int(RATE * CHARACTER_S * len(text)))
    return (8000 * np.sin(2 * np.pi * 220 * at / RATE)).astype(np.int16).astype(np.float32) / 32768.0


class Program:
    """The stand-in program in a folder of its own, and what it kept."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def how(self, **how) -> None:
        (self.folder / "how.json").write_text(json.dumps(how))

    def _kept(self, name: str) -> list[dict]:
        file = self.folder / name
        return [json.loads(line) for line in file.read_text().splitlines()] if file.exists() else []

    def starts(self) -> list[dict]:
        return self._kept("started.jsonl")

    def asked(self) -> list[dict]:
        return self._kept("asked.jsonl")


@pytest.fixture
def program(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in [name for name in sys.modules if name.split(".")[0] in ("core", "speech")]:
        monkeypatch.delitem(sys.modules, name)
    from speech import voice as module

    folder = tmp_path / "pocket-tts"
    folder.mkdir()
    (folder / "pocket-tts").write_text(f"#!{sys.executable}\n{PROGRAM}")
    (folder / "pocket-tts").chmod(0o755)
    for name in module.MODEL_FILES:
        (folder / name).write_bytes(b"a model")
    (tmp_path / "config.yaml").write_text("weights_path: model.safetensors\n")
    (tmp_path / "olga.safetensors").write_bytes(b"a voice")
    monkeypatch.setattr(module, "VOICE_DIR", folder)
    monkeypatch.setattr(module, "PROGRAM", folder / "pocket-tts")
    monkeypatch.setattr(module, "MODEL_CONFIG", tmp_path / "config.yaml")
    monkeypatch.setattr(module, "VOICE_FILE", tmp_path / "olga.safetensors")
    program = Program(folder)
    program.module, program.voice = module, module.Voice()
    yield program
    program.voice.stop()


def running(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    return True


def gone(pid: int, within: float = 3.0) -> bool:
    until = time.time() + within
    while running(pid) and time.time() < until:
        time.sleep(0.02)
    return not running(pid)


# --- Starting it ------------------------------------------------------------------------

def test_the_program_is_started_as_a_server_for_this_machine_alone_with_olgas_voice(program, capsys):
    program.voice.start()
    [start] = program.starts()
    arguments = start["arguments"]
    assert arguments[0] == "serve"
    assert arguments[arguments.index("--host") + 1] == "127.0.0.1", "nothing on the network can ask it for speech"
    assert arguments[arguments.index("--default-voice") + 1] == str(program.module.VOICE_FILE)
    assert 1024 < int(arguments[arguments.index("--port") + 1]) < 65536
    assert program.voice.is_running()
    line = capsys.readouterr().out
    assert "[voice] Started in " in line and "pocket-tts with olga.safetensors, 8-bit, on port" in line


def test_it_runs_in_the_models_folder_where_its_config_names_the_models_files(program):
    """The config names them by their file names, which the program looks
    for in the folder it is run in."""
    program.voice.start()
    [start] = program.starts()
    assert Path(start["folder"]).resolve() == program.folder.resolve()
    assert start["arguments"][start["arguments"].index("--config") + 1] == str(program.module.MODEL_CONFIG)


def test_the_config_names_the_models_files_in_that_folder_and_nothing_on_the_network(program):
    """Kyutai's config names them on Hugging Face ("hf://..."), and the
    program then fetches them when it starts."""
    import importlib
    config = (REPO / "voices" / "pocket-tts.yaml").read_text()
    named = re.findall(r"^\s*(?:weights_path\w*|tokenizer_path):\s*(\S+)", config, flags=re.MULTILINE)
    assert sorted(named) == sorted(program.module.MODEL_FILES)
    assert "://" not in re.sub(r"#.*", "", config), "nothing in it is an address"
    real = importlib.reload(program.module)
    assert real.MODEL_CONFIG == REPO / "voices" / "pocket-tts.yaml" and real.VOICE_FILE.parent == REPO / "voices"
    assert real.VOICE_DIR == REPO / "models" / "pocket-tts"


def test_the_config_takes_the_models_end_later_than_kyutais_does():
    """The program stops a sentence three steps after its model is this sure that the sentence is over.
    With Kyutai's value (-4.0, which the program takes when the config has none) a sentence that ends in
    a letter's name was stopped in the middle of it: "... of LedgerAI." was heard as "LedgerA"."""
    config = re.sub(r"#.*", "", (REPO / "voices" / "pocket-tts.yaml").read_text())
    [threshold] = re.findall(r"^default_eos_threshold:\s*(\S+)\s*$", config, flags=re.MULTILINE)
    assert float(threshold) == -1.0


def test_it_is_told_not_to_look_on_the_network(program):
    """Nothing is fetched when the app runs. The program would fetch a model
    its config did not name a file for."""
    program.voice.start()
    assert program.starts()[0]["offline"] == "1"


@pytest.mark.parametrize("eight_bit", [True, False])
def test_the_models_numbers_are_in_8_bits_when_that_is_chosen(program, monkeypatch, eight_bit):
    monkeypatch.setattr(program.module, "EIGHT_BIT", eight_bit)
    program.voice.start()
    assert ("--quantize" in program.starts()[0]["arguments"]) is eight_bit


def test_starting_waits_until_the_program_answers(program):
    program.how(loads_s=0.6)
    began = time.time()
    program.voice.start()
    assert time.time() - began >= 0.6
    assert sum(piece.size for piece in program.voice.sound_of("Yes.")) == tone("Yes.").size


def test_started_twice_it_runs_once(program):
    program.voice.start()
    program.voice.start()
    list(program.voice.sound_of("Yes."))
    assert len(program.starts()) == 1


@pytest.mark.parametrize("missing", ["pocket-tts", "model.safetensors", "tokenizer.json", "config.yaml", "olga.safetensors"])
def test_a_file_that_is_missing_is_named_with_what_puts_it_there(program, missing):
    (program.folder / missing if (program.folder / missing).exists() else program.folder.parent / missing).unlink()
    with pytest.raises(FileNotFoundError) as error:
        program.voice.start()
    assert missing in str(error.value) and "install_board.sh --stage models" in str(error.value)
    assert not program.voice.is_running()


def test_a_program_that_ends_as_it_starts_is_reported_with_what_it_wrote(program):
    program.how(exits=2, writes=["Error: cannot load model.safetensors"])
    with pytest.raises(RuntimeError) as error:
        program.voice.start()
    assert "ended as it started (exit 2)" in str(error.value) and "cannot load model.safetensors" in str(error.value)
    assert not program.voice.is_running()


def test_a_program_that_does_not_answer_is_ended_and_reported(program, monkeypatch):
    monkeypatch.setattr(program.module, "START_PATIENCE_S", 0.5)
    program.how(loads_s=30)
    with pytest.raises(RuntimeError) as error:
        program.voice.start()
    assert "did not answer in 0 s" in str(error.value) or "did not answer in 1 s" in str(error.value)
    assert gone(program.starts()[0]["pid"]), "it is not left running"
    assert not program.voice.is_running()


def test_what_the_program_complains_of_is_in_the_log_and_the_rest_is_not(program, capsys):
    program.how(writes=["WARN the voice was made for another model"])
    program.voice.start()
    time.sleep(0.1)
    said = capsys.readouterr().out
    assert "[voice] pocket-tts: WARN the voice was made for another model" in said
    assert "loading the model" not in said


# --- The sound of a sentence ------------------------------------------------------------

def test_the_sound_of_a_text_is_what_the_program_made_of_it(program):
    text = "It's 5 o'clock \u2014 the caf\u00e9 is \"open\"; ring 020, & ask."
    pieces = list(program.voice.sound_of(text))
    assert program.asked() == [{"text": text, "seconds": tone(text).size / RATE}], "the program got the text as it was"
    assert all(piece.dtype == np.float32 for piece in pieces)
    assert np.array_equal(np.concatenate(pieces), tone(text)), "every sample, a sample that came in two halves too"


@pytest.mark.times_a_sound
def test_each_piece_is_given_on_when_it_is_made_not_when_all_are(program):
    """The speaker plays a sentence while the rest of it is being made."""
    program.how(pace=1.0)
    text = "This one takes the program a second and a half to make."
    asked, times = time.time(), []
    for _ in program.voice.sound_of(text):
        times.append(time.time() - asked)
    assert times[0] < 0.5 < 1.0 < times[-1], f"first piece after {times[0]:.2f} s, last after {times[-1]:.2f} s"


def test_asking_for_a_sound_starts_the_program_if_it_is_not_running(program):
    assert np.concatenate(list(program.voice.sound_of("Yes."))).size == tone("Yes.").size
    assert len(program.starts()) == 1


def test_given_up_in_the_middle_the_program_makes_no_more_of_it_and_the_next_is_made_whole(program):
    """When Aura is stopped, the program must not go on making a sentence
    nobody will hear: it makes one at a time, and the next would wait."""
    program.how(pace=1.0)
    long = "A sentence of some length that she is stopped in the middle of, a while before its end."
    sound = program.voice.sound_of(long)
    for _ in range(3):
        next(sound)
    sound.close()
    program.how()
    began = time.time()
    assert np.concatenate(list(program.voice.sound_of("Yes."))).size == tone("Yes.").size
    assert time.time() - began < 1.0, "the next sentence waited for the one that was given up"
    first, second = program.asked()
    assert first["text"] == long and first["given_up_after_s"] < 1.0
    assert second == {"text": "Yes.", "seconds": tone("Yes.").size / RATE}


# --- When it fails ----------------------------------------------------------------------

def test_a_program_that_has_ended_is_started_again_for_the_next_sentence(program, capsys):
    list(program.voice.sound_of("Yes."))
    first = program.starts()[0]["pid"]
    os.kill(first, signal.SIGKILL)
    assert gone(first)
    time.sleep(0.2)
    assert not program.voice.is_running()
    assert np.concatenate(list(program.voice.sound_of("No."))).size == tone("No.").size
    assert len(program.starts()) == 2
    assert "[voice] The program ended (exit -9); it is started again for the next sentence." in capsys.readouterr().out


def test_a_program_that_ends_in_the_middle_of_a_sentence_gives_what_it_made_and_the_reason(program):
    program.how(ends_after_s=0.4)
    sound, got = program.voice.sound_of("The program ends while it is making this sentence."), 0
    with pytest.raises(RuntimeError) as error:
        for piece in sound:
            got += piece.size
    assert 0.3 < got / RATE < 0.5
    assert "broke off" in str(error.value)


def test_a_program_that_gives_nothing_more_is_not_waited_for_for_ever(program, monkeypatch):
    monkeypatch.setattr(program.module, "SOUND_PATIENCE_S", 0.5)
    program.how(silent_after_s=0.2)
    began = time.time()
    with pytest.raises(RuntimeError) as error:
        list(program.voice.sound_of("The program stops giving sound in the middle of this."))
    assert "gave nothing for" in str(error.value) and time.time() - began < 3.0


def test_sound_of_another_kind_is_refused_not_played_as_noise(program):
    program.how(rate=22050)
    with pytest.raises(RuntimeError) as error:
        list(program.voice.sound_of("Yes."))
    assert "sound of another kind than expected (1 channels, 22050 Hz, 16 bits)" in str(error.value)


def test_no_sound_at_all_is_an_error(program):
    program.how(no_sound=True)
    with pytest.raises(RuntimeError) as error:
        list(program.voice.sound_of("Yes."))
    assert "made no sound of it" in str(error.value)


def test_a_refusal_is_reported_with_what_the_program_said(program):
    program.how(answers=500)
    with pytest.raises(RuntimeError) as error:
        list(program.voice.sound_of("Yes."))
    assert "answered 500: no such voice" in str(error.value)


# --- Ending it --------------------------------------------------------------------------

def test_stopping_ends_the_program_and_says_nothing_of_it(program, capsys):
    program.voice.start()
    pid = program.starts()[0]["pid"]
    program.voice.stop()
    assert gone(pid) and not program.voice.is_running()
    time.sleep(0.1)
    assert "The program ended" not in capsys.readouterr().out


def test_the_program_is_ended_when_the_app_ends(program):
    """Left running, each start of the app would leave another 400 MB behind."""
    import subprocess
    app = f"""
import sys
sys.path.insert(0, {str(REPO / 'aura')!r})
from pathlib import Path
from speech import voice as module
module.VOICE_DIR, module.PROGRAM = Path({str(program.folder)!r}), Path({str(program.folder / 'pocket-tts')!r})
module.MODEL_CONFIG, module.VOICE_FILE = Path({str(program.module.MODEL_CONFIG)!r}), Path({str(program.module.VOICE_FILE)!r})
module.voice.start()
"""
    subprocess.run([sys.executable, "-c", app], check=True, capture_output=True, timeout=30)
    [start] = program.starts()
    assert gone(start["pid"])
