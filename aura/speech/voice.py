"""
speech.voice -- Aura's voice: Pocket TTS, run as a program beside the app.

Pocket TTS (Kyutai; a model of 100 million parameters, on the CPU) speaks
with a voice copied from a recording: Olga's, kept in VOICE_FILE. Kyutai's
own program runs it, `pocket-tts` (Rust, no Python), which on the Orin Nano
makes a second of speech in 0.3 s where the Python package took 2.5 s. The
app starts the program once, as a server that answers on this machine alone;
it keeps the model loaded, is asked for the sound of each sentence, and
gives the sound piece by piece (80 ms each) while it is still making the
rest.

    voice.start()                  start the program and wait until it answers
    voice.sound_of("A sentence.")  its sound, piece by piece as it is made
    voice.stop()                   end the program

The program and the model's files are in models/pocket-tts/, put there by
setup/install_board.sh. Nothing is fetched when the app runs: the config the
program is given (MODEL_CONFIG) names the model's files in that folder, and
the program is told not to look on the network for others (HF_HUB_OFFLINE).

The program reads digits badly ("180 pounds" came out "80 pounds"); what it
is given has its numbers in words (speech/in_words.py).

Zero Qt imports.
"""

from __future__ import annotations

import atexit
import http.client
import secrets
import socket
import subprocess
import threading
import time
from collections import deque
from typing import Iterator, Optional

import numpy as np

from core.config import MODELS_DIR, WORKSPACE_ROOT

# The program and the model's files: setup/install_board.sh puts them here
# (its VOICE_ settings; a test compares the names). The config names the
# model's files by their names alone, which the program looks for in the
# folder it is run in, so it is run in this one.
VOICE_DIR = MODELS_DIR / "pocket-tts"
PROGRAM = VOICE_DIR / "pocket-tts"
MODEL_FILES = ("model.safetensors", "tokenizer.json")
MODEL_CONFIG = WORKSPACE_ROOT / "voices" / "pocket-tts.yaml"

# Whose voice: what the model made of a recording of Olga, with her consent.
# The file fits this model only; for another model or another voice it is
# made again on a developer's machine (`pocket-tts export-voice`, which needs
# the model Kyutai gives to a Hugging Face account that accepted its terms).
VOICE_FILE = WORKSPACE_ROOT / "voices" / "aura_olga.safetensors"

# The model's numbers in 8 bits instead of 32: on the Orin Nano a second of
# speech took 0.29 to 0.34 s to make instead of 0.39 to 0.42 s, in 402 MB
# instead of 524 MB.
EIGHT_BIT = True

# What the program gives: 16-bit samples, one channel, at this rate.
SAMPLE_RATE = 24000

# How long the program may take to load the model and answer (1.2 s on the
# Orin Nano), and how long it may give nothing in the middle of a sentence.
START_PATIENCE_S = 30.0
SOUND_PATIENCE_S = 10.0

_HEADER_BYTES = 44              # of the WAV the program sends: the samples follow


