"""Tests for the reading of a document through (aura/llm/reads.py): what waits is read part by
part by the model, she answers nothing meanwhile and says how long it takes, the reading gives
way while somebody speaks to her, and told to stop she reads the rest when she is asleep.

The reader is run for real, on the bus it listens to, over a store of the test's own (aura/ingest/). The
stand-ins are the model (a test says what it writes of each thing it is asked, and what
happens while it writes) and the clock (a test says how long the model takes).

Limit: nothing here loads a model. What the 9B writes of a document, and how long it takes
on a board, no test here says.

Run:  .venv/bin/python -m pytest tests/aura/test_reads.py -q
"""

import sys
from pathlib import Path

import numpy as np
import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "aura"))

from llm import reads                                                                     # noqa: E402
from llm import maps                                                                      # noqa: E402
from ingest import api, store                                                             # noqa: E402
from ingest.records import READY, Cut                                                     # noqa: E402
from llm.library import as_listed, listing                                                # noqa: E402

A_CONVERSATION = {"kind": "conversation", "messages": 40, "by": [["Ana Ruiz", 22], ["Ben Okoro", 18]],
                  "first": "2025-06-03", "last": "2025-07-20"}


class Device:
    """A data folder with documents in it, as the ingest leaves them."""

    def __init__(self, folder: Path):
        self.folder = folder
        (folder / "input").mkdir()
        self.db = store.Store(folder)

    def has(self, name: str, count: int, chars: int = 300, headings=None, facts=None, unread: bool = False,
            as_it_is: bool = False):
        """A document of `count` passages of `chars` characters each. `unread`: the ingest has not got to it.
        `as_it_is`: the file is there already, and is not written again."""
        file = self.folder / "input" / name
        if not as_it_is:
            file.write_text("x" * (len(name) + count))
        if unread:
            return self
        stat = file.stat()
        document = store.documents.add(self.db, name, f"of {name} with {count}", stat.st_size, stat.st_mtime_ns)
        cuts = [Cut(headings if isinstance(headings, str) else headings[number] if headings else "",
                    (f"Passage {number} of the secret {name.split('.')[0]}. " * 60)[:chars - 1].strip())
                for number in range(count)]
        store.passages.put(self.db, document.id, cuts)
        store.passages.put_vectors(self.db, {passage.id: np.zeros(384, np.float32)
                                             for passage in store.passages.of(self.db, document.id)})
        store.documents.note(self.db, document.id, state=READY, counted=facts or {})
        return self

    def without(self, name: str):
        """The file is gone, and the ingest has seen it."""
        (self.folder / "input" / name).unlink()
        store.documents.forget(self.db, name)

    def begins_anew(self):
        """An ingest that keeps nothing of what was made before: every file is there, and none is read."""
        for document in store.documents.every(self.db):
            store.documents.forget(self.db, document.name)

    def _listed(self):
        return as_listed(api.Documents(self.folder, embedder=lambda texts: np.zeros((len(texts), 384), np.float32)))

    def maps(self) -> dict:
        files, passages = self._listed()
        return maps.made(self.folder, files, passages)

    def half_made(self, name: str):
        files, passages = self._listed()
        return maps.load(self.folder, name, files[name], sum(passage["file"] == name for passage in passages))


class Model:
    """Stands in for the engine's chat_direct. `writes(what, user, until)` is a test's: `what` is
    "part", "whole" or "section"."""

    def __init__(self, clock):
        self.clock, self.asked, self.takes_s = clock, [], 10.0
        self.writes = lambda what, user, until: {"part": "It is about a boat. The berth is paid in May.",
                                                 "whole": "Two people and their boat.", "section": "travel"}[what]

    def __call__(self, system, user, max_tokens=0, temperature=None, again=None, until=None):
        what = {reads.OF_A_PART: "part", reads.OF_THE_WHOLE: "whole", reads.FILED_UNDER: "section"}[system]
        assert (temperature, again) == (0.0, False) and callable(until)
        assert max_tokens == {"part": reads.PART_TOKENS, "whole": reads.WHOLE_TOKENS, "section": reads.FILED_TOKENS}[what]
        self.asked.append((what, user))
        self.clock.now += self.takes_s
        return self.writes(what, user, until)

    def what(self):
        return [what for what, _user in self.asked]


