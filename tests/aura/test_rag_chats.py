"""Tests for a conversation exported from a messenger (aura/rag/chats.py): which page and which text
file is one, how each message is read, and what is counted of the whole.

Every name and word in them is made up.

Run:  .venv/bin/python -m pytest tests/aura/test_rag_chats.py -q
"""

import datetime
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from rag import chats, documents                                                          # noqa: E402


def message(time, words, who=None, day="14 June 2025", more="", classes="default clearfix"):
    """A message as the export on the Orin NX has it: the day and time in the title of its time."""
    joined = "" if who else " joined"
    name = f'<div class="from_name">\n{who}\n</div>\n' if who else ""
    pic = ('<div class="pull_left userpic_wrap">\n<img class="userpic" style="width: 42px" src="photos/a.jpg"/>\n</div>\n'
           if who else "")
    text = f'<div class="text">\n{words}\n</div>\n' if words else ""
    return (f'<div class="message {classes}{joined}" id="message7">\n{pic}<div class="body">\n'
            f'<div class="pull_right date details" title="{day}, {time}:00">\n{time}\n</div>\n{name}{more}{text}</div>\n</div>\n')


def the_day(day):
    return f'<div class="message service">\n<div class="body details">\n{day}\n</div>\n</div>\n'


def export(*parts, name="Tobias Renner"):
    return ('<!DOCTYPE html>\n<html>\n<head>\n<meta charset="utf-8">\n<title>Exported Data</title>\n'
            '<link href="css/style.css" rel="stylesheet">\n<script src="js/script.js" type="text/javascript"></script>\n</head>\n'
            '<body onload="CheckLocation();">\n<div class="page_wrap">\n<div class="page_header chat_header">\n'
            '<div class="content bubble">\n<img class="userpic" src="photos/avatar.jpg"/>\n<div class="body">\n'
            f'<div class="name bold">{name}</div>\n</div>\n</div>\n</div>\n<div class="page_body chat_page">\n<div class="history">\n'
            + "".join(parts) + '</div>\n</div>\n</div>\n</body>\n</html>\n')


A_FEW = export(
    the_day("14 June 2025"),
    message("18:02", "It's ours. 6,400 for Petrel.", "Tobias Renner"),
    message("18:03", "3,200 each, as we said.<br>Send me your half."),
    message("18:05", "I can't believe we own a boat.", "Mara Lind"),
    the_day("3 July 2025"),
    message("09:40", "We get berth C17.", "Mara Lind", day="3 July 2025"),
)


def read(page):
    found = chats.of_a_page(page)
    assert found is not None
    return found


# --- a web page -----------------------------------------------------------------------------------

def test_each_message_has_its_day_its_time_who_wrote_it_and_what_it_says():
    """Read as any page, a message was three paragraphs, the time of day, the name and the words: the
    day stands in no text of the page, only in the title of the time."""
    messages, title = read(A_FEW)
    assert title == "Tobias Renner"
    assert [(message.when, message.who, message.text) for message in messages] == [
        (datetime.datetime(2025, 6, 14, 18, 2), "Tobias Renner", "It's ours. 6,400 for Petrel."),
        (datetime.datetime(2025, 6, 14, 18, 3), "Tobias Renner", "3,200 each, as we said. Send me your half."),
        (datetime.datetime(2025, 6, 14, 18, 5), "Mara Lind", "I can't believe we own a boat."),
        (datetime.datetime(2025, 7, 3, 9, 40), "Mara Lind", "We get berth C17.")]


def test_a_message_that_follows_one_of_the_same_person_has_that_persons_name():
    """A messenger writes the name once for several messages of one person: on the Orin NX's export a
    third of the messages had none."""
    messages, _title = read(export(message("10:00", "One.", "Mara Lind"), message("10:01", "Two."), message("10:02", "Three."),
                                   message("10:03", "Four.", "Tobias Renner"), message("10:04", "Five.")))
    assert [message.who for message in messages] == ["Mara Lind"] * 3 + ["Tobias Renner"] * 2