class Voice:
    """The program, and what is asked of it."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._program: Optional[subprocess.Popen] = None
        self._port = 0
        self._ended_by_us: set = set()

    def is_running(self) -> bool:
        program = self._program
        return program is not None and program.poll() is None

    def start(self) -> None:
        """Start the program, unless it is running, and wait until it
        answers. Raises with the reason if it does not."""
        with self._lock:
            if self.is_running():
                return
            for needed in (PROGRAM, *(VOICE_DIR / name for name in MODEL_FILES), MODEL_CONFIG, VOICE_FILE):
                if not needed.exists():
                    raise FileNotFoundError(f"{needed} is missing (setup/install_board.sh --stage models puts the voice's "
                                            "program and model in models/; the files in voices/ come with the repo)")
            began = time.monotonic()
            port = _a_free_port()
            # `env` gives the program the one variable that tells it not to
            # look on the network, and then becomes the program.
            command = ["env", "HF_HUB_OFFLINE=1", str(PROGRAM), "serve", "--config", str(MODEL_CONFIG),
                       "--default-voice", str(VOICE_FILE), "--host", "127.0.0.1", "--port", str(port)]
            program = subprocess.Popen(command + (["--quantize"] if EIGHT_BIT else []), cwd=VOICE_DIR,
                                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                       text=True, errors="replace")
            wrote: deque = deque(maxlen=8)
            threading.Thread(target=self._read, args=(program, wrote), daemon=True, name="voice-program").start()
            while not _answers(port):
                if program.poll() is not None:
                    time.sleep(0.1)                         # for its last lines to be read
                    self._ended_by_us.add(program.pid)
                    raise RuntimeError(f"the voice's program ended as it started (exit {program.returncode}): "
                                       + " | ".join(wrote))
                if time.monotonic() - began > START_PATIENCE_S:
                    self._ended_by_us.add(program.pid)
                    program.kill()
                    raise RuntimeError(f"the voice's program did not answer in {START_PATIENCE_S:.0f} s: " + " | ".join(wrote))
                time.sleep(0.05)
            self._program, self._port = program, port
            print(f"[voice] Started in {time.monotonic() - began:.1f} s: {PROGRAM.name} with {VOICE_FILE.name}"
                  f"{', 8-bit' if EIGHT_BIT else ''}, on port {port} of this machine alone")

    def sound_of(self, text: str) -> Iterator[np.ndarray]:
        """The sound of `text`: float32 samples at SAMPLE_RATE, in the pieces
        the program makes them in, each as soon as it is made. Closing this
        before its end tells the program to make no more of it."""
        self.start()
        boundary = secrets.token_hex(16)
        body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"text\"\r\n\r\n{text}\r\n"
                f"--{boundary}--\r\n").encode("utf-8")
        connection = http.client.HTTPConnection("127.0.0.1", self._port, timeout=SOUND_PATIENCE_S)
        try:
            try:
                connection.request("POST", "/tts", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})
                response = connection.getresponse()
                if response.status != 200:
                    raise RuntimeError(f"the voice's program answered {response.status}: "
                                       f"{response.read(300).decode(errors='replace')}")
                header, rest, samples = b"", b"", 0
                while data := response.read1(65536):
                    if len(header) < _HEADER_BYTES:
                        header += data
                        if len(header) < _HEADER_BYTES:
                            continue
                        header, data = header[:_HEADER_BYTES], header[_HEADER_BYTES:]
                        _check(header)
                    data = rest + data
                    whole = len(data) - len(data) % 2               # a sample is two bytes
                    data, rest = data[:whole], data[whole:]
                    if data:
                        samples += whole // 2
                        yield np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0
            except socket.timeout:
                raise RuntimeError(f"the voice's program gave nothing for {SOUND_PATIENCE_S:.0f} s") from None
            except (ConnectionError, http.client.HTTPException) as error:
                state = "is running" if self.is_running() else "has ended"
                raise RuntimeError(f"the voice's program {state} and broke off: {error!r}") from None
            if not samples:
                raise RuntimeError("the voice's program made no sound of it")
        finally:
            connection.close()

    def stop(self) -> None:
        """End the program."""
        with self._lock:
            program, self._program = self._program, None
        if program is not None and program.poll() is None:
            self._ended_by_us.add(program.pid)
            program.terminate()
            try:
                program.wait(timeout=2.0)
            except subprocess.TimeoutExpired:
                program.kill()

    def _read(self, program: subprocess.Popen, wrote: deque) -> None:
        """Keep the last lines the program wrote, and pass on what it
        complains of. It ends when the program does."""
        for line in program.stdout:
            line = line.strip()
            if line:
                wrote.append(line)
                if not line.startswith("INFO"):
                    print(f"[voice] {PROGRAM.name}: {line}")
        program.wait()
        if program.pid not in self._ended_by_us:
            print(f"[voice] The program ended (exit {program.returncode}); it is started again for the next sentence. "
                  f"It wrote last: {' | '.join(wrote)}")
        self._ended_by_us.discard(program.pid)


def _a_free_port() -> int:
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        return taken.getsockname()[1]


def _answers(port: int) -> bool:
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=1.0)
    try:
        connection.request("GET", "/health")
        return connection.getresponse().status == 200
    except (OSError, http.client.HTTPException):
        return False
    finally:
        connection.close()


def _check(header: bytes) -> None:
    """The samples are read as 16-bit, one channel, SAMPLE_RATE; anything
    else would be played as noise."""
    channels = int.from_bytes(header[22:24], "little")
    rate = int.from_bytes(header[24:28], "little")
    bits = int.from_bytes(header[34:36], "little")
    if header[:4] != b"RIFF" or header[8:12] != b"WAVE" or header[36:40] != b"data" \
            or (channels, rate, bits) != (1, SAMPLE_RATE, 16):
        raise RuntimeError(f"the voice's program sent sound of another kind than expected "
                           f"({channels} channels, {rate} Hz, {bits} bits): {header[:12]!r}")


voice = Voice()
atexit.register(voice.stop)