@pytest.fixture
def she(tmp_path, monkeypatch):
    """A reader over a device of the test's own, with the events it says on the bus."""
    monkeypatch.setattr(reads, "READS_THROUGH", True)
    bus = reads.bus

    class Clock:
        now = 1000.0

        def __call__(self):
            return self.now

    class She:
        clock = Clock()
        device = Device(tmp_path)
        events, over = [], []

        def says(self, event, **values):
            bus.emit(event, **values)

        def of(self, event):
            return [values for name, values in self.events if name == event]

    one = She()
    one.model = Model(one.clock)
    one.reader = reads.Reader(one.model, data_dir=tmp_path, clock=one.clock, after=lambda: one.over.append(True))
    one.waited = []                     # each wait of the reader's: the clock goes on by it, and the test does not wait
    one.while_she_waits = lambda: None
    one.reader._waits = lambda seconds: (one.waited.append(seconds), setattr(one.clock, "now", one.clock.now + seconds),
                                         one.while_she_waits(), False)[-1]
    one.clock.now += 60                # nobody has spoken to her for a minute
    listeners = {name: (lambda name: lambda **values: one.events.append((name, values)))(name)
                 for name in ("reading.waits", "reading.begin", "reading.progress", "reading.end")}
    for name, listener in listeners.items():
        bus.on(name, listener)
    yield one
    one.reader.stop()
    for name, listener in listeners.items():
        bus.off(name, listener)


# ── What waits, and when a reading begins ────────────────────────────────────


def test_a_long_document_and_a_conversation_wait_to_be_read_and_a_short_document_does_not(she):
    she.device.has("note.txt", 3).has("paper.pdf", 14).has("chat.html", 4, headings="June 2025", facts=A_CONVERSATION)
    waits = she.reader.waiting()
    assert [(name, len(its), conversation) for name, _about, its, conversation, _counted in waits] == [
        ("chat.html", 4, True), ("paper.pdf", 14, False)]
    assert waits[0][4] == A_CONVERSATION and waits[1][4] == {}
    assert she.reader.waiting() is waits                    # nothing has changed: the store is not read again


def test_nothing_is_read_on_a_device_without_documents_or_without_the_model(she):
    assert she.reader.waiting() == [] and not she.reader.look()
    she.device.has("paper.pdf", 14)
    she.reader._loaded = lambda: False
    assert not she.reader.look() and she.model.asked == []
    she.reader._loaded = lambda: True
    assert she.reader.look() and she.device.maps()


def test_a_reading_begins_only_when_nobody_has_spoken_to_her_and_she_has_said_nothing_for_a_while(she):
    she.device.has("paper.pdf", 14)
    for begins, ends in ((("listener.state", {"state": "recording"}), ("listener.state", {"state": "waiting"})),
                         (("tts.started", {}), ("tts.finished", {})),
                         (("llm.started", {}), ("llm.finished", {})),
                         # The start's lock, or somebody woke her and is asked who it is: Whisper and the voice's model are at it.
                         (("lock.state", {"locked": True, "asked": True}), ("lock.opened", {"by": "voice"})),
                         (("lock.state", {"locked": True, "asked": True}), ("lock.state", {"locked": False, "asked": False}))):
        she.says(begins[0], **begins[1])
        she.clock.now += 60
        assert not she.reader.look()                        # however long it goes on
        she.says(ends[0], **ends[1])
        she.clock.now += reads.QUIET_BEFORE_S - 0.5
        assert not she.reader.look()                        # a reply to her answer may still come
    she.clock.now += 1
    assert she.reader.look() and she.device.maps()
    assert not she.reader.look()                            # and then nothing waits


def test_asleep_and_locked_with_nobody_at_the_lock_she_reads_what_arrives(she):
    she.device.has("paper.pdf", 14)
    she.says("sleep.begin")
    she.says("lock.state", locked=True, asked=False)
    she.says("tts.finished")                                # her "Okay." to being put to sleep
    assert she.reader.look() and she.device.maps()          # at once: nobody is there to reply to anything
    # It is a reading like any other: woken meanwhile he would be told how long it still takes.
    assert she.of("reading.begin")[0]["quiet"] is False


def test_the_reading_waits_for_the_ingest_to_have_read_every_file_but_not_for_ever(she):
    she.device.has("paper.pdf", 14).has("more.pdf", 0, unread=True)
    assert not she.reader.look()
    she.clock.now += reads.WAITS_FOR_THE_INGEST_S - 1
    assert not she.reader.look() and she.model.asked == []
    she.clock.now += 2                                      # a file the ingest cannot read, or no ingest at all
    assert she.reader.look() and list(she.device.maps()) == ["paper.pdf"]


