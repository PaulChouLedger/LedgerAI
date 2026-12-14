"""What the LLM is given for each question, and how its reply comes back
(aura/llm/engine.py).

The engine is run for real up to the model: the stand-ins are the model, which
notes what it is asked and replies with the pieces a test gives it, in the
form llama-cpp-python streams them, and the document search (rag/search.py),
which returns fixed passages.

Why the layout matters: the model is loaded with llama-cpp-python's "qwen"
chat format, which puts the first system message in the prompt and drops every
other one. Passages sent as a second system message never reached the model,
and it made its answers up.

Limit: no test here loads the model or the chat format. What the model
answers, and how fast, is shown by running the simulation
(tools/simulate/simulate.py tools/simulate/example).
"""

import importlib
import re
import sys
import threading
import time
import types
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

PASSAGE = "The deductible is 750 dollars for every claim."
HISTORY = [{"role": "user", "content": "Hello."}, {"role": "assistant", "content": "Hello."}]


class Model:
    """Stands in for llama_cpp.Llama: notes what it is asked and streams
    `pieces` as the reply, ending the way `finish` says ("stop": the model was
    done, "length": it reached the token limit)."""

    def __init__(self, pieces=("It ", "is ", "750 ", "dollars."), finish="stop", gpu_lock=None, fails=False):
        self.pieces, self.finish, self.gpu_lock, self.fails = list(pieces), finish, gpu_lock, fails
        self.asked, self.given, self.cleared = [], 0, []
        self.lock_was_held = []
        self.removed, self.gpu = [], []
        self._ctx = types.SimpleNamespace(
            ctx="llama.cpp's context",
            kv_cache_clear=lambda: self.cleared.append("kv_cache_clear"),
            kv_cache_seq_rm=lambda seq_id, p0, p1: self.removed.append((seq_id, p0, p1)),
            decode=lambda batch: self.gpu.append(f"started on {batch}"))

    def reset(self):
        self.cleared.append("reset")

    def create_chat_completion(self, messages, **settings):
        self.asked.append((messages, settings))
        if self.fails:
            raise RuntimeError("the model broke down")
        if not settings.get("stream"):
            self._note_the_lock()
            return {"choices": [{"message": {"content": "".join(self.pieces)}, "finish_reason": self.finish}]}
        return self._stream()

    def _note_the_lock(self):
        if self.gpu_lock is not None:
            self.lock_was_held.append(self.gpu_lock.locked())

    def _stream(self):
        yield {"choices": [{"delta": {"role": "assistant"}, "finish_reason": None}]}
        for piece in self.pieces:
            self._note_the_lock()
            self.given += 1
            yield {"choices": [{"delta": {"content": piece}, "finish_reason": None}]}
        yield {"choices": [{"delta": {}, "finish_reason": self.finish}]}


class Search:
    """Stands in for the document search: finds `found` for every question,
    or, given a dict, what it has under the words searched for."""

    def __init__(self, found):
        self.found, self.queries = found, []
        # what it finds by a question's words (`by_words`), and what was asked for that way
        self.has_the_words, self.asked_by_words = [], []

    def find(self, question, most, least_score):
        self.queries.append((question, most, least_score))
        found = self.found[question] if isinstance(self.found, dict) else self.found
        return list(found)[:most]

    def by_words(self, question, most, within):
        self.asked_by_words.append((question, most, within))
        return list(self.has_the_words)[:most]


@pytest.fixture
def engine_module(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "llm.engine", raising=False)
    return importlib.import_module("llm.engine")


def engine_with(module, model, found=()):
    engine = module.LLMEngine()
    engine._llm, engine._loaded = model, True
    engine._search = Search(found if isinstance(found, dict) else list(found))
    return engine


def ask(module, question, found, history=()):
    """The messages the model is given for `question` when the search finds `found`."""
    engine = engine_with(module, Model(), found)
    assert list(engine.reply(question, list(history))) == ["It is 750 dollars."]
    [(messages, _settings)] = engine._llm.asked
    return messages


def sentences(module, pieces, finish="stop"):
    """The reply as the engine gives it when the model streams `pieces`."""
    return list(engine_with(module, Model(pieces, finish)).reply("Why?", []))


def passage(text, file="home_insurance.txt", score=0.6, heading=""):
    from rag.search import Found
    return Found(file, heading, text, score)


# ── What the model is given ──────────────────────────────────────────────────

