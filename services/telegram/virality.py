"""
virality -- Forward tracking, the #1 viral signal the bot does not record yet.

Replies and reactions get logged (metrics.py); forwards do not. But a forward
is the strongest organic-reach signal on Telegram: it carries a message out of
the room it was said in, in front of an audience the bot never touched. Growth
without ramping volume (which got us kicked from 12/23 groups) means making the
messages we ALREADY send travel further -- so we have to be able to see them
travel. This module is that instrument.

Two pieces, both stdlib-only, both self-contained:

  record_engagement(event, chat_id, ...) -- the shared low-level logger. Appends
    ONE line to config.ENGAGEMENT_METRICS_FILE in the exact shape the rest of the
    bot uses (metrics.py): event/chat_id/message_id/type/topic/text + a "ts". It
    is deliberately unconditional -- a logger that silently no-ops is the "silent
    success" trap; the CALLER decides whether an event is worth recording.

  forward_signal(update_or_message) -- pure detector. Given a Telegram update or
    message (a plain dict works too), returns a small dict describing the forward,
    or None when the message is not a forward. No I/O, no side effects.

Wiring (the CoS adds this to bot.py's message handler AFTER the feed/DM write,
next to the existing forward-provenance block around line 1268 -- ONE call):

    from virality import forward_signal, record_engagement
    _fs = forward_signal(msg)
    if _fs is not None:
        record_engagement("forward", chat_id, message_id=msg.message_id,
                           type="forward", from_bot=_fs["from_bot"],
                           origin=_fs["origin"],
                           orig_message_id=_fs["orig_message_id"])

A "forward" line where from_bot is True is one of OUR messages being carried into
a new room -- the reach signal growth_report can weight above a same-room reply.
"""

from __future__ import annotations

import json
import logging
import time

import config

log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Shared logger -- writes the same jsonl the rest of the bot reads
# ---------------------------------------------------------------------------
def record_engagement(
    event: str,
    chat_id: int,
    message_id=None,
    type: str = "",
    topic: str = "",
    text: str = "",
    **extra,
) -> None:
    """Append one engagement event to config.ENGAGEMENT_METRICS_FILE.

    Matches metrics.py's line shape exactly: event/chat_id/message_id/type/
    topic/text, plus a rounded "ts", plus any **extra fields the caller
    supplies (e.g. from_bot/origin/orig_message_id for a forward). Field
    lengths are clamped like record_sent so a pasted essay cannot bloat the
    log. Never raises -- a failed write is logged loudly, not swallowed
    silently, so a broken metrics path is visible instead of pretending.
    """
    record = {
        "event": event,
        "chat_id": chat_id,
        "message_id": message_id,
        "type": type,
        "topic": topic[:120],
        "text": text[:200],
    }
    record.update(extra)
    record["ts"] = round(time.time(), 2)
    try:
        with open(config.ENGAGEMENT_METRICS_FILE, "a") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except OSError as e:
        log.error("virality.record_engagement write FAILED (%s): %s",
                  e, event)


# ---------------------------------------------------------------------------
# Forward detection -- works on PTB objects and on plain dicts
# ---------------------------------------------------------------------------
def _get(obj, name):
    """Read attribute or dict key `name` off a PTB object or a plain dict."""
    if obj is None:
        return None
    if isinstance(obj, dict):
        return obj.get(name)
    return getattr(obj, name, None)


def _is_our_bot(user) -> bool:
    """True if a forward-origin user is OUR bot.

    Matches by username against config.BOT_USERNAME (case-insensitive, the
    stable identity the handler already keys on in brain.py). Falls back to
    the is_bot flag being usable but is conservative: unknown -> False, so a
    forward is only ever CREDITED to us when we can actually confirm it.
    """
    if user is None:
        return False
    ours = (config.BOT_USERNAME or "").lstrip("@").lower()
    uname = (_get(user, "username") or "").lstrip("@").lower()
    if ours and uname:
        return uname == ours
    return False


def forward_signal(update_or_message):
    """Detect whether a message is a forward; describe it if so.

    Accepts a Telegram Update (unwrapped to .message/.channel_post),
    a Message, or a plain dict mirroring either. Returns:

        {"from_bot": bool, "origin": str, "orig_message_id": int|None}

    or None when the message is not a forward. Detection covers both the
    modern forward_origin object and the legacy forward_from /
    forward_from_chat / forward_from_message_id fields.
    """
    obj = update_or_message
    # Unwrap an Update to its carried message.
    msg = _get(obj, "message") or _get(obj, "channel_post")
    if msg is None:
        msg = obj  # already a message (or a message-shaped dict)

    fwd_origin = _get(msg, "forward_origin")
    fwd_from = _get(msg, "forward_from")            # legacy: origin User
    fwd_from_chat = _get(msg, "forward_from_chat")  # legacy: origin Chat
    fwd_from_mid = _get(msg, "forward_from_message_id")

    if fwd_origin is None and fwd_from is None and \
            fwd_from_chat is None and fwd_from_mid is None:
        return None  # not a forward

    orig_message_id = fwd_from_mid
    from_bot = False
    origin = "unknown"

    if fwd_origin is not None:
        # MessageOrigin: type in {user, hidden_user, chat, channel}
        otype = _get(fwd_origin, "type") or "origin"
        sender_user = _get(fwd_origin, "sender_user")
        sender_chat = (_get(fwd_origin, "chat")
                       or _get(fwd_origin, "sender_chat"))
        if orig_message_id is None:
            orig_message_id = _get(fwd_origin, "message_id")
        if _is_our_bot(sender_user):
            from_bot = True
            origin = "bot"
        elif sender_user is not None:
            origin = f"user:{_get(sender_user, 'id')}"
        elif sender_chat is not None:
            origin = f"chat:{_get(sender_chat, 'id')}"
        else:
            # hidden_user (privacy-restricted) carries only a name
            origin = str(otype)
    else:
        # Legacy fields
        if _is_our_bot(fwd_from):
            from_bot = True
            origin = "bot"
        elif fwd_from is not None:
            origin = f"user:{_get(fwd_from, 'id')}"
        elif fwd_from_chat is not None:
            origin = f"chat:{_get(fwd_from_chat, 'id')}"

    return {
        "from_bot": from_bot,
        "origin": origin,
        "orig_message_id": orig_message_id,
    }
