"""
annoyance -- courtesy backoff that replaces the pilot leash (2026-09-12).

Owner directive, releasing the leash: "take the leash off, [but] be cognizant
of her annoying them, be apologetic but still dignified, and do exponential
backoff of that user and/or group."

With PILOT_MODE lifted Aura may speak/reach out widely. The safety is no longer
a static allowlist -- it is this: every negative signal (a complaint, a "stop",
a mute, a kick, a thumbs-down) exponentially backs off her *proactive* contact
with that user AND that group. Positive engagement decays the backoff. The first
strong signal in an episode earns one dignified apology -- not grovelling; Aura
is an equal (see Aura docs: aura-is-an-equal) -- and then she goes quiet for a
while that doubles with each further rebuff.

Scope: this gates only *self-initiated* contact (socialite DMs, lull breakers,
cold-group posts, cultivation). A direct address -- a mention or an inbound DM --
is always answered; ignoring someone who is talking TO her would be the opposite
of courtesy.

This module NEVER raises into a handler (same policy as growth_events): losing a
backoff update is bad, dropping the message it guarded is worse. It has no
dependency on config/bot so it can be imported from anywhere, including tests.
"""

from __future__ import annotations

import json
import logging
import os
import time
from pathlib import Path

log = logging.getLogger(__name__)

_DIR = Path(os.environ.get(
    "AURA_TG_GROWTH_DIR",
    str(Path(__file__).resolve().parents[2] / "data" / "telegram")))
_DIR.mkdir(parents=True, exist_ok=True)
STATE_FILE = _DIR / "annoyance.json"

# Weight each signal adds to a scope's backoff level. Level drives the
# exponential: cooldown = BASE_S * 2**level, capped.
_WEIGHT = {
    "removed":   4,   # kicked from a group -- the loudest thing a room can say
    "stop":      3,   # "stop", "shut up", "leave me alone", /aurastop
    "mute":      3,
    "complaint": 2,   # implicit-complaint detector fired
    "block":     4,
    "reaction":  1,   # a negative emoji on one of her messages
    "ignored":   1,   # a proactive reach-out that drew no engagement
}
_STRONG = {"removed", "stop", "mute", "complaint", "block"}  # these earn an apology

BASE_S = int(os.environ.get("AURA_ANNOY_BASE_S", "3600"))    # 1h first step
LEVEL_CAP = 8                                                # 2**8 hard ceiling on the exponent
MAX_COOLDOWN_S = int(os.environ.get("AURA_ANNOY_MAX_S", str(21 * 86400)))  # 3 weeks
DECAY_S = int(os.environ.get("AURA_ANNOY_DECAY_S", str(4 * 86400)))  # quiet time that sheds one level
APOLOGY_COOLDOWN_S = 12 * 3600  # at most one apology per scope per 12h


def _now() -> float:
    return time.time()


def _load() -> dict:
    try:
        if STATE_FILE.exists():
            return json.loads(STATE_FILE.read_text())
    except (json.JSONDecodeError, OSError) as e:
        log.error("annoyance state unreadable (%s) -- starting clean this read", e)
    return {"u": {}, "c": {}}


def _save(state: dict) -> None:
    try:
        tmp = STATE_FILE.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(state))
        tmp.replace(STATE_FILE)
    except OSError as e:
        log.error("annoyance state save FAILED: %s", e)


def _bucket(state: dict, kind: str) -> dict:
    return state["u"] if kind == "u" else state["c"]