def test_the_reading_waits_for_as_long_as_the_ingest_gets_on_with_the_files(she, capsys):
    # As the test puck's upload of 29 December: the ingest took longer than the wait over its files.
    she.device.has("paper.pdf", 14)
    for number in range(4):
        she.device.has(f"long{number}.pdf", 14, unread=True)
    for number in range(4):
        assert not she.reader.look()
        she.clock.now += reads.WAITS_FOR_THE_INGEST_S - 30
        assert not she.reader.look() and she.model.asked == []
        she.device.has(f"long{number}.pdf", 14, as_it_is=True)          # the ingest has got one further
    assert she.reader.look()
    assert she.of("reading.begin")[0]["documents"] == 5 and len(she.device.maps()) == 5
    assert "got no further" not in capsys.readouterr().out


def test_while_it_waits_for_the_ingest_it_says_so_once_and_notes_estimating_then_the_time(she, capsys):
    she.device.has("paper.pdf", 14).has("more.pdf", 14, unread=True)
    assert not she.reader.look() and not she.reader.look()
    assert she.of("reading.waits") == [{"documents": 1}], "once, however often it looks"
    assert maps.noted(she.device.folder) == {"paper.pdf": {"read_through": 0.0, "ready_in_s": None, "estimating": True}}
    assert ("[reads] 1 document(s) wait to be read through, and the ingest is still taking files in: "
            "how long is said when it is through") in capsys.readouterr().out
    she.device.has("more.pdf", 14, as_it_is=True)
    noted = []
    writes = she.model.writes
    she.model.writes = lambda *asked: (noted.append(maps.noted(she.device.folder)), writes(*asked))[1]
    assert she.reader.look()
    assert set(noted[0]) == {"paper.pdf", "more.pdf"} and all(
        isinstance(one["ready_in_s"], int) and "estimating" not in one for one in noted[0].values())
    assert she.of("reading.waits") == [{"documents": 1}] and maps.noted(she.device.folder) == {}


def test_documents_that_wait_for_an_ingest_that_finishes_none_of_them_long_leave_no_note(she):
    she.device.has("paper.pdf", 14).has("short.txt", 2, unread=True)
    assert not she.reader.look() and maps.noted(she.device.folder)
    she.device.without("paper.pdf")
    she.device.has("short.txt", 2, as_it_is=True)
    assert not she.reader.look() and maps.noted(she.device.folder) == {}


def test_an_ingest_that_gets_no_further_is_waited_for_only_so_long_and_the_log_says_so(she, capsys):
    she.device.has("paper.pdf", 14).has("stuck.pdf", 14, unread=True)
    assert not she.reader.look()
    she.clock.now += reads.WAITS_FOR_THE_INGEST_S + 1
    assert she.reader.look() and list(she.device.maps()) == ["paper.pdf"]
    assert ("[reads] The ingest has got no further for 180 s with 1 file(s) left: the reading begins without them"
            in capsys.readouterr().out)


def test_a_document_the_ingest_finishes_while_she_reads_is_read_and_counted_in_the_same_reading(she, capsys):
    she.device.has("paper.pdf", 14)
    writes = she.model.writes
    she.model.writes = lambda what, user, until: (she.device.has("later.pdf", 14) if not she.device.maps() and
                                                  len(she.model.asked) == 1 else None, writes(what, user, until))[1]
    assert she.reader.look()
    assert sorted(she.device.maps()) == ["later.pdf", "paper.pdf"]
    assert she.of("reading.begin")[0]["documents"] == 1
    grown = [progress for progress in she.of("reading.progress") if progress["documents"] == 2]
    assert grown and grown[0]["left_s"] > 0, "the time left is said again with the new document in it"
    assert [end["documents"] for end in she.of("reading.end")] == [2]
    assert "[reads] 1 more document(s) to read through, 1 parts, finished by the ingest meanwhile" in capsys.readouterr().out


def test_the_tools_that_ask_sets_of_questions_switch_the_reading_off(she, monkeypatch):
    she.device.has("paper.pdf", 14)
    monkeypatch.setattr(reads, "READS_THROUGH", False)
    she.reader.start()
    assert she.reader._thread is None and not she.reader.look() and she.model.asked == []
    # ... and have the maps made themselves, where they are wanted.
    assert len(she.reader.read(she.reader.waiting())) == 1 and she.device.maps()


