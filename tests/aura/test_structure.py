"""Which of the app's packages may use which.

aura/ is one package per part of the device. A part that reaches into another
it has no business with is how they grow together again, so the allowed uses
are written down here and an import outside them fails.

- core uses none of the others, and everything may use core;
- rag stands alone: the ingest watcher runs it in its own process, without the app;
- ingest stands alone too, and uses nothing of rag, which it is to take the place of;
- screen is the screen, drawn with Qt Quick (PySide6). It and aura.py, which shows it, are the only code
  that uses Qt: the other parts say what they do on the bus, and the screen hears them there;
- aura.py starts the parts and connects them.
"""

import ast
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
AURA = REPO / "aura"

MAY_USE = {
    "core": set(),
    "rag": set(),
    "ingest": set(),
    "speech": {"core"},
    "llm": {"core", "rag", "ingest"},       # the documents are asked for through ingest/api.py
    "dialog": {"core", "llm"},
    "device": {"core", "speech", "llm"},            # health reports whether Whisper and the LLM loaded
    "boot": {"core", "speech", "llm", "device"},
    "screen": {"core", "PySide6"},
    "aura.py": {"core", "rag", "speech", "llm", "dialog", "device", "boot", "screen", "PySide6"},
}
PACKAGES = sorted(path.name for path in AURA.iterdir() if (path / "__init__.py").exists())


def uses(part: str) -> dict[str, str]:
    """Every other part (or Qt binding) the files of `part` import -> one file that does."""
    files = [AURA / part] if part.endswith(".py") else sorted((AURA / part).rglob("*.py"))
    found = {}
    for path in files:
        for node in ast.walk(ast.parse(path.read_text(), filename=str(path))):
            if isinstance(node, ast.ImportFrom) and node.level == 0:
                modules = [node.module]
            elif isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            else:
                continue
            for module in modules:
                top = module.split(".")[0]
                if top != part and (top in PACKAGES or top in ("PyQt5", "PySide6")):
                    found.setdefault(top, str(path.relative_to(REPO)))
    return found


def test_every_part_of_the_app_is_listed():
    assert sorted(MAY_USE) == sorted(PACKAGES + ["aura.py"])
    assert [path.name for path in AURA.glob("*.py")] == ["aura.py"], "aura.py is the only file outside a package"


@pytest.mark.parametrize("part", sorted(MAY_USE))
def test_a_part_uses_only_what_it_is_allowed_to(part):
    not_allowed = {used: file for used, file in uses(part).items() if used not in MAY_USE[part]}
    assert not_allowed == {}, f"{part} may use {sorted(MAY_USE[part]) or 'no other part'}"


def test_the_scan_sees_each_way_of_importing(tmp_path, monkeypatch):
    monkeypatch.setattr("test_structure.AURA", tmp_path)
    monkeypatch.setattr("test_structure.REPO", tmp_path)
    (tmp_path / "speech").mkdir()
    (tmp_path / "speech" / "listener.py").write_text(
        "import screen.screen\n"
        "from core.bus import bus\n"
        "from speech.wake_word import WakeWord\n"
        "from . import alsa_mic\n"
        "def later():\n"
        "    from PyQt5.QtCore import QTimer\n"
        "    from PySide6.QtQuick import QQuickView\n"
        "    import numpy\n"
    )
    assert uses("speech") == {"screen": "speech/listener.py", "core": "speech/listener.py", "PyQt5": "speech/listener.py",
                              "PySide6": "speech/listener.py"}
