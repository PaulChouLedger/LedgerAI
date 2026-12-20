"""
boot.summary -- Whether her next greeting is a summary report's line, and which.

The summary reports are kept by llm/digest.py; the lines are
boot/conversation_engine.py's. This reads the store at each greeting (the
welcome after a start, the lock's greeting, and "I'm here. Go ahead." after
sleep), so a summary written while the app was down is said too, and said
once: the conversation says "digest.said" or "digest.asked" when the line
has been said to its end, and the writing keeps that in the store.

aura.py hands this module to the conversation (dialog/conversation.py's
`greets_with_the_summary`), which may not reach into boot itself: what it
says of a summary and how it hears his yes or no are all here.

Nothing here asks the model; the lines are said by the voice as they are.
"""

from __future__ import annotations

from pathlib import Path

from boot.conversation_engine import summary_answer, summary_line  # noqa: F401  (the conversation's, by aura.py)


def summary_due(data_dir=None) -> tuple[str, str]:
    """What the store says is due at the next greeting: ("ready", its id),
    ("asks", "") or ("", ""). Ready comes first; the question waits for a
    greeting of its own. A store that cannot be read gives the regular greeting."""
    try:
        from core import config
        from llm import digest
        data_dir = Path(data_dir or config.DATA_DIR)
        store = digest.Digests(digest.folder(data_dir))
        id = store.to_say()
        if id:
            return "ready", id
        if store.to_ask(digest.documents_in(data_dir / "input")):
            return "asks", ""
    except Exception as e:
        print(f"[conversation] The summary reports could not be looked at: {type(e).__name__}")
    return "", ""


def summary_greeting(hello: bool, name: str = "", data_dir=None) -> tuple[str, str, dict]:
    """The greeting of the moment if a summary is ready or he is to be asked:
    (the line, the event that marks it when it has been said to its end, its
    values); ("", "", {}) when the greeting is the regular one. `hello`: the
    welcome or the lock's greeting, which begin with a hello and the name."""
    due, id = summary_due(data_dir)
    if due == "ready":
        return summary_line("summary_ready_hello" if hello else "summary_ready", name), "digest.said", {"id": id}
    if due == "asks":
        return summary_line("summary_asks_hello" if hello else "summary_asks", name), "digest.asked", {}
    return "", "", {}
