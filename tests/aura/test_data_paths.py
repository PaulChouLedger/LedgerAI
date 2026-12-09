"""The code on the board finds its files from where the repo is.

Nothing on the boot path may name an account, a home folder, or one of the
old shortcuts in the filesystem root (/app, /models). Those only existed on
boards set up by hand: the ingest watcher wrote the document index to
<repo>/data/embeddings while the voice path read /app/data/embeddings, and
the two were the same folder only where someone had made the /app link.
"""

import re
import subprocess
import sys
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

# Files that run on the board at boot or inside the app.
BOOT_PATH_FILES = (sorted((REPO / "aura").rglob("*.py")) + sorted((REPO / "rag").rglob("*.py"))
                   + sorted((REPO / "boot").glob("*.sh")))

FIXED_LOCATIONS = {
    "a home folder": re.compile(r"/home/\w"),
    "the /app shortcut": re.compile(r"""["'=\s]/app/"""),
    "the /models shortcut": re.compile(r"""["'=\s]/models/"""),
}


def test_voice_path_opens_the_index_the_ingest_watcher_writes(monkeypatch):
    calls = []
    fake_rag = types.ModuleType("rag")
    fake_rag.get_rag_client = lambda **kwargs: calls.append(kwargs) or object()
    monkeypatch.setitem(sys.modules, "rag", fake_rag)
    monkeypatch.syspath_prepend(str(REPO / "aura"))

    from voice.llm_engine import LLMEngine

    assert LLMEngine()._get_rag_client() is not None
    assert calls == [{"base_dir": str(REPO / "data")}]


@pytest.mark.parametrize("what", sorted(FIXED_LOCATIONS))
def test_boot_path_code_does_not_name_a_fixed_location(what):
    pattern = FIXED_LOCATIONS[what]
    offenders = [
        f"{path.relative_to(REPO)}:{number}"
        for path in BOOT_PATH_FILES
        for number, line in enumerate(path.read_text(errors="replace").splitlines(), start=1)
        if pattern.search(line)
    ]
    assert offenders == [], f"these lines name {what}"


def test_the_check_above_sees_the_lines_it_is_meant_to_catch():
    assert FIXED_LOCATIONS["a home folder"].search("source /home/ledger/aura-env/bin/activate")
    assert FIXED_LOCATIONS["the /app shortcut"].search('settings = "/app/data/app_settings.json"')
    assert FIXED_LOCATIONS["the /models shortcut"].search('model_path = "/models/Qwen.gguf"')
    assert not FIXED_LOCATIONS["the /models shortcut"].search('requests.get(f"{LLM_URL}/models/status")')


def test_model_folder_is_inside_the_repo(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from core import config

    assert config.MODELS_DIR == REPO / "models"


def test_boot_paths_follow_the_repo_folder_and_the_account(tmp_path):
    """boot/paths.sh, copied into a repo with another name, run by another account."""
    repo = tmp_path / "SomeOtherName"
    (repo / "boot").mkdir(parents=True)
    (repo / "boot" / "paths.sh").write_text((REPO / "boot" / "paths.sh").read_text())

    result = subprocess.run(
        ["bash", "-c", f'source "{repo}/boot/paths.sh"; echo "$AURA_REPO_DIR"; echo "$AURA_VENV_DIR"'],
        cwd="/", env={"HOME": "/home/someone", "PATH": "/usr/bin:/bin"},
        capture_output=True, text=True, check=True,
    )
    repo_dir, venv_dir = result.stdout.splitlines()
    assert Path(repo_dir).resolve() == repo.resolve()
    assert venv_dir == "/home/someone/aura-env"


def test_boot_script_takes_its_paths_from_paths_sh():
    script = (REPO / "boot" / "start_aura.sh").read_text()
    assert 'source "$(dirname "${BASH_SOURCE[0]}")/paths.sh"' in script
    assert 'source "$AURA_VENV_DIR/bin/activate"' in script
    assert 'cd "$AURA_REPO_DIR/aura"' in script
