"""Tests for the names a document has, which of them are one thing, and which a question names
(aura/ingest/names.py, entities.py, named.py).

On 18 December "What do I know about Margaret Oyelaran?" was answered from the one document that
has that name (tools/simulate/things): her letter is signed with an initial and her mail with a
short name, and neither has the name the other has. The names are told by how they are written,
and which are one thing by the names themselves; no model is asked. The people here are made up.

Run:  .venv/bin/python -m pytest tests/aura/test_ingest_names.py -q
"""

import inspect

import pytest

from ingest_stand_ins import Words, put

from ingest import config, entities, extract, named, names, run, store      # noqa: E402
from ingest.entities import POSSIBLY, SAME, Link, Thing                     # noqa: E402
from ingest.records import Cut                                              # noqa: E402


def of(text: str, heading: str = "") -> list:
    """The names in one passage of a document that has no other, as written."""
    [found] = names.of(extract.marked([Cut(heading, text)]))
    return [name.as_written for name in found]


# --- Which names a document has ---------------------------------------------------------------

def test_a_name_is_words_that_begin_with_a_capital_one_after_another():
    assert of("The roof was mended by Anselm Korda of Pellow & Strand, who came from Upper Wick.") == [
        "Anselm Korda", "Pellow & Strand", "Upper Wick"]
    assert of("It is signed by R. Delacroix and by Ottilie van Beek.") == ["R. Delacroix", "Ottilie", "Beek"]
    assert of("We spoke to O'Hanlon and to Anne-Marie Voss.") == ["O'Hanlon", "Anne-Marie Voss"]


def test_capitals_alone_are_no_name():
    assert of("The letter is signed R. Delacroix FCA, and the INVOICE is attached.") == ["R. Delacroix"]


def test_a_word_that_begins_a_sentence_is_no_name_for_that():
    assert of("Kitchens are most of the work. Without them the year would be thin. Thank you for the plans.") == []
    # ... and a run that begins one loses the word sentences begin with
    assert of("Dear Ottilie and Bram,\nThank you. However Bram Tessel was away.") == ["Ottilie", "Bram", "Bram Tessel"]


def test_a_word_the_document_also_writes_small_is_no_name_wherever_it_stands():
    assert of("Subject: Bank statements\n\nI have no bank statements for the Harrow account.") == ["Harrow"]
    assert of("He said Harrow was closed. The account at the bank is with Harrow.") == ["Harrow", "Harrow"]
    assert of("Total for the work: 40. He added the total twice. I'll ask Harrow. They're slow.") == ["Harrow"]


def test_one_word_that_begins_a_sentence_is_a_name_when_the_document_has_it_as_one_elsewhere():
    assert of("Ottilie Brandis runs the yard. Ottilie draws every job. Drawing takes her a day.") == ["Ottilie Brandis", "Ottilie"]
    # across the passages of one document
    found = names.of(extract.marked([Cut("", "Ottilie draws every job."), Cut("", "The yard is run by Ottilie Brandis.")]))
    assert [[name.as_written for name in its] for its in found] == [["Ottilie"], ["Ottilie Brandis"]]


def test_one_word_that_is_all_its_line_or_its_field_has_is_a_name():
    assert of("I need them this week.\n\nThanks,\nWilla") == ["Willa"]
    assert of("From: Willa <willa@korda-strand.example>\nTo: Bram Tessel") == ["Willa", "willa@korda-strand.example", "Bram Tessel"]
    assert of("Who: Mirren; Activity: Swimming lesson; Place: Kestrel Baths\nWho: Tovey; Activity: Chess; Place: home") == [
        "Mirren", "Kestrel Baths", "Tovey", "Chess"]


def test_what_a_field_is_called_and_what_a_line_of_a_conversation_begins_with_are_no_names():
    assert of("Activity: Swimming lesson; Price: 12 dollars") == []
    assert of("3 May, 09:31, Bram Tessel: Keep looking.\n3 May, 09:32, Willa Korda: Perfect.\n3 May, 09:40, Bram Tessel: I'll call Willa.") == [
        "Bram Tessel", "Willa Korda", "Bram Tessel", "Willa"]