# ── A reading ────────────────────────────────────────────────────────────────


def test_each_document_is_read_part_by_part_then_what_the_whole_is_about_is_written_and_where_it_belongs(she):
    she.device.has("paper.pdf", 40, chars=500, headings=["Fees"] * 20 + ["Kilns"] * 20)
    she.device.has("chat.html", 6, headings=["June 2025"] * 4 + ["July 2025"] * 2, facts=A_CONVERSATION)
    during = []
    writes = she.model.writes
    she.model.writes = lambda *asked: (during.append(she.reader.reading), writes(*asked))[1]

    read = she.reader.read(she.reader.waiting())

    # The conversation: its two months, then the whole; it is filed by what it is, and the model is not asked.
    # The document: four parts, the whole, and where it belongs.
    assert she.model.what() == ["part"] * 2 + ["whole"] + ["part"] * 4 + ["whole", "section"]
    users = [user for _what, user in she.model.asked]
    assert users[0].startswith("[chat.html, a conversation exported from a messenger. This part: June 2025]\n\nPassage 0 of")
    assert users[3].startswith("[paper.pdf, a document. This part: part 1 of 4: Fees]\n\n## Fees\nPassage 0 of")
    # The whole is written of the notes, and of a conversation with what was counted of it.
    assert users[2].startswith("[chat.html: a conversation of 40 messages") and "22 from Ana Ruiz" in users[2]
    assert users[2].endswith("]\n\nJune 2025: It is about a boat. The berth is paid in May.\nJuly 2025: It is about a boat. The berth is paid in May.")
    assert users[7].startswith("[paper.pdf]\n\npart 1 of 4: Fees: It is about a boat.") and users[8] == "Two people and their boat."

    made = she.device.maps()
    assert [part["about"] for part in made["paper.pdf"]["parts"]] == ["It is about a boat. The berth is paid in May."] * 4
    assert (made["paper.pdf"]["whole"], made["paper.pdf"]["section"]) == ("Two people and their boat.", "travel")
    assert (made["chat.html"]["whole"], made["chat.html"]["section"]) == ("Two people and their boat.", "people")
    # (The first is not begun until she has said that she reads: a second after its beginning.)
    assert [(one["parts"], one["section"], round(one["took_s"]), one["begun_again"]) for one in read] == [
        (2, "people", 31, 0), (4, "travel", 60, 0)]
    assert she.reader.last == read

    # She answers nothing from its beginning to its end, and the engine is told when its prompts are over.
    assert during == [True] * 9 and not she.reader.reading and she.over == [True]
    assert not she.reader.look() and len(she.model.asked) == 9


def test_it_says_on_the_bus_when_it_begins_how_far_it_is_and_when_it_is_over(she):
    she.device.has("paper.pdf", 40, chars=500).has("chat.html", 6, headings="June 2025", facts=A_CONVERSATION)
    she.reader.read(she.reader.waiting())
    (begin,), (end,) = she.of("reading.begin"), she.of("reading.end")
    assert (begin["documents"], begin["parts"], begin["quiet"]) == (2, 5, False) and begin["left_s"] > 60
    assert end == {"documents": 2, "stopped": False, "quiet": False, "took_s": pytest.approx(81)}
    progress = she.of("reading.progress")
    # At its beginning, after each part and after each document.
    assert [one["done"] for one in progress] == [0, 1, 1, 2, 3, 4, 5, 5]
    assert all(one["documents"] == 2 and one["parts"] == 5 and not one["quiet"] for one in progress)
    left = [one["left_s"] for one in progress]
    assert left[0] == begin["left_s"] == max(left) and left[-1] == 0 and left[-2] < 10
    names = [name for name, _values in she.events]
    assert names[:2] == ["reading.progress", "reading.begin"] and names[-1] == "reading.end"


