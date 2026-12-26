#!/usr/bin/env python3
"""Check that the board's Python environment can run the app. Changes nothing.

Run it with the environment's own interpreter. setup/install_board.sh does
this for you (`setup/install_board.sh --check`); by hand it is:

    ~/aura-env/bin/python setup/check_board_env.py
    ~/aura-env/bin/python setup/check_board_env.py --models \\
        --llm-file <path> --filler-file <path> --lock-voice-file <path> --wake-word-file <path> --ocr-data-file <path>
        --voice-program <path> --voice-model <path> --voice-tokenizer <path>
        --picture-model-file <path> --picture-sees-file <path>
        --whisper-model <name> --embedding-model <name>

One line is printed per item:

    ok       the item is in place
    MISSING  the item is not; the app cannot run without it

Exit code: 0 when every required item is in place, otherwise 1.
"""

import argparse
import contextlib
import hashlib
import importlib
import importlib.metadata
import importlib.util
import io
import os
import sys
import tempfile
import threading
import time
from pathlib import Path

# Every third-party module the code on the board imports, and where the
# install script gets it from. A test compares this with the imports in the
# code, so a new import has to be added here and to the install lists.
REQUIRED_IMPORTS = {
    "PySide6.QtQuick": "pip: PySide6-Essentials",
    # The browser for a network's sign-in page; it fails to import without the libraries stage system brings.
    "PySide6.QtWebEngineQuick": "pip: PySide6-Addons",
    "numpy": "pip: numpy",
    "scipy": "pip: scipy",
    "alsaaudio": "pip: pyalsaaudio",
    "torch": "pytorch-cpu: torch",
    "llama_cpp": "built: llama-cpp-python",
    "onnxruntime": "jetson: onnxruntime-gpu",
    "ctranslate2": "jetson: ctranslate2",
    "faster_whisper": "no-deps: faster-whisper",
    "sentence_transformers": "pip: sentence-transformers",
    "pymupdf": "pip: PyMuPDF",
    "docx": "pip: python-docx",
    "openpyxl": "pip: openpyxl",
    # The lock: what takes the speech out of a recording before the model that tells voices apart is given
    # it (that model runs on onnxruntime, above). After torch, and it has to stay there: on the board
    # resemblyzer imported first loads a BLAS library with scipy that torch cannot use, and torch then fails
    # ("libtorch_cpu.so: undefined symbol: sbgemm_"). The app imports torch first too (boot/enrollment.py).
    "resemblyzer": "pip: resemblyzer",
}

# Modules whose import needs libraries of the system that stage system brings (setup/install_board.sh:
# APT_PACKAGES and WEBP_LIB_URL). A tap makes the pack's environment (--prepare) before that pack's stage system
# can run, which is at the next start (--from-pack), so for --prepare (--system-later) such a library missing
# is what is still to come, and nothing else is: a plain check says MISSING until it is there.
NEEDS_THE_SYSTEM_STAGE = ("PySide6.QtWebEngineQuick",)
_A_LIBRARY_MISSING = "cannot open shared object file"

SILERO_CACHE = Path.home() / ".cache" / "torch" / "hub" / "snakers4_silero-vad_master"


class Report:
    def __init__(self):
        self.missing = 0

    def ok(self, item, detail=""):
        print(f"ok       {item}" + (f"  ({detail})" if detail else ""))

    def fail(self, item, detail):
        self.missing += 1
        print(f"MISSING  {item}: {detail}")


def short(error):
    text = f"{type(error).__name__}: {error}".strip()
    return text.splitlines()[0][:200]


def check_imports(report, system_later=False):
    for name, source in REQUIRED_IMPORTS.items():
        try:
            importlib.import_module(name)
            report.ok(f"import {name}")
        except Exception as error:  # ImportError, or OSError from a missing system library
            if system_later and name in NEEDS_THE_SYSTEM_STAGE and _A_LIBRARY_MISSING in str(error):
                report.ok(f"import {name}", f"installed; {short(error).split(':')[1].strip()} comes with stage system, "
                                            "at the start after the tap")
            else:
                report.fail(f"import {name}", f"{short(error)}  [{source}]")


