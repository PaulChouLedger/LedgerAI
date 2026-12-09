"""
services.health -- Lightweight service health checks.

Whisper and the LLM run inside aura.py, so a check is a look at whether the
engine has loaded. There are no HTTP services left to ping.
"""

from __future__ import annotations


def check_service(name: str) -> bool:
    """Return True when the named in-process engine ('whisper' or 'llm') is loaded."""
    if name == "whisper":
        try:
            from voice.whisper_engine import whisper_engine
            return whisper_engine.loaded
        except Exception:
            return False
    if name == "llm":
        try:
            from voice.llm_engine import llm_engine
            return llm_engine.loaded
        except Exception:
            return False
    return False


def ensure_containers() -> None:
    """No-op, kept for the boot orchestrator. Nothing is started outside aura.py."""
    print("[health] Whisper+LLM run in-process; no external services to start")