def test_how_long_it_takes_is_worked_out_for_a_board_and_put_right_by_how_long_the_parts_so_far_took(she):
    she.device.has("paper.pdf", 60, chars=600)                 # 36,000 characters: six parts
    a_part = reads._on_a_board(6000, reads.A_PART_IS_WRITTEN_IN_TOKENS)
    assert 14 < a_part < 16                                     # 2,300 tokens read at 450 a second, 110 written at 11
    the_end = reads._on_a_board(6 * 110 * 3 * 1.3, 80) + reads._on_a_board(300, 2)
    lefts = []
    she.model.takes_s = 2 * a_part                              # this machine is half as fast as was worked out
    she.model.writes = lambda what, user, until: (lefts.append(she.reader.left_s), "It is about a boat.")[1]

    she.reader.read(she.reader.waiting())

    assert lefts[0] == pytest.approx(6 * a_part + the_end, rel=0.02)            # before anything is done: as worked out
    assert lefts[1] == pytest.approx(2 * (5 * a_part + the_end), rel=0.05)      # after one part: twice that of what is left
    assert lefts[5] == pytest.approx(2 * (a_part + the_end), rel=0.1)
    assert she.reader.left_s == 0
    assert she.reader.last[0]["worked_out_s"] == pytest.approx(6 * a_part + the_end, rel=0.02)


def test_whoever_lists_the_documents_is_told_how_far_each_is_and_when_it_will_be_done(she):
    she.device.has("note.txt", 2).has("chat.html", 4, headings="June 2025", facts=A_CONVERSATION).has("paper.pdf", 30, chars=600)
    noted = []
    she.model.writes = lambda what, user, until: (noted.append(listing(she.device.folder)), "It is about a boat.")[1]
    she.reader.read(she.reader.waiting())

    def of(entries, name):
        return next(entry for entry in entries if entry["name"] == name)
    first, last = noted[0], noted[-1]
    assert of(first, "note.txt") == {"name": "note.txt", "passages": 2}            # has no map and waits for nothing
    assert of(first, "chat.html")["read_through"] == 0 and of(first, "paper.pdf")["read_through"] == 0
    # The one that is read first is ready first; the other when both are.
    assert 0 < of(first, "chat.html")["ready_in_s"] < of(first, "paper.pdf")["ready_in_s"]
    assert of(first, "paper.pdf")["ready_in_s"] == pytest.approx(she.of("reading.begin")[0]["left_s"], abs=1)
    assert "read_through" not in of(last, "chat.html") and 0.7 < of(last, "paper.pdf")["read_through"] < 1
    # When it is over nothing is noted.
    assert listing(she.device.folder) == [{"name": name, "passages": count}
                                          for name, count in (("chat.html", 4), ("note.txt", 2), ("paper.pdf", 30))]
    assert not maps.note_file(she.device.folder).exists()


def test_a_part_of_which_the_model_writes_nothing_is_read_in_two_halves(she):
    she.device.has("table.pdf", 12, chars=400)                 # one part of twelve passages
    she.model.writes = lambda what, user, until: ("" if what == "part" and "Passage 11" in user and "Passage 0 " in user
                                                  else "It is a table of figures.")
    she.reader.read(she.reader.waiting())
    made = she.device.maps()["table.pdf"]
    assert [(part["called"], part["first"], part["last"]) for part in made["parts"]] == [
        ("part 1 of 1, first half", 0, 5), ("part 1 of 1, second half", 6, 11)]
    assert all(part["about"] == "It is a table of figures." for part in made["parts"])
    assert she.model.what() == ["part"] * 3 + ["whole", "section"]


def test_a_sentence_with_a_number_its_part_does_not_have_is_left_out(she, capsys):
    she.device.has("paper.pdf", 12)
    she.model.writes = lambda what, user, until: {
        "part": "Part 1 of 1 is about passage 3 and passage 11. The sail cost 2000 euros. Nothing else is said.",
        "whole": "A paper of 12 parts.", "section": "work"}[what]
    read = she.reader.read(she.reader.waiting())
    made = she.device.maps()["paper.pdf"]
    # (What the part is called counts as the part's: a conversation's month and year stand nowhere else.)
    assert made["parts"][0]["about"] == "Part 1 of 1 is about passage 3 and passage 11. Nothing else is said."
    assert made["whole"] == "A paper of 12 parts."             # what is written of the whole is of the notes: kept as it is
    assert read[0]["left_out"] == 1
    assert "1 sentence(s) left out for a number their part does not have" in capsys.readouterr().out


