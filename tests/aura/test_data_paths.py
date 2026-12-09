"""The voice path reads the document index from the repo's data folder.

The ingest watcher writes the index to <repo>/data/embeddings. The voice path
used to read it from /app/data/embeddings, which only pointed at the same
folder because the memory service's launch script created an /app symlink.
That script is gone, so on a new board /app does not exist: the voice path
must name the folder itself, or documents are ingested and never found.
"""

import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]


def test_voice_path_opens_the_index_the_ingest_watcher_writes(monkeypatch):
    calls = []
    fake_rag = types.ModuleType("rag")
    fake_rag.get_rag_client = lambda **kwargs: calls.append(kwargs) or object()
    monkeypatch.setitem(sys.modules, "rag", fake_rag)
    monkeypatch.syspath_prepend(str(REPO / "aura"))

    from voice.llm_engine import LLMEngine

    assert LLMEngine()._get_rag_client() is not None
    assert calls == [{"base_dir": str(REPO / "data")}]


def test_app_code_does_not_read_through_the_app_symlink():
    offenders = [
        str(path.relative_to(REPO))
        for path in sorted((REPO / "aura").rglob("*.py"))
        if "/app/data" in path.read_text(errors="replace")
    ]
    assert offenders == []