def check_speech_is_found(report, repo_root):
    """Has the lock's own code take the speech out of a second of noise, as it does with every recording
    before the model is given it: resemblyzer's trimming and torch, loaded in the app's order. On a new
    board this is also where numba compiles what librosa needs (half a minute, once), so the lock does
    not wait for it. The lock's code is given a folder of its own: nothing of a voice she has learned is
    read or written."""
    item = "the lock finds the speech in a sound"
    if "resemblyzer" not in sys.modules:
        return  # already reported by check_imports
    sys.path.insert(0, str(repo_root / "aura"))
    try:
        import numpy
        from boot.enrollment import VoiceEnrollment
        noise = (0.05 * numpy.random.default_rng(0).standard_normal(16000)).astype(numpy.float32)
        began = time.monotonic()
        with tempfile.TemporaryDirectory() as nobodys, contextlib.redirect_stdout(io.StringIO()):
            VoiceEnrollment(nobodys).speech_seconds(noise)
        seconds = time.monotonic() - began
    except Exception as error:
        report.fail(item, f"{short(error)}  [pip: resemblyzer]")
        return
    finally:
        sys.path.pop(0)
    report.ok(item, f"a second of sound in {seconds:.1f} s")


def check_documents_are_looked_up(report, repo_root):
    """Has the ingest's own code (aura/ingest/) keep a passage and find it by a word of it, as the search
    by words does with every question: SQLite's FTS5 with its porter tokenizer and its bm25(), which is
    in the sqlite3 of the board's own Python or not there at all. In a folder of its own: nothing of the
    user's documents is read or written."""
    item = "documents are looked up by their words"
    if "numpy" not in sys.modules:
        return  # already reported by check_imports
    sys.path.insert(0, str(repo_root / "aura"))
    try:
        import sqlite3
        import numpy
        from ingest import api, store, words
        from ingest.records import READY, Cut
        with tempfile.TemporaryDirectory() as nobodys, contextlib.redirect_stdout(io.StringIO()):
            db = store.Store(nobodys)
            document = store.documents.add(db, "note.txt", "", 0, 0)
            cuts = [Cut("", "The plumber is Dale Okafor."), Cut("", "The bins go out on Thursday.")]
            store.passages.put(db, document.id, cuts, [words.indexed(cut) for cut in cuts])
            store.passages.put_vectors(db, {passage.id: numpy.ones(1, numpy.float32) for passage in store.passages.of(db, document.id)})
            store.documents.note(db, document.id, state=READY)
            asked = api.Documents(nobodys, embedder=lambda texts: numpy.ones((len(texts), 1), numpy.float32))
            found = [passage.text for passage in asked.by_words("Who are the plumbers?", 2, 0.0)]
            asked.close()
            db.close()
    except Exception as error:
        report.fail(item, f"{short(error)}  [the sqlite3 of this Python]")
        return
    finally:
        sys.path.pop(0)
    if found == [cuts[0].text]:
        report.ok(item, f"SQLite {sqlite3.sqlite_version}")
    else:
        report.fail(item, f"asked for the plumbers, it found {len(found)} of the two passages")


def check_voices_are_told_apart(report, path, repo_root):
    """Has the lock's own code load the model that tells voices apart and make its numbers of a second of
    noise, as the app does before the first voice. With a folder of its own, so a voice the board learned
    with another model is not made anew here: the check changes nothing."""
    item = "the lock tells voices apart"
    if not os.path.isfile(path):
        return  # already reported by check_model_file
    if "resemblyzer" not in sys.modules or "onnxruntime" not in sys.modules:
        return  # already reported by check_imports
    sys.path.insert(0, str(repo_root / "aura"))
    try:
        from boot import voice_model
        from boot.enrollment import VoiceEnrollment
        if Path(path).resolve() != voice_model.MODEL_PATH.resolve():
            report.fail(item, f"the app looks for the model at {voice_model.MODEL_PATH}, not at {path}")
            return
        with tempfile.TemporaryDirectory() as nobodys, contextlib.redirect_stdout(io.StringIO()):
            seconds = VoiceEnrollment(nobodys).warm_up()
    except Exception as error:
        report.fail(item, short(error))
        return
    finally:
        sys.path.pop(0)
    report.ok(item, f"a second of sound in {seconds:.1f} s")