def test_what_the_model_writes_is_made_plain_sentences():
    assert reads.as_notes("<think>Let me see.</think>\n- It is about a boat.\n2. The berth is 1,240 euros a year\n\n**Sold** in May. And the") == (
        "It is about a boat. The berth is 1,240 euros a year Sold in May.", 0)
    assert reads.as_notes("") == ("", 0) and reads.as_notes(None) == ("", 0)
    assert reads.as_notes("One whole sentence. And half of the ne") == ("One whole sentence.", 0)
    # A number is the part's when its digits stand there, however they are grouped; a year the part has is its.
    source = "The berth costs 1,240 euros from 2025. Paid on 3 May."
    assert reads.as_notes("It costs 1240 euros. Since 2025. On 3 May. It was 1,300 before. Half of 240.", source) == (
        "It costs 1240 euros. Since 2025. On 3 May. Half of 240.", 1)
    assert reads.as_section("Travel.") == "travel" and reads.as_section("It belongs under money") == "money"
    assert reads.as_section("holidays") == reads.as_section("") == reads.as_section(None) == "other"


def test_nothing_of_a_document_is_in_the_log(she, capsys):
    she.device.has("paper.pdf", 30, chars=500, headings="Kilns").has("chat.html", 4, headings="June 2025", facts=A_CONVERSATION)
    she.reader.read(she.reader.waiting())
    out = capsys.readouterr().out
    lines = out.splitlines()
    assert lines[0] == "[reads] 2 document(s) to read through, 4 parts: about a minute, and she answers nothing until then"
    assert lines[1] == "[reads] A document of 1 parts is read through in 21 s; filed under people"
    assert lines[2] == "[reads] A document of 3 parts is read through in 50 s; filed under travel"
    assert lines[3].startswith("[reads] Read through: 2 document(s) in 71 s, where ") and len(lines) == 4
    for word in ("paper", "chat", "secret", "Passage", "Kilns", "June", "boat", "Ana", "1,240"):
        assert word not in out


# ── Somebody speaks to her meanwhile ─────────────────────────────────────────


def test_the_reading_gives_way_while_somebody_speaks_to_her_and_begins_the_part_again_after(she):
    she.device.has("paper.pdf", 12)
    heard = []

    def writes(what, user, until):
        if what == "part" and not heard:
            assert not until()
            she.says("listener.state", state="recording")       # the wake phrase, and what he says
            heard.append(she.clock.now)
            assert until()                                      # asked after the next token: the model is given up
            return "It is ab"
        return {"part": "It is about a boat.", "whole": "A boat.", "section": "travel"}[what]
    she.model.writes = writes

    # He is answered (the conversation says her line), and a second after her last sound the reading goes on.
    steps = [("listener.state", {"state": "transcribing"}), ("tts.started", {}), ("listener.state", {"state": "waiting"}),
             ("tts.finished", {})]

    def a_second_on():
        if heard and steps and she.clock.now - heard[-1] >= 1:
            heard.append(she.clock.now)
            she.says(steps[0][0], **steps.pop(0)[1])
    she.while_she_waits = a_second_on

    read = she.reader.read(she.reader.waiting())

    assert she.model.what() == ["part", "part", "whole", "section"]
    assert she.model.asked[0][1] == she.model.asked[1][1]        # the same part, from its beginning
    assert she.device.maps()["paper.pdf"]["parts"][0]["about"] == "It is about a boat."
    assert read[0]["begun_again"] == 1
    assert steps == []                                           # not before she had said her line
    assert she.model.clock.now - heard[-1] >= reads.SETTLES_S    # ... and a moment more
    assert she.reader.reading is False and she.of("reading.end")[0]["stopped"] is False


