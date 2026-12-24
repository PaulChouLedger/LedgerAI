"""Tests for what was counted of a conversation, said in words (aura/llm/chats.py).

These are the cases of tests/aura/test_rag_chats.py that are of how a count is said, which went with
the code on 19 December when aura/rag/ was deleted; how a conversation is read and counted is held
by tests/aura/test_ingest_chat.py.

Every name and word in them is made up.

Run:  .venv/bin/python -m pytest tests/aura/test_llm_chats.py -q
"""

import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from llm import chats                                   # noqa: E402


def test_what_is_counted_of_a_conversation_is_one_and_nothing_else_is():
    counted = {"kind": "conversation", "title": "Tobias Renner", "messages": 4,
               "by": [["Mara Lind", 2], ["Tobias Renner", 2]], "first": "2025-06-14", "last": "2025-07-03",
               "months": [["2025-06", 3], ["2025-07", 1]]}
    assert chats.is_one(counted) and not chats.is_one({}) and not chats.is_one(None) and not chats.is_one({"kind": "conversation"})


def test_it_is_said_in_words():
    counted = {"kind": "conversation", "title": "Tobias Renner", "messages": 1430, "by": [["Tobias Renner", 720], ["Mara Lind", 710]],
               "first": "2025-06-14", "last": "2026-09-26", "months": [["2025-06", 72], ["2026-09", 61]]}
    assert chats.described(counted) == ('a conversation named "Tobias Renner" of 1,430 messages, from 14 June 2025 to 26 September 2026: '
                                        '720 from Tobias Renner and 710 from Mara Lind')
    assert chats.described(counted, whose=False) == \
        'a conversation named "Tobias Renner" of 1,430 messages, from 14 June 2025 to 26 September 2026'
    assert chats.by_month(counted) == "June 2025: 72; September 2026: 61"
    assert chats.described({}) == "" and chats.by_month({}) == "" and chats.described({"kind": "something else", "messages": 3}) == ""


@pytest.mark.parametrize("counted, said", [
    ({"messages": 1, "by": [["Mara Lind", 1]], "first": "2025-06-14", "last": "2025-06-14"},
     "a conversation of one message, all on 14 June 2025, all from Mara Lind"),
    ({"messages": 5, "by": [["Mara Lind", 3]]}, "a conversation of 5 messages: 3 from Mara Lind"),
    ({"messages": 5, "by": []}, "a conversation of 5 messages"),
    ({"messages": 40, "by": [[name, 5] for name in "ABCDEFGH"]},
     "a conversation of 40 messages: 5 from A, 5 from B, 5 from C, 5 from D, 5 from E, 5 from F and 10 from 2 others"),
])
def test_one_message_one_person_and_many(counted, said):
    assert chats.described({"kind": "conversation", **counted}) == said


def test_what_the_ingest_counts_of_a_conversation_is_said_in_words(tmp_path):
    from ingest import parse
    text = tmp_path / "chat.txt"
    text.write_text("[14/06/2025, 18:02:11] Tobias Renner: It's ours.\n"
                    "[14/06/2025, 18:03:40] Mara Lind: I can't believe we own a boat.\n"
                    "[03/07/2025, 09:40:02] Mara Lind: We get berth C17.\n", encoding="utf-8")
    counted = parse.read(text).counted
    assert chats.described(counted) == ("a conversation of 3 messages, from 14 June 2025 to 3 July 2025: "
                                        "2 from Mara Lind and 1 from Tobias Renner")
    assert chats.by_month(counted) == "June 2025: 2; July 2025: 1"


def test_nothing_in_it_is_run_or_fetched():
    source = (REPO / "aura" / "llm" / "chats.py").read_text()
    for word in ("urllib", "requests", "socket", "subprocess", "open(", "eval(", "exec("):
        assert word not in source, word


def test_its_times_are_worked_out():
    """The Mac with the Orin NX's index, 22 December: "When was the conversation busiest?" was answered with
    a day, "Which months had no messages?" that it was not found, and "How many messages in 2025?" wrongly."""
    counted = {"kind": "conversation", "messages": 9, "first": "2025-11-03", "last": "2026-04-20",
               "months": [["2025-11", 1], ["2026-02", 2], ["2026-04", 6]]}
    assert chats.over_time(counted) == (
        "the busiest month is April 2026 (6 messages), the quietest November 2025 (1); no messages at all in December 2025 "
        "to January 2026, March 2026; in 2025, one message; in 2026, 8 messages; it spans 6 months, from its first message "
        "on 3 November 2025 to its last on 20 April 2026; month by month: November 2025: 1; February 2026: 2; April 2026: 6")
    assert chats.over_time({}) == "" and chats.over_time({"kind": "conversation", "messages": 3}) == ""


@pytest.mark.parametrize("asked", ["When was the conversation busiest?", "Which months had no messages?",
                                   "How many messages in 2025?", "How did the conversation end?", "What did they talk about in March?"])
def test_what_asks_of_its_times(asked):
    assert chats.OF_ITS_TIMES.search(asked)


@pytest.mark.parametrize("asked", ["Who is Mara?", "Summarize my conversation with Tobias.", "What did Tobias say about the boat?"])
def test_what_does_not_ask_of_its_times(asked):
    assert not chats.OF_ITS_TIMES.search(asked)


def test_who_wrote_the_first_message_and_who_the_last_is_read_off_its_ends(tmp_path):
    """Asked who began the conversation, the 9B named the one it is named after; the counts did not say."""
    from ingest import parse
    text = tmp_path / "chat.txt"
    text.write_text("[14/06/2025, 18:02:11] Mara Lind: Did you see the listing?\n"
                    "[14/06/2025, 18:03:40] Tobias Renner: It's ours.\n"
                    "[03/07/2025, 09:40:02] Tobias Renner: We get berth C17.\n", encoding="utf-8")
    read = parse.read(text)
    counted = dict(read.counted, title="Tobias Renner")
    lines = [block.text for block in read.blocks]
    ends = chats.with_its_ends(counted, "\n".join(lines[:2]), "\n".join(lines[1:]))
    assert (ends["first_by"], ends["last_by"]) == ("Mara Lind", "Tobias Renner")
    assert chats.described(ends).endswith("; the first message is from Mara Lind, the last from Tobias Renner")
    assert "first message on 14 June 2025 (from Mara Lind) to its last on 3 July 2025 (from Tobias Renner)" in chats.over_time(ends)
    assert "first_by" not in chats.with_its_ends(counted, "Something else.", "")
    assert chats.with_its_ends({}, lines[0], lines[-1]) == {}
