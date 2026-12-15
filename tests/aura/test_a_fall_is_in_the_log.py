"""A fall of the app's whole process leaves in the log what each thread was doing (aura/aura.py).

On 14 December the app on the Orin NX was ended by a segmentation fault in a library, and its log had not a
word of it: which thread it was, and whether it was in Qt, in the model or in the sound, could not be told.
aura.py now has Python's own fault handler write that to the error output, which on a board is the journal.

The top of aura.py is run here as it stands, in a process of its own that is then ended by the same signal.
Limit: the signal is sent, not caused by a fault in a library; what Python writes is the same.
"""
import signal
import subprocess
import sys
from pathlib import Path

AURA_PY = Path(__file__).resolve().parents[2] / "aura" / "aura.py"
SWITCHED_ON = "faulthandler.enable()\n"

THEN = '''
import threading, time

def another_thread():
    time.sleep(30)

def the_one_that_falls():
    os.kill(os.getpid(), signal.{signal})

threading.Thread(target=another_thread, daemon=True).start()
time.sleep(0.2)
the_one_that_falls()
time.sleep(5)
'''


def the_top_of_aura_py() -> str:
    """aura.py from its first line to the line that switches the fault handler on."""
    source = AURA_PY.read_text()
    assert source.count(SWITCHED_ON) == 1
    return source[:source.index(SWITCHED_ON) + len(SWITCHED_ON)]


def fallen(by: str) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, "-c", the_top_of_aura_py() + THEN.format(signal=by)],
                          capture_output=True, text=True, timeout=30)


def test_it_is_switched_on_before_anything_but_pythons_own_is_imported():
    """A fall while a library is loading is one of those that said nothing: onnxruntime ended a Python so on a
    new Orin NX with four cores off (CLAUDE.md, "New board")."""
    top = the_top_of_aura_py()
    imported = [line.split()[1].split(".")[0] for line in top.splitlines() if line.startswith(("import ", "from "))]
    assert "faulthandler" in imported
    assert set(imported) <= set(sys.stdlib_module_names) | {"__future__"}
    assert "sys.path.insert" not in top, "before the app's own folder is on the path, so before any of its parts"


def test_a_segmentation_fault_leaves_where_every_thread_was_and_which_one_fell():
    ended = fallen("SIGSEGV")
    assert "Fatal Python error: Segmentation fault" in ended.stderr
    the_falling_one = ended.stderr[ended.stderr.index("Current thread 0x"):].split("\n\n")[0]
    assert "in the_one_that_falls" in the_falling_one
    assert "in another_thread" not in the_falling_one
    assert "in another_thread" in ended.stderr, "and what the others were doing"


def test_the_process_still_ends_by_the_signal_so_the_unit_starts_it_again_as_before():
    """systemd's `Restart=` and its line "Main process exited, code=dumped, status=11/SEGV" are as they were."""
    assert fallen("SIGSEGV").returncode == -signal.SIGSEGV


def test_an_abort_is_written_too():
    """llama.cpp ends the process so when a check of its own fails (GGML_ASSERT; "LLM and RAG")."""
    ended = fallen("SIGABRT")
    assert "Fatal Python error: Aborted" in ended.stderr
    assert "in the_one_that_falls" in ended.stderr
    assert ended.returncode == -signal.SIGABRT