def test_told_to_stop_she_keeps_what_is_written_and_reads_the_rest_when_she_is_asleep(she, capsys):
    she.device.has("paper.pdf", 40, chars=500)                  # four parts
    stops_at = [2]

    def writes(what, user, until):
        if what == "part" and len(she.model.asked) == stops_at[0]:
            assert she.reader.later() is True                    # "Stop reading."
            assert until()
            return "It is"
        return {"part": "It is about a boat.", "whole": "A boat.", "section": "travel"}[what]
    she.model.writes = writes

    assert she.reader.look() and she.model.what() == ["part", "part"]
    assert not she.reader.reading and she.of("reading.end") == [{"documents": 0, "stopped": True, "quiet": False, "took_s": pytest.approx(21)}]
    assert she.device.maps() == {}
    assert [part["about"] for part in she.device.half_made("paper.pdf")["parts"]] == ["It is about a boat.", None, None, None]
    assert "[reads] Told to stop: 1 document(s) are read when she is asleep" in capsys.readouterr().out
    assert listing(she.device.folder) == [{"name": "paper.pdf", "passages": 40}]

    # Awake, she does not go on with it, however long she is left alone.
    stops_at[0] = None
    she.clock.now += 3600
    assert not she.reader.look() and len(she.model.asked) == 2

    # Asleep, she does, without a word and without being suspended: from where she was.
    she.says("sleep.begin")
    during = []
    she.model.writes = lambda what, user, until: (during.append(she.reader.reading), writes(what, user, until))[1]
    assert she.reader.look()
    assert she.model.what()[2:] == ["part", "part", "part", "whole", "section"] and during == [False] * 5
    assert "part 2 of 4" in she.model.asked[2][1]
    assert she.of("reading.begin")[1]["quiet"] is True and she.of("reading.end")[1]["quiet"] is True
    assert she.of("reading.end")[1]["documents"] == 1 and she.device.maps()["paper.pdf"]["whole"] == "A boat."
    assert "while she is asleep" in capsys.readouterr().out


def test_woken_while_she_reads_asleep_she_gives_way_for_good_and_goes_on_when_she_is_next_asleep(she, capsys):
    she.device.has("paper.pdf", 40, chars=500)
    she.model.writes = lambda what, user, until: (she.reader.later(), "It")[1]
    she.reader.look()                                            # told to stop at the first part
    she.says("sleep.begin")

    def writes(what, user, until):
        if len(she.model.asked) == 3:
            she.says("sleep.wake")                               # the wake phrase, or a tap
            assert until()
            return "It is"
        return {"part": "It is about a boat.", "whole": "A boat.", "section": "travel"}[what]
    she.model.writes = writes
    assert she.reader.look() and len(she.model.asked) == 3
    assert she.of("reading.end")[-1] == {"documents": 0, "stopped": True, "quiet": True, "took_s": 20.0}
    assert "[reads] She was woken: 1 document(s) are read when she is next asleep" in capsys.readouterr().out
    she.clock.now += 3600
    assert not she.reader.look()
    she.says("sleep.begin")
    assert she.reader.look() and she.device.maps()


def test_a_document_that_arrives_after_she_was_told_to_stop_is_read_at_once_with_the_one_that_waits(she):
    she.device.has("paper.pdf", 14)
    she.model.writes = lambda what, user, until: (she.reader.later(), "It")[1]
    she.reader.look()
    she.model.writes = lambda what, user, until: "It is about a boat."
    she.clock.now += 60
    assert not she.reader.look()
    she.device.has("more.pdf", 14)
    assert she.reader.look() and sorted(she.device.maps()) == ["more.pdf", "paper.pdf"]
    assert she.of("reading.begin")[-1]["documents"] == 2 and she.of("reading.begin")[-1]["quiet"] is False


def test_the_screen_has_her_stop_by_saying_so_on_the_bus(she):
    she.device.has("paper.pdf", 14)
    she.says("reading.stop")                                    # she is not reading: nothing comes of it
    she.model.writes = lambda what, user, until: (she.says("reading.stop"), "It")[1]
    assert she.reader.look() and she.of("reading.end")[0]["stopped"] is True
    assert not she.reader.reading and she.reader.later() is False


def test_when_the_app_ends_the_model_is_given_up_at_its_next_token_and_what_is_written_is_kept(she, capsys):
    """The process is taken down with the model loaded: a thread that is still at a part then is in
    the model's library while it is freed."""
    she.device.has("paper.pdf", 40, chars=500)
    ending = []
    she.reader._ends = lambda: bool(ending)

    def writes(what, user, until):
        if len(she.model.asked) == 2:
            ending.append(True)                                  # SIGTERM, or the power is to go
            assert until()
            return "It is"
        return "It is about a boat."
    she.model.writes = writes
    assert she.reader.look() and len(she.model.asked) == 2
    assert she.of("reading.end")[0]["stopped"] is True and not she.reader.reading
    assert [part["about"] for part in she.device.half_made("paper.pdf")["parts"]] == ["It is about a boat.", None, None, None]
    assert "Told to stop" not in capsys.readouterr().out         # nobody told her to: at the next start she goes on with it
    assert she.reader._later is False