def test_a_title_before_a_name_and_what_it_owns_are_no_part_of_it():
    assert of("The summons is for Mr Bram Tessel. It was Tessel's third. Dr. Korda wrote for him.") == ["Bram Tessel", "Tessel", "Korda"]
    assert names.words_of("Mr Bram Tessel") == names.words_of("Bram Tessel's") == ("bram", "tessel")
    assert names.words_of("R. Delacroix") == ("r.", "delacroix") and names.words_of("Pellow & Strand") == ("pellow", "strand")
    assert names.words_of("Willa@Korda-Strand.example") == ("willa@korda-strand.example",)


def test_the_calendars_words_and_what_a_date_or_a_number_has_taken_are_no_names():
    assert of("We meet in April and again on Friday. The invoice of 3 March 2026 is INV-2026-0417, paid to Harrow Mutual.") == [
        "Harrow Mutual"]


def test_a_heading_makes_no_name():
    assert of("It costs 40 dollars a month.", heading="The Lease Of The Workshop At Mill Lane") == []


def test_where_a_name_begins_is_where_it_stands_in_the_text():
    text = "Dear Ottilie, the roof was mended by Mr Anselm Korda. Korda's bill is with Willa <willa@korda.example>."
    [found] = names.of(extract.marked([Cut("", text)]))
    assert all(text[name.at:name.at + len(name.as_written)] == name.as_written for name in found)
    assert [(name.as_written, name.kind) for name in found] == [
        ("Ottilie", ""), ("Anselm Korda", ""), ("Korda", ""), ("Willa", ""), ("willa@korda.example", names.ADDRESS)]


# --- Which names are one thing ----------------------------------------------------------------

def things(*said) -> list:
    """Things as (name, the documents that have it), numbered from 1."""
    return [Thing(number, name, names.ADDRESS if "@" in name else "", frozenset(documents))
            for number, (name, documents) in enumerate(said, 1)]


def linked(*said) -> list:
    every = things(*said)
    by_id = {thing.id: thing.name for thing in every}
    return [(by_id[link.a], by_id[link.b], link.relation, link.sure, link.why) for link in entities.links(every)]


def test_a_name_with_an_initial_is_the_same_as_the_one_name_it_fits():
    assert linked(("Wilhelmina Korda", {1}), ("W. Korda", {2}), ("Anselm Korda", {3})) == [
        ("Wilhelmina Korda", "W. Korda", SAME, config.SAME_BY_INITIAL, "initial")]
    # with two it fits, it is possibly either, and no more
    assert linked(("Wilhelmina Korda", {1}), ("W. Korda", {2}), ("Walter Korda", {3})) == [
        ("Wilhelmina Korda", "W. Korda", POSSIBLY, config.ONE_OF_SEVERAL, "initial"),
        ("W. Korda", "Walter Korda", POSSIBLY, config.ONE_OF_SEVERAL, "initial")]
    assert linked(("Wilhelmina Korda", {1}), ("W. Strand", {1})) == []


def test_one_word_is_the_longer_name_it_begins_only_in_one_document():
    assert linked(("Ottilie Brandis", {1}), ("Ottilie", {1, 2})) == [
        ("Ottilie Brandis", "Ottilie", SAME, config.SAME_BY_PART, "part")]
    assert linked(("Ottilie Brandis", {1}), ("Ottilie", {2})) == [
        ("Ottilie Brandis", "Ottilie", POSSIBLY, config.POSSIBLY_BY_PART, "part")]
    # a town, and a trust in it; a family's name
    assert linked(("Upper Wick Harbour Trust", {1}), ("Wick", {1})) == []
    assert linked(("Saltby Harbour Trust", {1}), ("Saltby", {1})) == [
        ("Saltby Harbour Trust", "Saltby", POSSIBLY, config.POSSIBLY_BY_PART, "part")]
    assert linked(("Ottilie Brandis", {1}), ("Brandis", {1})) == [
        ("Ottilie Brandis", "Brandis", POSSIBLY, config.POSSIBLY_BY_PART, "part")]
    # of two it could be, possibly either
    assert linked(("Ottilie Brandis", {1}), ("Ottilie Marsh", {1}), ("Ottilie", {1})) == [
        ("Ottilie Brandis", "Ottilie", POSSIBLY, config.ONE_OF_SEVERAL, "part"),
        ("Ottilie Marsh", "Ottilie", POSSIBLY, config.ONE_OF_SEVERAL, "part")]


