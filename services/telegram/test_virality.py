"""
test_virality -- forward detection + shared engagement logger.

No Telegram, no LLM, no production data: synthetic message dicts and a temp
metrics file (config.ENGAGEMENT_METRICS_FILE monkeypatched). Proves:

  1. a plain (non-forwarded) message -> forward_signal returns None
  2. a forwarded message -> origin detected, from_bot False
  3. a forward of OUR bot's own message -> from_bot True
  4. record_engagement writes a valid "forward" line to the temp file,
     matching the existing metrics shape (event/chat_id/message_id/type/
     topic/text/ts) plus the forward extras -- and never touches prod data

Run:  python3 test_virality.py     (from services/telegram)
"""

import json
import tempfile
from pathlib import Path

import config

# Redirect the shared log to a temp file BEFORE importing/using the logger,
# and give the bot a known username so from_bot detection has something to
# match against. Both are monkeypatched on the config module the code reads.
_TMP = Path(tempfile.mkdtemp(prefix="tg_virality_test_"))
config.ENGAGEMENT_METRICS_FILE = _TMP / "engagement_metrics.jsonl"
config.BOT_USERNAME = "AuraLedgerBot"

import virality  # noqa: E402  (after the monkeypatch)


def _read_lines():
    p = config.ENGAGEMENT_METRICS_FILE
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def test_plain_message_is_not_a_forward():
    msg = {"message_id": 100, "chat": {"id": -1001},
           "text": "just a normal message"}
    assert virality.forward_signal(msg) is None
    # also via an Update wrapper
    assert virality.forward_signal({"message": msg}) is None
    print("  [ok] plain message -> None")


def test_forwarded_message_detected():
    msg = {
        "message_id": 200,
        "chat": {"id": -1002},
        "text": "someone else's hot take",
        "forward_origin": {
            "type": "user",
            "sender_user": {"id": 777, "username": "randstranger",
                            "is_bot": False},
        },
        "forward_from_message_id": 42,
    }
    sig = virality.forward_signal(msg)
    assert sig is not None, "expected a forward, got None"
    assert sig["from_bot"] is False, sig
    assert sig["origin"] == "user:777", sig
    assert sig["orig_message_id"] == 42, sig
    print(f"  [ok] forward detected -> {sig}")

    # legacy field shape (older Bot API payloads) still works
    legacy = {
        "message_id": 201,
        "chat": {"id": -1002},
        "forward_from_chat": {"id": -1009, "title": "Some Channel"},
        "forward_from_message_id": 7,
    }
    lsig = virality.forward_signal(legacy)
    assert lsig is not None and lsig["from_bot"] is False, lsig
    assert lsig["origin"] == "chat:-1009", lsig
    assert lsig["orig_message_id"] == 7, lsig
    print(f"  [ok] legacy forward detected -> {lsig}")


def test_forward_of_our_own_message():
    msg = {
        "message_id": 300,
        "chat": {"id": -1003},
        "text": "the thing Aura said, now travelling",
        "forward_origin": {
            "type": "user",
            "sender_user": {"id": 999, "username": "AuraLedgerBot",
                            "is_bot": True},
            "message_id": 55,
        },
    }
    sig = virality.forward_signal(msg)
    assert sig is not None, "expected a forward, got None"
    assert sig["from_bot"] is True, sig
    assert sig["origin"] == "bot", sig
    assert sig["orig_message_id"] == 55, sig
    print(f"  [ok] forward of OUR message -> {sig}")


def test_record_engagement_writes_valid_forward_line():
    before = len(_read_lines())
    msg = {
        "message_id": 300,
        "chat": {"id": -1003},
        "forward_origin": {
            "type": "user",
            "sender_user": {"id": 999, "username": "AuraLedgerBot",
                            "is_bot": True},
            "message_id": 55,
        },
    }
    sig = virality.forward_signal(msg)
    # exactly what the bot handler will do on a detected forward
    virality.record_engagement(
        "forward", -1003, message_id=300, type="forward",
        from_bot=sig["from_bot"], origin=sig["origin"],
        orig_message_id=sig["orig_message_id"])

    lines = _read_lines()
    assert len(lines) == before + 1, "expected exactly one new line"
    rec = lines[-1]
    # shape matches the shared engagement_metrics.jsonl contract
    for k in ("event", "chat_id", "message_id", "type", "topic", "text", "ts"):
        assert k in rec, f"missing key {k!r} in {rec}"
    assert rec["event"] == "forward", rec
    assert rec["chat_id"] == -1003, rec
    assert rec["message_id"] == 300, rec
    assert rec["from_bot"] is True, rec
    assert rec["origin"] == "bot", rec
    assert rec["orig_message_id"] == 55, rec
    assert isinstance(rec["ts"], (int, float)) and rec["ts"] > 0, rec
    print(f"  [ok] forward line written -> {rec}")


def test_writes_to_temp_not_prod():
    # the monkeypatched path is under the temp dir, never data/telegram
    assert str(config.ENGAGEMENT_METRICS_FILE).startswith(str(_TMP)), \
        "test must not touch production metrics"
    print(f"  [ok] writing to temp only -> {config.ENGAGEMENT_METRICS_FILE}")


if __name__ == "__main__":
    tests = [
        test_plain_message_is_not_a_forward,
        test_forwarded_message_detected,
        test_forward_of_our_own_message,
        test_record_engagement_writes_valid_forward_line,
        test_writes_to_temp_not_prod,
    ]
    failed = 0
    for t in tests:
        print(t.__name__)
        try:
            t()
        except AssertionError as e:
            failed += 1
            print(f"  [FAIL] {e}")
    print()
    if failed:
        print(f"FAILED: {failed}/{len(tests)} test(s)")
        raise SystemExit(1)
    print(f"PASSED: {len(tests)}/{len(tests)} tests")