def test_what_the_page_says_between_the_messages_is_no_message():
    messages, _title = read(export(the_day("14 June 2025"), message("10:00", "One.", "Mara Lind"),
                                   '<div class="message service">\n<div class="body details">\nMara Lind pinned this message\n</div>\n</div>\n',
                                   message("10:01", "Two."), the_day("15 June 2025"),
                                   message("10:02", "Three.", "Tobias Renner", day="15 June 2025")))
    assert [message.text for message in messages] == ["One.", "Two.", "Three."]


@pytest.mark.parametrize("inside, said", [
    ('<div class="media_wrap clearfix">\n<a class="photo_wrap clearfix pull_left" href="photos/p.jpg">\n'
     '<img class="photo" src="photos/p_thumb.jpg"/>\n</a>\n</div>\n', "(a photo)"),
    ('<div class="media_wrap clearfix">\n<a class="video_file_wrap clearfix pull_left" href="v.mp4">\n<div class="video_play_bg">\n'
     '<div class="video_play">\n</div>\n</div>\n<div class="video_duration details">\n00:14\n</div>\n</a>\n</div>\n', "(a video)"),
    ('<div class="media_wrap clearfix">\n<a class="sticker_wrap clearfix pull_left" href="s.webp">\n<img class="sticker" src="s.webp"/>\n'
     '</a>\n</div>\n', "(a sticker)"),
    ('<div class="media_wrap clearfix">\n<a class="media clearfix pull_left block_link media_voice_message" href="a.ogg">\n'
     '<div class="body">\n<div class="title bold">\nVoice message\n</div>\n<div class="status details">\n00:09\n</div>\n</div>\n</a>\n</div>\n',
     "(a voice message)"),
    ('<div class="media_wrap clearfix">\n<a class="media clearfix pull_left block_link media_file" href="files/plan.pdf">\n'
     '<div class="body">\n<div class="title bold">\nplan.pdf\n</div>\n<div class="status details">\n1.2 MB\n</div>\n</div>\n</a>\n</div>\n',
     "(a file)"),
    ('<div class="media_wrap clearfix">\n<div class="something_new">\n</div>\n</div>\n', "(something that is not words)"),
])
def test_a_message_with_no_words_says_what_it_is(inside, said):
    """It is counted as a message, which it is, and nothing of it is opened or fetched."""
    messages, _title = read(export(message("10:00", "Look.", "Mara Lind"), message("10:01", "", more=inside), message("10:02", "Nice.", "Tobias Renner")))
    assert [message.text for message in messages] == ["Look.", said, "Nice."]


def test_a_message_with_words_and_a_picture_is_its_words():
    photo = '<div class="media_wrap clearfix">\n<a class="photo_wrap clearfix pull_left" href="p.jpg">\n<img class="photo" src="t.jpg"/>\n</a>\n</div>\n'
    messages, _title = read(export(message("10:00", "The new sail.", "Mara Lind", more=photo), message("10:01", "A."), message("10:02", "B.")))
    assert messages[0].text == "The new sail."


def test_the_title_of_a_page_a_message_links_to_is_kept_and_what_it_answers_is_not():
    link = ('<div class="media_wrap clearfix">\n<div class="webpage_site">example.org</div>\n'
            '<div class="webpage_title bold">How to bed deck fittings</div>\n<div class="webpage_description">Step by step.</div>\n</div>\n')
    answers = ('<div class="reply_to details">\nIn reply to <a href="#go_to_message6" onclick="return GoToMessage(6)">this message</a>\n</div>\n')
    messages, _title = read(export(message("10:00", '<a href="https://example.org/x">https://example.org/x</a>', "Mara Lind", more=link),
                                   message("10:01", "Useful.", "Tobias Renner", more=answers), message("10:02", "Thought so.", "Mara Lind")))
    assert [message.text for message in messages] == ["https://example.org/x (How to bed deck fittings)", "Useful.", "Thought so."]