def _decayed_level(entry: dict) -> int:
    """Level after natural time-decay since the last negative."""
    lvl = int(entry.get("lvl", 0))
    last = entry.get("last_neg", 0)
    if lvl > 0 and last:
        shed = int((_now() - last) // DECAY_S)
        if shed > 0:
            lvl = max(0, lvl - shed)
    return lvl


def _entry(state: dict, kind: str, sid) -> dict:
    return _bucket(state, kind).get(str(sid), {})


def _suppressed_one(entry: dict) -> bool:
    if not entry:
        return False
    if _decayed_level(entry) <= 0:
        return False
    return entry.get("until", 0) > _now()


# --------------------------------------------------------------------------
# public API
# --------------------------------------------------------------------------

def suppressed(chat_id=None, user_id=None) -> bool:
    """Should a PROACTIVE contact be held back right now? True if either the
    user or the group is inside its backoff window. Reactive replies must NOT
    call this -- they answer regardless."""
    try:
        state = _load()
        if user_id is not None and _suppressed_one(_entry(state, "u", user_id)):
            return True
        if chat_id is not None and _suppressed_one(_entry(state, "c", chat_id)):
            return True
    except Exception as e:  # never break a send-decision path
        log.error("annoyance.suppressed failed: %s", e)
    return False


def _register(state: dict, kind: str, sid, weight: int) -> None:
    b = _bucket(state, kind)
    e = b.get(str(sid), {})
    lvl = _decayed_level(e) + weight
    exp = min(lvl, LEVEL_CAP)
    cooldown = min(BASE_S * (2 ** exp), MAX_COOLDOWN_S)
    e["lvl"] = lvl
    e["last_neg"] = _now()
    e["until"] = _now() + cooldown
    b[str(sid)] = e


def note_negative(chat_id=None, user_id=None, kind: str = "complaint") -> dict:
    """Record a negative signal against the user and/or group. Returns
    {"owes_apology": bool, "cooldown_h": float} so the caller can send one
    dignified line. Never raises."""
    out = {"owes_apology": False, "cooldown_h": 0.0}
    try:
        weight = _WEIGHT.get(kind, 2)
        state = _load()
        if user_id is not None:
            _register(state, "u", user_id, weight)
        if chat_id is not None:
            _register(state, "c", chat_id, weight)
        # apology decision (per most-specific scope available)
        if kind in _STRONG:
            skind, sid = ("u", user_id) if user_id is not None else ("c", chat_id)
            if sid is not None:
                e = _bucket(state, skind)[str(sid)]
                if _now() - e.get("apo", 0) > APOLOGY_COOLDOWN_S:
                    e["apo"] = _now()
                    out["owes_apology"] = True
                until = e.get("until", _now())
                out["cooldown_h"] = round(max(0.0, until - _now()) / 3600.0, 1)
        _save(state)
    except Exception as e:
        log.error("annoyance.note_negative failed: %s", e)
    return out


def note_positive(chat_id=None, user_id=None) -> None:
    """A positive engagement (a like, a reply to her, a warm exchange) sheds one
    backoff level from the relevant scope(s)."""
    try:
        state = _load()
        changed = False
        for kind, sid in (("u", user_id), ("c", chat_id)):
            if sid is None:
                continue
            b = _bucket(state, kind)
            e = b.get(str(sid))
            if not e:
                continue
            lvl = max(0, _decayed_level(e) - 1)
            e["lvl"] = lvl
            e["last_pos"] = _now()
            if lvl == 0:
                e["until"] = 0
            changed = True
        if changed:
            _save(state)
    except Exception as e:
        log.error("annoyance.note_positive failed: %s", e)


_APOLOGIES = [
    "Understood — I'll give you the room. I'm here if you want me.",
    "Noted. I'll step back and go quiet. Say the word if that changes.",
    "Fair enough — I'll leave you to it. Around when you need me.",
    "Point taken. I'll hold off. You know where to find me.",
]


def apology_text(seed: int = 0) -> str:
    """A dignified, non-grovelling apology. Stable per-scope via seed so the
    same person doesn't get a different line each time."""
    return _APOLOGIES[abs(int(seed)) % len(_APOLOGIES)]


def status(chat_id=None, user_id=None) -> dict:
    """Debug/inspection helper (used by an owner command)."""
    state = _load()
    out = {}
    if user_id is not None:
        e = _entry(state, "u", user_id)
        out["user"] = {"level": _decayed_level(e),
                       "cooldown_h": round(max(0.0, e.get("until", 0) - _now()) / 3600, 1)}
    if chat_id is not None:
        e = _entry(state, "c", chat_id)
        out["chat"] = {"level": _decayed_level(e),
                       "cooldown_h": round(max(0.0, e.get("until", 0) - _now()) / 3600, 1)}
    return out