def test_the_system_message_is_the_instructions_and_then_the_time(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday 10 December 2026. The time is 3:42 PM.")
    messages = ask(engine_module, "What is the deductible on my home insurance?", [passage(PASSAGE)])
    assert [message["role"] for message in messages] == ["system", "user"]
    assert messages[0]["content"] == (engine_module.INSTRUCTIONS
                                      + "\n\nToday is Thursday 10 December 2026. The time is 3:42 PM.")


def test_every_prompt_starts_with_the_same_words_so_the_model_reads_them_once(engine_module, monkeypatch):
    """llama.cpp keeps what it has read of the last prompt and reads on from
    where the next one differs. Nothing that changes may come before the
    instructions, or inside them."""
    times = iter(["Today is Thursday. The time is 3:42 PM.", "Today is Friday. The time is 9:05 AM."])
    monkeypatch.setattr(engine_module, "_now", lambda: next(times))
    first = ask(engine_module, "What is the deductible?", [passage(PASSAGE)])[0]["content"]
    second = ask(engine_module, "Hello.", [], history=HISTORY)[0]["content"]
    assert first != second
    assert first.startswith(engine_module.INSTRUCTIONS) and second.startswith(engine_module.INSTRUCTIONS)
    assert PASSAGE not in first, "the passages are not in the system message"
    assert "{" not in engine_module.INSTRUCTIONS, "nothing is filled in"


def test_without_a_name_the_model_is_told_nothing_of_the_user(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday 10 December 2026. The time is 3:42 PM.")
    assert engine_module.state.active_user_name is None
    messages = ask(engine_module, "When does my passport expire?", [passage(PASSAGE)])
    assert messages[0]["content"].endswith("The time is 3:42 PM.")
    assert messages[1]["content"].startswith("When does my passport expire?\n\n")


@pytest.mark.parametrize("said", ["When does my passport expire?", "And the driving licence?", "Hello."])
def test_the_model_is_told_who_the_user_is_after_the_time(engine_module, monkeypatch, said):
    """The documents name people, so "my passport" needs a name."""
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday 10 December 2026. The time is 3:42 PM.")
    monkeypatch.setitem(engine_module.state._data, "active_user_name", "Elena Marsh")
    system, *history, user = ask(engine_module, said, [passage(PASSAGE)], history=HISTORY)
    assert system["content"] == (engine_module.INSTRUCTIONS + "\n\nToday is Thursday 10 December 2026. "
                                 "The time is 3:42 PM. The user is Elena Marsh.")
    assert history == HISTORY, "the turns before are as they were said"
    assert user["content"].startswith(f"{said}\n\n[Found in my documents")
    assert "Elena" not in user["content"], "what the user said is as they said it"


def test_the_user_is_named_when_nothing_was_found_too(engine_module, monkeypatch):
    monkeypatch.setitem(engine_module.state._data, "active_user_name", "Elena Marsh")
    system, user = ask(engine_module, "Who am I?", [])
    assert system["content"].endswith(" The user is Elena Marsh.")
    assert user["content"] == engine_module.NO_PASSAGES + "\n\nWho am I?"


def test_the_note_that_nothing_was_found_says_that_and_not_what_to_answer(engine_module):
    """On a device with no documents every question comes with it. While it also said when "the only
    right answer" was that it was not found, the 4B gave that answer to "What is the capital of
    France?" (the Orin NX, 12 December): what to answer is in the instructions, once."""
    note = engine_module.NO_PASSAGES
    assert note.startswith("[") and note.endswith("]"), "in brackets, like the passages"
    assert "my documents" in note, "as the user's own words, so the model says 'your documents'"
    assert not re.search(r"answer|did not find|say\b|tell|must|only|never|unless", note, re.I)
    assert "did not find it in the user's documents" in engine_module.INSTRUCTIONS
    assert "General knowledge" in engine_module.INSTRUCTIONS


def test_the_search_is_for_what_was_said_without_the_name(engine_module, monkeypatch):
    monkeypatch.setitem(engine_module.state._data, "active_user_name", "Elena Marsh")
    engine = engine_with(engine_module, Model(), [passage(PASSAGE)])
    list(engine.reply("When does my passport expire?", []))
    assert [question for question, *_ in engine._search.queries] == ["When does my passport expire?"]


def test_passages_come_with_the_question_and_after_it(engine_module):
    """Measured on the example documents: with the passages before the
    question the model often read the wrong entry of a list, or gave part of
    an answer."""
    question = "What is the deductible on my home insurance?"
    said = ask(engine_module, question, [passage(PASSAGE)])[-1]["content"]
    assert said.startswith(question + "\n\n")
    assert "From home_insurance.txt:\n" + PASSAGE in said
    assert engine_module.NO_PASSAGES not in said


def test_the_question_is_said_again_after_the_passages(engine_module):
    """Measured with the 1.5B model on 190 household questions asked one
    after another: without this it gave 27 of them the answer to an earlier
    question, word for word; with it, none."""
    question = "Who is the plumber?"
    said = ask(engine_module, question, [passage(PASSAGE), passage("The code is 2749.", file="notes.txt")],
               history=HISTORY)[-1]["content"]
    assert said.startswith(question + "\n\n[Found in my documents for this:]")
    assert said.endswith("From notes.txt:\nThe code is 2749.\n\n[My question is: Who is the plumber?]")
    assert said.count(question) == 2


def test_with_nothing_found_the_question_is_said_once(engine_module):
    assert ask(engine_module, "Who is the plumber?", [])[-1]["content"].count("Who is the plumber?") == 1


def test_a_question_with_braces_in_it_is_given_as_it_was_said(engine_module):
    said = ask(engine_module, "What is {this}?", [passage(PASSAGE)])[-1]["content"]
    assert said.endswith("[My question is: What is {this}?]")


def test_the_passages_are_given_to_the_model_best_first(engine_module):
    found = [passage(PASSAGE), passage("The policy renews on the first of September.", score=0.58),
             passage("Rubbish is collected on Tuesday.", file="household_notes.txt", score=0.55)]
    said = ask(engine_module, "Tell me about the policy.", found)[-1]["content"]
    places = [said.index(entry.text) for entry in found]
    assert places == sorted(places), "in the order they were found"
    assert said.count("From home_insurance.txt:") == 1 and said.count("From household_notes.txt:") == 1, \
        "a file is named once for what was found of it (under one heading)"


def test_what_was_found_under_one_heading_is_written_as_it_stands_in_the_document(engine_module):
    """A long paragraph is cut in pieces, each beginning with its first sentence, and several are found
    for one question, the later before the earlier as often as not."""
    from rag.search import Found
    first, later = "Ann Reed leads finance.", "She was at Northwind before. She has a degree in law."
    second = "As Co-Founder she sets the budget. She joined in March."
    found = [Found("paper.pdf", "The team", "Ben Ortiz builds the boilers.", 0.80, parts=((0, 4, 2, 1),)),
             Found("paper.pdf", "The team", f"{first}\n{later}", 0.78, parts=((0, 4, 1, 1), (len(first) + 1, 4, 1, 4))),
             Found("notes.txt", "", "The code is 2749.", 0.75, parts=((0, None, 7, 1),)),
             Found("paper.pdf", "The team", f"{first} {second}", 0.74, parts=((0, 4, 1, 1),))]
    said = ask(engine_module, "Who is on the team?", found)[-1]["content"]
    assert said.split("\n\n")[1:-1] == [
        "[Found in my documents for this:]",
        f"From paper.pdf, The team:\n{first} {second} {later}\nBen Ortiz builds the boilers.",
        "From notes.txt:\nThe code is 2749."], \
        "each sentence once, a paragraph on a line, in the document's order; the heading where its best passage was"


def test_a_sentence_left_out_between_two_of_a_paragraph_is_marked(engine_module):
    from rag.search import Found
    first, later = "Ann Reed leads finance.", "She has a degree in law."
    cut = "Ben Ortiz has built bridges and boilers for ..."
    found = [Found("paper.pdf", "", f"{first}\n{later}", 0.8, parts=((0, 4, 1, 1), (len(first) + 1, 4, 1, 5))),
             Found("paper.pdf", "", f"{cut}\nHe joined in May.", 0.7, parts=((0, 4, 2, 1), (len(cut) + 1, 4, 2, 6)))]
    said = ask(engine_module, "Who is on the team?", found)[-1]["content"]
    assert f"From paper.pdf:\n{first} ... {later}\n{cut} He joined in May.\n\n" in said, \
        "and not after a first sentence that was cut short, which says so itself"


def test_a_passage_that_does_not_say_where_it_stands_is_written_whole(engine_module):
    """What the search writes about a document (rag/about.py), and a passage of an index made before places were kept."""
    from rag.search import Found
    found = [Found("paper.pdf", "About this document", "paper.pdf is one of my documents: a PDF of 29 pages.\nIt begins: March 2025", 0.8),
             Found("old.txt", "", "The plumber is Dev Okafor.\nThe plumber is Dev Okafor.", 0.78),
             Found("old.txt", "", "The alarm code is 2749.", 0.76)]
    said = ask(engine_module, "What is the paper?", found)[-1]["content"]
    assert said.split("\n\n")[2:-1] == [
        "From paper.pdf, About this document:\npaper.pdf is one of my documents: a PDF of 29 pages.\nIt begins: March 2025",
        "From old.txt:\nThe plumber is Dev Okafor.\nThe plumber is Dev Okafor.\nThe alarm code is 2749."]


def test_a_passage_is_given_with_its_file_and_the_heading_it_stands_under(engine_module):
    found = [passage("You pay the first 500 dollars of every claim.", file="car_insurance.pdf", heading="Deductibles"),
             passage("The code is 2749.", file="notes.txt")]
    said = ask(engine_module, "What is the deductible on the car?", found)[-1]["content"]
    assert said == ("What is the deductible on the car?\n\n[Found in my documents for this:]\n\n"
                    "From car_insurance.pdf, Deductibles:\nYou pay the first 500 dollars of every claim.\n\n"
                    "From notes.txt:\nThe code is 2749.\n\n[My question is: What is the deductible on the car?]")


def test_the_search_is_asked_for_the_best_few_passages_above_the_least_score(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "PASSAGES", 2)
    monkeypatch.setattr(engine_module, "PASSAGE_MIN_SCORE", 0.5)
    engine = engine_with(engine_module, Model(), [passage(PASSAGE)])
    list(engine.reply("What is the deductible?", []))
    assert engine._search.queries == [("What is the deductible?", 2, 0.5)]


def test_what_was_found_for_a_question_is_in_the_log(engine_module, capsys):
    engine = engine_with(engine_module, Model(), [passage(PASSAGE), passage("The code is 2749.", file="notes.txt", score=0.5149)])
    assert len(engine.find("What is the deductible?", [])) == 2
    assert "[llm_engine] Passages: home_insurance.txt 0.60, notes.txt 0.51" in capsys.readouterr().out
    engine._search.found = []
    assert engine.find("Hello.", []) == []
    assert "[llm_engine] Passages: none" in capsys.readouterr().out


def test_the_log_says_where_in_its_document_each_passage_stands(engine_module, capsys):
    """From the log of a board, an answer can be traced to the page it was given."""
    from rag.search import Found
    policy = Found("policy.pdf", "Deductibles", "You pay the first 500 dollars.\nGlass is not counted.", 0.861,
                   parts=((0, 3, 2, 1), (31, 3, 3, 1)))
    notes = Found("notes.txt", "", "The code is 2749.", 0.82, parts=((0, None, 7, 1),))
    over_a_page = Found("policy.pdf", "", "It goes on\nover the page.", 0.81, parts=((0, 3, 9, 2), (11, 4, 1, 1)))
    engine = engine_with(engine_module, Model(), [policy, notes, over_a_page])
    engine.find("What is the deductible?", [])
    assert ("[llm_engine] Passages: policy.pdf (page 3, paragraphs 2 to 3) 0.86, notes.txt (paragraph 7) 0.82, "
            "policy.pdf (pages 3 to 4) 0.81") in capsys.readouterr().out


def test_the_engine_says_where_the_wait_for_a_reply_went(engine_module, monkeypatch, capsys):
    """The search, the prompt being read (to the first token) and the writing: in the log, for a
    board's journal, and in `timing`, for the tools that measure the wait."""
    clock = iter([10.0, 10.05,              # the reply is asked for; the search is over
                  11.25, 11.35, 11.45, 11.55])    # the model's four tokens
    monkeypatch.setattr(engine_module, "time", types.SimpleNamespace(
        monotonic=lambda: next(clock), localtime=time.localtime, strftime=time.strftime))
    model = Model()
    model.n_tokens = 913                    # what llama.cpp has read when it gives its first token: the prompt and that token
    engine = engine_with(engine_module, model, [passage(PASSAGE)])
    assert engine.timing == {}
    assert list(engine.reply("What is the deductible?", [])) == ["It is 750 dollars."]
    assert engine.timing == {"search_s": pytest.approx(0.05), "first_token_s": pytest.approx(1.25), "prompt_tokens": 912,
                             "tokens": 4, "written_s": pytest.approx(0.3)}
    assert ("[llm_engine] Reply: the search 0.05 s, the prompt's 912 tokens read in 1.20 s, 4 tokens written in 0.30 s"
            in capsys.readouterr().out)


def scored(*scores):
    return [passage(f"Passage {number}.", file=f"{number}.txt", score=score) for number, score in enumerate(scores, 1)]


def files(found):
    return [passage.file for passage in found]


@pytest.fixture
def rule(engine_module, monkeypatch):
    """The rule with the values it was measured with."""
    for name, value in (("PASSAGES", 6), ("PASSAGES_ALWAYS", 2), ("PASSAGE_SCORE_SPAN", 0.1),
                        ("PASSAGE_MIN_SCORE", 0.5), ("PASSAGES_FOR_FOLLOW_UP", 2), ("FOLLOW_UP_WITHIN", 0.05),
                        ("PASSAGES_BY_WORDS", 4), ("BY_WORDS_WITHIN", 0.8), ("BY_WORDS_SCORE_SPAN", 0.15)):
        monkeypatch.setattr(engine_module, name, value)
    return engine_module


@pytest.mark.parametrize("scores, given", [
    # one clear passage: it and the next
    ((0.83, 0.62, 0.61, 0.60, 0.58, 0.57), ["1.txt", "2.txt"]),
    # those within a tenth of the best
    ((0.80, 0.75, 0.72, 0.69, 0.68, 0.60), ["1.txt", "2.txt", "3.txt"]),
    # many about equally close: all six
    ((0.66, 0.65, 0.64, 0.62, 0.60, 0.58), ["1.txt", "2.txt", "3.txt", "4.txt", "5.txt", "6.txt"]),
    ((0.55,), ["1.txt"]),
    ((), []),
])
def test_the_model_gets_the_best_two_passages_and_those_close_to_the_best(rule, scores, given):
    """Measured on the household questions: the passage with the answer was
    among the best three for 118 of 122 and among the best six for all, and
    this rule kept it for all while giving 3.8 passages a question."""
    engine = engine_with(rule, Model(), scored(*scores))
    assert files(engine.find("What is the deductible?", [])) == given
    assert engine._search.queries == [("What is the deductible?", 6, 0.5)]


PLUMBER = [{"role": "user", "content": "Who is the plumber?"}, {"role": "assistant", "content": "Dev Okafor."},
           {"role": "user", "content": "Is he any good?"}, {"role": "assistant", "content": "I did not find that."}]
TOGETHER = "Who is the plumber? Is he any good? What is his number?"


def numbered(*numbers):
    return [passage(f"Passage {number}.", file=f"{number}.txt") for number in numbers]


def test_a_question_that_follows_others_is_also_searched_for_together_with_them(rule):
    """Measured on the household conversations: searched for on their own, 7
    of 19 follow-up questions found their passage; this way all did."""
    engine = engine_with(rule, Model(), {"What is his number?": numbered(1, 2, 3, 4, 5, 6),
                                         TOGETHER: numbered(2, 7, 1, 8, 9, 3)})
    list(engine.reply("What is his number?", PLUMBER))
    assert engine._search.queries == [("What is his number?", 6, 0.5), (TOGETHER, 6, 0.5)]
    [(messages, _settings)] = engine._llm.asked
    # the passages for the question itself first, all of them, then two
    # found with the conversation, and none twice
    assert re.findall(r"From (\d)\.txt", messages[-1]["content"]) == ["1", "2", "3", "4", "5", "6", "7", "8"]


def test_what_the_conversation_finds_takes_no_place_from_the_questions_own_passages(rule):
    """Asked one after another, 6 of 168 household questions lost the passage with their answer, their
    own fifth or sixth, to two passages about what had been asked before."""
    own = scored(0.66, 0.65, 0.64, 0.62, 0.60, 0.58)
    about_the_others = [passage(f"Passage {number}.", file=f"{number}.txt", score=0.63) for number in (7, 8, 9)]
    engine = engine_with(rule, Model(), {"When is the dentist?": own, DENTIST: about_the_others})
    assert files(engine.find("When is the dentist?", EARLIER)) == \
        ["1.txt", "2.txt", "3.txt", "4.txt", "5.txt", "6.txt", "7.txt", "8.txt"]


def test_a_follow_up_with_one_clear_passage_gets_it_and_two_from_the_conversation(rule):
    engine = engine_with(rule, Model(), {"What is his number?": scored(0.83, 0.62, 0.61),
                                         TOGETHER: [passage(f"Passage {number}.", file=f"{number}.txt", score=0.85)
                                                    for number in (7, 8, 9)]})
    assert files(engine.find("What is his number?", ["Who is the plumber?", "Is he any good?"])) == \
        ["1.txt", "2.txt", "7.txt", "8.txt"]


EARLIER = ["Who is the plumber?", "Is he any good?"]
DENTIST = "Who is the plumber? Is he any good? When is the dentist?"


@pytest.mark.parametrize("with_the_others, given", [
    # as good with the earlier questions as alone, or better: a follow-up
    (0.84, ["1.txt", "2.txt", "7.txt", "8.txt"]),
    (0.74, ["1.txt", "2.txt", "7.txt", "8.txt"]),
    # a little worse still counts: two follow-ups of the household set were better by 0.005 and 0.01 only
    (0.70, ["1.txt", "2.txt", "7.txt", "8.txt"]),
    # plainly worse: the question is about something new
    (0.68, ["1.txt", "2.txt"]),
    (0.55, ["1.txt", "2.txt"]),
])
def test_a_question_about_something_new_gets_nothing_from_the_conversation(rule, with_the_others, given):
    """Measured on 168 household questions each asked after four unrelated
    ones: alone their best passage scored 0.74 in the middle, with the
    earlier questions 0.68, and what that search found was about those. So
    the model has less to read that the question is not about."""
    together = [passage(f"Passage {number}.", file=f"{number}.txt", score=with_the_others - place * 0.01)
                for place, number in enumerate((7, 8, 9))]
    engine = engine_with(rule, Model(), {"When is the dentist?": scored(0.74, 0.60, 0.59), DENTIST: together})
    assert files(engine.find("When is the dentist?", EARLIER)) == given
    assert [question for question, *_ in engine._search.queries] == ["When is the dentist?", DENTIST]


def test_a_follow_up_that_finds_nothing_on_its_own_gets_what_the_conversation_finds(rule):
    engine = engine_with(rule, Model(), {"And his?": [], "Who is the plumber? Is he any good? And his?": numbered(7, 8, 9)})
    assert files(engine.find("And his?", EARLIER)) == ["7.txt", "8.txt"]


def test_the_first_question_of_a_conversation_is_searched_for_once(rule):
    engine = engine_with(rule, Model(), numbered(1, 2, 3, 4, 5, 6))
    list(engine.reply("Who is the plumber?", []))
    assert [question for question, _most, _least in engine._search.queries] == ["Who is the plumber?"]


def test_a_follow_up_gets_the_passages_of_the_question_itself_first_whatever_came_before(rule):
    """So a question about something new is answered as it would be at the
    start of a conversation."""
    engine = engine_with(rule, Model(), {"When is the dentist?": numbered(1, 2, 3),
                                         "Who is the plumber? When is the dentist?": numbered(7, 8, 9, 1, 2)})
    alone = engine.find("When is the dentist?", [])
    assert engine.find("When is the dentist?", ["Who is the plumber?"])[:len(alone)] == alone


def test_passages_that_have_the_questions_words_are_given_after_those_found_by_meaning(rule, capsys):
    """Seen on the Orin NX on 14 December: "Who are the co-founders of Ledger AI?" was given six passages
    about the founders, and not the two that say of the third and the fourth that they are co-founders,
    which the embedding model put 22nd and 7th of the paper's 131. She named two and said of the third
    that he was not listed as one."""
    engine = engine_with(rule, Model(), scored(0.78, 0.77, 0.76))
    engine._search.has_the_words = [passage("Passage 9.", file="9.txt", score=0.70), passage("Passage 2.", file="2.txt", score=0.77),
                                    passage("Passage 8.", file="8.txt", score=0.75)]
    assert files(engine.find("Who are the co-founders?", [])) == ["1.txt", "2.txt", "3.txt", "9.txt", "8.txt"], \
        "after the others, and none twice"
    assert engine._search.asked_by_words == [("Who are the co-founders?", 4, 0.8)]
    assert ("[llm_engine] Passages: 1.txt 0.78, 2.txt 0.77, 3.txt 0.76, 9.txt 0.70 by its words, 8.txt 0.75 by its words"
            in capsys.readouterr().out)


def test_the_passages_of_the_conversation_come_after_those_found_by_words(rule, capsys):
    engine = engine_with(rule, Model(), {"What is his number?": scored(0.83, 0.62, 0.61),
                                         TOGETHER: [passage(f"Passage {number}.", file=f"{number}.txt", score=0.85)
                                                    for number in (7, 8, 9)]})
    engine._search.has_the_words = [passage("Passage 5.", file="5.txt", score=0.75), passage("Passage 7.", file="7.txt", score=0.7)]
    assert files(engine.find("What is his number?", ["Who is the plumber?", "Is he any good?"])) == \
        ["1.txt", "2.txt", "5.txt", "7.txt", "8.txt", "9.txt"]
    assert engine._search.asked_by_words == [("What is his number?", 4, 0.8)], "by the question's own words alone"
    assert "2.txt 0.62, 5.txt 0.75 by its words, 7.txt 0.70 by its words, 8.txt 0.85, 9.txt 0.85" in capsys.readouterr().out


def test_a_passage_that_has_the_words_and_is_far_from_the_question_in_meaning_is_not_given(rule, capsys):
    """A word is in many sentences that are about something else: "How long do I boil an egg?" found
    "How long it lasts", of the jury service, which the embedding model had 0.2 under the recipe."""
    engine = engine_with(rule, Model(), scored(0.70, 0.65))
    engine._search.has_the_words = [passage("Passage 9.", file="9.txt", score=0.50), passage("Passage 8.", file="8.txt", score=0.55),
                                    passage("Passage 7.", file="7.txt", score=0.54)]
    assert files(engine.find("How long do I boil an egg?", [])) == ["1.txt", "2.txt", "8.txt"], \
        "the one within 0.15 of the best by meaning, and not the two under it"
    assert "2.txt 0.65, 8.txt 0.55 by its words\n" in capsys.readouterr().out


def test_nothing_is_looked_for_by_words_when_nothing_was_found_by_meaning(rule):
    """A device is asked many things that are not in its documents, and any sentence may have a word of
    the question: the note that nothing was found stays as it was."""
    engine = engine_with(rule, Model(), [])
    engine._search.has_the_words = [passage("Passage 9.", file="9.txt")]
    assert engine.find("What is the capital of France?", []) == []
    assert engine._search.asked_by_words == []


def test_the_search_by_words_can_be_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "PASSAGES_BY_WORDS", 0)
    engine = engine_with(rule, Model(), scored(0.78, 0.77))
    engine._search.has_the_words = [passage("Passage 9.", file="9.txt")]
    assert files(engine.find("Who are the co-founders?", [])) == ["1.txt", "2.txt"]
    assert engine._search.asked_by_words == []


def test_the_instructions_name_the_documents_as_the_user_is_to_hear_them(engine_module):
    """Measured with Qwen3-4B-Instruct-2507 on the 227 household questions:
    told to say that it did not find something "in their documents", it said
    those words to the user eight times ("I did not find it in their
    documents"), and once "You did not find it". With "your documents" named
    it said neither, and answered as many as expected."""
    assert "their documents" not in engine_module.INSTRUCTIONS
    assert '"your documents"' in engine_module.INSTRUCTIONS


def test_the_instructions_say_not_to_tell_how_general_knowledge_is_known(engine_module):
    """Measured with Qwen3-4B-Instruct-2507 on a device with no documents: in a
    conversation that began with a question heard without its first word, it
    ended five answers of seven "I know this from general knowledge.", the
    instructions' own words for what it may answer from. With this sentence
    after those words, none. "Do not say how you know it." and "Say the answer
    and not how you know it." in its place changed nothing."""
    assert ("- General knowledge, for questions that are not about the user. "
            "Give the answer, without saying how you know it.\n") in engine_module.INSTRUCTIONS


def test_with_nothing_found_the_model_is_told_so_before_the_question(engine_module):
    """Measured: told after the question, the model answered general knowledge
    and small talk with "I did not find it in your documents" too; told in the
    system message, it made facts up in follow-up questions."""
    said = ask(engine_module, "Who is our dentist?", [])[-1]["content"]
    assert said == engine_module.NO_PASSAGES + "\n\nWho is our dentist?"


def test_earlier_turns_come_between_the_system_message_and_the_question(engine_module):
    messages = ask(engine_module, "And when does it renew?", [passage(PASSAGE)], history=HISTORY)
    assert [message["role"] for message in messages] == ["system", "user", "assistant", "user"]
    assert messages[1:3] == HISTORY
    assert messages[3]["content"].startswith("And when does it renew?")


def test_there_is_never_a_second_system_message(engine_module):
    for passages in ("", "Passages."):
        for history in ([], HISTORY):
            messages = engine_module._build_messages(passages, history, "Why?")
            assert [message["role"] for message in messages].count("system") == 1
            assert messages[0]["role"] == "system"


def test_the_model_is_loaded_with_the_chat_format_this_relies_on(engine_module):
    """If the format changes, check again where it puts system messages."""
    source = Path(engine_module.__file__).read_text()
    assert source.count("chat_format=") == 1 and 'chat_format="qwen"' in source


@pytest.mark.parametrize("clock, said", [
    ((2026, 12, 10, 15, 42), "Today is Thursday 10 December 2026. The time is 3:42 PM."),
    ((2026, 6, 1, 9, 5), "Today is Monday 1 June 2026. The time is 9:05 AM."),
    ((2027, 1, 2, 0, 7), "Today is Saturday 2 January 2027. The time is 12:07 AM."),
    ((2027, 1, 2, 12, 0), "Today is Saturday 2 January 2027. The time is 12:00 PM."),
    ((2027, 1, 2, 23, 59), "Today is Saturday 2 January 2027. The time is 11:59 PM."),
])
def test_the_model_is_told_the_date_and_time_in_the_words_it_should_say(engine_module, monkeypatch, clock, said):
    at = time.localtime(time.mktime((*clock, 0, 0, 0, -1)))
    monkeypatch.setattr(engine_module, "time", types.SimpleNamespace(localtime=lambda: at, strftime=time.strftime,
                                                                     monotonic=time.monotonic))
    assert engine_module._now() == said
    assert ask(engine_module, "What time is it?", [])[0]["content"].endswith("\n\n" + said)


def test_the_settings_at_the_top_of_the_file_are_the_ones_the_model_gets(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "MAX_TOKENS", 77)
    monkeypatch.setattr(engine_module, "TEMPERATURE", 0.15)
    monkeypatch.setattr(engine_module, "TOP_P", 0.85)
    engine = engine_with(engine_module, Model())
    list(engine.reply("Why?", []))
    [(_messages, settings)] = engine._llm.asked
    assert settings == {"max_tokens": 77, "temperature": 0.15, "top_p": 0.85, "stream": True}


def test_what_the_model_has_read_is_kept_from_one_question_to_the_next(engine_module):
    """The engine used to clear it before every reply, and the model read the
    instructions again each time: seconds before the first word."""
    engine = engine_with(engine_module, Model())
    list(engine.reply("Why?", []))
    list(engine.reply("And then?", HISTORY))
    assert engine._llm.cleared == []


# ── The reply, one sentence at a time ────────────────────────────────────────

def words(text):
    """`text` in pieces the size the model streams: a word and the space before it."""
    first, *rest = text.split(" ")
    return [first, *(" " + word for word in rest)]


@pytest.mark.parametrize("reply, expected", [
    ("On Tuesday. Bins go out by seven.", ["On Tuesday.", "Bins go out by seven."]),
    ("Really? Yes! It is.", ["Really?", "Yes!", "It is."]),
    ("One. Two. Three. Four. Five.", ["One.", "Two.", "Three.", "Four.", "Five."]),
    ("The pressure should stay between 1.0 and 1.5 bar.", ["The pressure should stay between 1.0 and 1.5 bar."]),
    ("It costs 1,240.50 dollars. That is all.", ["It costs 1,240.50 dollars.", "That is all."]),
    ("The plumber is Dr. Okafor. Call him.", ["The plumber is Dr. Okafor.", "Call him."]),
    ("It leaves at 7 p.m. on Thursday.", ["It leaves at 7 p.m. on Thursday."]),
    ("Take a coat, e.g. the blue one.", ["Take a coat, e.g. the blue one."]),
    ('She said "no." Then she left.', ['She said "no."', "Then she left."]),
    ("Wait... it is here.", ["Wait...", "it is here."]),
    ("1. Loosen the nuts. 2. Lift the car.", ["1. Loosen the nuts.", "2. Lift the car."]),
    ("The first line\nThe second line", ["The first line", "The second line"]),
    ("It is the year 2026. Then 2027.", ["It is the year 2026.", "Then 2027."]),
    ("No full stop at the end", ["No full stop at the end"]),
    ("Okay.", ["Okay."]),
    ("  \n", []),
])
def test_the_reply_is_given_in_whole_sentences(engine_module, reply, expected):
    assert sentences(engine_module, words(reply)) == expected
    assert sentences(engine_module, [reply]) == expected, "however the model cuts it into pieces"
    assert sentences(engine_module, list(reply)) == expected


@pytest.mark.parametrize("reply, expected", [
    # what the 4B wrote on a device with no documents, 14 times of 14
    ("your documents do not contain information about your plumber.",
     ["Your documents do not contain information about your plumber."]),
    # the first letter of the reply, and of no later sentence
    ("your documents do not say. it may be in the lease.", ["Your documents do not say.", "it may be in the lease."]),
    # a first sentence given in two parts: the first letter of the first
    ("your documents do not contain information about your plumber, or about his number.",
     ["Your documents do not contain information about your plumber,", "or about his number."]),
    # a reply with no full stop, and one that is one letter
    ("okay", ["Okay"]),
    ("a", ["A"]),
    # what does not begin with a small letter is given as it is written
    ("The capital of France is Paris.", ["The capital of France is Paris."]),
    ("750 dollars. that is the excess.", ["750 dollars.", "that is the excess."]),
    ('"yes" is what the letter says.', ['"yes" is what the letter says.']),
    ("élan is the word.", ["Élan is the word."]),
])
def test_a_reply_begins_with_a_capital_letter(engine_module, reply, expected):
    """The screen shows the sentence as the engine gives it, and so do the turns the model sees next."""
    assert sentences(engine_module, words(reply)) == expected
    assert sentences(engine_module, [reply]) == expected, "however the model cuts it into pieces"
    assert sentences(engine_module, list(reply)) == expected


@pytest.mark.parametrize("reply, expected", [
    # a comma thirty characters in or further: the sentence comes in two parts
    ("The plumber is Dev Okafor of Okafor and Sons, and his number is 555 0177. He comes on Tuesdays.",
     ["The plumber is Dev Okafor of Okafor and Sons,", "and his number is 555 0177.", "He comes on Tuesdays."]),
    # the first comma is too early to be worth it, the second is not
    ("Before the trip to Lisbon, you need to renew Jonah's passport, and ask Priya to water the plants.",
     ["Before the trip to Lisbon, you need to renew Jonah's passport,", "and ask Priya to water the plants."]),
    # a semicolon and a colon end a part as a comma does
    ("The boiler has locked after three attempts; press reset once.",
     ["The boiler has locked after three attempts;", "press reset once."]),
    ("You need three things for the jury service: the letter, your passport and a book.",
     ["You need three things for the jury service:", "the letter, your passport and a book."]),
    # a comma inside a number, a time or a date is not the end of a part
    ("The deductible on the home insurance is 1,500 dollars for storm damage.",
     ["The deductible on the home insurance is 1,500 dollars for storm damage."]),
    ("The next residents' meeting is on 11 June, 2026 at 7:30 in the evening.",
     ["The next residents' meeting is on 11 June, 2026 at 7:30 in the evening."]),
    # a short sentence with a comma is given whole
    ("On Tuesday, by seven. Bins go out the night before, if it is dry.",
     ["On Tuesday, by seven.", "Bins go out the night before, if it is dry."]),
    # only the first sentence: the later ones are written while she speaks
    ("It is on Tuesday. The bins go out the night before that, if the weather is dry.",
     ["It is on Tuesday.", "The bins go out the night before that, if the weather is dry."]),
    # one part and the rest, however many commas the sentence has
    ("The deductible on the home insurance is 750 dollars, except for storm damage, where it is more, and for subsidence.",
     ["The deductible on the home insurance is 750 dollars,", "except for storm damage, where it is more, and for subsidence."]),
])
def test_a_long_first_sentence_is_given_in_two_parts_at_a_comma(engine_module, reply, expected):
    """What the user waits for is the first thing said, and the model takes as long over a long first
    sentence as the sentence is long."""
    assert engine_module.FIRST_PART_CHARS == 30
    assert sentences(engine_module, words(reply)) == expected
    assert sentences(engine_module, [reply]) == expected, "however the model cuts it into pieces"
    assert sentences(engine_module, list(reply)) == expected
    assert " ".join(expected) == reply, "nothing of the reply is lost or added"


def test_the_first_part_is_given_as_soon_as_the_word_after_its_comma_begins(engine_module):
    """And not when the sentence is whole: the speaker starts on it while the model writes the rest."""
    model = Model(words("The plumber is Dev Okafor of Okafor and Sons, and his number is 555 0177."))
    reply = engine_with(engine_module, model).reply("Who is the plumber?", [])
    assert next(reply) == "The plumber is Dev Okafor of Okafor and Sons,"
    assert model.given == 10, "nine words and the first of the rest"
    assert list(reply) == ["and his number is 555 0177."]


def test_with_no_length_set_the_first_sentence_is_given_whole(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "FIRST_PART_CHARS", 0)
    reply = "The plumber is Dev Okafor of Okafor and Sons, and his number is 555 0177."
    assert sentences(engine_module, words(reply)) == [reply]


def test_a_sentence_is_given_as_soon_as_the_next_one_begins(engine_module):
    """The speaker starts on the first sentence while the model writes the second."""
    model = Model(["On", " Tuesday.", " Bins", " go", " out", " by", " seven."])
    reply = engine_with(engine_module, model).reply("When is the rubbish collected?", [])
    assert next(reply) == "On Tuesday."
    assert model.given == 3, "the model had only begun the second sentence"
    assert list(reply) == ["Bins go out by seven."]


def test_a_reply_cut_at_the_token_limit_loses_the_sentence_it_was_in(engine_module, capsys):
    """Half a sentence is not spoken; the log says what was left out."""
    pieces = words("The trip is in June. The outbound flight is on")
    assert sentences(engine_module, pieces, finish="length") == ["The trip is in June."]
    assert "not spoken: 'The outbound flight is on'" in capsys.readouterr().out
    assert sentences(engine_module, pieces, finish="stop") == ["The trip is in June.", "The outbound flight is on"]
    assert "not spoken" not in capsys.readouterr().out


def test_a_reply_that_ends_on_a_whole_sentence_at_the_limit_is_given_whole(engine_module):
    assert sentences(engine_module, words("The trip is in June. "), finish="length") == ["The trip is in June."]


# ── Stopping a reply, and the GPU ────────────────────────────────────────────

def test_a_cancelled_reply_gives_nothing_more_and_stops_the_model(engine_module):
    model = Model(words("One two. Three four. Five six. Seven eight."))
    cancelled = threading.Event()
    reply = engine_with(engine_module, model).reply("Count.", [], cancelled)
    assert next(reply) == "One two."
    given = model.given
    cancelled.set()
    assert list(reply) == []
    assert model.given == given + 1, "the model is asked for one more piece at the most"


def test_the_gpu_is_held_while_the_model_writes_and_let_go_afterwards(engine_module):
    """Whisper uses the same GPU; core.gpu.gpu_lock keeps the two apart."""
    lock = engine_module.gpu_lock
    model = Model(words("One two. Three four."), gpu_lock=lock)
    assert list(engine_with(engine_module, model).reply("Count.", [])) == ["One two.", "Three four."]
    assert model.lock_was_held == [True] * 4
    assert not lock.locked()


def test_the_gpu_is_let_go_when_the_reply_is_cancelled_abandoned_or_fails(engine_module):
    lock = engine_module.gpu_lock
    cancelled = threading.Event()
    reply = engine_with(engine_module, Model(words("One two. Three four. Five."))).reply("Count.", [], cancelled)
    next(reply)
    assert lock.locked()
    cancelled.set()
    list(reply)
    assert not lock.locked()

    reply = engine_with(engine_module, Model(words("One two. Three four. Five."))).reply("Count.", [])
    next(reply)
    reply.close()
    assert not lock.locked()

    with pytest.raises(RuntimeError, match="the model broke down"):
        list(engine_with(engine_module, Model(fails=True)).reply("Count.", []))
    assert not lock.locked()


# ── Loading ──────────────────────────────────────────────────────────────────

@pytest.fixture
def llama(engine_module, monkeypatch):
    """Stands in for the llama_cpp module; notes how the model is loaded."""
    loaded = []

    def Llama(**how):
        if llama.fails:
            raise ValueError("no such file")
        model = Model(["Hello."], gpu_lock=engine_module.gpu_lock)
        loaded.append((how, model))
        return model

    class SearchLoaded:
        """Stands in for the document search, which loads the embedding model."""
        def __init__(self, data_dir):
            if llama.search_fails:
                raise OSError("the embedding model is not on this machine")
            llama.searches.append(data_dir)

    def llama_synchronize(context):
        [(_how, model)] = loaded
        assert context is model._ctx.ctx
        model.gpu.append("waited")

    llama = types.SimpleNamespace(Llama=Llama, llama_synchronize=llama_synchronize, loaded=loaded, fails=False,
                                  searches=[], search_fails=False)
    monkeypatch.setitem(sys.modules, "llama_cpp", llama)
    monkeypatch.setattr(engine_module, "Search", SearchLoaded)
    return llama


def test_the_model_is_loaded_with_the_settings_at_the_top_of_the_file(engine_module, llama, monkeypatch, tmp_path):
    monkeypatch.setattr(engine_module, "MODELS_DIR", tmp_path)
    monkeypatch.setattr(engine_module, "N_CTX", 2048)
    monkeypatch.setattr(engine_module, "N_GPU_LAYERS", 20)
    engine = engine_module.LLMEngine()
    assert not engine.loaded
    assert engine.load() is True and engine.loaded
    [(how, _model)] = llama.loaded
    assert how["model_path"] == str(tmp_path / engine_module.LLM_MODEL_FILE)
    assert (how["n_ctx"], how["n_gpu_layers"], how["chat_format"]) == (2048, 20, "qwen")
    assert engine.load() is True and len(llama.loaded) == 1, "it is loaded once"


def test_the_model_chosen_at_install_is_the_one_loaded(engine_module, llama, monkeypatch, tmp_path):
    monkeypatch.setattr(engine_module, "MODELS_DIR", tmp_path)
    (tmp_path / engine_module.LLM_CHOICE_NAME).write_text(engine_module.LLM_MODEL_1_5B_FILE + "\n")
    assert engine_module.LLMEngine().load() is True
    [(how, _model)] = llama.loaded
    assert how["model_path"] == str(tmp_path / engine_module.LLM_MODEL_1_5B_FILE)


def test_the_model_before_is_still_loaded_where_it_was_chosen(engine_module, llama, monkeypatch, tmp_path):
    """A board installed with the 7B has its name in models/llm_model, and
    goes on with it when the app's own choice becomes another."""
    monkeypatch.setattr(engine_module, "MODELS_DIR", tmp_path)
    (tmp_path / engine_module.LLM_CHOICE_NAME).write_text(engine_module.LLM_MODEL_7B_FILE + "\n")
    assert engine_module.LLM_MODEL_7B_FILE != engine_module.LLM_MODEL_FILE
    assert engine_module.LLMEngine().load() is True
    [(how, _model)] = llama.loaded
    assert how["model_path"] == str(tmp_path / engine_module.LLM_MODEL_7B_FILE)


def test_an_unknown_model_choice_loads_the_nx_model(engine_module, llama, monkeypatch, tmp_path):
    monkeypatch.setattr(engine_module, "MODELS_DIR", tmp_path)
    (tmp_path / engine_module.LLM_CHOICE_NAME).write_text("../other.gguf\n")
    assert engine_module.LLMEngine().load() is True
    [(how, _model)] = llama.loaded
    assert how["model_path"] == str(tmp_path / engine_module.LLM_MODEL_FILE)


def test_every_layer_goes_on_the_gpu(engine_module):
    """Measured on the development machine: with some layers left on the CPU
    the first word of an answer came a second and a half later."""
    assert engine_module.N_GPU_LAYERS == -1


def test_loading_reads_the_instructions_so_the_first_question_does_not_wait_for_it(engine_module, llama):
    engine = engine_module.LLMEngine()
    engine.load()
    [(_how, model)] = llama.loaded
    [(messages, settings)] = model.asked
    assert messages[0]["role"] == "system" and messages[0]["content"].startswith(engine_module.INSTRUCTIONS)
    assert settings == {"max_tokens": 1}
    assert model.lock_was_held == [True] and not engine_module.gpu_lock.locked()


def test_the_models_memory_is_cleared_by_the_number_of_its_sequence(engine_module, llama):
    """llama-cpp-python asks for sequence -1, every sequence, before each
    prompt. The llama.cpp in the Jetson build stops the process on that."""
    engine_module.LLMEngine().load()
    [(_how, model)] = llama.loaded
    model._ctx.kv_cache_seq_rm(-1, 120, -1)
    model._ctx.kv_cache_seq_rm(0, 7, 40)
    assert model.removed == [(0, 120, -1), (0, 7, 40)]


def test_the_gpu_is_waited_for_after_every_batch_of_a_prompt(engine_module, llama):
    """On the board the next batch was started while the GPU was still on the
    one before, and every reply after a long prompt was one letter, 150
    times."""
    engine_module.LLMEngine().load()
    [(_how, model)] = llama.loaded
    model._ctx.decode("batch 1")
    model._ctx.decode("batch 2")
    assert model.gpu == ["started on batch 1", "waited", "started on batch 2", "waited"]


def test_a_model_that_cannot_be_loaded_is_reported(engine_module, llama, capsys):
    llama.fails = True
    engine = engine_module.LLMEngine()
    assert engine.load() is False and not engine.loaded
    assert "[llm_engine] Failed to load: no such file" in capsys.readouterr().out


def test_the_document_search_is_loaded_with_the_model_on_the_apps_data_folder(engine_module, llama, capsys):
    """At the boot, behind the boot screen: the first question does not wait
    for the embedding model."""
    engine = engine_module.LLMEngine()
    assert engine.load() is True
    assert llama.searches == [engine_module.DATA_DIR]
    assert "[llm_engine] Document search loaded in" in capsys.readouterr().out
    engine.load()
    engine.load_search()
    assert llama.searches == [engine_module.DATA_DIR], "it is loaded once"


def test_without_the_document_search_the_engine_does_not_load(engine_module, llama, capsys):
    """No answering without the documents: a board whose install is not
    whole says so at the boot instead of making answers up."""
    llama.search_fails = True
    engine = engine_module.LLMEngine()
    assert engine.load() is False and not engine.loaded and llama.loaded == []
    assert "[llm_engine] Failed to load: the embedding model is not on this machine" in capsys.readouterr().out


def test_the_document_search_can_be_loaded_without_the_model(engine_module, llama):
    """tools/simulate/ask.py --search does: it measures the search alone."""
    engine = engine_module.LLMEngine()
    engine.load_search()
    assert llama.searches == [engine_module.DATA_DIR] and llama.loaded == [] and not engine.loaded


# ── One reply to a prompt of the caller's own ────────────────────────────────

def instructions_read_again():
    """Wait for the thread that reads the instructions again after a direct reply."""
    for thread in threading.enumerate():
        if thread.name == "llm-instructions":
            thread.join(timeout=10)
            assert not thread.is_alive()


def test_a_direct_reply_uses_the_callers_prompt_alone(engine_module):
    engine = engine_with(engine_module, Model([" Welcome ", "back. "], gpu_lock=engine_module.gpu_lock), [passage(PASSAGE)])
    assert engine.chat_direct("Greet the user.", "Maya is home.", max_tokens=30, temperature=0.5) == "Welcome back."
    instructions_read_again()
    (messages, settings) = engine._llm.asked[0]
    assert messages == [{"role": "system", "content": "Greet the user."}, {"role": "user", "content": "Maya is home."}]
    assert (settings["max_tokens"], settings["temperature"], settings["stream"]) == (30, 0.5, False)
    assert engine._search.queries == [], "the documents are not searched"
    assert engine._llm.lock_was_held == [True, True] and not engine_module.gpu_lock.locked()


def test_after_a_direct_reply_the_instructions_are_read_again(engine_module, capsys):
    """llama.cpp reads a prompt on from where it differs from the last. The boot has the model write its
    greeting with a prompt of its own, and the first question after every start then read the instructions
    anew: on the Orin NX with the 4B its first sentence came after 2.1 s where the same question took 1.0 s
    later, and on the Mac the prompt was read in 1.4 s where it takes 0.1 s. They are read again as the
    load reads them, where nobody waits for it."""
    engine = engine_with(engine_module, Model(["Hey there."], gpu_lock=engine_module.gpu_lock))
    assert engine.chat_direct("Write a greeting.", "One greeting.") == "Hey there."
    instructions_read_again()
    [_greeting, (messages, settings)] = engine._llm.asked
    assert messages[0]["role"] == "system" and messages[0]["content"].startswith(engine_module.INSTRUCTIONS)
    assert settings == {"max_tokens": 1}
    assert "[llm_engine] The instructions read again in" in capsys.readouterr().out

    # ... and after several in a row (the boot asks again when a greeting was unusable) they are what was read last
    for _ in range(3):
        engine.chat_direct("Write a greeting.", "One greeting.")
    instructions_read_again()
    last, settings = engine._llm.asked[-1]
    assert last[0]["content"].startswith(engine_module.INSTRUCTIONS) and settings == {"max_tokens": 1}


def test_a_direct_reply_is_empty_without_the_model_or_when_it_fails(engine_module, capsys):
    assert engine_module.LLMEngine().chat_direct("Greet the user.", "Maya is home.") == ""
    assert engine_with(engine_module, Model(fails=True)).chat_direct("Greet the user.", "Maya is home.") == ""
    instructions_read_again()
    assert "[llm_engine] The instructions were not read again: the model broke down" in capsys.readouterr().out
    assert not engine_module.gpu_lock.locked()