def check_numpy_1(report):
    try:
        import numpy
    except Exception:
        return  # already reported by check_imports
    if int(numpy.__version__.split(".")[0]) < 2:
        report.ok("numpy is version 1", numpy.__version__)
    else:
        report.fail("numpy is version 1", f"found {numpy.__version__}; the Jetson onnxruntime-gpu needs NumPy 1")


def check_torch_is_cpu_build(report):
    """The app uses torch on the CPU only. A CUDA build is either PyPI's (several GB of
    libraries the Jetson cannot use) or the Jetson one (needs libraries JetPack lacks)."""
    try:
        import torch
    except Exception:
        return  # already reported by check_imports
    if torch.version.cuda is None:
        report.ok("torch is the CPU build", torch.__version__)
    else:
        report.fail("torch is the CPU build",
                    f"found {torch.__version__}, built for CUDA {torch.version.cuda}; "
                    "it must come from PyTorch's CPU index")


def check_single_onnxruntime(report):
    """The CPU build from PyPI and the Jetson build install the same module; only one may be present."""
    try:
        importlib.metadata.distribution("onnxruntime")
    except importlib.metadata.PackageNotFoundError:
        report.ok("no CPU build of onnxruntime next to the Jetson one")
    else:
        report.fail("no CPU build of onnxruntime next to the Jetson one",
                    "the 'onnxruntime' package is installed; remove it with: pip uninstall -y onnxruntime")


def check_llm_gpu(report):
    try:
        import llama_cpp
        supported = bool(llama_cpp.llama_supports_gpu_offload())
    except Exception as error:
        report.fail("LLM can use the GPU", short(error))
        return
    if supported:
        report.ok("LLM can use the GPU", f"llama-cpp-python {llama_cpp.__version__}")
    else:
        report.fail("LLM can use the GPU", "llama-cpp-python was built without CUDA; the install builds it with CUDA (--stage python)")


def check_whisper_gpu(report):
    try:
        import ctranslate2
        devices = ctranslate2.get_cuda_device_count()
        types = ctranslate2.get_supported_compute_types("cuda") if devices else set()
    except Exception as error:
        report.fail("Whisper can use the GPU", f"{short(error)}  [if libctranslate2.so is not found: --stage system]")
        return
    if devices and "float16" in types:           # COMPUTE_TYPE in aura/speech/whisper_engine.py
        report.ok("Whisper can use the GPU", f"ctranslate2 {ctranslate2.__version__}, float16 on CUDA")
    elif devices:
        report.fail("Whisper can use the GPU", f"CUDA found but float16 is not supported (supported: {sorted(types)})")
    else:
        report.fail("Whisper can use the GPU", "ctranslate2 sees no CUDA device; it must come from the Jetson index")


