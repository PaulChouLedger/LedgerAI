"""
voice.router -- Picks the emotional style TTS uses for a reply.
"""

from __future__ import annotations


def choose_style(user_text: str, reply_text: str, model: str) -> str:
    u = (user_text or "").lower()
    r = (reply_text or "").lower()

    if any(k in u for k in [
        "error", "debug", "stack", "trace", "cuda", "latency",
        "vad", "systemd", "linux", "jetson", "orin",
    ]):
        return "technical"
    if any(k in u for k in ["sorry", "anxious", "overwhelmed", "hard day", "stressed"]) or \
       any(k in r for k in ["i hear you", "that sounds hard"]):
        return "empathy"
    if any(k in u for k in ["urgent", "now", "stop", "immediately", "asap"]) or \
       any(k in r for k in ["do this", "right now", "one thing at a time"]):
        return "assertive"
    if any(k in u for k in ["haha", "joke", "funny"]):
        return "playful"
    if any(k in u for k in ["good morning", "hello", "hi", "good evening"]):
        return "warm"
    if model == "qwen":
        return "technical"
    return "neutral"