def test_an_address_is_of_the_name_before_its_at_and_possibly_of_one_its_other_parts_have():
    assert linked(("Willa", {1}), ("willa@korda-strand.example", {1}), ("Wilhelmina Korda", {2}), ("Korda & Strand", {3}),
                  ("Bram Tessel", {1})) == [
        ("Willa", "willa@korda-strand.example", SAME, config.SAME_BY_ADDRESS, "address"),
        ("willa@korda-strand.example", "Wilhelmina Korda", POSSIBLY, config.POSSIBLY_BY_ADDRESS, "address"),
        ("willa@korda-strand.example", "Korda & Strand", POSSIBLY, config.POSSIBLY_BY_ADDRESS, "address")]
    # the last part of an address is every firm's, and a name's first word in one ties nothing
    assert linked(("Example Motors", {1}), ("willa@korda.example", {1}), ("Korda Boatworks", {1})) == []


def test_names_the_names_do_not_settle_are_not_linked():
    assert linked(("Willa", {1}), ("Wilhelmina Korda", {1}), ("Li", {1}), ("Li Korda", {1}), ("Anselm Strand", {1})) == []


def test_a_link_of_a_link_is_followed_as_far_as_the_two_together_are_sure():
    links = [Link(1, 2, SAME, 0.9, "initial"), Link(2, 3, POSSIBLY, 0.5, "address"), Link(3, 4, SAME, 0.9, "address"),
             Link(4, 5, POSSIBLY, 0.5, "part")]
    assert entities.with_its_others(1, links) == {1: 1.0, 2: 0.9, 3: pytest.approx(0.45)}
    assert entities.with_its_others(3, links) == {3: 1.0, 2: 0.5, 4: 0.9, 1: pytest.approx(0.45), 5: pytest.approx(0.45)}
    assert entities.with_its_others(9, links) == {9: 1.0}


# --- Through the ingest, and what a question names --------------------------------------------

PROFILE = """# The yard in brief

Korda Boatworks was founded in 2011 by Ottilie Brandis and Bram Tessel. Ottilie draws every job.

## Who advises us

Our accountant is Wilhelmina Korda of Korda & Strand in Upper Wick.
"""
LETTER = """Korda & Strand, Chartered Accountants
14 Custom Quay, Upper Wick

4 January 2026

Dear Ottilie and Bram,

Our fee for the annual accounts is 1,900, and other work is charged at 80 an hour.

Yours sincerely,

W. Korda
Partner
"""
MAIL = """From: Willa <willa@korda-strand.example>
To: Ottilie Brandis
Date: Monday 9 March 2026

Hi Ottilie,

I still have no receipts for the Harrow account.

Thanks,
Willa
"""


@pytest.fixture
def db(tmp_path):
    put(tmp_path, "profile.md", PROFILE)
    put(tmp_path, "letter.txt", LETTER)
    put(tmp_path, "mail.txt", MAIL)
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    held = store.Store(tmp_path)
    yield held
    held.close()


def the_passages(db, ids) -> list:
    return [(name, text.split("\n")[0][:40]) for passage in ids for name, text in db.read(
        "select d.name, p.text from passages p join documents d on d.id = p.document where p.id = ?", (passage,))]


def test_the_ingest_notes_the_names_of_each_document_and_links_them(db):
    every = {thing.name: thing for thing in store.things.every(db)}
    assert {"Korda Boatworks", "Ottilie Brandis", "Bram Tessel", "Ottilie", "Wilhelmina Korda", "Korda & Strand", "Upper Wick",
            "W. Korda", "Bram", "Willa", "willa@korda-strand.example", "Harrow"} <= set(every)
    assert len(every["Ottilie"].documents) == 3 and len(every["Korda & Strand"].documents) == 2
    by_id = {thing.id: thing.name for thing in every.values()}
    links = {frozenset((by_id[link.a], by_id[link.b])): (link.relation, link.why) for link in store.things.links(db)}
    assert links[frozenset(("Wilhelmina Korda", "W. Korda"))] == (SAME, "initial")
    assert links[frozenset(("Ottilie Brandis", "Ottilie"))] == (SAME, "part")
    assert links[frozenset(("Willa", "willa@korda-strand.example"))] == (SAME, "address")
    assert links[frozenset(("Wilhelmina Korda", "willa@korda-strand.example"))] == (POSSIBLY, "address")
    assert frozenset(("Willa", "Wilhelmina Korda")) not in links, "the two share no word: only the address ties them"