def test_a_message_that_was_passed_on_says_from_whom_and_is_the_message_of_who_passed_it_on():
    passed_on = '<div class="forwarded_from details">\nForwarded from Halvorsen Sails\n</div>\n'
    messages, _title = read(export(message("10:00", "Look at this.", "Tobias Renner"),
                                   message("10:01", "Order 5518 confirmed.", more=passed_on), message("10:02", "Good.", "Mara Lind")))
    assert (messages[1].who, messages[1].text) == ("Tobias Renner", "(passed on from Halvorsen Sails) Order 5518 confirmed.")


def test_telegrams_own_page_is_read_too():
    """The same build with the day in figures, the conversation's name in another element, and what
    was passed on in a body of its own with the name and the day it was first written."""
    def one(time, words, who=None, more=""):
        name = f'<div class="from_name">\n{who}\n</div>\n' if who else ""
        text = f'<div class="text">\n{words}\n</div>\n' if words else ""
        return (f'<div class="message default clearfix{"" if who else " joined"}" id="message3">\n<div class="body">\n'
                f'<div class="pull_right date details" title="04.03.2026 {time}:11 UTC+01:00">\n{time}\n</div>\n{name}{more}{text}</div>\n</div>\n')
    passed_on = ('<div class="pull_left forwarded userpic_wrap">\n<div class="userpic userpic5">\n<div class="initials">\nHS\n</div>\n</div>\n</div>\n'
                 '<div class="forwarded body">\n<div class="from_name">\nHalvorsen Sails <span class="date details" title="01.03.2026 09:00:00 UTC+01:00"> '
                 '01.03.2026 09:00:00</span>\n</div>\n<div class="text">\nOrder 5518 confirmed.\n</div>\n</div>\n')
    page = ('<html><head><meta charset="utf-8"/><title>Exported Data</title></head><body><div class="page_wrap">'
            '<div class="page_header"><div class="content"><div class="text bold">\nTobias Renner\n</div></div></div>'
            '<div class="page_body chat_page"><div class="history">'
            '<div class="message service" id="message-1"><div class="body details">\n4 March 2026\n</div></div>'
            + one("18:02", "The mooring fee went up.", "Tobias Renner") + one("18:03", "310 a quarter now.")
            + one("18:10", "", "Mara Lind", more=passed_on) + '</div></div></div></body></html>')
    messages, title = read(page)
    assert title == "Tobias Renner"
    assert [(message.when, message.who, message.text) for message in messages] == [
        (datetime.datetime(2026, 3, 4, 18, 2, 11), "Tobias Renner", "The mooring fee went up."),
        (datetime.datetime(2026, 3, 4, 18, 3, 11), "Tobias Renner", "310 a quarter now."),
        (datetime.datetime(2026, 3, 4, 18, 10, 11), "Mara Lind", "(passed on from Halvorsen Sails) Order 5518 confirmed.")]


def test_a_time_with_no_day_in_its_title_takes_the_day_the_page_last_said():
    page = export(the_day("14 June 2025"), message("10:00", "One.", "Mara Lind"), message("10:01", "Two."),
                  the_day("15 June 2025"), message("09:00", "Three.", "Tobias Renner")).replace('title="14 June 2025, ', 'title="')
    messages, _title = read(page)
    assert [message.when for message in messages] == [datetime.datetime(2025, 6, 14, 10, 0), datetime.datetime(2025, 6, 14, 10, 1),
                                                      datetime.datetime(2025, 6, 15, 9, 0)]


@pytest.mark.parametrize("page", [
    "<html><body><h1>Lease</h1><p>The rent is 1,450 a month.</p><p>It is due on the first.</p></body></html>",
    # a page that has the word and not the build
    '<html><body><p class="message">Welcome.</p><p class="from_name">The shop</p><p>Thank you for your order.</p></body></html>',
    # two messages are a page like any other
    export(message("10:00", "One.", "Mara Lind"), message("10:01", "Two.")),
    # elements of that class with no time in them
    '<div class="message"><div class="from_name">A</div><div class="text">x</div></div>' * 5,
    "",
])
def test_any_other_page_is_not_a_conversation(page):
    assert chats.of_a_page(page) is None