def sha256_of(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(8 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def check_model_file(report, kind, path, expected_sha256):
    """kind is "LLM", "small", "lock's", "wake word", "text recognition" or "voice"."""
    check_file(report, f"{kind} model file {Path(path).name}", path, expected_sha256)


def check_file(report, item, path, expected_sha256):
    if not os.path.isfile(path):
        report.fail(item, f"not found at {path}")
        return
    size = f"{os.path.getsize(path) / 1e6:,.0f} MB"
    if not expected_sha256:
        report.ok(item, f"{size}, checksum not verified")
        return
    actual = sha256_of(path)
    if actual == expected_sha256:
        report.ok(item, f"{size}, checksum matches")
    else:
        report.fail(item, f"checksum is {actual}, expected {expected_sha256}; the download is incomplete or a different file")


def check_wake_word_runs(report, path, repo_root):
    """Loads the model the way the app does and gives it one second of silence."""
    item = "wake word model runs"
    if not os.path.isfile(path):
        return  # already reported by check_model_file
    sys.path.insert(0, str(repo_root / "aura"))
    try:
        import numpy
        from speech import wake_word
        if Path(path).resolve() != wake_word.MODEL_PATH.resolve():
            report.fail(item, f"the app looks for the wake word model at {wake_word.MODEL_PATH}, not at {path}")
            return
        with contextlib.redirect_stdout(io.StringIO()):
            woke = wake_word.WakeWord(path).heard(numpy.zeros(16000, numpy.float32))
    except Exception as error:
        report.fail(item, short(error))
        return
    finally:
        sys.path.pop(0)
    if woke:
        report.fail(item, "it heard the wake phrase in silence")
    else:
        report.ok(item)


def check_a_phrase_is_written(report, path, repo_root):
    """Starts the small model's process the way the app does and has it write the phrase for a question:
    what she says while an answer is worked out (aura/llm/filler.py)."""
    item = "the small model writes a phrase"
    if not os.path.isfile(path):
        return  # already reported by check_model_file
    if importlib.util.find_spec("llama_cpp") is None:
        return  # already reported by check_imports
    question = "What is the deductible on my home insurance?"
    sys.path.insert(0, str(repo_root / "aura"))
    try:
        from llm import filler as module
        if Path(path).resolve() != (module.MODELS_DIR / module.FILLER_MODEL_FILE).resolve():
            report.fail(item, f"the app looks for the small model at {module.MODELS_DIR / module.FILLER_MODEL_FILE}, not at {path}")
            return
        filler, wrote, said = module.Filler(), [], io.StringIO()
        with contextlib.redirect_stdout(said):
            try:
                # The first is asked while the model is loaded, and waits for that; the second is timed.
                for patience in (90, 30):
                    written, began = threading.Event(), time.monotonic()
                    if not filler.ask(question, lambda *about, written=written: (wrote.append(about), written.set())):
                        break
                    # A process that ends takes the question with it and is started again, three times
                    # at the most: then it is given up, and so is this.
                    while not written.wait(0.2) and time.monotonic() - began < patience:
                        if not filler.asked_and_not_written() and not filler.ask(
                                question, lambda *about, written=written: (wrote.append(about), written.set())):
                            break
                    if not written.is_set():
                        break
            finally:
                filler.stop()
    except Exception as error:
        report.fail(item, short(error))
        return
    finally:
        sys.path.pop(0)
    if len(wrote) < 2:
        report.fail(item, "its process wrote none: " + (" | ".join(said.getvalue().splitlines()[-2:]) or "it said nothing")
                    + "  [built: llama-cpp-python]")
        return
    phrase, why, took = wrote[1]
    # What the small model wrote, before the app gave it an opening of its own ("I'll check ...": OPENINGS)
    written = (filler.wrote or {}).get("written", phrase)
    if not written.startswith(module.BEGINS):
        report.fail(item, f"it wrote {written!r} for {question!r}" + (f" ({why})" if why else ""))
    else:
        report.ok(item, f"{written!r} in {took:.2f} s, on the CPU with {module.THREADS} threads, in a process of its own")


def check_whisper_cached(report, repo_id):
    """The app loads Whisper offline. faster-whisper stores only the files it reads, not the whole repository."""
    try:
        from faster_whisper.utils import download_model
        path = download_model(
            repo_id,
            local_files_only=True,
            cache_dir=os.path.expanduser("~/.cache/huggingface/hub"),
        )
        # A finished download is a symlink to the weights. A pointer left in
        # their place is a few dozen bytes and must not count as the model.
        size = (Path(path) / "model.bin").stat().st_size
        if size < 100_000_000:
            raise RuntimeError(f"model.bin is {size} bytes")
    except Exception as error:
        report.fail("Whisper model", f"{repo_id} is not in the local cache ({short(error)})")
        return
    report.ok("Whisper model", repo_id)


def check_hub_model(report, item, repo_id):
    """The app runs with HF_HUB_OFFLINE=1, so the model must already be in the local cache."""
    try:
        from huggingface_hub import snapshot_download
        snapshot_download(repo_id, local_files_only=True)
        report.ok(item, repo_id)
    except Exception as error:
        report.fail(item, f"{repo_id} is not in the local cache ({short(error)})")


def check_silero(report):
    if (SILERO_CACHE / "hubconf.py").is_file():
        report.ok("speech detector (Silero VAD) is in the local cache")
    else:
        report.fail("speech detector (Silero VAD) is in the local cache", f"{SILERO_CACHE} not found")


def check_voice_speaks(report, program, repo_root):
    """Starts the voice's program the way the app does and has it say a word."""
    item = "the voice speaks"
    if not os.path.isfile(program):
        return  # already reported by check_file
    sys.path.insert(0, str(repo_root / "aura"))
    try:
        from speech import voice as module
        if Path(program).resolve() != module.PROGRAM.resolve():
            report.fail(item, f"the app looks for the voice's program at {module.PROGRAM}, not at {program}")
            return
        voice = module.Voice()
        with contextlib.redirect_stdout(io.StringIO()):
            try:
                seconds = sum(piece.size for piece in voice.sound_of("Ready.")) / module.SAMPLE_RATE
            finally:
                voice.stop()
    except Exception as error:
        report.fail(item, short(error))
        return
    finally:
        sys.path.pop(0)
    report.ok(item, f"{module.VOICE_FILE.name}: {seconds:.1f} s of sound for one word")


def check_text_recognition_runs(report, path, repo_root):
    """Has the ingest read a PDF whose one page is a picture of a line of text."""
    item = "text recognition runs"
    if not os.path.isfile(path):
        return  # already reported by check_model_file
    words = "The alarm code is 2749."
    sys.path.insert(0, str(repo_root / "aura"))
    try:
        import pymupdf
        from ingest import chunk, parse
        from ingest.parse import pictures
        was = pictures.ready
        pictures.ready = lambda: False      # this check is of Tesseract, the reader of print
        try:
            with tempfile.TemporaryDirectory() as folder, pymupdf.open() as typed, pymupdf.open() as scan:
                typed.new_page().insert_text((72, 100), words, fontsize=14)
                page = scan.new_page()
                page.insert_image(page.rect, pixmap=typed[0].get_pixmap(dpi=150))
                scan.save(Path(folder) / "scan.pdf")
                with contextlib.redirect_stdout(io.StringIO()):
                    read = " ".join(passage.text for passage in chunk.cut(parse.read(Path(folder) / "scan.pdf").blocks))
        finally:
            pictures.ready = was
    except Exception as error:
        report.fail(item, short(error))
        return
    finally:
        sys.path.pop(0)
    if read == words:
        report.ok(item)
    else:
        report.fail(item, f"it read {read!r} in a picture of {words!r}")


def check_pictures_are_read(report, model, sees):
    """The engine can be given a picture: llama-cpp-python's part that sees is there."""
    item = "pictures can be read"
    if not (os.path.isfile(model) and os.path.isfile(sees)):
        return
    try:
        from llama_cpp.llama_chat_format import MTMDChatHandler
        if MTMDChatHandler is None:
            raise ImportError("MTMDChatHandler")
    except Exception as error:
        report.fail(item, short(error))
        return
    report.ok(item)


def embedding_repo_id(name):
    return name if "/" in name else f"sentence-transformers/{name}"


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--models", action="store_true", help="also check the model files")
    parser.add_argument("--system-later", action="store_true",
                        help="for --prepare: a system library that stage system brings may still be missing")
    parser.add_argument("--llm-file", help="path of the LLM model file")
    parser.add_argument("--llm-sha256", default="", help="expected SHA-256 of the LLM model file")
    parser.add_argument("--filler-file", help="path of the small model's file, which writes the phrase said while an answer is worked out")
    parser.add_argument("--filler-sha256", default="", help="expected SHA-256 of the small model's file")
    parser.add_argument("--lock-voice-file", help="path of the file of the model that tells voices apart, for the lock")
    parser.add_argument("--lock-voice-sha256", default="", help="expected SHA-256 of that file")
    parser.add_argument("--wake-word-file", help="path of the wake word model file")
    parser.add_argument("--wake-word-sha256", default="", help="expected SHA-256 of the wake word model file")
    parser.add_argument("--ocr-data-file", help="path of Tesseract's data file, which scanned PDFs are read with")
    parser.add_argument("--ocr-data-sha256", default="", help="expected SHA-256 of Tesseract's data file")
    parser.add_argument("--picture-model-file", help="path of LightOnOCR, which a pictured page and a note are read with")
    parser.add_argument("--picture-model-sha256", default="", help="expected SHA-256 of LightOnOCR")
    parser.add_argument("--picture-sees-file", help="path of LightOnOCR's seeing part")
    parser.add_argument("--picture-sees-sha256", default="", help="expected SHA-256 of LightOnOCR's seeing part")
    parser.add_argument("--voice-program", help="path of the program that runs the voice's model")
    parser.add_argument("--voice-program-sha256", default="", help="expected SHA-256 of that program")
    parser.add_argument("--voice-model", help="path of the voice's model file")
    parser.add_argument("--voice-model-sha256", default="", help="expected SHA-256 of the voice's model file")
    parser.add_argument("--voice-tokenizer", help="path of the voice model's tokenizer file")
    parser.add_argument("--voice-tokenizer-sha256", default="", help="expected SHA-256 of the tokenizer file")
    parser.add_argument("--whisper-model", help="Hugging Face name of the Whisper model")
    parser.add_argument("--embedding-model", help="name of the sentence-transformers model")
    args = parser.parse_args(argv)

    report = Report()
    print(f"-- Python {sys.version.split()[0]} at {sys.executable}")
    check_imports(report, system_later=args.system_later)
    check_numpy_1(report)
    check_torch_is_cpu_build(report)
    check_single_onnxruntime(report)
    check_llm_gpu(report)
    check_whisper_gpu(report)
    repo_root = Path(__file__).resolve().parents[1]
    check_speech_is_found(report, repo_root)
    check_documents_are_looked_up(report, repo_root)

    if args.models:
        if not (args.llm_file and args.filler_file and args.lock_voice_file and args.wake_word_file and args.ocr_data_file
                and args.picture_model_file and args.picture_sees_file
                and args.whisper_model and args.embedding_model and args.voice_program and args.voice_model
                and args.voice_tokenizer):
            parser.error("--models needs --llm-file, --filler-file, --lock-voice-file, --wake-word-file, --ocr-data-file, "
                         "--picture-model-file, --picture-sees-file, "
                         "--voice-program, --voice-model, --voice-tokenizer, --whisper-model and --embedding-model")
        check_model_file(report, "LLM", args.llm_file, args.llm_sha256)
        check_model_file(report, "small", args.filler_file, args.filler_sha256)
        check_a_phrase_is_written(report, args.filler_file, repo_root)
        check_model_file(report, "lock's", args.lock_voice_file, args.lock_voice_sha256)
        check_voices_are_told_apart(report, args.lock_voice_file, repo_root)
        check_model_file(report, "wake word", args.wake_word_file, args.wake_word_sha256)
        check_wake_word_runs(report, args.wake_word_file, repo_root)
        check_model_file(report, "text recognition", args.ocr_data_file, args.ocr_data_sha256)
        check_text_recognition_runs(report, args.ocr_data_file, repo_root)
        check_model_file(report, "picture reader", args.picture_model_file, args.picture_model_sha256)
        check_model_file(report, "picture reader", args.picture_sees_file, args.picture_sees_sha256)
        check_pictures_are_read(report, args.picture_model_file, args.picture_sees_file)
        check_whisper_cached(report, args.whisper_model)
        check_hub_model(report, "embedding model", embedding_repo_id(args.embedding_model))
        check_silero(report)
        check_file(report, f"the voice's program {Path(args.voice_program).name}", args.voice_program, args.voice_program_sha256)
        check_model_file(report, "voice", args.voice_model, args.voice_model_sha256)
        check_model_file(report, "voice", args.voice_tokenizer, args.voice_tokenizer_sha256)
        check_voice_speaks(report, args.voice_program, repo_root)

    if report.missing:
        print(f"-- {report.missing} required item(s) missing")
        return 1
    print("-- every required item is in place")
    return 0


if __name__ == "__main__":
    sys.exit(main())