def test_a_question_names_a_thing_and_comes_with_its_other_names_and_their_passages(db):
    [asked] = named.in_question(db, "What do I know about Wilhelmina Korda?")
    assert (asked.said, asked.name, asked.heard) == ("Wilhelmina Korda", "Wilhelmina Korda", False)
    assert asked.others == (("W. Korda", 0.9), ("willa@korda-strand.example", 0.5), ("Willa", pytest.approx(0.45)))
    # her own passage first, then the letter she signed and the mail from her firm's address
    assert the_passages(db, asked.passages) == [("profile.md", "Our accountant is Wilhelmina Korda of Ko"),
                                                ("letter.txt", "Dear Ottilie and Bram,"),
                                                ("mail.txt", "From: Willa <willa@korda-strand.example>")]
    # by the short name, the other way round
    [short] = named.in_question(db, "What is Willa waiting for?")
    assert short.name == "Willa" and ("Wilhelmina Korda", pytest.approx(0.45)) in short.others
    assert the_passages(db, short.passages)[0][0] == "mail.txt"


def test_words_of_a_name_that_few_names_have_name_those(db):
    found = named.in_question(db, "What does Strand charge an hour?")
    assert [(one.said, one.name) for one in found] == [("Strand", "Korda & Strand")]
    assert {one.name for one in named.in_question(db, "Is Korda a good firm?")} == {"Korda Boatworks", "Wilhelmina Korda", "Korda & Strand"} \
        or named.in_question(db, "Is Korda a good firm?") == []     # (a word of four names names nobody: config.NAMED_IN_PART)
    assert len({one.name for one in named.in_question(db, "Is Korda a good firm?")}) <= config.NAMED_IN_PART


def test_one_word_names_a_thing_only_with_its_capital_and_not_as_the_questions_first(db):
    assert named.in_question(db, "What is the capital of Norway?") == []
    assert named.in_question(db, "who is ottilie?") == []
    assert named.in_question(db, "Harrow has which account?") == []
    assert [one.name for one in named.in_question(db, "Which account is with Harrow?")] == ["Harrow"]
    assert [one.name for one in named.in_question(db, "Summarize Korda Boatworks.")] == ["Korda Boatworks"]
    assert [one.name for one in named.in_question(db, "Ottilie Brandis founded what?")] == ["Ottilie Brandis"]


def test_a_name_heard_a_sound_off_is_taken_for_the_one_thing_near_it(db):
    [heard] = named.in_question(db, "Who is Wilhelmena Corda?")
    assert (heard.said, heard.name, heard.heard) == ("Wilhelmena Corda", "Wilhelmina Korda", True)
    [heard] = named.in_question(db, "What did Otilie Brandiss found?")
    assert (heard.said, heard.name, heard.heard) == ("Otilie Brandiss", "Ottilie Brandis", True)
    # one word of it: the things near it that are one by their links count once
    [heard] = named.in_question(db, "What does Otilly draw?")
    assert (heard.name, heard.heard) == ("Ottilie Brandis", True)


def test_a_part_of_what_was_heard_that_is_near_a_name_is_taken_for_it_when_the_whole_is_near_none(db):
    """The Mac with the Orin NX's index, 24 December: "Who is Will Spect?" named nothing, for "Will" is no
    word of the one-word name that "Spect" is a sound off."""
    [heard] = named.in_question(db, "Who is Will Brandiss?")
    assert (heard.said, heard.name, heard.heard) == ("Brandiss", "Ottilie Brandis", True)
    # ... and not where what is left of it is a name of its own: that is the whole near none
    assert named.in_question(db, "Who is Wilhelmena O'Corda?") == []