def test_a_page_that_is_a_conversation_is_read_message_by_message_under_its_month(tmp_path):
    file = tmp_path / "messages.html"
    file.write_text(A_FEW, encoding="utf-8")
    found = documents.passages(file)
    assert [(passage.heading, passage.text) for passage in found] == [
        ("June 2025", "14 June, 18:02, Tobias Renner: It's ours. 6,400 for Petrel.\n"
                      "14 June, 18:03, Tobias Renner: 3,200 each, as we said. Send me your half.\n"
                      "14 June, 18:05, Mara Lind: I can't believe we own a boat."),
        ("July 2025", "3 July, 09:40, Mara Lind: We get berth C17.")]


def test_a_page_that_is_none_is_read_as_it_was(tmp_path):
    file = tmp_path / "lease.html"
    file.write_text("<html><head><title>Lease</title></head><body><p>The rent is 1,450 a month.</p></body></html>", encoding="utf-8")
    assert [(passage.heading, passage.text) for passage in documents.passages(file)] == [("Lease", "The rent is 1,450 a month.")]
    assert documents.facts(file) == {}


# --- a text file ----------------------------------------------------------------------------------

IN_BRACKETS = """\
[14/06/2025, 18:02:11] Tobias Renner: It's ours. 6,400 for Petrel.
[14/06/2025, 18:03:40] Tobias Renner: 3,200 each, as we said.
Send me your half.
[14/06/2025, 18:05:02] Mara Lind: \u200eimage omitted
[03/07/2025, 09:40:00] Mara Lind: We get berth C17: the inner pier.
"""
WITH_A_DASH = """\
14/06/2025, 18:02 - Messages and calls are end-to-end encrypted.
14/06/2025, 18:02 - Tobias Renner: It's ours. 6,400 for Petrel.
14/06/2025, 18:03 - Tobias Renner: 3,200 each, as we said.
Send me your half.
14/06/2025, 18:05 - Mara Lind: <Media omitted>
03/07/2025, 09:40 - Mara Lind: We get berth C17: the inner pier.
"""


@pytest.mark.parametrize("text, third", [(IN_BRACKETS, "image omitted"), (WITH_A_DASH, "<Media omitted>")])
def test_a_text_file_of_messages_is_read_message_by_message(text, third):
    messages, title = chats.of_a_text(text)
    assert title == ""
    assert [(message.when.replace(second=0), message.who, message.text) for message in messages] == [
        (datetime.datetime(2025, 6, 14, 18, 2), "Tobias Renner", "It's ours. 6,400 for Petrel."),
        (datetime.datetime(2025, 6, 14, 18, 3), "Tobias Renner", "3,200 each, as we said. Send me your half."),
        (datetime.datetime(2025, 6, 14, 18, 5), "Mara Lind", third),
        (datetime.datetime(2025, 7, 3, 9, 40), "Mara Lind", "We get berth C17: the inner pier.")]


def test_the_month_is_told_from_the_day_by_a_number_over_twelve():
    month_first = "6/14/25, 6:02 PM - Tobias Renner: One.\n6/14/25, 6:03 PM - Mara Lind: Two.\n7/3/25, 9:40 AM - Mara Lind: Three.\n"
    messages, _title = chats.of_a_text(month_first)
    assert [message.when for message in messages] == [datetime.datetime(2025, 6, 14, 18, 2), datetime.datetime(2025, 6, 14, 18, 3),
                                                      datetime.datetime(2025, 7, 3, 9, 40)]


def test_a_day_that_begins_with_its_year_is_read_so():
    text = "[2025-06-14, 18:02:11] Tobias Renner: One.\n[2025-06-14, 18:03:00] Mara Lind: Two.\n[2025-07-03, 09:40:00] Mara Lind: Three.\n"
    messages, _title = chats.of_a_text(text)
    assert [message.when for message in messages] == [datetime.datetime(2025, 6, 14, 18, 2, 11), datetime.datetime(2025, 6, 14, 18, 3),
                                                      datetime.datetime(2025, 7, 3, 9, 40)]