def test_a_reading_that_fails_ends_and_is_not_tried_again_at_every_look(she, capsys):
    she.device.has("paper.pdf", 14)

    def fails(what, user, until):
        raise OSError("No space left on device")
    she.model.writes = fails
    assert she.reader.look()
    assert not she.reader.reading and she.of("reading.end")[0]["stopped"] is True and she.over == [True]
    assert not maps.note_file(she.device.folder).exists()
    assert "[reads] The documents were not read through: OSError; it is tried again in 10 minutes" in capsys.readouterr().out
    she.model.writes = lambda what, user, until: "It is about a boat."
    she.clock.now += reads.TRIES_AGAIN_AFTER_S - 30
    assert not she.reader.look()
    she.clock.now += 60
    assert she.reader.look() and she.device.maps()


def test_a_document_that_was_changed_is_read_through_again_and_the_map_of_one_that_is_gone_is_removed(she):
    she.device.has("paper.pdf", 14).has("chat.html", 3, headings="June 2025", facts=A_CONVERSATION)
    she.reader.look()
    assert sorted(she.device.maps()) == ["chat.html", "paper.pdf"] and len(she.model.asked) == 5
    she.clock.now += 60
    she.device.has("paper.pdf", 15)                             # sent again, another file
    she.device.without("chat.html")
    assert not she.reader.look()                                # this look removes the two maps
    assert she.reader.look() and sorted(she.device.maps()) == ["paper.pdf"]
    assert len(list(maps.maps_dir(she.device.folder).glob("*.json"))) == 1


def test_a_map_is_kept_while_the_ingest_has_not_got_to_its_file_and_holds_when_the_file_is_read_as_it_was(she):
    """An ingest that begins anew (another code, a database made another way) reads every file
    again. Until it has, the documents it has not got to are not gone: the reading of a long one
    took a quarter of an hour on the Orin NX."""
    she.device.has("paper.pdf", 14).has("chat.html", 3, headings="June 2025", facts=A_CONVERSATION).has("note.txt", 2)
    assert she.reader.look()
    made = she.device.maps()
    assert sorted(made) == ["chat.html", "paper.pdf"] and len(she.model.asked) == 5
    there = sorted(path.name for path in maps.maps_dir(she.device.folder).glob("*.json") if path.name != maps.NOTE)

    she.device.begins_anew()
    she.clock.now += 60
    assert not she.reader.look() and she.reader.waiting() == []
    she.device.has("note.txt", 2, as_it_is=True)                  # the first file is read, the others are not yet
    she.clock.now += 60
    assert not she.reader.look()
    assert sorted(path.name for path in maps.maps_dir(she.device.folder).glob("*.json") if path.name != maps.NOTE) == there, \
        "no map is removed for a file that is there and not read yet"
    she.device.has("paper.pdf", 14, as_it_is=True).has("chat.html", 3, headings="June 2025", facts=A_CONVERSATION, as_it_is=True)
    she.clock.now += 60
    assert not she.reader.look() and she.device.maps() == made, "read as they were: the maps hold"
    assert len(she.model.asked) == 5, "nothing was read through again"


# ── What she says of it ──────────────────────────────────────────────────────


def test_she_says_how_long_in_minutes_and_which_of_one_document_or_several():
    assert reads.in_about(20) == "in under a minute" and reads.in_about(49) == "in under a minute"
    assert reads.in_about(50) == reads.in_about(89) == "in about a minute"
    assert reads.in_about(100) == "in about 2 minutes" and reads.in_about(755) == "in about 13 minutes"
    assert reads.says(1, 400, begins=True) == "I'm reading your document. I'll be ready in about 7 minutes."
    assert reads.says(3, 30) == "I'm still reading your documents. I'll be ready in under a minute."
    assert reads.has_read(1) == "I've read your document." and reads.has_read(2) == "I've read your documents."


@pytest.mark.parametrize("said", ["Stop reading.", "Stop the reading, please.", "Read it later.", "Okay, read the rest later.",
                                  "Don't read it now.", "Stop, I need you to read later.", "Cancel reading.", "Pause the reading."])
def test_told_to_stop_reading_is_known_by_its_words(said):
    assert reads.asks_to_stop(said)


@pytest.mark.parametrize("said", ["Who is the plumber?", "How long will it take?", "What are you reading?", "Thank you.",
                                  "Read me the lease.", "When does the bus stop running?", ""])
def test_anything_else_said_meanwhile_is_not(said):
    assert not reads.asks_to_stop(said)