def test_nothing_is_taken_by_sound_for_a_word_the_documents_have_or_for_one_that_is_far(db):
    assert named.in_question(db, "What is the capital of Norway?") == []
    assert named.in_question(db, "Who is Barnaby Tusk?") == []
    # "Founded" is near no name; "Accounts" is a word of the documents
    assert named.in_question(db, "Who does the Accounts?") == []
    # a word with an apostrophe or a hyphen in it is looked up by its parts, and is no error
    assert named.in_question(db, "Who is Wilhelmena O'Corda?") == []
    assert [one.name for one in named.in_question(db, "Is Wilhelmina Korda a Co-Founder?")] == ["Wilhelmina Korda"]


def test_a_word_of_the_language_is_not_taken_by_sound_with_no_word_of_the_name_as_written(db):
    """The Mac with the Orin NX's index, 22 December: "What's the capital of Japan?", "... of Spain?", "Who
    wrote Romeo and Juliet?" were each taken for a name of the documents a sound off, searched for as that,
    and given its passages."""
    words = {"otilly", "eleina", "corda"}.__contains__
    assert named.in_question(db, "What does Otilly draw?", words) == []
    # a word of the name heard as written holds it, and so does a word that is not one of the language's
    [heard] = named.in_question(db, "Who is Wilhelmena Corda?", words)
    assert (heard.name, heard.heard) == ("Wilhelmina Korda", True)
    [heard] = named.in_question(db, "What does Otilly draw?", set().__contains__)
    assert heard.name == "Ottilie Brandis"