def test_when_no_number_is_over_twelve_no_day_is_said():
    """3/7 is the third of July or the seventh of March, and nothing in the file says which: the
    messages are counted, and the days are as they are written."""
    text = "3/7/25, 09:40 - Tobias Renner: One.\n4/7/25, 09:41 - Mara Lind: Two.\n5/7/25, 09:42 - Mara Lind: Three.\n"
    messages, _title = chats.of_a_text(text)
    assert [message.when for message in messages] == [None] * 3
    counted = chats.facts(messages)
    assert counted["messages"] == 3 and "first" not in counted and "months" not in counted
    assert chats.blocks(messages)[0] == ("", "3/7/25, 09:40, Tobias Renner: One.")
    assert chats.described(counted) == "a conversation of 3 messages: 2 from Mara Lind and 1 from Tobias Renner"


@pytest.mark.parametrize("text", [
    "The plumber is Dev Okafor.\n\nHis number is 555-0142.\n\nHe comes on Tuesdays.\n",
    # a diary: lines that begin with a day and have no name
    "14/06/2025, 18:02 - Bought the boat.\n15/06/2025, 09:00 - Painted the hull.\n16/06/2025, 10:00 - Rain all day.\n",
    # a program's log: a day, a time and a colon, and neither the brackets nor the dash
    "2025-06-14 18:02:11 INFO: started\n2025-06-14 18:02:12 INFO: listening\n2025-06-14 18:02:13 ERROR: no card\n",
    # two messages
    "14/06/2025, 18:02 - Tobias Renner: One.\n14/06/2025, 18:03 - Mara Lind: Two.\n",
    # messages quoted in the middle of a letter
    "Dear Mara,\n\nyou wrote:\n14/06/2025, 18:02 - Mara Lind: One.\n14/06/2025, 18:03 - Mara Lind: Two.\n14/06/2025, 18:04 - Mara Lind: Three.\n",
    "",
])
def test_any_other_text_is_not_a_conversation(text):
    assert chats.of_a_text(text) is None


def test_a_text_file_that_is_a_conversation_is_read_so_and_one_in_markdown_never(tmp_path):
    file = tmp_path / "chat.txt"
    file.write_text(WITH_A_DASH, encoding="utf-8")
    assert [(passage.heading, passage.text.splitlines()[0]) for passage in documents.passages(file)] == [
        ("June 2025", "14 June, 18:02, Tobias Renner: It's ours. 6,400 for Petrel."),
        ("July 2025", "3 July, 09:40, Mara Lind: We get berth C17: the inner pier.")]
    assert documents.facts(file)["messages"] == 4
    as_markdown = tmp_path / "chat.md"
    as_markdown.write_text(WITH_A_DASH, encoding="utf-8")
    assert documents.facts(as_markdown) == {}


# --- what is counted ------------------------------------------------------------------------------

def test_what_is_counted_of_a_conversation():
    counted = chats.facts(*read(A_FEW))
    assert counted == {"kind": "conversation", "title": "Tobias Renner", "messages": 4,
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


def test_the_facts_of_a_file_are_those_of_a_conversation_and_nothing_of_any_other_file(tmp_path):
    page = tmp_path / "messages.html"
    page.write_text(A_FEW, encoding="utf-8")
    assert documents.facts(page)["messages"] == 4 and documents.facts(page)["title"] == "Tobias Renner"
    for name, content in (("notes.txt", "The plumber is Dev Okafor."), ("paper.pdf", "%PDF-1.4"), ("gone.html", None)):
        if content is not None:
            (tmp_path / name).write_text(content)
        assert documents.facts(tmp_path / name) == {}


def test_nothing_in_a_message_is_run_or_fetched():
    """A conversation is a page like any other in this: it is read, and nothing it names is opened."""
    source = (REPO / "aura" / "rag" / "chats.py").read_text()
    for word in ("urllib", "requests", "socket", "subprocess", "open(", "eval(", "exec("):
        assert word not in source, word