def test_two_words_heard_for_one_of_a_files_name_or_a_month_misheard_are_written_as_the_documents_write_them(tmp_path):
    """The Mac with the Orin NX's index, 22 December: a file's name heard as two words, and a month
    heard a sound off, were each given another document or nothing."""
    put(tmp_path, "Staff Handbook.md", "The office of Kettlebridge Joinery opens at eight.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    db = store.Store(tmp_path)
    language = {"hand", "book", "what", "does", "the", "say", "did", "spend", "in", "summarize", "who", "runs",
                "capital", "of", "france", "is", "work", "bridge", "kettle", "handbook"}.__contains__
    assert named.as_written(db, "Summarize the hand book.", language) == "Summarize the Handbook."
    assert named.as_written(db, "Who runs kettle bridge?", language) == "Who runs Kettlebridge?"
    assert named.as_written(db, "What did I spend in Agust?", language) == "What did I spend in August?"
    # what is none of it is left as it was
    for question in ["What is the capital of France?", "What did I spend in total?", "Who runs the work?",
                     "What was Kettlebridge Joinery's turnover?"]:
        assert named.as_written(db, question, language) == question
    # without the language's words, no month is guessed at
    assert named.as_written(db, "What did I spend in Agust?") == "What did I spend in Agust?"
    db.close()


def test_a_word_one_sound_off_one_the_documents_have_is_written_as_they_write_it(tmp_path):
    """The test puck, 25 December: Whisper wrote a word the language does not have, one sound off
    a word the documents have, and she kept the word as heard. Made-up words, not his."""
    put(tmp_path, "Notes.md", "The office uses RAG architecture to read its papers.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    db = store.Store(tmp_path)
    # "rac" is not a word of this language, and "rag" is: one letter off, and the documents have it.
    language = lambda word: word.lower() in {"the", "office", "uses", "to", "read", "its", "papers", "what",
                                             "about", "using", "architecture", "and", "cat", "rag"}
    assert named.as_written(db, "What about using RAC architecture?", language) == "What about using RAG architecture?"
    # a word of the language is left as it was heard
    assert named.as_written(db, "What about the cat?", language) == "What about the cat?"
    # the conversation already has the word, and the documents do not
    db.close()
    (tmp_path / "input" / "Notes.md").unlink()
    put(tmp_path, "Other.md", "The office opens at eight.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    db = store.Store(tmp_path)
    assert named.as_written(db, "What about RAC?", language, earlier=["We use RAG for the papers."]) == "What about RAG?"
    assert named.as_written(db, "What about RAC?", language) == "What about RAC?"
    db.close()


def test_when_several_words_are_one_letter_off_the_one_that_stands_with_the_question_is_taken(tmp_path):
    put(tmp_path, "Notes.md", "RAG architecture reads the papers. The RAM is small.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    db = store.Store(tmp_path)
    language = lambda word: word.lower() in {"the", "is", "small", "reads", "papers", "what", "about",
                                             "using", "architecture", "and", "rag", "ram"}
    assert named.as_written(db, "What about using RAC architecture?", language) == "What about using RAG architecture?"
    db.close()


def test_a_chiefs_title_is_not_written_as_another_that_is_one_letter_off(tmp_path):
    put(tmp_path, "Notes.md", "The CEO runs the office. Knowledge of the architecture is in the papers.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    db = store.Store(tmp_path)
    language = lambda word: word.lower() in {"the", "runs", "office", "knowledge", "of", "architecture",
                                             "is", "in", "papers", "who", "what", "about", "ceo"}
    assert named.as_written(db, "Who is the CFO?", language) == "Who is the CFO?"
    db.close()


def test_two_words_are_not_joined_when_one_is_short_or_the_documents_write_them_side_by_side(tmp_path):
    """The Mac with the Orin NX's index, 23 December: "send it back" was written "send Outback", "the home
    insurance a year" "the home Insurance year", and "Don ALPHA", as the documents write him, "DonAlpha"."""
    put(tmp_path, "Outback Trip.md", "The trip with Don Alpha, who signs as DonAlpha, is in May.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    db = store.Store(tmp_path)
    language = {"send", "it", "back", "who", "is", "don", "alpha", "and", "how", "long"}.__contains__
    for question in ["And how long to send it back?", "Who is Don Alpha?"]:
        assert named.as_written(db, question, language) == question
    db.close()


def test_two_things_near_a_name_that_was_heard_are_both_given(tmp_path):
    put(tmp_path, "crew.md", "The crew this year: Elena Marsh steers, and Elina Marsh keeps the log.\n")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    db = store.Store(tmp_path)
    found = named.in_question(db, "What does Eleina Marsh do?")
    assert [(one.said, one.name, one.heard) for one in found] == [("Eleina Marsh", "Elena Marsh", True), ("Eleina Marsh", "Elina Marsh", True)]
    # said as the documents write one of them, it is that one
    assert [(one.name, one.heard) for one in named.in_question(db, "What does Elena Marsh do?")] == [("Elena Marsh", False)]
    db.close()


@pytest.mark.parametrize("one, other, near", [
    ("Lindquist", "Lindqvist", True), ("Oyeleran", "Oyelaran", True), ("Eleanor", "Elena", True), ("Martha", "Marta", True),
    ("Corda", "Korda", True), ("Phelan", "Felan", True), ("Brant", "Brandt", True),
    ("Elena", "Elena", False), ("Norway", "Norvald", False), ("Harris", "Paris", False), ("Li", "Lu", False),
    ("Tessel", "Brandis", False), ("France", "Finra", False), ("France", "Finance", False)])
def test_two_words_sound_nearly_alike(one, other, near):
    assert named.sounds_near(one, other) is near and named.sounds_near(other, one) is near


def test_how_the_passages_given_write_what_was_asked_for_under_another_name(db):
    asked = named.in_question(db, "What do I know about Wilhelmina Korda?")
    # "W. Korda" says itself whose name it is; "Willa" does not
    assert named.written_as(db, list(asked[0].passages), asked) == [("Willa", "Wilhelmina Korda", pytest.approx(0.45))]
    short = named.in_question(db, "What is Willa waiting for?")
    assert sorted(named.written_as(db, list(short[0].passages), short)) == [
        ("Korda & Strand", "Willa", pytest.approx(0.45)), ("W. Korda", "Willa", pytest.approx(0.45)),
        ("Wilhelmina Korda", "Willa", pytest.approx(0.45))]
    assert named.written_as(db, list(asked[0].passages[:1]), asked) == [] and named.written_as(db, [], asked) == []


def test_a_document_that_is_gone_takes_its_names_with_it(db, tmp_path):
    (tmp_path / "input" / "mail.txt").unlink()
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    assert named.in_question(db, "What is Willa waiting for?") == []
    [asked] = named.in_question(db, "What do I know about Wilhelmina Korda?")
    assert asked.others == (("W. Korda", 0.9),) and [file for file, _ in the_passages(db, asked.passages)] == ["profile.md", "letter.txt"]
    assert db.read("select count(*) from mentions m join things t on t.id = m.thing where t.name = 'Willa'") == [(0,)]


def test_done_again_it_gives_the_same(db, tmp_path):
    before = (store.things.every(db), store.things.links(db), db.read("select * from mentions order by passage, at"))
    db.read("select 1")
    with db.writing() as at:
        at.execute("update jobs set state = 'waiting' where stage = 'names'")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    assert (store.things.every(db), store.things.links(db), db.read("select * from mentions order by passage, at")) == before


def test_the_passages_words_are_read_once_between_questions_and_again_when_a_passage_comes(db, tmp_path, monkeypatch):
    """With 5,000 documents, reading every passage for each question was 1.1 s of it (passage_words.py)."""
    from ingest import passage_words
    read = []
    of = store.passages.of
    monkeypatch.setattr(store.passages, "of", lambda *asked, **how: read.append(asked[1]) or of(*asked, **how))
    written, known, sentences = passage_words.of(db)
    assert "accountant" in written and known["accountant"].lower() == "accountant" and any("accountant" in one for one in sentences)
    passage_words.of(db)
    named.as_written(db, "What does Maggie wait for?", is_a_word=lambda word: True)
    assert len(read) == 3, "the passages are as they were: each of the three documents' once"
    put(tmp_path, "later.txt", "Quillfeather rang on Monday.")
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    read.clear()
    assert "quillfeather" in passage_words.of(db)[0] and len(read) == 4, "read again, the four documents' passages"


def test_no_model_is_asked_and_no_module_is_long():
    for module in (names, entities, named):
        source = inspect.getsource(module)
        assert "llama" not in source and "embed" not in source, module.__name__
        assert source.count("\n") <= 300, module.__name__


# --- Which documents are a thing's own (store/things.py, `whose`; named.py, `files`) ----------------

YARD = "# Korda Boatworks: the yard in brief\n\nWritten by Ottilie Brandis in January 2026.\n\n## The money\n\nTurnover in 2025 was 230,000.\n"
MILL = "# An overview for Ottilie\n\nHarrow Mill was founded in 2019 by Piet Vane. Harrow Mill saws oak.\n\n## The figures\n\nTurnover in 2025 was 95,000.\n"
MILL_LEASE = "# Lease\n\nBetween Corvane Estates and the tenant.\n\n## Term\n\nFive years, ending on 30 June 2029.\n"
BETWEEN = "# Agreement on the planks\n\nBetween Korda Boatworks and Harrow Mill.\n\n## The price\n\nKorda Boatworks pays 40 a plank.\n"
NOTES = "# Notes of the week\n\nThe slip was cleared on Tuesday.\n\n## Calls\n\nPiet Vane rang about the planks, and Bram Tessel took the call. Harrow Mill is closed in August.\n"


@pytest.fixture
def firms(tmp_path):
    for name, text in (("korda_boatworks.md", YARD), ("mill_overview.md", MILL), ("harrow_mill_lease.md", MILL_LEASE),
                       ("planks_agreement.md", BETWEEN), ("notes.md", NOTES)):
        put(tmp_path, name, text)
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    held = store.Store(tmp_path)
    yield held
    held.close()


def test_a_things_own_documents_have_it_in_their_name_their_first_heading_or_their_first_passage(firms):
    [mill] = named.in_question(firms, "What is the turnover of Harrow Mill?")
    # its file's name; its first passage; the agreement between the two, which is both's: and not the
    # notes, which have it further down
    assert mill.files == ("harrow_mill_lease.md", "mill_overview.md", "planks_agreement.md")
    [yard] = named.in_question(firms, "What is the turnover of Korda Boatworks?")
    assert yard.files == ("korda_boatworks.md", "planks_agreement.md")


def test_a_thing_that_no_document_is_about_has_those_it_stands_in(firms):
    [bram] = named.in_question(firms, "Who is Bram Tessel?")
    assert bram.files == ("notes.md",)
    # ... and one that a document begins with has that one, and not every one it stands in
    [piet] = named.in_question(firms, "Who is Piet Vane?")
    assert piet.files == ("mill_overview.md",)


def test_a_document_that_is_gone_is_nobodys(firms, tmp_path):
    (tmp_path / "input" / "mill_overview.md").unlink()
    ingest = run.Ingest(tmp_path, Words())
    ingest.sync()
    ingest.close()
    [mill] = named.in_question(firms, "What is the turnover of Harrow Mill?")
    assert mill.files == ("harrow_mill_lease.md", "planks_agreement.md")
