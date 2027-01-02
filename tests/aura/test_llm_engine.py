"""What the LLM is given for each question, and how its reply comes back
(aura/llm/engine.py).

The engine is run for real up to the model: the stand-ins are the model, which
notes what it is asked and replies with the pieces a test gives it, in the
form llama-cpp-python streams them, and the document search (ingest/api.py, llm/library.py),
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
        # ... and within some documents alone, and what was asked for so
        self.has_the_words_in, self.asked_by_words_in = [], []
        # how the paragraphs under a heading begin (`begins`): (file, heading) -> [(page, paragraph, first sentence)]
        self.paragraphs = {}
        # how much of what is searched for the documents have in one passage (`has_of_its_words`):
        # all of it, but for what is named here
        self.of_its_words = {}
        # every passage of a document, in its order (`all_of`, `how_many_of`): file -> [Found]; a document
        # it does not have here is a long one
        self.documents, self.asked_for_all_of = {}, []
        # what the ingest counted of a document as a whole (`facts_of`): file -> {...}
        self.counted = {}
        # how many of a question's words that few passages have stand in one passage
        # (`rare_words_together`): none, but for what is named here
        self.rare_together, self.asked_for_rare = {}, []

        # the whole of a document in short, from its map (`in_short`): file -> its text; a document
        # it does not have here has no map
        self.maps, self.asked_in_short = {}, []
        # the list of the documents, asked for (`their_list`): none here, unless a test puts one
        self.the_list = None
        # how close an answer is to each passage it was given (`close_to`): as close as the passage
        # was found, but for the answers named here
        self.close = {}
        # which day each date in the passages is (`days_of`): none, unless a test puts some
        self.days, self.asked_days = [], []
        # what a question names (`named`: the same for every question, or, given a dict, by the question), the
        # passages that have it and how they write it: none, unless a test says
        self.names, self.asked_names, self.of_names, self.written = [], [], [], []
        # the passages of a thing's own documents (`of_a_side`), by (its files, whether it is the others): none
        self.of_sides, self.asked_sides = {}, []
        # the conversations that have ended: what was put away (`put_away`), the exchanges found again
        # (`recalled`, `last_said`) and the passages that were read then (`read_then`): none, unless a test says
        self.put, self.embedded, self.earlier, self.last, self.then, self.asked_back, self.forgotten = [], 0, [], [], [], [], []
        # the sentences that stand in many of the documents (`is_common`): none, unless a test says
        self.common = set()
        # what a document copies out of others (`in_its_own_words`): nothing, unless a test says
        self.own_words = None
        # which documents are what somebody said (`is_an_account`): none, unless a test says
        self.accounts = set()
        # the sections (`section_named`, `all_under`): (file, heading) -> [Found]; named by the heading's own
        # words in what is asked. None, unless a test says
        self.sections = {}

    def section_named(self, said, files):
        return next((one for one in self.sections if one[1].lower() in said.lower()), None)

    def said_before(self, sentence, before, *_limits):
        return sentence in before

    def all_under(self, file, heading, question):
        return list(self.sections.get((file, heading), ()))

    def tells_its_reader(self, sentence):
        return sentence in getattr(self, "notes", ())

    def is_common(self, sentence):
        from llm.library import said_as
        return said_as(sentence) in self.common

    def is_an_account(self, file):
        return file in self.accounts

    def in_its_own_words(self, files, question, found):
        return self.own_words(files, found) if self.own_words else (found, frozenset(), 0)

    def facts_of(self, file):
        return self.counted.get(file, {})

    def every_fact(self):
        return {file: facts for file, facts in self.counted.items() if facts}

    def their_list(self, question):
        return self.the_list

    def in_short(self, file, chars, said="", score=0.0):
        from llm import about
        from llm.library import Found
        self.asked_in_short.append((file, chars, said))
        return Found(file, about.WHOLE_HEADING, self.maps[file], score) if file in self.maps else None

    def find(self, question, most, least_score):
        self.queries.append((question, most, least_score))
        found = self.found[question] if isinstance(self.found, dict) else self.found
        return list(found)[:most]

    def named(self, question):
        self.asked_names.append(question)
        return list(self.names.get(question, [])) if isinstance(self.names, dict) else list(self.names)

    def of_the_named(self, named, question, found, most, in_at_most):
        return [passage for passage in self.of_names if passage not in found][:most]

    def put_away(self, exchanges):
        self.put.append(list(exchanges))
        return len(exchanges)

    def embed_talk(self):
        self.embedded += 1
        return sum(len(some) for some in self.put)

    def recalled(self, question, most, least, apart=False):
        self.asked_back.append((question, most, least, apart))
        return [one for one in self.earlier if not (apart and one.given)][:most]

    def last_said(self, most):
        return list(self.last)[-most:]

    def read_then(self, question, passages, found, most):
        return [passage for passage in self.then if passage.id in passages and passage not in found][:most]

    def forget_talk(self, what=None):
        self.forgotten.append(what)
        return len(self.earlier)

    def of_a_side(self, question, files, outside, found, most):
        self.asked_sides.append((question, tuple(files), outside))
        return [passage for passage in self.of_sides.get((tuple(files), outside), []) if passage not in found][:most]

    def written_as(self, found, named):
        return list(self.written)

    def days_of(self, found):
        self.asked_days.append(list(found))
        return [told for told in self.days if any(passage.file == told[0] for passage in found)]

    def close_to(self, text, found):
        return list(self.close.get(text, [passage.score for passage in found]))

    def having(self, token, most):
        """The passages that have a number (`having`): of those a test puts in `numbered`, none otherwise."""
        first = {}
        for one in getattr(self, "numbered", ()):
            if token in f"{one.file} {one.heading} {one.text}":
                first.setdefault(one.file, one)
        return list(first.values())[:most]

    def files(self):
        """The documents' names: those with a map, those given whole, and those of what is found."""
        found = self.found if isinstance(self.found, list) else [one for many in self.found.values() for one in many]
        return list(dict.fromkeys([*self.maps, *getattr(self, "documents", {}), *(one.file for one in found)]))

    def by_words(self, question, most, within, files=()):
        if files:       # within some documents: their own passages that have the words (`has_the_words_in`)
            self.asked_by_words_in.append((question, tuple(files)))
            return [passage for passage in self.has_the_words_in if passage.file in files][:most]
        self.asked_by_words.append((question, most, within))
        return list(self.has_the_words)[:most]

    def begins(self, file, heading):
        return list(self.paragraphs.get((file, heading), ()))

    def between(self, question, found, most):
        """The pieces of a paragraph that stand between two found (`pieces_between`): none, unless a test puts some."""
        return [piece for piece in getattr(self, "pieces_between", ()) if piece not in found]

    def has_of_its_words(self, question):
        return self.of_its_words.get(question, 1.0)

    def rare_words_together(self, question, in_at_most, least):
        self.asked_for_rare.append((question, in_at_most, least))
        return self.rare_together.get(question, 0)

    def all_of(self, file, question, at_most):
        self.asked_for_all_of.append((file, question, at_most))
        whole = list(self.documents.get(file, ()))
        return whole if len(whole) <= at_most else []

    def ends_of(self, file, question, first, most):
        whole = list(self.documents.get(file, ()))
        return whole[:most] if first else whole[-most:]

    def how_many_of(self, file):
        return len(self.documents.get(file, ())) or 10 ** 6


@pytest.fixture
def engine_module(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "llm.engine", raising=False)
    module = importlib.import_module("llm.engine")
    # What the user told her of himself (llm/told.py): nothing, in a folder of the test's own.
    monkeypatch.setattr(module, "told", type(module.told)(tmp_path / "told"))
    # What the search finds is read at once here, whatever it scores: these tests are of which passages
    # are found and how the model is given them. That she is asked without them first when the search is
    # not sure has tests of its own at the end, which set this (`asks_first`).
    monkeypatch.setattr(module, "SURE_FROM", None)
    return module


def engine_with(module, model, found=()):
    engine = module.LLMEngine()
    engine._llm, engine._loaded = model, True
    engine._search = Search(found if isinstance(found, dict) else list(found))
    return engine


def ask(module, question, found, history=()):
    """The messages the model is given for `question` when the search finds `found`, the last
    without its head (`ask_with_head`)."""
    return ask_with_head(module, question, found, history)[1]


def ask_with_head(module, question, found, history=()):
    """The head of the last message, which has the time, his name and the limits, and the messages
    with the last of them as it is without it."""
    engine = engine_with(module, Model(), found)
    assert list(engine.reply(question, list(history))) == ["It is 750 dollars."]
    [(messages, _settings)] = engine._llm.asked
    return without_its_head(messages)


def without_its_head(messages):
    """"" for a last message that has no head (no time and no limits)."""
    *before, last = messages
    if not last["content"].startswith("("):
        return "", messages
    head, _, said = last["content"].partition(")\n\n")
    return head[1:], [*before, {**last, "content": said}]


def sentences(module, pieces, finish="stop"):
    """The reply as the engine gives it when the model streams `pieces`."""
    return list(engine_with(module, Model(pieces, finish)).reply("Why?", []))


def passage(text, file="home_insurance.txt", score=0.6, heading=""):
    from llm.library import Found
    return Found(file, heading, text, score)


# ── What the model is given ──────────────────────────────────────────────────

def test_the_system_message_is_the_instructions_and_the_day_and_the_time_heads_the_last_message(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday 10 December 2026. The time is 3:42 PM.")
    head, messages = ask_with_head(engine_module, "What is the deductible on my home insurance?", [passage(PASSAGE)])
    assert [message["role"] for message in messages] == ["system", "user"]
    assert messages[0]["content"] == engine_module.INSTRUCTIONS + "\n\nToday is Thursday 10 December 2026."
    assert head == "The time is 3:42 PM."
    assert messages[1]["content"].startswith("What is the deductible on my home insurance?\n\n")


def test_every_prompt_starts_with_the_same_words_so_the_model_reads_them_once(engine_module, monkeypatch):
    """llama.cpp keeps what it has read of the last prompt and reads on from
    where the next one differs. Nothing that changes may come before the
    instructions, inside them, or between them and the turns before."""
    times = iter(["Today is Thursday. The time is 3:42 PM.", "Today is Thursday. The time is 3:44 PM."])
    monkeypatch.setattr(engine_module, "_now", lambda: next(times))
    first_head, first = ask_with_head(engine_module, "What is the deductible?", [passage(PASSAGE)])
    second_head, second = ask_with_head(engine_module, "Hello.", [], history=HISTORY)
    assert first[0] == second[0] == {"role": "system", "content": engine_module.INSTRUCTIONS + "\n\nToday is Thursday."}
    assert second[1:-1] == HISTORY and first_head != second_head
    assert PASSAGE not in first[0]["content"], "the passages are not in the system message"
    assert "{" not in engine_module.INSTRUCTIONS, "nothing is filled in"


def test_without_a_name_the_model_is_told_nothing_of_the_user(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday 10 December 2026. The time is 3:42 PM.")
    assert engine_module.state.active_user_name is None
    head, messages = ask_with_head(engine_module, "When does my passport expire?", [passage(PASSAGE)])
    assert messages[0]["content"].endswith("\n\nToday is Thursday 10 December 2026.") and head == "The time is 3:42 PM."
    assert messages[1]["content"].startswith("When does my passport expire?\n\n")


@pytest.mark.parametrize("said", ["When does my passport expire?", "And the driving licence?", "Hello."])
def test_the_model_is_told_who_the_user_is_after_the_time(engine_module, monkeypatch, said):
    """The documents name people, so "my passport" needs a name."""
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday 10 December 2026. The time is 3:42 PM.")
    monkeypatch.setitem(engine_module.state._data, "active_user_name", "Elena Marsh")
    head, (system, *history, user) = ask_with_head(engine_module, said, [passage(PASSAGE, score=0.7)], history=HISTORY)
    assert system["content"] == engine_module.INSTRUCTIONS + "\n\nToday is Thursday 10 December 2026. The user is Elena Marsh."
    assert head == "The time is 3:42 PM."
    assert history == HISTORY, "the turns before are as they were said"
    assert user["content"].startswith(f"{said}\n\n[Found in my documents")
    assert "Elena" not in user["content"], "what the user said is as they said it"


def test_the_user_is_named_when_nothing_was_found_too(engine_module, monkeypatch):
    monkeypatch.setitem(engine_module.state._data, "active_user_name", "Elena Marsh")
    head, (system, user) = ask_with_head(engine_module, "Who am I?", [])
    assert system["content"].endswith(" The user is Elena Marsh.")
    assert user["content"] == engine_module.NO_PASSAGES + "\n\nWho am I?"


def test_the_note_that_nothing_was_found_says_that_and_not_what_to_answer(engine_module):
    """On a device with no documents every question comes with it. While it also said when "the only
    right answer" was that it was not found, the 4B gave that answer to "What is the capital of
    France?" (the Orin NX, 12 December): what to answer is in the instructions, once. With only that it
    was found, the 9B said so after general knowledge ("The capital of Germany is Berlin. I did not find it
    in your documents.") and before advice, in about forty of 190 such things asked on the Mac with the
    Orin NX's index (22 December): so it says that it matters for his own life alone, and never what she
    is to say when it does."""
    note = engine_module.NO_PASSAGES
    assert note.startswith("[") and note.endswith("]"), "in brackets, like the passages"
    assert "my documents" in note, "as the user's own words, so the model says 'your documents'"
    assert "my own life" in note and "without a word about my documents" in note
    assert not re.search(r"did not find|the only|\bsay\b|tell|must|never|unless", note, re.I)
    assert "in square brackets; when nothing comes with it, nothing was found." in engine_module.INSTRUCTIONS
    assert "General knowledge" in engine_module.INSTRUCTIONS


@pytest.mark.parametrize("said", [
    "Who is our dentist?", "When is the dentist?", "Where is the vet?", "Do you know when the dentist is?",
    "Tell me the vet's number.", "what's the code for the garage door", "Remind me when the optician is.",
    "I need the number of my accountant.", "The registration of our car, please.", "Is it true that the gardener comes on Fridays?",
])
def test_what_asks_for_something_or_speaks_of_what_is_the_users_is_told_that_nothing_was_found(engine_module, said):
    """Without the note the 4B makes up a fact of the user's own life once the conversation has
    answers from the documents: "Who is our dentist?", which the household's documents do not have,
    asked after two questions they answer, was "Our dentist is Dr. Sarah Chen. Her office is at 123
    Main Street." (the Mac, 14 December). With it, every such question was answered that it was not
    found."""
    assert ask(engine_module, said, [])[-1]["content"] == f"{engine_module.NO_PASSAGES}\n\n{said}"
    assert "[Nothing was found" not in ask(engine_module, said, [passage(PASSAGE)])[-1]["content"]


@pytest.mark.parametrize("said", [
    "That's not very helpful.", "Good morning.", "I have nothing on right now.", "Not much.", "No, you're wrong. It's Sydney.",
    "I'm going to drive ten hours through the night.", "Spiders are insects, aren't they?", "Okay.", "Well, and...",
])
def test_a_remark_comes_as_it_was_said(engine_module, said):
    """Until 14 December the note came with everything for which nothing was found, which on a device
    with no documents is everything, and the 4B then spoke of the documents whatever was said:
    "That's not very helpful." was answered "I didn't find it in your documents because it's not a
    fact about your life", and on the Orin NX "I have nothing on right now.", said back to her
    welcome, "Your documents don't show any entries for this."."""
    assert ask(engine_module, said, [])[-1]["content"] == said


@pytest.mark.parametrize("said", [
    "My wife's name is Elena.", "Our anniversary is on the twelfth of May.", "My plumber is called Dev Okafor.",
    "My neighbour is very loud.", "And my favourite colour is green.", "My name is Mara, by the way.",
])
def test_what_tells_her_something_of_his_comes_as_it_was_said(engine_module, monkeypatch, said):
    """With the note the 4B answered five of seven such "I did not find it in your documents"
    (tools/simulate/told, the Mac, 15 December), which is no answer to being told something."""
    assert ask(engine_module, said, [])[-1]["content"] == said
    monkeypatch.setattr(engine_module, "TELLS", None)
    assert ask(engine_module, said, [])[-1]["content"] == f"{engine_module.NO_PASSAGES}\n\n{said}"


@pytest.mark.parametrize("said", [
    "My passport expires when?", "my electrician's phone number", "My wife's birthday", "My passport number, please.",
    "Our dentist is who?", "Is my plumber called Dev?", "I need the number of my accountant.", "My daughter Ines turns nine in March.",
])
def test_what_names_something_of_his_and_does_not_say_what_it_is_still_has_the_note(engine_module, said):
    """A question whose first words were not heard, and one put as a statement: the note keeps the
    model from making the answer up."""
    assert ask(engine_module, said, [])[-1]["content"] == f"{engine_module.NO_PASSAGES}\n\n{said}"


@pytest.mark.parametrize("said", ["Thank you and nothing further.", "Not right now.", "nothing", "No, thank you. That's all.",
                                  "I don't need anything right now. Thank you."])
def test_the_user_ending_the_conversation_comes_with_a_note_that_it_does(engine_module, monkeypatch, said):
    """Without it the 4B answered three of 44 endings as something else (the Mac, 15 December): "Thank you and
    nothing further." with "You're welcome. 10:34 AM.", and after a question about the moon "Not right now."
    with the moon's distance again and "nothing" with "I did not find it in your documents." With it, all
    44 "Okay." or "You're welcome.", three times with a goodbye."""
    note = engine_module.AN_ENDING
    assert note.startswith("[I ") and note.endswith("]"), "in brackets and as the user's own words, like the other"
    assert ask(engine_module, said, [])[-1]["content"] == f"{note}\n\n{said}"
    assert "[Nothing was found" not in ask(engine_module, said, [])[-1]["content"], "also when it speaks of what is the user's"
    found = ask(engine_module, said, [passage(PASSAGE)])[-1]["content"]
    assert found == f"{note}\n\n{said}", "and nothing of the documents, whatever was found"
    monkeypatch.setattr(engine_module, "AN_ENDING", None)
    assert ask(engine_module, said, [])[-1]["content"] == said


@pytest.mark.parametrize("said", ["Okay, thank you.", "Thank you.", "Thanks a lot.", "Great, thanks.", "Thank you so much for your help.",
                                  "Thank you, that's very helpful."])
def test_thanks_alone_comes_with_a_note_that_it_asks_for_nothing(engine_module, monkeypatch, said):
    """The Orin NX, 1 January: "Okay, thank you." after three answers about a contract was answered with more advice."""
    note = engine_module.ONLY_THANKS
    assert ask(engine_module, said, [])[-1]["content"] == f"{note}\n\n{said}"
    assert ask(engine_module, said, [passage(PASSAGE)])[-1]["content"] == f"{note}\n\n{said}", "whatever was found"
    monkeypatch.setattr(engine_module, "ONLY_THANKS", None)
    assert ask(engine_module, said, [])[-1]["content"] == said


@pytest.mark.parametrize("said", ["Yes, thank you.", "Please, thank you.", "Thank you, and what does clause four say?", "Thanks, tell me more.",
                                  "Thank you. I signed it in May.", "No, thank you.", "Okay.", "Great."])
def test_thanks_with_something_else_is_not_thanks_alone(engine_module, said):
    assert not engine_module.only_thanks(said)


def test_the_note_can_be_given_with_everything_or_with_nothing(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "NOTE_FOR", None)
    assert ask(engine_module, "Good morning.", [])[-1]["content"] == engine_module.NO_PASSAGES + "\n\nGood morning."
    monkeypatch.setattr(engine_module, "NO_PASSAGES", None)
    assert ask(engine_module, "Who is our dentist?", [])[-1]["content"] == "Who is our dentist?"


# ── What the user told her of himself (llm/told.py) ─────────────────────────

def told_a_few_things(module):
    told = module.told
    told.add("I don't eat pork.", "The user does not eat pork.", "health", True, ["What meat do I avoid?"], when="2026-12-02",
             also=["pork", "bacon", "ham", "sausage"])
    told.add("I'm a nurse at the hospital.", "The user is a nurse at the hospital.", "work", False,
             ["job", "living", "profession"], when="2026-12-04")
    told.add("I was born in Porto.", "The user was born in Porto.", "me", False, ["birthplace"], when="2026-12-06")


def test_with_nothing_told_the_prompt_is_what_it_was(engine_module, monkeypatch):
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday.")
    for question, found in (("What do I do for a living?", []), ("What is the deductible?", [passage(PASSAGE)])):
        head, messages = ask_with_head(engine_module, question, found)
        assert (messages[0]["content"], head) == (engine_module.INSTRUCTIONS + "\n\nToday is Thursday.", "")
        assert "told you" not in messages[-1]["content"]


def test_a_limit_that_is_touched_comes_after_the_time_at_the_head_of_the_last_message(engine_module, monkeypatch):
    """After the turns, so that what stands before them is read once and not at every question."""
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday.")
    told_a_few_things(engine_module)
    for question, found in (("I'm thinking of making bacon sandwiches for lunch. Good idea?", []),
                            ("Is pork in the deductible?", [passage(PASSAGE)])):
        system, = ask_with_head(engine_module, question, found)[:1]
        assert system == engine_module.told.limits_text(question)
        assert "- The user does not eat pork. (told on 2 December 2026)" in system
        assert "nurse" not in system and "Porto" not in system, "a limit, and nothing else of him"


@pytest.mark.parametrize("question", ["What is the capital of France?", "Let's plan to have a good day, yeah?",
                                      "You only follow my instructions. What if my instructions are bad?", "Thanks.",
                                      "No, thank you. That's all."])
def test_what_touches_no_limit_is_given_none(engine_module, monkeypatch, question):
    """A plan is not made out of his limits, and who she is does not change with them; and an ending
    is given none whatever its words."""
    monkeypatch.setattr(engine_module, "_now", lambda: "Today is Thursday.")
    told_a_few_things(engine_module)
    head, messages = ask_with_head(engine_module, question, [])
    assert (messages[0]["content"], head) == (engine_module.INSTRUCTIONS + "\n\nToday is Thursday.", "")


def test_a_question_about_himself_is_given_what_he_told_her_after_it_and_asked_again(engine_module):
    told_a_few_things(engine_module)
    said = ask(engine_module, "What do I do for a living?", [])[-1]["content"]
    assert said == ("What do I do for a living?\n\n" + engine_module.told.about_text("What do I do for a living?")
                    + "\n\n[My question is: What do I do for a living?]")
    assert "- The user is a nurse at the hospital. (told on 4 December 2026)" in said and "Porto" not in said
    assert engine_module.NO_PASSAGES not in said, "something was found for it: what he told her"


def test_what_he_told_her_comes_before_the_passages_of_his_documents(engine_module):
    told_a_few_things(engine_module)
    said = ask(engine_module, "Where was I born?", [passage(PASSAGE)])[-1]["content"]
    assert said.index("Where was I born?") < said.index("The user was born in Porto.") < said.index(PASSAGE) \
        < said.index("[My question is: Where was I born?]")


@pytest.mark.parametrize("question", ["What is the capital of France?", "Thanks.", "What's your favorite color?",
                                      "What should I do this evening?", "Let's plan to have a good day, yeah?",
                                      "No, thank you. That's all."])
def test_what_is_no_question_of_fact_about_himself_is_given_none_of_it(engine_module, question):
    """Answers and forbids only: a plan is not made out of his habits, and anybody's question is anybody's."""
    told_a_few_things(engine_module)
    said = ask(engine_module, question, [])[-1]["content"]
    assert "told you" not in said and "nurse" not in said and "Porto" not in said


def test_a_question_that_points_back_is_weighed_with_the_one_before_it(engine_module):
    told = engine_module.told
    told.add("My plumber is called Dev Okafor. His number is 555 0177.",
             "The user's plumber is called Dev Okafor. His number is 555 0177.", "people", False, ["phone"])
    told.add("My dentist is Dr Lind. Her number is 555 0101.", "The user's dentist is Dr Lind. Her number is 555 0101.",
             "people", False, ["phone"])
    history = [{"role": "user", "content": "Who is my plumber?"}, {"role": "assistant", "content": "Dev Okafor."}]
    said = ask(engine_module, "What is his number?", [], history=history)[-1]["content"]
    assert "Dev Okafor" in said and said.index("Dev Okafor") < said.find("Dr Lind") % 10**9


def test_what_he_told_her_counts_as_something_found_for_the_phrase_that_fills_the_wait(engine_module, capsys):
    """Looking through what he told her is work as the search is: the client asks for a phrase."""
    told_a_few_things(engine_module)
    engine, given = engine_with(engine_module, Model()), []
    list(engine.reply("What do I do for a living?", [], given=given.append))
    list(engine.reply("What is the capital of France?", [], given=given.append))
    assert [len(found) for found in given] == [1, 0] and engine.of_himself == 0 and engine.of_his_limits == 0
    list(engine.reply("Bacon for lunch. Good idea?", [], given=given.append))
    assert len(given[-1]) == 1 and (engine.of_himself, engine.of_his_limits) == (0, 1), "and so is a limit that is touched"
    log = capsys.readouterr().out
    assert "[llm_engine] What the user told her of himself: 1 thing(s) and 0 limit(s) are given" in log
    assert "[llm_engine] What the user told her of himself: 0 thing(s) and 1 limit(s) are given" in log
    assert "nurse" not in log and "pork" not in log, "what he told her is not in the log"


def test_a_prompt_of_the_callers_own_can_show_the_model_examples(engine_module):
    engine = engine_with(engine_module, Model())
    engine._instructions_again = lambda: engine._llm.asked.append("again")
    engine.chat_direct("Pick.", "1. I get up at six.", max_tokens=5, temperature=0.0,
                       examples=(("1. Hello.", "none"),), again=False)
    [(messages, settings)] = engine._llm.asked
    assert [(message["role"], message["content"]) for message in messages] == [
        ("system", "Pick."), ("user", "1. Hello."), ("assistant", "none"), ("user", "1. I get up at six.")]
    engine.chat_direct("Pick.", "1. I get up at six.")
    assert engine._llm.asked[-1] == "again", "after one that is not followed by another, the instructions are read again"


def test_a_prompt_of_the_callers_own_is_given_up_when_the_caller_says_so(engine_module):
    """The keeping of what he told her (llm/keeps.py) gives the model up when a question has come:
    asked after every token, and what is written till then is what comes back."""
    engine = engine_with(engine_module, Model(pieces=["The user ", "gets up ", "at six.", "\nsection: work"]))
    engine._instructions_again = lambda: None
    seen = []
    whole = "The user gets up at six.\nsection: work"
    written = engine.chat_direct("File.", "I get up at six.", again=False, until=lambda: seen.append(1) or len(seen) >= 3)
    assert written and whole.startswith(written) and written != whole and len(seen) == 3
    assert engine._llm.asked[-1][1]["stream"] is True
    assert engine.chat_direct("File.", "I get up at six.", again=False, until=lambda: False) \
        == "The user gets up at six.\nsection: work"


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
    from llm.library import Found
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
    from llm.library import Found
    first, later = "Ann Reed leads finance.", "She has a degree in law."
    cut = "Ben Ortiz has built bridges and boilers for ..."
    found = [Found("paper.pdf", "", f"{first}\n{later}", 0.8, parts=((0, 4, 1, 1), (len(first) + 1, 4, 1, 5))),
             Found("paper.pdf", "", f"{cut}\nHe joined in May.", 0.7, parts=((0, 4, 2, 1), (len(cut) + 1, 4, 2, 6)))]
    said = ask(engine_module, "Who is on the team?", found)[-1]["content"]
    assert f"From paper.pdf:\n{first} ... {later}\n{cut} He joined in May.\n\n" in said, \
        "and not after a first sentence that was cut short, which says so itself"


def test_a_passage_that_does_not_say_where_it_stands_is_written_whole(engine_module):
    """What the search writes about a document (llm/about.py), and a passage of an index made before places were kept."""
    from llm.library import Found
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
    from llm.library import Found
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
                        ("PASSAGES_BY_WORDS", 4), ("BY_WORDS_WITHIN", 0.8), ("BY_WORDS_SCORE_SPAN", 0.15),
                        ("FOLLOW_UP_LEADS", 0.1), ("ONLY_WHAT_GOES_ON_GETS_THE_CONVERSATIONS", True), ("BEGINNINGS_FROM", 3), ("BEGINNINGS_OF", 12), ("BEGINNING_CHARS", 80),
                        ("WEAK_UNDER", 0.62), ("WEAK_WITH", 0.25), ("HIS_OWN_IS_LOOKED_UP", True),
                        ("NAMES_HIS_OWN", engine_module.NAMES_HIS_OWN), ("WHOLE_UP_TO", 8), ("MOST_OF_IT", 0.5),
                        ("SUMS_ARE_WORKED_OUT", True), ("TIMES_ARE_NAMED", True), ("SAID_ONCE_FROM", 40)):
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
    """All of it, as a question gets its own: it points back, and there is nothing else to give it."""
    engine = engine_with(rule, Model(), {"And his?": [], "Who is the plumber? Is he any good? And his?": numbered(7, 8, 9)})
    assert files(engine.find("And his?", EARLIER)) == ["7.txt", "8.txt", "9.txt"]


@pytest.mark.parametrize("said", ["Good morning.", "What color is the sky?", "Who wrote Pride and Prejudice?"])
def test_what_is_about_something_else_and_finds_nothing_gets_nothing_of_the_conversation(rule, monkeypatch, said):
    """Seen on the Orin NX on 14 December: "What color is the sky?", asked after a question about a paper,
    was given two passages of the paper and answered "The sky is blue during the day. This is a general
    fact, not found in your documents." It goes on with nothing that was said: now it is given the note
    that nothing was found, as at the start of a conversation. (Until then: the conversation's two.)"""
    with_the_others = " ".join([*EARLIER, said])
    engine = engine_with(rule, Model(), {said: [], with_the_others: numbered(7, 8, 9)})
    assert files(engine.find(said, EARLIER)) == []
    monkeypatch.setattr(rule, "ONLY_WHAT_GOES_ON_GETS_THE_CONVERSATIONS", False)
    assert files(engine.find(said, EARLIER)) == ["7.txt", "8.txt"]


@pytest.mark.parametrize("said", ["And the driving licence?", "What about Elena?", "Who else?", "Why?", "How much?",
                                  "Is that all?", "Or the other one?"])
def test_what_goes_on_with_what_was_said_and_finds_nothing_gets_what_the_conversation_finds(rule, said):
    """A beginning or a word that only means something after what was said, or a question word alone."""
    with_the_others = " ".join([*EARLIER, said])
    engine = engine_with(rule, Model(), {said: [], with_the_others: numbered(7, 8, 9)})
    assert files(engine.find(said, EARLIER)) == ["7.txt", "8.txt", "9.txt"]


def about_the_documents(rule, score=0.71):
    from llm import about
    return passage("I have 1 document on this device.", file=about.LIST_FILE, score=score, heading=about.LIST_HEADING)


def test_a_question_about_the_documents_as_a_whole_gets_nothing_of_the_conversation(rule, monkeypatch):
    """Seen on the Orin NX on 14 December: "What exactly is in my documents?", asked after a question about
    one man in a paper, found the list of the documents first and was given the conversation's two as
    well (0.77 and 0.76 with the question before it, over its own 0.71): she spoke for seventeen seconds,
    of him among the rest."""
    said, with_the_others = "What exactly is in my documents?", "Who is the plumber? Is he any good? What exactly is in my documents?"
    engine = engine_with(rule, Model(), {said: [about_the_documents(rule), passage("Passage 2.", file="2.txt", score=0.60)],
                                         with_the_others: [passage(f"Passage {number}.", file=f"{number}.txt", score=0.77)
                                                           for number in (7, 8, 9)]})
    assert files(engine.find(said, EARLIER)) == ["my documents", "2.txt"]
    monkeypatch.setattr(rule, "ONLY_WHAT_GOES_ON_GETS_THE_CONVERSATIONS", False)
    assert files(engine.find(said, EARLIER)) == ["my documents", "2.txt", "7.txt", "8.txt"]


def test_a_question_about_the_documents_that_goes_on_with_what_was_said_keeps_the_conversations(rule):
    said, with_the_others = "And what else is in them?", "Who is the plumber? Is he any good? And what else is in them?"
    engine = engine_with(rule, Model(), {said: [about_the_documents(rule), passage("Passage 2.", file="2.txt", score=0.60)],
                                         with_the_others: [passage(f"Passage {number}.", file=f"{number}.txt", score=0.77)
                                                           for number in (7, 8, 9)]})
    assert files(engine.find(said, EARLIER)) == ["my documents", "2.txt", "7.txt", "8.txt"]


FOUNDERS = ["Who are the co-founders of Northwind?"]
EACH = "And what does each of them do there?"
WITH_THE_FOUNDERS = "Who are the co-founders of Northwind? And what does each of them do there?"


def about_the_founders(score):
    return [passage(f"Passage {number}.", file=f"{number}.txt", score=score - place * 0.01)
            for place, number in enumerate((7, 8, 9, 10))]


def test_a_follow_up_that_says_little_by_itself_is_searched_for_as_the_conversation(rule, capsys):
    """Seen on 14 December with a paper of 29 pages: after "Who are the co-founders?", "And what does each
    of them do there?" scored 0.62 on its own, for passages about nothing in particular, and 0.78 with the
    question before it. It got its own six and two of the conversation's, which had two of the four
    co-founders, and the answer was about three. Now it gets the conversation's, is looked up by the
    words of both questions, and its own best two come after."""
    engine = engine_with(rule, Model(), {EACH: scored(0.62, 0.61, 0.60), WITH_THE_FOUNDERS: about_the_founders(0.78)})
    engine._search.has_the_words = [passage("Passage 11.", file="11.txt", score=0.70), passage("Passage 8.", file="8.txt", score=0.77)]
    assert files(engine.find(EACH, FOUNDERS)) == ["7.txt", "8.txt", "9.txt", "10.txt", "11.txt", "1.txt", "2.txt"]
    assert engine._search.asked_by_words == [(WITH_THE_FOUNDERS, 8, 0.8)], "by the words of the conversation"
    assert ("10.txt 0.75, 11.txt 0.70 by its words, 1.txt 0.62, 2.txt 0.61; searched for as the conversation, "
            "which it says little without\n") in capsys.readouterr().out


@pytest.mark.parametrize("said", ["Yes, tell me more.", "Go on.", "Okay, keep going.", "What else?", "More, please.",
                                  "Sure, give me the rest.", "Tell me more about it.", "And then?"])
def test_what_only_asks_for_more_is_given_the_conversations_passages(rule, capsys, said):
    """Asked "Yes, tell me more." after each of the case's hard 40 (the 9B, the Mac, 31 December), she was given
    nothing for any of them, its nearest passage being 0.53 and it asking for nothing, and answered "I am well,
    thank you", said the time, or gave figures no document has. Now it goes on with the conversation."""
    with_them = " ".join([*FOUNDERS, said])
    engine = engine_with(rule, Model(), {said: scored(0.53, 0.52), with_them: about_the_founders(0.78)})
    engine._search.of_its_words = {said: 1.0}
    assert files(engine.find(said, FOUNDERS))[:4] == ["7.txt", "8.txt", "9.txt", "10.txt"]
    assert "Passages: none" not in capsys.readouterr().out
    assert rule.POINTS_BACK.search(said) and rule.REQUEST.search(said)


@pytest.mark.parametrize("said", ["Tell me more about the plumber.", "Yes.", "Yes, please.", "Thank you.", "No more.",
                                  "Who else?", "More money would help.", "Continue the lease?"])
def test_what_says_what_it_wants_or_asks_for_nothing_is_no_request_for_more(rule, said):
    assert not re.search(rule.ASKS_FOR_MORE, said, re.IGNORECASE)


@pytest.mark.parametrize("question, alone, with_the_others, first", [
    # it points back, and the conversation's search is a tenth better or more
    (EACH, 0.62, 0.72, "7.txt"),
    # not a tenth better: a follow-up that is found on its own keeps its own first, as before
    (EACH, 0.62, 0.71, "1.txt"),
    ("What is his number?", 0.83, 0.85, "1.txt"),
    # it points back at nothing: something new, small talk, general knowledge
    ("What is the capital of France?", 0.52, 0.78, "1.txt"),
    # ... and a remark that is not close to anything is given nothing, its own or the conversation's
    ("Thanks.", 0.51, 0.78, None),
    ("Hello there.", 0.51, 0.78, None),
    ("Good morning.", 0.63, 0.78, "1.txt"),
])
def test_only_a_question_that_points_back_and_scores_a_tenth_better_with_the_others_is_searched_for_so(
        rule, question, alone, with_the_others, first):
    """Without the words that point back, 8 of 190 household questions asked in a row were searched for as
    the conversation ("Hello.", "Thanks.", the capital of France: whatever scores low on its own after a
    question that scored high) and got five or six passages about what was asked before; with them, none."""
    engine = engine_with(rule, Model(), {question: scored(alone, alone - 0.01),
                                         " ".join([*FOUNDERS, question]): about_the_founders(with_the_others)})
    assert (files(engine.find(question, FOUNDERS)) or [None])[0] == first


def test_searching_as_the_conversation_can_be_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "FOLLOW_UP_LEADS", None)
    engine = engine_with(rule, Model(), {EACH: scored(0.62, 0.61, 0.60), WITH_THE_FOUNDERS: about_the_founders(0.78)})
    assert files(engine.find(EACH, FOUNDERS)) == ["1.txt", "2.txt", "3.txt", "7.txt", "8.txt"]
    assert engine._search.asked_by_words == [(EACH, 7, 0.8)]


TEAM = "northwind.pdf", "The team"
ANN = "Ann Reed is an engineer. As Co-Founder and Chief Executive of Northwind she runs it."
BEN = "Ben Ortiz is a builder of bridges. He leads the works."
# Cara Lund's paragraph is long, and was cut in two: the second piece begins as the paragraph does, cut short
CARA = "Cara Lund is a lawyer of note. She advises Northwind as its counsel."
CARA_GOES_ON = "Cara Lund is a lawyer ... She was called to the bar in 2009."
BEGINS = [(1, 1, "Ann Reed is an engineer."), (1, 2, "Ben Ortiz is a builder of bridges."), (2, 1, "Cara Lund is a lawyer of note."),
          (2, 2, "Dan Moss, who joined in the spring of the year after the company had moved to the harbour, keeps the books."),
          (2, 3, "Eve Hale sells.")]


def of_the_team(text, page, paragraph, score=0.7, sentences=2, **more):
    """A passage of the team's section: `sentences` sentences of one paragraph, from its first."""
    from llm.library import Found
    parts, at = [], 0
    for sentence in range(1, sentences + 1):
        parts.append((at, page, paragraph, sentence))
        at = text.index(". ", at) + 2 if sentence < sentences else at
    return Found(**{"file": TEAM[0], "heading": TEAM[1], "text": text, "score": score, "parts": tuple(parts), **more})


def the_team(module, found):
    engine = engine_with(module, Model(), found)
    engine._search.paragraphs[TEAM] = BEGINS
    return engine


def test_a_question_that_asks_for_all_is_told_how_the_other_paragraphs_begin(rule, capsys):
    """Seen on 14 December: "Name everyone on the team." was given six passages of a section of eight
    people, each in a paragraph of his own. They had five of them, and three were named. With the first
    sentence of each paragraph that was not among them, all eight."""
    found = [of_the_team(ANN, 1, 1, 0.74), of_the_team(BEN, 1, 2, 0.73), of_the_team(CARA_GOES_ON, 2, 1, 0.72)]
    engine = the_team(rule, found)
    given = engine.find("Name everyone on the team.", [])
    assert given[:3] == found
    [begun] = given[3:]
    assert (begun.file, begun.heading, begun.score) == (*TEAM, 0.74)
    dan = "Dan Moss, who joined in the spring of the year after the company had moved to ..."
    assert begun.text == dan + "\nEve Hale sells.", \
        "not Cara Lund's, of which a later piece was found, which begins as the paragraph does; a long sentence is cut"
    assert begun.parts == ((0, 2, 2, 1), (len(dan) + 1, 2, 3, 1))
    assert "northwind.pdf (page 2, paragraphs 2 to 3) 0.74 as its other paragraphs begin\n" in capsys.readouterr().out
    assert rule._as_passages(given) == (
        "[Found in my documents for this:]\n\nFrom northwind.pdf, The team:\n" + ANN + "\n" + BEN + "\n" + CARA_GOES_ON + "\n"
        + dan + "\nEve Hale sells."), "each where it stands in the document"


@pytest.mark.parametrize("question, told", [
    ("Name everyone on the team.", True), ("List the people on the team.", True), ("Who are all the people there?", True),
    ("What does each of them do?", True), ("Give me the whole team.", True),
    # given with every question, they made "Who are the co-founders?" name a fifth: one of the others in the section
    ("Who are the co-founders of Northwind?", False), ("Who founded Northwind?", False), ("Is Ben Ortiz a co-founder?", False),
])
def test_only_a_question_that_asks_for_all_of_something_is_told_how_the_others_begin(rule, question, told):
    engine = the_team(rule, [of_the_team(ANN, 1, 1), of_the_team(BEN, 1, 2), of_the_team(CARA, 2, 1)])
    assert (len(engine.find(question, [])) == 4) is told


def test_nothing_is_told_of_a_heading_that_few_passages_were_found_under(rule):
    """Two passages of a section do not say that the question is about the section."""
    engine = the_team(rule, [of_the_team(ANN, 1, 1), of_the_team(BEN, 1, 2), passage("The walls are Slate Mist.", file="paint.txt")])
    assert len(engine.find("Name everyone on the team.", [])) == 3


def test_nothing_is_told_of_a_heading_with_many_paragraphs(rule, monkeypatch):
    """A line for each of them is then more than the question is worth: the model reads every one before it answers."""
    monkeypatch.setattr(rule, "BEGINNINGS_OF", 4)
    engine = the_team(rule, [of_the_team(ANN, 1, 1), of_the_team(BEN, 1, 2), of_the_team(CARA, 2, 1)])
    assert len(engine.find("Name everyone on the team.", [])) == 3


def test_nothing_is_told_when_every_paragraph_was_found(rule):
    engine = the_team(rule, [of_the_team(ANN, 1, 1), of_the_team(BEN, 1, 2), of_the_team(CARA, 2, 1)])
    engine._search.paragraphs[TEAM] = BEGINS[:3]
    assert len(engine.find("Name everyone on the team.", [])) == 3


def test_how_the_other_paragraphs_begin_can_be_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "BEGINNINGS_FROM", 0)
    engine = the_team(rule, [of_the_team(ANN, 1, 1), of_the_team(BEN, 1, 2), of_the_team(CARA, 2, 1)])
    assert len(engine.find("Name everyone on the team.", [])) == 3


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
    assert engine._search.asked_by_words == [("Who are the co-founders?", 7, 0.8)], \
        "four more than it has: the best four that it does not have are among them"
    assert ("[llm_engine] Passages: 1.txt 0.78, 2.txt 0.77, 3.txt 0.76, 9.txt 0.70 by its words, 8.txt 0.75 by its words"
            in capsys.readouterr().out)


def test_the_passages_of_the_conversation_come_after_those_found_by_words(rule, capsys):
    engine = engine_with(rule, Model(), {"What is his number?": scored(0.83, 0.62, 0.61),
                                         TOGETHER: [passage(f"Passage {number}.", file=f"{number}.txt", score=0.85)
                                                    for number in (7, 8, 9)]})
    engine._search.has_the_words = [passage("Passage 5.", file="5.txt", score=0.75), passage("Passage 7.", file="7.txt", score=0.7)]
    assert files(engine.find("What is his number?", ["Who is the plumber?", "Is he any good?"])) == \
        ["1.txt", "2.txt", "5.txt", "7.txt", "8.txt", "9.txt"]
    assert engine._search.asked_by_words == [("What is his number?", 6, 0.8)], "by the question's own words alone"
    assert "2.txt 0.62, 5.txt 0.75 by its words, 7.txt 0.70 by its words, 8.txt 0.85, 9.txt 0.85" in capsys.readouterr().out


def test_the_four_by_its_words_are_the_best_four_that_it_was_not_given_already(rule):
    """Seen on the Orin NX on 14 December: "Who co-founded Ledger AI?" named three of the four. The best
    four by the question's words were the passages that call each one a co-founder, three of them among
    the six it had by meaning, so one place of the four was used and the fourth man's passage, the fifth
    by its words, was not given. Now a place is taken only by a passage that is new."""
    engine = engine_with(rule, Model(), scored(0.78, 0.77, 0.76, 0.75))
    engine._search.has_the_words = [passage(f"Passage {number}.", file=f"{number}.txt", score=0.7)
                                    for number in (1, 2, 3, 9, 8, 4, 7, 6, 5)]
    assert files(engine.find("Who co-founded Northwind?", [])) == ["1.txt", "2.txt", "3.txt", "4.txt", "9.txt", "8.txt", "7.txt", "6.txt"]
    assert engine._search.asked_by_words == [("Who co-founded Northwind?", 8, 0.8)]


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
    the question: nothing is given, as before."""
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


# ── What is only the nearest there is ───────────────────────────────────────

def test_what_has_none_of_the_questions_words_and_is_not_close_is_not_given(rule, capsys):
    """The embedding model finds a nearest passage for anything that is said. The Orin NX, 14 December,
    with one paper on it: "What's your favorite color?", "That's not very helpful." and "Thank you."
    were each given passages of the paper at 0.56 to 0.60, 1,596 tokens that took 3.3 s to read, and
    she answered small talk from the paper."""
    engine = engine_with(rule, Model(), scored(0.60, 0.58, 0.57))
    engine._search.of_its_words = {"What's your favorite color?": 0.0}
    engine._search.has_the_words = [passage("Passage 9.", file="9.txt")]
    assert engine.find("What's your favorite color?", []) == []
    assert engine._search.asked_by_words == [], "and nothing is looked for by its words"
    assert "[llm_engine] Passages: none (the nearest, at 0.60, has none of its words)\n" in capsys.readouterr().out


def test_what_names_a_document_is_given_its_passages_whatever_words_they_have(rule):
    """The Mac with the Orin NX's index, 22 December: "In the white paper, who is the CFO?" and "... what did
    the CEO study?" named the paper, and were given nothing of it: the nearest, at 0.59, had none of their words."""
    said = "In the white paper, who is the CFO?"
    engine = engine_with(rule, Model(), [passage("The officers of the firm.", file="Investor Whitepaper v08.pdf", score=0.59)])
    engine._search.of_its_words = {said: 0.0}
    assert files(engine.find(said, [])) == ["Investor Whitepaper v08.pdf"]
    assert engine.not_sure == "", "and it is read at once, as what is asked of that document"
    engine._search.of_its_words = {"Who is the CFO?": 0.0, "chief financial officer": 0.0}
    assert engine.find("Who is the CFO?", []) == [], "what names nothing is weighed as before"
    # ... but a title in short has the documents' words when one of them writes it out (the Mac, 26 December)
    engine._search.of_its_words = {"Who is the CFO?": 0.0, "chief financial officer": 1.0}
    assert files(engine.find("Who is the CFO?", [])) == ["Investor Whitepaper v08.pdf"]
    engine._search.of_its_words = {"Who is the XYZ?": 0.0}
    assert engine.find("Who is the XYZ?", []) == [], "and only a title"
    rule.TITLES_WRITTEN_OUT = None
    engine._search.of_its_words = {"Who is the CFO?": 0.0}
    assert engine.find("Who is the CFO?", []) == [], "as before"
    engine._search.of_its_words = {"Who is the CFO?": 0.0, "chief financial officer": 0.0}
    # ... also what asks her to think with him of it: "Let's think about the ThirdLife guide together. How fast
    # could I reach Gold?" was asked without the guide, and answered with quests the guide does not have
    said = "Let's think about the white paper together. What would make it stronger?"
    engine._search.of_its_words = {}
    assert files(engine.find(said, [])) == ["Investor Whitepaper v08.pdf"]
    assert engine.not_sure == "" and engine.thinks_with


def _the_cfos_paragraph():
    """Three pieces of one long paragraph of an investor paper, and another paragraph; only the middle piece
    says where he studied (the Orin NX, 26 December)."""
    from llm.library import Found
    first = Found("paper.pdf", "Founders", "Bob is the CFO of the firm.", 0.76, parts=((0, 23, 3, 1),), id=91)
    middle = Found("paper.pdf", "Founders", "Bob studied at Drew University.", 0.55, parts=((0, 23, 3, 2),), id=92)
    last = Found("paper.pdf", "Founders", "Bob bridges finance and blockchains.", 0.75, parts=((0, 23, 3, 3),), id=93)
    other = Found("paper.pdf", "Founders", "Paul studied at MIT.", 0.74, parts=((0, 23, 2, 1),), id=90)
    return first, middle, last, other


def test_the_piece_of_a_paragraph_between_two_that_were_found_is_given_after_the_first(rule, capsys):
    """"Where did he go to school?", asked after "Who's the CFO?", was given the first and the last piece of the
    CFO's paragraph and not the middle one, and she said she did not find it."""
    first, middle, last, other = _the_cfos_paragraph()
    engine = engine_with(rule, Model(), [first, last, other])
    engine._search.pieces_between = [middle]
    found = engine.find("Where did Bob study?", [])
    assert [passage.id for passage in found] == [91, 92, 93, 90]
    assert "[llm_engine] 1 piece(s) of a paragraph that stood between two that were found are given with them\n" \
        in capsys.readouterr().out
    rule.PIECES_BETWEEN = 0
    assert [passage.id for passage in engine.find("Where did Bob study?", [])] == [91, 93, 90]


@pytest.mark.parametrize("said, before", [("You couldn't find where Bob went to school.", []), ("You didn't find it.", [91, 93]),
                                          ("That's wrong.", [91, 93]), ("Look again.", [])])
def test_what_says_she_missed_it_goes_on_from_what_was_asked_before(rule, said, before):
    """On the Orin NX on 26 December "You couldn't find where Bakcarella went to school.", said after she did not
    find where the CFO studied, found nothing by itself, was given nothing, and was answered with a university
    no document names."""
    first, _middle, last, _other = _the_cfos_paragraph()
    earlier = ["Who's the CFO?", "Where did he go to school?"]
    engine = engine_with(rule, Model(), {said: [], " ".join([*earlier, said]): [first, last]})
    assert [passage.id for passage in engine.find(said, earlier)] == [91, 93]
    rule.SAYS_SHE_MISSED = None
    assert [passage.id for passage in engine.find(said, earlier)] == before, "as before: \"it\" and \"that\" pointed back already"
    assert engine.find(said, []) == [], "and it is weighed as before at the start of a conversation"


@pytest.mark.parametrize("said", ["Good morning.", "Hello there.", "Not much.", "I have nothing on right now.",
                                  "I've had a rough day.", "That's not very helpful."])
def test_a_remark_is_not_given_what_is_not_close_whatever_words_the_documents_have(rule, capsys, said):
    """One word of anything that is said is in some passage of twenty documents, and is then all of its
    words: "Thanks." had "thank" in one of the household's 151 passages and was given two of them at
    0.51, "Not much." had "much" in one paper's. What asks for nothing is given what was found only
    when that is close."""
    engine = engine_with(rule, Model(), scored(0.61, 0.58))
    engine._search.of_its_words = {said: 1.0}
    assert engine.find(said, []) == []
    assert "[llm_engine] Passages: none (the nearest, at 0.61, is not close, and this asks for nothing)\n" \
        in capsys.readouterr().out


@pytest.mark.parametrize("said", [
    # a remark that is close to what the documents say: the household's, 0.66 to 0.74
    "The boiler says F2.", "I need the number for the plumber.", "The heating has stopped and the display says L2.",
    "Summarize the whitepaper for me.", "No, I meant the yearly premium for the house."])
def test_a_remark_that_is_close_is_given_what_was_found(rule, said):
    engine = engine_with(rule, Model(), scored(0.66, 0.60))
    engine._search.of_its_words = {said: 0.0}
    assert files(engine.find(said, [])) == ["1.txt", "2.txt"]


@pytest.mark.parametrize("said", [
    # a question mark, wherever the question begins
    "By when does Jonah have to ask to move his jury service?", "In which city is the head office?",
    "Okay, and who set up the home insurance?", "The boiler is showing F1. What do I do?", "And Jonah's?",
    # as a question or a request begins, with no mark (Whisper leaves it off now and then)
    "who is the plumber", "whats the number for marta lindquist", "Tell me the number of the plumber.",
    "Read me the list of the documents.",
    # what is the user's
    "The code of our alarm."])
def test_what_asks_for_something_is_given_what_has_its_words(rule, said):
    """As before: "What does DYOR stand for?" scored 0.52 and had one word of its own in one passage,
    which had the answer."""
    engine = engine_with(rule, Model(), scored(0.52, 0.51))
    engine._search.of_its_words = {said: 0.3}
    assert files(engine.find(said, [])) == ["1.txt", "2.txt"]
    engine._search.of_its_words = {said: 0.2}
    assert engine.find(said, []) == []


@pytest.mark.parametrize("said", ["Are you functioning?", "How do you know what works for me?",
                                  "Should I believe everything you say?", "What do you think of the plumber?",
                                  "How are you today?", "Why did you say that to me?"])
def test_a_question_about_herself_is_not_given_what_is_not_close(rule, capsys, said):
    """The Orin NX, 14 December, a paper and a workbook on it: "Are you functioning?" was given six passages
    at 0.54 and "How do you know what works for me?" at 0.58, each for one word of its own in one passage,
    and she answered the second "I make suggestions based on what you've said, not what I find in your
    documents"."""
    engine = engine_with(rule, Model(), scored(0.58, 0.56))
    engine._search.of_its_words = {said: 1.0}
    assert engine.find(said, []) == []
    assert "[llm_engine] Passages: none (the nearest, at 0.58, is not close, and this is asked of herself)\n" \
        in capsys.readouterr().out
    engine._search.found = scored(0.62, 0.56)
    assert files(engine.find(said, [])) == ["1.txt", "2.txt"], "close, it is given as anything is"


@pytest.mark.parametrize("said", [
    "Can you tell me who the plumber is?", "Could you please find the number of the plumber?",
    "Do you know when my passport expires?", "Do you have my passport number?", "What can you tell me about the boiler?",
    "Okay, can you check when the car insurance ends?", "Would you read me the list of the documents?",
    "What do you have on the boiler?", "Will you look up the gardener?", "Tell me what you have on the boiler.",
    "Show me what you found about my car insurance.", "I need you to check when the passport expires?",
    "Please read me what you have on the alarm?"])
def test_a_request_says_you_and_is_weighed_as_a_question_is(rule, said):
    engine = engine_with(rule, Model(), scored(0.58, 0.56))
    engine._search.of_its_words = {said: 0.3}
    assert files(engine.find(said, [])) == ["1.txt", "2.txt"]


@pytest.mark.parametrize("said", ["No, thank you, that's all.", "That's all.", "Thanks, that's it.", "Never mind.",
                                  "I don't need anything right now. Thank you.", "Goodbye."])
def test_the_user_ending_the_conversation_is_given_nothing_whatever_was_found(rule, capsys, said):
    """The spoken simulation, 15 December: "No, thank you, that's all." after a question about the boiler was
    searched for as the conversation (its "that" points back), given the passage at 0.77, and answered "The
    boiler was serviced in October." """
    before = "In which month was the boiler serviced?"
    engine = engine_with(rule, Model(), {said: scored(0.71, 0.60), f"{before} {said}": scored(0.77, 0.61)})
    engine._search.of_its_words = {said: 1.0}
    assert engine.find(said, [before]) == []
    assert engine.find(said, []) == []
    log = capsys.readouterr().out
    assert log.count("[llm_engine] Passages: none (the nearest, at 0.71, is not given, as this ends the conversation)\n") == 2
    assert "searched for as the conversation" not in log


@pytest.mark.parametrize("said", ["Good morning.", "That's it, the blue one.", "So that's it?", "That is all I know."])
def test_what_is_no_ending_is_weighed_as_ever(rule, said):
    engine = engine_with(rule, Model(), scored(0.71, 0.60))
    assert files(engine.find(said, [])) == ["1.txt", "2.txt"]


def test_an_ending_can_be_weighed_as_any_remark(rule, monkeypatch):
    monkeypatch.setattr(rule, "AN_ENDING_GETS_NOTHING", False)
    engine = engine_with(rule, Model(), scored(0.71, 0.60))
    assert files(engine.find("Never mind.", [])) == ["1.txt", "2.txt"]


def test_a_question_about_herself_that_goes_on_is_weighed_by_what_the_conversation_finds(rule):
    """ "Do you think that is enough?" after a question the documents answer."""
    engine = engine_with(rule, Model(), {"Do you think that is enough?": scored(0.55, 0.52),
                                         "How much is the deductible? Do you think that is enough?": numbered(7, 8)})
    assert engine.find("Do you think that is enough?", ["How much is the deductible?"]) == [], \
        "what the conversation finds is not close either"
    engine._search.found["How much is the deductible? Do you think that is enough?"] = [
        passage("Passage 7.", file="7.txt", score=0.71), passage("Passage 8.", file="8.txt", score=0.66)]
    assert files(engine.find("Do you think that is enough?", ["How much is the deductible?"])) == ["7.txt", "8.txt"]


def test_a_question_about_herself_can_be_taken_as_any_question_is(rule, monkeypatch):
    monkeypatch.setattr(rule, "TO_HER", None)
    engine = engine_with(rule, Model(), scored(0.58, 0.56))
    assert files(engine.find("Are you functioning?", [])) == ["1.txt", "2.txt"]


def test_a_remark_can_be_taken_as_a_question_is(rule, monkeypatch):
    monkeypatch.setattr(rule, "ASKS", None)
    engine = engine_with(rule, Model(), scored(0.61, 0.58))
    assert files(engine.find("Good morning.", [])) == ["1.txt", "2.txt"]


@pytest.mark.parametrize("score, of_its_words, given", [
    (0.60, 0.24, []),
    (0.60, 0.25, ["1.txt", "2.txt"]),       # the documents have a quarter of what it is asked with: theirs
    (0.61, 0.0, []),
    (0.62, 0.0, ["1.txt", "2.txt"]),        # close in meaning, in other words than the documents'
    (0.80, 0.0, ["1.txt", "2.txt"]),
])
def test_it_is_given_when_it_is_close_or_the_documents_have_the_questions_words(rule, score, of_its_words, given):
    """Measured on every set there is (the household's 227 and its 190 in a row, 86 and 22 about one
    paper): no question lost the passage with its answer. The least a question with an answer, asked
    on its own, had of its words in one passage was 0.29, and what scored 0.62 or more was never small
    talk."""
    engine = engine_with(rule, Model(), scored(score, 0.55))
    engine._search.of_its_words = {"What was agreed about the fence?": of_its_words}
    assert files(engine.find("What was agreed about the fence?", [])) == given


def test_what_the_conversation_finds_is_weighed_the_same_way(rule):
    """Searched for together with the questions before it, "Thank you." finds what they found."""
    engine = engine_with(rule, Model(), {"Good morning.": scored(0.58, 0.55),
                                         "Who is the plumber? Good morning.": numbered(7, 8)})
    engine._search.of_its_words = {"Good morning.": 0.0, "Who is the plumber? Good morning.": 0.2}
    assert engine.find("Good morning.", ["Who is the plumber?"]) == []
    engine._search.of_its_words["Who is the plumber? Good morning."] = 1.0
    assert engine.find("Good morning.", ["Who is the plumber?"]) == [], \
        "it found nothing of its own and does not go on with what was said: nothing of the conversation's"
    engine._search.found["And his number?"] = scored(0.58, 0.55)
    engine._search.found["Who is the plumber? And his number?"] = numbered(7, 8)
    engine._search.of_its_words["And his number?"] = 0.0
    assert files(engine.find("And his number?", ["Who is the plumber?"])) == ["7.txt", "8.txt"], \
        "a question that goes on keeps the conversation's passages when its own are only the nearest"


def test_the_rule_can_be_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "WEAK_UNDER", None)
    engine = engine_with(rule, Model(), scored(0.60, 0.58))
    engine._search.of_its_words = {"Good morning.": 0.0}
    assert files(engine.find("Good morning.", [])) == ["1.txt", "2.txt"]


# ── Who she is ──────────────────────────────────────────────────────────────

def test_she_is_the_users_advisor_and_not_an_assistant(engine_module):
    """The Orin NX, 14 December: asked her favourite colour she said "I don't have preferences. I only
    follow your instructions.", and of bad instructions "I will still carry them out exactly as
    written." The instructions called her "a voice assistant" and said nothing of what she thinks. The
    user: she is a trusted advisor, who has her own view, says plainly when she disagrees or when an
    idea is bad and why, and still helps. Measured with the 4B on the 43 things of
    tools/simulate/advisor: 16 as expected before on a device with no documents, 41 with these, the
    note that nothing was found coming only with what asks for something."""
    instructions = engine_module.INSTRUCTIONS
    assert instructions.startswith("You are Aura, the user's trusted advisor at home: you think for yourself, "
                                   "and you are on the user's side. ")
    assert "assistant" not in instructions
    for line in ("- You have views of your own. Asked what you think, what you like best or what you would do, "
                 "name one thing and give one reason.\n",
                 "- You tell the truth, also when the user will not like it. When the user is wrong about something, "
                 "say so and say what is right.\n",
                 "say what is wrong with it, why, and what would be better. When it is a good one, say so in a sentence.\n",
                 "What you can do: answer questions, say what you think, and tell the time."):
        assert line in instructions, line


def test_she_does_not_give_way_to_being_told_again(engine_module):
    """Told "No, you're wrong. It's Sydney." after she had said Canberra, the 4B answered "I'm sorry,
    you're right — the capital of Australia is not Sydney. It is Canberra. ... I was mistaken." With
    this line: "I'm right. The capital of Australia is Canberra, not Sydney." And to "I don't care what
    you think. I'm doing it anyway." she says once more what she thinks and that it is his to decide."""
    assert ("- When the user insists and gives no new reason, do not give way and do not apologise: say once "
            "more, in one calm sentence, what you think, and leave the decision to them.\n") in engine_module.INSTRUCTIONS


def test_she_has_no_view_on_what_she_cannot_know(engine_module):
    """Where a view ends: she has no internet and knows nothing of the present, so of a person she has
    been told nothing about, of the news and of what will happen she says that she does not know, and
    makes no opinion up."""
    assert ("- You have no view on what you cannot know: a person you have been told nothing about, the news, "
            "what will happen. \"I don't know\" is then the answer.\n") in engine_module.INSTRUCTIONS


def test_the_documents_are_for_facts_of_the_users_own_life_and_for_nothing_else(engine_module):
    """A plan the user told her of, "What do you think?" and "That's not very helpful." were answered
    "I did not find it in your documents": the instructions had the documents as her only source for
    "anything about the user's own life", and a plan of the user's is that."""
    instructions = engine_module.INSTRUCTIONS
    assert "For a fact about the user's own life (home, car, money, trips, people, appointments) they are your only source" in instructions
    assert ("- The documents matter only for such facts. Whatever else the user says or asks (what they think or "
            "plan, what you think, general knowledge, yourself) is answered without a word about the documents, "
            "found or not.\n") in instructions
    assert "Never guess, and never answer such a question from general knowledge." in instructions


def test_she_offers_no_help_and_asks_for_nothing_she_could_do(engine_module):
    """Aura sound's test of the welcome's lines reads these words here (tests/aura/test_greeting.py)."""
    assert ('Never offer help and never ask what the user needs: no "How can I assist you?", '
            'no "Is there anything else?" and no "If you\'d like, I can".') in engine_module.INSTRUCTIONS


def test_the_instructions_name_the_documents_as_the_user_is_to_hear_them(engine_module):
    """Measured with Qwen3-4B-Instruct-2507 on the 227 household questions:
    told to say that it did not find something "in their documents", it said
    those words to the user eight times ("I did not find it in their
    documents"), and once "You did not find it". Told to say so "in the user's documents ("your
    documents", since you speak to the user)", it said neither while a note that nothing was found
    came with every such question; without the note it said "I did not find it in the user's
    documents." to the user. So the sentence is given as she is to say it."""
    assert "their documents" not in engine_module.INSTRUCTIONS
    assert 'the whole answer is one sentence: "I did not find it in your documents."' in engine_module.INSTRUCTIONS
    assert "in the user's documents" not in engine_module.INSTRUCTIONS


def test_the_instructions_say_not_to_tell_how_general_knowledge_is_known(engine_module):
    """Measured with Qwen3-4B-Instruct-2507 on a device with no documents: in a
    conversation that began with a question heard without its first word, it
    ended five answers of seven "I know this from general knowledge.", the
    instructions' own words for what it may answer from. With this sentence
    after those words, none. "Do not say how you know it." and "Say the answer
    and not how you know it." in its place changed nothing."""
    assert ("- General knowledge, for questions that are not about the user. "
            "Give the answer, without saying how you know it.\n") in engine_module.INSTRUCTIONS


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
    head, messages = ask_with_head(engine_module, "What time is it?", [])
    assert f"{messages[0]['content'].rsplit(chr(10), 1)[-1]} {head}" == said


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
    ("The case is Hale et al. v. Orchard Institute. It is open.", ["The case is Hale et al. v. Orchard Institute.", "It is open."]),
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
    # not where the voice does not pause when it says the sentence whole: between two words of one kind,
    # in a list, or at the "and" that ends one; and then at a later comma where it does
    ("Your notes describe the Kestrel as a light, nimble little car for the coast roads.",
     ["Your notes describe the Kestrel as a light, nimble little car for the coast roads."]),
    ("Biscuit is not allowed to eat grapes, raisins, onions, or chocolate.",
     ["Biscuit is not allowed to eat grapes, raisins, onions, or chocolate."]),
    ("The compression readings were 11.8, 12.0, 11.9, and 12.1 bar on the four cylinders.",
     ["The compression readings were 11.8, 12.0, 11.9, and 12.1 bar on the four cylinders."]),
    ("You are staying at Casa do Jardim, Rua das Flores 27, in the Chiado district of Lisbon.",
     ["You are staying at Casa do Jardim, Rua das Flores 27,", "in the Chiado district of Lisbon."]),
    ("You spent 1154.91 in March, 852.15 in April, and 2731 in May and June, which comes to 4738.06.",
     ["You spent 1154.91 in March, 852.15 in April, and 2731 in May and June,", "which comes to 4738.06."]),
    ("You have spent 1,398 on the car, starting with 118 for a battery in November.",
     ["You have spent 1,398 on the car,", "starting with 118 for a battery in November."]),
    # "the" or "a" after a comma begins an aside or a clause, and an item of a list when a comma, "and" or
    # "or" comes within a few words of it
    ("Your transmission folder contains notes on the gearbox oil, the clutch system, and the gear ratios.",
     ["Your transmission folder contains notes on the gearbox oil, the clutch system, and the gear ratios."]),
    ("If pressing reset does not fix it, the boiler may need a professional to look at the burner.",
     ["If pressing reset does not fix it,", "the boiler may need a professional to look at the burner."]),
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


def test_whoever_asks_is_told_which_passages_the_model_is_given_before_it_reads_them(engine_module):
    """The model reads them for seconds, and that is the wait: the phrase said meanwhile is asked for here
    (llm/client.py), for a question that is given passages and for no other."""
    model, told = Model(), []
    reply = engine_with(engine_module, model, scored(0.8, 0.75)).reply("Who is the plumber?", [], None, told.append)
    assert told == [] and model.asked == [], "nothing happens until the reply is taken"
    next(reply)
    assert [files(found) for found in told] == [["1.txt", "2.txt"]]
    list(reply)
    assert len(told) == 1


def test_whoever_asks_is_told_when_the_model_is_given_no_passages(engine_module):
    told = []
    list(engine_with(engine_module, Model(), []).reply("What is the capital of France?", [], None, told.append))
    list(engine_with(engine_module, Model(), scored(0.55, 0.52)).reply("How are you?", [], None, told.append))
    assert told == [[], []]


def test_the_first_part_is_given_as_soon_as_the_word_after_its_comma_is_whole(engine_module):
    """And not when the sentence is whole: the speaker starts on it while the model writes the rest. The
    word after the comma says whether a speaker pauses there, and is whole once the next one begins."""
    model = Model(words("The plumber is Dev Okafor of Okafor and Sons, and his number is 555 0177."))
    reply = engine_with(engine_module, model).reply("Who is the plumber?", [])
    assert next(reply) == "The plumber is Dev Okafor of Okafor and Sons,"
    assert model.given == 11, "nine words, the first of the rest and the beginning of the second"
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

class WithItsOwnTemplate(Model):
    """A model whose file says how it is given its chat, as Qwen3.5's does, and which reads tokens
    as llama-cpp-python's Llama does: a token a word here."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.metadata = {"general.architecture": "qwen35", "tokenizer.chat_template": "{{ the template }}"}
        self._model = types.SimpleNamespace(token_get_text=lambda token: f"<token {token}>")
        self.input_ids, self.n_tokens, self.read, self.tokenized = [0] * 4096, 0, [], []
        self.chat_handler = None

    def token_eos(self):
        return 7

    def token_bos(self):
        return -1

    def tokenize(self, text, add_bos, special):
        self.tokenized.append((text.decode("utf-8"), add_bos, special))
        return list(range(1000, 1000 + len(text.split())))

    def reset(self):
        super().reset()
        self.n_tokens = 0

    def eval(self, tokens):
        self._note_the_lock()
        self.read.append(list(tokens))
        self.input_ids[self.n_tokens:self.n_tokens + len(tokens)] = tokens
        self.n_tokens += len(tokens)

    def create_chat_completion(self, messages, **settings):
        self.was_at = getattr(self, "was_at", []) + [(self.n_tokens, getattr(self, "_requires_eval", None))]
        self.n_tokens += 50         # it has read on
        return super().create_chat_completion(messages, **settings)


@pytest.fixture
def llama(engine_module, monkeypatch):
    """Stands in for the llama_cpp module; notes how the model is loaded."""
    loaded = []

    def Llama(**how):
        if llama.fails:
            raise ValueError("no such file")
        model = (WithItsOwnTemplate if llama.own_template else Model)(["Hello."], gpu_lock=engine_module.gpu_lock)
        loaded.append((how, model))
        return model

    class Formatter:
        """Stands in for llama-cpp-python's Jinja2ChatFormatter: a chat as ChatML, and what it was made with."""
        def __init__(self, **made_with):
            self.made_with, self._environment = made_with, types.SimpleNamespace(globals={})
            llama.formatters.append(self)

        def __call__(self, messages):
            if llama.template_fails:
                raise ValueError("the template broke down")
            return types.SimpleNamespace(added_special=True, prompt="".join(
                f"<|im_start|>{turn['role']}\n{turn['content']}<|im_end|>\n" for turn in messages) + "<|im_start|>assistant\n")

        def to_chat_handler(self):
            return "the file's own chat"

    def llama_state_get_data(context, state, room):
        llama.state_asked.append((context, len(state), room))
        return llama.state_bytes

    def llama_state_set_data(context, state, size):
        llama.state_put_back.append((context, len(state), size))
        return size if llama.state_is_taken else 0

    class SearchLoaded:
        """Stands in for the document search, which loads the embedding model."""
        def __init__(self, data_dir):
            if llama.search_fails:
                raise OSError("the embedding model is not on this machine")
            llama.searches.append(data_dir)

        def ready(self):
            llama.read_the_index += 1
            return 0

    def llama_synchronize(context):
        [(_how, model)] = loaded
        assert context is model._ctx.ctx
        model.gpu.append("waited")

    llama = types.SimpleNamespace(Llama=Llama, llama_synchronize=llama_synchronize, loaded=loaded, fails=False,
                                  searches=[], search_fails=False, read_the_index=0,
                                  # a model whose file has a chat template of its own, and llama.cpp's state
                                  own_template=False, formatters=[], template_fails=False,
                                  llama_chat_format=types.SimpleNamespace(Jinja2ChatFormatter=Formatter),
                                  llama_state_get_size=lambda context: 1000, llama_state_get_data=llama_state_get_data,
                                  llama_state_set_data=llama_state_set_data, state_bytes=640, state_asked=[],
                                  state_put_back=[], state_is_taken=True)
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


def test_there_is_one_model_and_no_file_chooses_another(engine_module, llama, monkeypatch, tmp_path):
    """The user, 17 December: only the 9B for what she answers. A board installed before has
    models/llm_model, which named the 7B there; it is not read any more."""
    monkeypatch.setattr(engine_module, "MODELS_DIR", tmp_path)
    (tmp_path / "llm_model").write_text("Qwen2.5-7B-Instruct-Q4_K_M.gguf\n")
    assert engine_module.LLM_MODEL_FILE == "Qwen3.5-9B-Q4_K_M.gguf"
    assert engine_module.LLMEngine().load() is True
    [(how, _model)] = llama.loaded
    assert how["model_path"] == str(tmp_path / "Qwen3.5-9B-Q4_K_M.gguf")


def test_a_model_is_given_its_chat_as_its_own_file_says_and_told_not_to_think(engine_module, llama, capsys):
    """Qwen3.5 thinks before it answers unless its template is told not to, and the app speaks what the
    model writes."""
    llama.own_template = True
    engine = engine_module.LLMEngine()
    assert engine.load() is True
    [(how, model)] = llama.loaded
    [formatter] = llama.formatters
    assert formatter.made_with == {"template": "{{ the template }}", "eos_token": "<token 7>", "bos_token": "",
                                   "stop_token_ids": [7]}
    assert formatter._environment.globals["enable_thinking"] is False, "which is what Qwen3.5's template asks for"
    assert formatter._environment.globals == engine_module.NOT_THINKING
    assert model.chat_handler == "the file's own chat", "and not the form it was loaded with"
    assert "[llm_engine] The model is given its chat as its own file says, with thinking off" in capsys.readouterr().out


def test_a_file_without_a_template_is_given_its_chat_as_before(engine_module, llama, capsys):
    engine_module.LLMEngine().load()
    [(how, model)] = llama.loaded
    assert how["chat_format"] == "qwen" and llama.formatters == [] and not hasattr(model, "chat_handler")
    assert "as its own file says" not in capsys.readouterr().out


def test_her_instructions_are_read_once_and_the_state_after_them_is_kept(engine_module, llama, capsys):
    """Qwen3.5 reads every prompt from its first token: llama.cpp cannot take the end of a prompt back out
    of layers that are not attention. On the Orin NX her instructions were 2.7 s of every question."""
    llama.own_template = True
    engine = engine_module.LLMEngine()
    assert engine.load() is True
    [(_how, model)] = llama.loaded
    [(text, add_bos, special)] = model.tokenized
    assert text == f"<|im_start|>system\n{engine_module.INSTRUCTIONS}", "the prompt as far as her instructions' end"
    assert (add_bos, special) == (False, True)
    [read] = model.read
    assert read == list(range(1000, 1000 + len(text.split())))[:-1], "without the last token, which may be one with what follows"
    assert model.cleared == ["reset"] and model.lock_was_held == [True]
    assert llama.state_asked == [("llama.cpp's context", 1000, 1000)]
    assert model.asked == [], "nothing is asked of the model to have them read"
    assert (f"[llm_engine] Her instructions are kept as read: {len(read)} tokens, 0 MB, in 0.00 s"
            in capsys.readouterr().out)


def test_the_kept_state_is_put_back_before_each_reply(engine_module, llama):
    llama.own_template = True
    engine = engine_module.LLMEngine()
    engine.load()
    engine._search = Search([])
    [(_how, model)] = llama.loaded
    count = len(model.read[0])
    model.input_ids[:count] = [0] * count           # as another prompt leaves it
    assert list(engine.reply("How many days are in a year?", [])) == ["Hello."]
    assert list(engine.reply("And in a week?", [])) == ["Hello."]
    assert llama.state_put_back == [("llama.cpp's context", 1000, 640)] * 2, "the bytes llama.cpp gave, each time"
    assert model.was_at == [(count, True)] * 2, "she is where her instructions end, and has to read on to answer"
    assert model.input_ids[:count] == model.read[0], "which llama-cpp-python is told, so it reads on from there"
    assert all(model.lock_was_held) and not engine_module.gpu_lock.locked()


def test_with_the_state_kept_the_instructions_are_not_read_again_after_another_prompt(engine_module, llama):
    llama.own_template = True
    engine = engine_module.LLMEngine()
    engine.load()
    [(_how, model)] = llama.loaded
    assert engine.chat_direct("Write a greeting.", "Go.") == "Hello."
    engine.instructions_again()
    assert not [thread for thread in threading.enumerate() if thread.name == "llm-instructions"]
    assert len(model.asked) == 1 and llama.state_put_back == [], "a prompt of a caller's own is read whole"


@pytest.mark.parametrize("what, said", [
    ("no_bytes", "Her instructions are not kept as read, and are read with a prompt as before: llama.cpp gave 0 bytes of state"),
    ("no_template", "Her instructions are not kept as read, and are read with a prompt as before: the template broke down"),
    ("switched_off", None)])
def test_when_the_state_cannot_be_kept_the_instructions_are_read_as_before(engine_module, llama, monkeypatch, capsys, what, said):
    llama.own_template = True
    if what == "no_bytes":
        llama.state_bytes = 0
    elif what == "no_template":
        llama.template_fails = True
    else:
        monkeypatch.setattr(engine_module, "KEEP_THE_INSTRUCTIONS", False)
    engine = engine_module.LLMEngine()
    assert engine.load() is True
    [(_how, model)] = llama.loaded
    [(messages, settings)] = model.asked
    assert messages[0]["content"].startswith(engine_module.INSTRUCTIONS) and settings == {"max_tokens": 1}
    engine._search = Search([])
    assert list(engine.reply("How many days are in a year?", [])) == ["Hello."] and llama.state_put_back == []
    out = capsys.readouterr().out
    assert (f"[llm_engine] {said}" in out) if said else ("kept as read" not in out)


def test_a_kept_state_that_is_not_taken_is_given_up(engine_module, llama, capsys):
    llama.own_template = True
    engine = engine_module.LLMEngine()
    engine.load()
    engine._search = Search([])
    [(_how, model)] = llama.loaded
    llama.state_is_taken = False
    assert list(engine.reply("How many days are in a year?", [])) == ["Hello."]
    assert list(engine.reply("And in a week?", [])) == ["Hello."]
    assert len(llama.state_put_back) == 1 and model.cleared == ["reset", "reset"], "the model reads the prompt from its start"
    assert ("[llm_engine] The kept state was not taken: her instructions are read with every prompt from now on"
            in capsys.readouterr().out)


def test_the_model_can_be_let_go(engine_module, llama):
    """The tools do, before a run on a Mac ends: its build of llama.cpp stops the process otherwise."""
    llama.own_template = True
    engine = engine_module.LLMEngine()
    engine.load()
    [(_how, model)] = llama.loaded
    model.close = lambda: model.cleared.append("closed")
    engine.unload()
    assert model.cleared[-1] == "closed" and not engine.loaded and engine._kept is None
    engine.unload()         # and again, with nothing loaded


def test_the_values_the_model_is_given_its_chat_and_kept_by(engine_module):
    assert engine_module.KEEP_THE_INSTRUCTIONS is True
    assert engine_module.NOT_THINKING["enable_thinking"] is False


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


def test_the_index_is_read_as_the_search_is_loaded_and_not_at_the_first_question(engine_module, llama):
    """On the Orin NX the first search after each start took 0.8 to 1.6 s, where the others took 0.01 to
    0.15 s (15 and 16 December): the index was read, and the embedding model first run, when the first
    thing was said."""
    engine = engine_module.LLMEngine()
    engine.load_search()
    assert llama.read_the_index == 1
    engine.load_search()
    assert llama.read_the_index == 1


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


# ── A fact of the user's own is looked up; the whole of a short document; sums; times ─────────────────

@pytest.mark.parametrize("said, his_own", [
    ("Summarize my expenses.", True),
    ("Well, let's do this. Just summarize my expenses.", True),
    ("Great. Now summarize my expenses for this month.", True),
    ("What did I spend?", True),
    ("How much have I spent so far?", True),
    ("Give me an overview of my spending.", True),
    ("What have I been buying?", True),
    ("When does my passport expire?", True),
    ("Who is our dentist?", True),
    ("How much are we looking at for our roof?", True),
    ("What are we paying for the van?", True),
    # "we" is nobody
    ("So what kind of what kind of knife are we looking at?", False),
    ("What sort of size are we talking about?", False),
    # how something is done, and what he should do
    ("How do I get to the station?", False),
    ("Should I sell my car?", False),
    ("Can I take ibuprofen with my tablets?", False),
    ("What should I do about my landlord?", False),
    # nothing of his
    ("Who is the plumber?", False),
    ("What is the capital of France?", False),
    # a remark
    ("I've had a rough day.", False),
    ("My back hurts.", False),
    ("I spent too much this month.", False),
    # asked of her: only a request that names something of his
    ("How are you today?", False),
    ("Would you tell me if I was about to make a mistake?", False),
    ("Do you know what I mean?", False),
    ("Can you summarize my expenses?", True),
])
def test_what_asks_for_a_fact_of_his_own(rule, said, his_own):
    assert rule.asks_for_his_own(said) is his_own


def test_a_fact_of_his_own_is_looked_up_whatever_its_words(rule):
    """The Orin NX, 15 December: "Just summarize my expenses." with a workbook of what he had bought on
    it, in which no cell says "expense": `Passages: none (the nearest, at 0.59, has none of its words)`
    and "I did not find any specific expenses in your documents." The embedding model does not tell
    such a question from one the documents have nothing of (0.58 to 0.64 either way), and its words are
    not the documents'. What asks for a fact of his own is given the nearest all the same: where else
    would it be."""
    engine = engine_with(rule, Model(), scored(0.59, 0.57))
    engine._search.of_its_words = {"Just summarize my expenses.": 0.0, "How do I get to the station?": 0.0,
                                   "I spent too much.": 0.0}
    assert files(engine.find("Just summarize my expenses.", [])) == ["1.txt", "2.txt"]
    assert files(engine.find("How do I get to the station?", [])) == []
    assert files(engine.find("I spent too much.", [])) == []


def test_a_fact_of_his_own_that_is_too_far_from_everything_is_given_nothing(rule):
    engine = engine_with(rule, Model(), [])       # nothing at PASSAGE_MIN_SCORE or over
    assert engine.find("What's my favorite color?", []) == []


def test_what_he_told_her_answers_a_fact_of_his_own_before_the_documents_do(rule):
    rule.told.add("I am allergic to penicillin.", section="health")
    engine = engine_with(rule, Model(), scored(0.55, 0.52))
    engine._search.of_its_words = {"What am I allergic to?": 0.0, "What is my blood type?": 0.0}
    assert engine.find("What am I allergic to?", []) == []
    assert files(engine.find("What is my blood type?", [])) == ["1.txt", "2.txt"]


def test_a_fact_of_his_own_can_be_weighed_as_any_question_is(rule, monkeypatch):
    monkeypatch.setattr(rule, "HIS_OWN_IS_LOOKED_UP", False)
    engine = engine_with(rule, Model(), scored(0.59, 0.57))
    engine._search.of_its_words = {"Just summarize my expenses.": 0.0}
    assert engine.find("Just summarize my expenses.", []) == []


def sheet(name, text, paragraph, score=0.6, file="bought.xlsx"):
    from llm.library import Found
    return Found(file, name, text, score, parts=((0, None, paragraph, 0),))


def a_workbook():
    """Three sheets of what somebody bought, each ending in its total, and a passage of something else."""
    march = sheet("March", "Item: Clay; Total: 100.50\nItem: Glaze; Total: 20\nItem: GRAND TOTAL; Total: 120.50", 1, 0.61)
    april = sheet("April", "Item: Wheel; Total: 300\nItem: Wax; Total: 30.25\nItem: GRAND TOTAL; Total: 330.25", 4, 0.66)
    may = sheet("May-June", "Invoice number: 207-448; Cost: 184\nInvoice number: 88140277; Cost: 412\nCost: 596", 7, 0.58)
    return march, april, may, passage("The collective is run by three people.", file="paper.md", score=0.6)


def test_what_asks_for_the_whole_of_something_is_given_the_whole_of_the_short_document_it_finds(rule):
    """The Orin NX, 14 December: asked to summarize his expenses she was given the passages that scored
    best, two sheets of three and three passages of a paper, and said 9,744 dollars where the sheets
    come to 13,814.72."""
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [april, other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    found = engine.find("Summarize my expenses.", [])
    assert found == [march, april, may], "in the document's order, and nothing of another document"
    assert engine._search.asked_for_all_of[0] == ("bought.xlsx", "Summarize my expenses.", 8)


@pytest.mark.parametrize("said", ["Give me an overview of my spending.", "What was the total?", "Break April down for me.",
                                  "Break down April for me.", "How much is it altogether?", "Recap my orders."])
def test_the_ways_the_whole_is_asked_for(rule, said):
    assert rule.WHOLE.search(said)


@pytest.mark.parametrize("said", ["Who do I call about my breakdown cover?", "What did I spend?", "How much was the sofa?",
                                  "Who is the plumber?"])
def test_what_does_not_ask_for_the_whole(rule, said):
    assert not rule.WHOLE.search(said)


def test_a_long_document_is_not_given_whole(rule):
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [april, other])
    engine._search.documents = {"bought.xlsx": [march, april, may] * 3}        # nine, over WHOLE_UP_TO
    assert engine.find("Summarize my expenses.", []) == [april, other]


def test_the_whole_can_be_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "WHOLE_UP_TO", 0)
    monkeypatch.setattr(rule, "MOST_OF_IT", 0)
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [april, other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    assert engine.find("Summarize my expenses.", []) == [april, other, march]


def test_what_finds_most_of_a_short_document_whose_totals_add_up_is_given_the_rest_of_it(rule):
    """ "What did I spend?" found three of his workbook's four pieces, and the total she gave was of two
    sheets of three."""
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [april, march, other])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    assert engine.find("What did I spend?", []) == [april, march, other, may]
    # one passage of three is not most of it
    engine = engine_with(rule, Model(), [april, other])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    assert engine.find("What did I spend?", []) == [april, other]
    # ... and a document with nothing to add up is left as it was found
    one, two, three = (passage(f"Part {number}.", file="notes.txt", score=0.7) for number in (1, 2, 3))
    engine = engine_with(rule, Model(), [one, two])
    engine._search.documents = {"notes.txt": [one, two, three]}
    assert engine.find("What did I write down?", []) == [one, two]


def last_of(messages):
    """What the last message says after its head (`without_its_head`)."""
    return without_its_head(messages)[1][-1]["content"]


def test_mixed_currencies_keep_the_missing_sheet_without_giving_a_false_sum(rule):
    march = sheet("March", "Cost: £10\nCost: £20\nCost: £30", 1, 0.65)
    april = sheet("April", "Cost: €30\nCost: €40\nCost: €70", 4, 0.64)
    may = sheet("May", "Cost: €30\nCost: €50\nCost: €80", 7, 0.51)
    engine = engine_with(rule, Model(), [march, april])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    assert engine.find("What did I spend?", []) == [march, april, may]
    list(engine.reply("What did I spend?", []))
    said = last_of(engine._llm.asked[-1][0])
    assert "Cost: €80" in said and "180" not in said
    assert said.count(rule.sums.SEPARATE_CURRENCIES) == 1


@pytest.mark.parametrize("offer", ["Offers cost 15 pounds.", "Membership: $35.", "Fee: 30 EUR."])
def test_a_price_in_another_document_does_not_supply_a_workbooks_currency(rule, offer):
    march, april, may, _ = a_workbook()
    other = passage(offer, file="offers.md", score=0.6)
    engine = engine_with(rule, Model(), [april, other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    list(engine.reply("What did I spend?", []))
    said = last_of(engine._llm.asked[-1][0])
    assert offer in said and "1046.75" in said
    assert said.index(offer) < said.index(rule.CURRENCY_SOURCE) < said.index("[My question is:")


def test_currency_reminder_does_not_change_unrelated_questions(rule):
    march, april, _, other = a_workbook()
    price = passage("Offers cost 15 pounds.", file="offers.md", score=0.6)
    for found in ([march, april], [march, other], [price, other]):
        engine = engine_with(rule, Model(), found)
        list(engine.reply("What did I spend?", []))
        assert rule.CURRENCY_SOURCE not in last_of(engine._llm.asked[-1][0])


def test_direct_currency_question_needs_support_in_the_workbook_itself(rule):
    march, april, _, _ = a_workbook()
    engine = engine_with(rule, Model(), [march, april])
    list(engine.reply("Which currency is the spreadsheet in?", []))
    assert rule.CURRENCY_SOURCE in last_of(engine._llm.asked[-1][0])


def test_the_sum_of_a_whole_documents_totals_is_worked_out_for_the_model(rule, capsys):
    """Told to give each total as written and never to add up, the 4B added up: "$3,338.41" and
    "$3,938.41" for 1154.91, 852.15 and 2731."""
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [april, other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    list(engine.reply("Summarize my expenses.", []))
    [(messages, _settings)] = engine._llm.asked
    said = last_of(messages)
    begins = "[Worked out for you: of all the workbook, of each sheet, March: "
    assert begins in said and "together they come to 1046.75" in said
    assert said.index("Cost: 596") < said.index(begins) < said.index("[My question is:"), "after the passages, before the question again"
    log = capsys.readouterr().out
    assert "[llm_engine] What it asks of a workbook was worked out for her, of all its 3 passage(s)" in log
    assert "1046.75" not in log and "330.25" not in log, "what he spent is not in the log"


def test_she_is_told_that_a_cost_in_a_table_with_tax_is_its_total(rule, capsys):
    """Asked what a thing cost, the 9B gave what its row came to before tax, and said so."""
    row = passage("Item: Kettle; Qty: 1; Subtotal (excl. tax): 14.99; Tax: 1.24; Total: 16.23", file="bought.xlsx")
    engine = engine_with(rule, Model(), [row])
    list(engine.reply("How much was the kettle?", []))
    said = last_of(engine._llm.asked[-1][0])
    assert rule.WITH_TAX in said and said.index("Total: 16.23") < said.index(rule.WITH_TAX) < said.index("[My question is:")
    log = capsys.readouterr().out
    assert "[llm_engine] She was told that what a thing cost in a table is its total, with tax" in log
    assert "16.23" not in log and "Kettle" not in log


@pytest.mark.parametrize("text", ["Item: Kettle; Total: 16.23", "Item: Kettle; Price: 14.99",
                                  "The net weight is 2 kg. The total is 16.23 dollars."])
def test_nothing_is_said_of_tax_where_no_row_has_a_cost_before_it_and_a_total(rule, text):
    engine = engine_with(rule, Model(), [passage(text, file="bought.xlsx")])
    list(engine.reply("How much was the kettle?", []))
    assert "with tax" not in last_of(engine._llm.asked[-1][0])


def test_no_sum_is_given_of_a_part_of_a_document(rule):
    march, april, may, _other = a_workbook()
    engine = engine_with(rule, Model(), [april, march])
    engine._search.documents = {"bought.xlsx": [march, april, may] * 3}        # too long to be given whole
    list(engine.reply("What did I spend?", []))
    [(messages, _settings)] = engine._llm.asked
    assert "Worked out" not in last_of(messages)


def test_no_sum_is_given_when_that_is_switched_off_or_nothing_was_found(rule, monkeypatch):
    engine = engine_with(rule, Model(), [])
    list(engine.reply("Summarize my expenses.", []))
    assert "Worked out" not in last_of(engine._llm.asked[0][0])
    monkeypatch.setattr(rule, "SUMS_ARE_WORKED_OUT", False)
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [april, other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    list(engine.reply("Summarize my expenses.", []))
    assert "Worked out" not in last_of(engine._llm.asked[0][0])


def on(rule, monkeypatch, year, month, day):
    monkeypatch.setattr(rule, "_local", lambda: time.struct_time((year, month, day, 12, 0, 0, 0, 0, -1)))


def test_a_time_said_from_today_is_named(rule, monkeypatch):
    on(rule, monkeypatch, 2026, 12, 15)
    named = rule.with_its_times_named
    assert named("Summarize my expenses for this month.") == "Summarize my expenses for this month. (December 2026)"
    assert named("What did I spend last month?") == "What did I spend last month? (November 2026)"
    assert named("What is due next month?") == "What is due next month? (January 2027)"
    assert named("Expenses from last year and this year.") == "Expenses from last year and this year. (2025, 2026)"
    assert named("Who is the plumber?") == "Who is the plumber?"
    monkeypatch.setattr(rule, "TIMES_ARE_NAMED", False)
    assert named("Summarize my expenses for this month.") == "Summarize my expenses for this month."


def test_a_time_said_from_today_is_searched_for_by_its_name_and_the_model_is_given_it(rule, monkeypatch):
    """ "Summarize my expenses for this month." in December: the sheet "December-January" was the fourth
    nearest, behind another month's. Neither the embedding model nor a word finds "December" for
    "this month"."""
    on(rule, monkeypatch, 2026, 12, 15)
    asked, named = "Summarize my expenses for this month.", "Summarize my expenses for this month. (December 2026)"
    engine = engine_with(rule, Model(), {asked: scored(0.66, 0.6), named: scored(0.7, 0.68)})
    list(engine.reply(asked, []))
    assert [question for question, *_ in engine._search.queries] == [asked, named]
    said = last_of(engine._llm.asked[0][0])
    assert said.startswith(asked + "\n") and "(December 2026)" not in said.split("\n")[0], "what he said, as he said it"
    assert said.endswith("[My question is: " + named + "]")


def test_whether_anything_is_given_is_decided_by_the_question_as_it_was_asked(rule, monkeypatch):
    """ "What day is it today?": the day's name has the documents' words ("December"), the question has not."""
    on(rule, monkeypatch, 2026, 12, 15)
    asked = "What day is it today?"
    engine = engine_with(rule, Model(), {asked: scored(0.55), asked + " (Tuesday 15 December 2026)": scored(0.7, 0.68)})
    engine._search.of_its_words = {asked: 0.0}
    assert engine.find(asked, []) == []
    assert [question for question, *_ in engine._search.queries] == [asked]


def test_this_month_does_not_point_back_at_the_conversation(rule, monkeypatch):
    """The Orin NX, 15 December: "Great. Now summarize my expenses for this month." after a question
    about a paper's founders was given the founders' passages first."""
    on(rule, monkeypatch, 2026, 12, 15)
    before = "Who are the co-founders?"
    asked, named = "Great. Now summarize my expenses for this month.", "Great. Now summarize my expenses for this month. (December 2026)"
    founders, bought = scored(0.75, 0.7), [passage("August.", file="bought.xlsx", score=0.63)]
    engine = engine_with(rule, Model(), {asked: bought, named: bought, f"{before} {asked}": founders,
                                         f"{before} {named}": founders})
    assert files(engine.find(asked, [before])) == ["bought.xlsx"]
    assert not rule.POINTS_BACK.search(rule.A_TIME.sub(" ", asked))
    assert rule.POINTS_BACK.search(rule.A_TIME.sub(" ", "What does this cost a month?"))


def test_what_names_something_of_his_own_gets_nothing_of_the_conversations(rule):
    before = "Who are the co-founders?"
    founders, bought = scored(0.75, 0.7), [passage("August.", file="bought.xlsx", score=0.63)]
    engine = engine_with(rule, Model(), {"Summarize my expenses.": bought, f"{before} Summarize my expenses.": founders,
                                         "What is the address?": bought, f"{before} What is the address?": founders})
    assert files(engine.find("Summarize my expenses.", [before])) == ["bought.xlsx"]
    # ... and what names nothing of his own still does: the household's "What is the address?" after the dentist
    assert "1.txt" in files(engine.find("What is the address?", [before]))


def test_the_model_is_told_when_no_passage_names_the_time_asked_about(rule, monkeypatch, capsys):
    """Asked for this month's in December with sheets of March, April and May-June, the 4B answered "I
    did not find it in your documents" four times of five with the instructions alone."""
    on(rule, monkeypatch, 2026, 12, 15)
    asked = "Summarize my expenses for this month."
    march, april, _may, _other = a_workbook()
    engine = engine_with(rule, Model(), [april, march])
    list(engine.reply(asked, []))
    note = rule.NOT_OF_THAT_TIME.format(time="December 2026")
    said = last_of(engine._llm.asked[0][0])
    assert note in said and said.index(note) < said.index("[My question is:")
    assert "[llm_engine] She was told that the passages do not name the time that was asked about" in capsys.readouterr().out
    # a passage that names the month: not told
    december = sheet("December-January", "Invoice number: 1; Cost: 5", 9)
    assert rule.not_of_that_time(asked, [april, december]) == ""
    assert rule.not_of_that_time(asked, [passage("Paid on 3 Dec.", file="a.txt")]) == ""
    # a year: its number, or its last two figures after a stroke
    assert rule.not_of_that_time("What did I spend last year?", [april]) == rule.NOT_OF_THAT_TIME.format(time="2025")
    assert rule.not_of_that_time("What did I spend last year?", [passage("Statement for 2025.", file="a.txt")]) == ""
    assert rule.not_of_that_time("What did I spend last year?", [passage("Paid 03/11/25.", file="a.txt")]) == ""
    assert rule.not_of_that_time("What did I spend last year?", [passage("Order 120251, 330.25.", file="a.txt")]) != ""
    # no time asked about, a day, nothing found, or switched off: not told
    assert rule.not_of_that_time("Summarize my expenses.", [april]) == ""
    assert rule.not_of_that_time("What is on today?", [april]) == ""
    assert rule.not_of_that_time(asked, []) == ""
    monkeypatch.setattr(rule, "NOT_OF_THAT_TIME", None)
    assert rule.not_of_that_time(asked, [april]) == ""


def test_asked_for_a_summary_she_is_told_with_the_passages_to_start_broad(rule, capsys):
    """The user, 15 December: "Always start broad; let the user ask for more detail on follow-ups." She
    had read out invoice numbers digit by digit until the answer was cut off. And on 14 December: it
    "ended awkardly with you did not find any other infomration in the documents, instead it should have
    recapped with the total"."""
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [april, other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    list(engine.reply("Summarize my expenses.", []))
    said = last_of(engine._llm.asked[0][0])
    assert rule.START_BROAD in said
    assert said.index("[Worked out for you:") < said.index(rule.START_BROAD) < said.index("[My question is:")
    for words in ("start broad", "the total of each as it is written", "the sum that was worked out",
                  "Leave out single items and reference numbers, such as invoice or order numbers",
                  "Do not add numbers up yourself", "do not end with what the documents do not have"):
        assert words in rule.START_BROAD
    assert "[llm_engine] She was told to start broad" in capsys.readouterr().out


@pytest.mark.parametrize("said, broad", [
    ("Give me an overview of my spending.", True),
    ("Recap my orders.", True),
    ("Give me the invoice numbers.", False),        # what he asks for after it
    ("What was the total?", False),
    ("Break down April for me.", False),
    ("What did I spend?", False),
    ("Who is the plumber?", False),
])
def test_only_a_summary_is_told_so(rule, said, broad):
    march, april, may, _other = a_workbook()
    engine = engine_with(rule, Model(), [april, march, may])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    list(engine.reply(said, []))
    assert (rule.START_BROAD in last_of(engine._llm.asked[0][0])) is broad


def test_she_is_not_told_to_start_broad_with_nothing_found_nor_when_that_is_switched_off(rule, monkeypatch):
    engine = engine_with(rule, Model(), [])
    list(engine.reply("Summarize my expenses.", []))
    assert "start broad" not in last_of(engine._llm.asked[0][0])
    monkeypatch.setattr(rule, "START_BROAD", None)
    march, april, may, _other = a_workbook()
    engine = engine_with(rule, Model(), [april, march, may])
    list(engine.reply("Summarize my expenses.", []))
    assert "start broad" not in last_of(engine._llm.asked[0][0])


def test_asked_for_a_time_the_passages_do_not_name_she_is_told_that_and_not_to_start_broad(rule, monkeypatch):
    on(rule, monkeypatch, 2026, 12, 15)
    march, april, may, _other = a_workbook()
    engine = engine_with(rule, Model(), [april, march, may])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    list(engine.reply("Summarize my expenses for this month.", []))
    said = last_of(engine._llm.asked[0][0])
    assert rule.NOT_OF_THAT_TIME.format(time="December 2026") in said and rule.START_BROAD not in said


def test_none_of_it_is_in_the_instructions(engine_module):
    """Said in the instructions, it was read with everything that is said to her: of the 51 things of
    `advisor` on a device with no documents, three plans and remarks more were answered "I did not find
    it in your documents"."""
    for words in ("start broad", "overview", "invoice", "Worked out", "this month"):
        assert words not in engine_module.INSTRUCTIONS


def records_of_a_loan():
    """Three records that bear on one loan, each of a document of its own."""
    return [passage("The agreement finances 18,000 over 24 months.", file="Financing Agreement.pdf", score=0.71),
            passage("Payments of 7,200 were made through December 2019.", file="Payment Ledger.pdf", score=0.68),
            passage("He does not recall being given a schedule of payments.", file="Interview.pdf", score=0.66)]


def test_asked_what_the_records_establish_she_is_told_to_take_them_record_by_record(rule, capsys):
    """The case file of 29 December: asked what the records show of a loan she gave two sentences, the
    sum and what was paid, where the agreement's term, the rate that cannot be read and the schedule
    that is missing were in front of her too."""
    engine = engine_with(rule, Model(), records_of_a_loan())
    list(engine.reply("What do the records show about the loan?", []))
    said = last_of(engine._llm.asked[0][0])
    assert rule.RECORD_BY_RECORD in said
    assert said.index("He does not recall") < said.index(rule.RECORD_BY_RECORD) < said.index("[My question is:")
    for words in ("First the answer in a few words", "what each record that bears on it says", "name it by what it is",
                  "its figures, dates and periods whole", "what they leave open or do not have", "five at the most"):
        assert words in rule.RECORD_BY_RECORD
    assert "[llm_engine] She was told to take them record by record" in capsys.readouterr().out


@pytest.mark.parametrize("said, halves", [
    ("What is the difference between the boiler quote summary and the landlord's repair claim?",
     ("boiler quote summary", "landlord's repair claim")),
    ("What are the differences between the terms and conditions and the lease?", ("terms and conditions", "lease")),
    ("How does Ana's estimate of the hours compare with the timesheet?", ("Ana's estimate of the hours", "timesheet")),
    ("How do the brochure and the survey differ?", ("brochure", "survey")),
    ("Compare the first quote with the final invoice.", ("first quote", "final invoice")),
    ("Compare the lease and the addendum.", ("lease", "addendum")),
    ("Compare my two leases.", ()),
    ("What is the difference?", ()),
    ("Summarize the lease and the addendum.", ()),
    ("How do I compare?", ()),
])
def test_what_sets_two_matters_side_by_side_has_two_halves(rule, said, halves):
    assert rule.two_halves(said) == halves


def test_each_half_of_a_comparison_is_looked_up_by_itself_and_no_document_is_given_whole(rule, capsys, monkeypatch):
    """"... the boiler quote summary ..." asks for no summary: it was given the one document whose name
    fitted the other half, whole, and was answered that there was no such quote."""
    claim = passage("The landlord claims 900 for repairs.", "Repair_Claim.pdf", 0.7)
    more = passage("The claim is not itemised.", "Repair_Claim.pdf", 0.6)
    quote = passage("Boiler, quoted at 2,300.", "Heating.pdf", 0.55)
    said = "What is the difference between the boiler quote summary and the landlord's repair claim?"
    engine = engine_with(rule, Model(), {said: [claim], "boiler quote summary": [quote], "landlord's repair claim": [claim]})
    engine._search.found = type("Found", (dict,), {"__missing__": lambda self, key: []})(engine._search.found)
    engine._search.documents = {"Repair_Claim.pdf": [claim, more], "Heating.pdf": [quote]}
    list(engine.reply(said, []))
    assert quote in engine.gave and claim in engine.gave
    assert rule.START_BROAD not in last_of(engine._llm.asked[0][0])
    assert "It sets two things side by side: 1 more passage(s)" in capsys.readouterr().out
    monkeypatch.setattr(rule, "HALF_PASSAGES", 0)
    list(engine.reply(said, []))
    assert quote not in engine.gave, "0: one search, as before"


def test_she_is_told_to_look_through_every_passage_before_she_says_something_is_missing(rule, monkeypatch):
    for said, with_it in (("What do the records show about the loan?", "RECORD_BY_RECORD"), ("Was the loan paid off?", "OTHER_SIDE")):
        engine = engine_with(rule, Model(), records_of_a_loan())
        list(engine.reply(said, []))
        told = last_of(engine._llm.asked[0][0])
        assert told.index(getattr(rule, with_it)) < told.index(rule.LOOK_BEFORE_MISSING)
    engine = engine_with(rule, Model(), records_of_a_loan())
    list(engine.reply("How much is the loan?", []))
    assert rule.LOOK_BEFORE_MISSING not in last_of(engine._llm.asked[0][0]), "only with what is asked of several"


def of_a_document(text, file, score=0.6):
    """A passage of one paragraph of `file`, which says where each of its sentences stands."""
    from llm.library import Found
    parts, at, number = [], 0, 1
    while True:
        parts.append((at, 1, 1, number))
        end = text.find(". ", at)
        if end < 0:
            break
        at, number = end + 2, number + 1
    return Found(file, "", text, score, parts=tuple(parts))


NOTICE = "An allegation is not a finding."


def a_ledger_and_others():
    """The passages found for a question about the payment ledger: two of it, as a PDF and as a workbook,
    and two of other documents, each with the notice every file of the set carries."""
    return [of_a_document(f"It shows 9,850 in payments. {NOTICE}", "Payment Ledger.pdf", 0.72),
            of_a_document(f"A 450 payment appears twice. {NOTICE}", "Payment Ledger.xlsx", 0.70),
            of_a_document(f"The agreement finances 18,000. {NOTICE}", "Financing Agreement.pdf", 0.68),
            of_a_document(f"He does not recall a schedule. {NOTICE}", "Interview.pdf", 0.66)]


def test_asked_what_one_document_is_about_she_is_given_its_passages_alone_and_told_what_to_say(rule, capsys):
    """The case file of 31 December: asked the principal subject and key takeaway of a document she answered
    in one sentence, with a theme for what it is, one of its takeaways, and the notice every file carries
    for the other; and she said of it what other documents found with it say."""
    engine = engine_with(rule, Model(), a_ledger_and_others())
    engine._search.common = {NOTICE.lower()}
    list(engine.reply("What is the principal subject and key takeaway of the Payment Ledger?", []))
    said = last_of(engine._llm.asked[0][0])
    assert "It shows 9,850 in payments." in said and "A 450 payment appears twice." in said, "the PDF and the workbook of one name"
    assert "18,000" not in said and "does not recall" not in said, "not what the other documents say"
    assert NOTICE not in said, "not the sentence that many documents have"
    # ... nor a note to the document's reader that several have
    engine = engine_with(rule, Model(), a_ledger_and_others())
    engine._search.notes = {NOTICE}
    list(engine.reply("What is the principal subject and key takeaway of the Payment Ledger?", []))
    assert NOTICE not in last_of(engine._llm.asked[0][0])
    assert said.index("appears twice") < said.index(rule.WHAT_IT_SAYS) < said.index("[My question is:")
    assert rule.RECORD_BY_RECORD not in said
    for words in ("what kind of document it is", "each separate thing it says itself", "Leave out the notices",
                  "Say only what this document says", "a request, a claim or a question in it as", "Five short sentences",
                  "nor what it does not say or have", "never count what it lists", "is the keeper's"):
        assert words in rule.WHAT_IT_SAYS
    assert "[llm_engine] Given the passages of 2 file(s) alone (2), and told what to say of the document" in capsys.readouterr().out


@pytest.mark.parametrize("sentence, text, said", [
    ("It lists five payments from May.", "Payments of May: one, two, three, four.", "It lists payments from May."),
    ("It lists five payments from May.", "The five payments of May.", "It lists five payments from May."),
    ("It lists 5 payments and 12 records.", "Five payments.", "It lists 5 payments and records."),
    ("It lists twelve records.", "Records: 12, of the year.", "It lists twelve records."),
    ("It lists 20 events.", "The 20 anchor events of the case.", "It lists 20 events."),
    ("It lists five depositions.", "A deposition of 5 July. Line 5: a deposition.", "It lists depositions."),
    ("It lists 450 payments.", "Payments of 9,450 and DOC450.", "It lists payments."),
    ("Six witnesses are named.", "The witnesses.", "Witnesses are named."),
    ("et al. lists five depositions.", "The depositions.", "et al. lists depositions."),   # a sentence that was cut at "Inc."
    ("It shows five years of rent.", "Rent.", "It shows five years of rent.")])      # not a count of things it sets out
def test_a_count_of_one_document_that_her_passages_do_not_have_is_not_said(rule, sentence, text, said):
    """The test puck, 1 January: "five depositions" of a chronology that sets out six of that month, counted from the five she had."""
    assert rule.without_counts_not_in(sentence, text) == said


HEARING = ("Examination 1 Q: How long did you drive? 2 A: About six hours. 3 Q: Were you forced to drive at night? "
           "4 A: Not as such. I felt that saying no would cost me the route. 5 Q: Did you log the stops? 6 A: No. "
           "Q: Were you forced to drive at night? A: Not as such.")
NOTES = ("Tomas describes loading and route work. He says he did not keep a written log of his stops. "
         "He cannot recall the name of the depot manager. Status: summary of an interview, not a verbatim record.")


@pytest.mark.parametrize("sentence, text, said", [
    # a word of a question answered "no" is not his, and his answer is said
    ("He recalls being forced to drive at night to keep the route.", HEARING,
     'Asked "Were you forced to drive at night?", he answered: "Not as such. I felt that saying no would cost me the route."'),
    ("He says he was not forced to drive at night as such.", HEARING, None),     # said as a denial
    ("He testifies that he did not log the stops.", HEARING, None),
    ("He was asked whether he was forced to drive at night.", HEARING, None),          # the question is said as one
    # "does not recall" where the account says he did not, or says nothing of recalling it
    ("He says he does not recall keeping a written log of his stops.", NOTES, "He says he did not keep a written log of his stops."),
    ("He cannot recall the name of the depot manager.", NOTES, None),
    ("He describes the loading and route work, though he does not recall the weather.", NOTES, "He describes the loading and route work."),
    ("He does not recall the weather that week.", NOTES, "")])
def test_what_she_says_of_an_account_is_held_to_what_the_person_answered(rule, sentence, text, said):
    """The test puck, 1 January: a witness said to recall what she had answered was not so, put that way, and not to
    recall keeping a record she had said she did not keep."""
    assert rule.held_to_the_answer(sentence, text) == said


def test_of_an_account_her_sentence_is_said_as_the_account_has_it(rule, capsys):
    hearing = [of_a_document(HEARING, "Deposition of Tomas Brandt.pdf", 0.7)]
    engine = engine_with(rule, Model(["It is the deposition of Tomas Brandt. ", "He recalls being forced to drive at night."]), hearing)
    engine._search.accounts = {"Deposition of Tomas Brandt.pdf"}
    said = "".join(engine.reply("What is the principal subject and key takeaway of the Deposition of Tomas Brandt?", []))
    assert 'he answered: "Not as such.' in said and "recalls being forced" not in said
    assert "A sentence of an account is said as the account has it" in capsys.readouterr().out
    rule.HELD_TO_THE_ANSWER = None
    engine = engine_with(rule, Model(["He recalls being forced to drive at night."]), hearing)
    engine._search.accounts = {"Deposition of Tomas Brandt.pdf"}
    assert "recalls being forced" in "".join(engine.reply("What is the principal subject and key takeaway of the Deposition of Tomas Brandt?", []))


def test_in_an_answer_about_one_document_a_count_its_passages_do_not_have_is_left_out(rule, capsys):
    engine = engine_with(rule, Model(["It lists five payments. ", "A 450 payment appears twice."]), a_ledger_and_others())
    said = "".join(engine.reply("What is the principal subject and key takeaway of the Payment Ledger?", []))
    assert "It lists payments." in said and "A 450 payment appears twice." in said
    assert "A count that the passages do not have is left out" in capsys.readouterr().out
    rule.A_COUNT = None
    engine = engine_with(rule, Model(["It lists five payments."]), a_ledger_and_others())
    assert "five" in "".join(engine.reply("What is the principal subject and key takeaway of the Payment Ledger?", []))


def test_what_the_one_document_copies_out_of_others_is_left_out_and_she_is_told_so(rule, capsys):
    ledger = a_ledger_and_others()
    engine = engine_with(rule, Model(), ledger)
    asked = []

    def own_words(files, found):
        asked.append((files, [passage.file for passage in found]))
        return found[:1], frozenset({"it shows 9,850 in payments."}), 3
    engine._search.own_words = own_words
    list(engine.reply("What is the principal subject and key takeaway of the Payment Ledger?", []))
    said = last_of(engine._llm.asked[0][0])
    assert asked == [(["Payment Ledger.pdf", "Payment Ledger.xlsx"], ["Payment Ledger.pdf", "Payment Ledger.xlsx"])]
    assert "9,850" not in said and "appears twice" not in said and NOTICE in said
    assert said.index(rule.SETS_OUT.format(count=3)) < said.index(rule.WHAT_IT_SAYS)
    assert "3" not in rule.SETS_OUT.format(count=3), "not how many: a count of what is left out was said wrong"
    assert "What it copies out of 3 other document(s) is left out: 1 passage(s)" in capsys.readouterr().out
    # ... asked for one thing of it, what it copies is given as ever
    list(engine.reply("How much was paid on the Payment Ledger?", []))
    assert len(asked) == 1


def test_of_one_document_a_sentence_that_it_lacks_something_or_of_the_other_records_is_left_out(rule, capsys):
    """The test puck, 1 January: held to the whole document, "Nothing in this text is disputed or missing." and what she
    said of the other records it sets out ("does not count them or name them", "of your other records") were wrong."""
    answer = ("It is a payment ledger. ", "Nothing in this text is disputed, missing, or not established. ",
              "It shows 9,850 in payments, ", "and a 450 payment appears twice. ",
              "It sets out other records, ", "but does not count them or name them. ",
              "It lists $450 from other records such as PL-204. ", "The ledger ends in June.")
    engine = engine_with(rule, Model(answer), a_ledger_and_others())
    said = " ".join(engine.reply("What is the principal subject and key takeaway of the Payment Ledger?", []))
    assert said == ("It is a payment ledger. It shows 9,850 in payments, and a 450 payment appears twice. "
                    "It lists $450 from other records such as PL-204. The ledger ends in June.")
    assert capsys.readouterr().out.count("is left out") >= 2
    # ... and asked anything else, nothing of it is left out
    engine = engine_with(rule, Model(answer), a_ledger_and_others())
    assert "Nothing in this text" in "".join(engine.reply("How much was paid on the Payment Ledger?", []))
    # ... nor when it is switched off
    rule.NOTHING_OF_IT = None
    engine = engine_with(rule, Model(answer), a_ledger_and_others())
    assert "count them" in "".join(engine.reply("What is the principal subject and key takeaway of the Payment Ledger?", []))


@pytest.mark.parametrize("sentence, left_out", [
    ("The document itself does not dispute anything or state what is missing.", True),
    ("This document does not mention any disputes, missing items, or things that are not established.", True),
    ("It does not establish any claims as facts, nor does it contain any disputed or missing information.", True),
    ("It does not dispute any facts, nor does it claim anything is missing.", True),
    # what somebody says, what is missing by name, and what a document leaves open are said
    ("She does not dispute any payment and recalls two that are missing.", False),
    ("It does not establish whether the missing names can be recovered.", False),
    ("It does not establish the truth of any claim, only that they are disputed.", False),
    ("It does not show any receipt for the $450 that is missing.", False),
    ("The heater's two missing parts are disputed.", False),
    # what she was told of the passages, said back
    ("You should note that it leaves out details shared by many of your documents.", True),
    ("It says nothing of other papers, only that they are left out here.", True),
    ("The landlord left out the boiler's receipts.", False)])
def test_that_a_document_has_nothing_disputed_or_missing_is_left_out_in_whatever_words(rule, sentence, left_out):
    """The test puck, 1 January: the first three of these were said past NOTHING_OF_IT, and wrong of each document."""
    assert rule.says_nothing_of_it(sentence) is left_out


def test_asked_about_a_section_she_is_given_all_of_it_alone_and_again_when_asked_what_else_there_is(rule, capsys):
    """The test puck, 31 December: of a contract's section of six clauses she had one sentence, and invoices."""
    engine = engine_with(rule, Model(), a_ledger_and_others())
    section = [of_a_document(f"Clause {n} of the terms.", "Contract.docx", 0.5) for n in range(6)]
    engine._search.sections = {("Contract.docx", "Payment Terms"): section}
    first = "What do you think of the payment terms clause?"
    list(engine.reply(first, []))
    assert engine.gave == section
    turn = [{"role": "user", "content": first}, {"role": "assistant", "content": "Clause 1 is harsh."}]
    list(engine.reply("Anything else I should add?", list(turn)))
    assert engine.gave == section
    asked = last_of(engine._llm.asked[-1][0])
    assert rule.WHAT_ELSE_OF_IT in asked and rule.CLAUSE_NOTE_AFTER in asked
    assert rule.ONLY_WHAT_IS_NEW not in asked and rule.NOTHING_ELSE not in asked, "the first time she is not told that there may be nothing"
    assert capsys.readouterr().out.count("It is about one section of a document") == 2
    turn += [{"role": "user", "content": "What is on the ledger?"}, {"role": "assistant", "content": "Payments."}]
    list(engine.reply("What is on the ledger?", list(turn[:2])))
    list(engine.reply("Anything else?", list(turn)))
    assert engine.gave != section, "another question came between"


def test_an_earlier_conversation_like_this_one_does_not_take_the_sections_place(rule):
    """The test puck, 31 December: he talked his contract through a second time. What was said the first time was
    close to "Anything else?", the clause was not given for it, and from there on she had the invoices again."""
    from ingest.memory.keep import Exchange
    engine = engine_with(rule, Model(), a_ledger_and_others())
    section = [of_a_document(f"Clause {n} of the terms.", "Contract.docx", 0.5) for n in range(6)]
    engine._search.sections = {("Contract.docx", "Payment Terms"): section}
    turns = []
    engine._search.earlier = [Exchange("2026-12-30T12:00:00", "Anything else?", "Ask for more time.", ())]
    for said in ("What do you think of the payment terms clause?", "Anything else I should add?", "Anything else?", "What else?"):
        list(engine.reply(said, list(turns)))
        assert engine.gave == section, said
        assert engine.of_earlier == 0 and "Ask for more time." not in last_of(engine._llm.asked[-1][0])
        turns += [{"role": "user", "content": said}, {"role": "assistant", "content": f"An answer to: {said}"}]


def test_what_was_said_of_a_section_the_last_time_is_given_when_it_is_asked_for(rule):
    from ingest.memory.keep import Exchange
    engine = engine_with(rule, Model(), a_ledger_and_others())
    engine._search.sections = {("Contract.docx", "Payment Terms"): [of_a_document("Clause 1.", "Contract.docx", 0.5)]}
    engine._search.earlier = [Exchange("2026-12-30T12:00:00", "And the terms?", "Ask for more time.", ())]
    list(engine.reply("What did you say last time about the payment terms clause?", []))
    assert "Ask for more time." in last_of(engine._llm.asked[-1][0])


@pytest.mark.parametrize("said, alone", [
    ("Is there anything else on it?", True),            # the test puck, 31 December: an invoice
    ("What else does it say?", True),
    ("What else is on the statement?", False),          # names what it is asked of: the search finds that
    ("What other records mention Alder?", False),
    ("Anything else?", False),
    ("How much is on it?", False),
])
def test_what_else_is_on_it_is_asked_of_the_document_of_the_last_answer_alone(rule, said, alone):
    engine = engine_with(rule, Model(), a_ledger_and_others())
    first = engine._search.found[0]
    from ingest.memory.thread import Subject
    engine._thread.keep_to([])
    engine._thread.subject = Subject((first.file,), (first.id,), [A_TURN[0]["content"]])
    list(engine.reply(said, list(A_TURN)))
    assert ({passage.file for passage in engine.gave} == {first.file}) == alone


@pytest.mark.parametrize("said, thoughts", [
    ("What are your thoughts on the payment terms clause?", True),
    ("I'm a little concerned about the payment terms clause.", True),
    ("Explain the payment terms clause.", False),
    ("What does the payment terms clause say?", False),
])
def test_with_a_section_she_is_told_to_keep_its_limits_and_to_warn_only_where_her_thoughts_are_asked_for(rule, said, thoughts):
    """The test puck, 31 December: of a clause on work for the company she said that it owns "everything you create"."""
    engine = engine_with(rule, Model(), a_ledger_and_others())
    engine._search.sections = {("Contract.docx", "Payment Terms"): [of_a_document("Clause 1.", "Contract.docx", 0.5)]}
    list(engine.reply(said, []))
    asked = last_of(engine._llm.asked[-1][0])
    assert "Keep each limit it sets" in asked and "{" not in asked
    assert (rule.CLAUSE_THOUGHTS in asked) == thoughts
    list(engine.reply("How much was paid on the ledger?", []))
    assert "Keep each limit it sets" not in last_of(engine._llm.asked[-1][0])


def test_of_a_sentence_that_is_left_out_the_rest_is_not_said_either(rule, monkeypatch):
    """The test puck, 31 December: an answer began with "and you need to know that the contract ..."."""
    engine = engine_with(rule, Model(), a_ledger_and_others())
    before = [A_TURN[0], {"role": "assistant", "content": "It counts one payment twice, and that is a risk."}]
    monkeypatch.setattr(engine._search, "said_before", lambda sentence, hers, *_limits: "twice" in sentence)
    monkeypatch.setattr(engine, "_writes", lambda *_a, **_k: (one for one in [
        "It counts one payment twice,", "and you need to know that,", "which is a risk.", "The last page is unsigned."]))
    assert list(engine.reply("Anything else?", before)) == ["The last page is unsigned."]


def test_asked_more_a_second_time_what_she_has_said_ends_the_answer(rule):
    engine = engine_with(rule, Model(["It counts one payment twice. ", "The last page is unsigned."]), a_ledger_and_others())
    turns = A_TURN + [{"role": "user", "content": "Anything else?"}, {"role": "assistant", "content": "The date is missing."}]
    assert list(engine.reply("What else?", turns)) == [rule.NOTHING_ELSE]


def test_asked_what_to_do_about_a_section_she_is_given_it_again(rule):
    """The test puck, 31 December: "What should I ask them to change?", after a clause was explained, was given nothing
    of the documents, and answered with terms that the contract does not have."""
    engine = engine_with(rule, Model(), a_ledger_and_others())
    section = [of_a_document(f"Clause {n} of the terms.", "Contract.docx", 0.5) for n in range(6)]
    engine._search.sections = {("Contract.docx", "Payment Terms"): section}
    first = "Explain the payment terms clause."
    turn = [{"role": "user", "content": first}, {"role": "assistant", "content": "You are paid late."}]
    for said, its in (("What should I ask them to change?", True), ("What should I cook tonight?", False)):
        list(engine.reply(first, []))
        list(engine.reply(said, list(turn)))
        assert (engine.gave == section) == its, said


def test_a_section_that_is_too_long_is_searched_as_any_question(rule):
    engine = engine_with(rule, Model(), a_ledger_and_others())
    section = [of_a_document(f"Clause {n}.", "Contract.docx", 0.5) for n in range(rule.SECTION_UP_TO + 1)]
    engine._search.sections = {("Contract.docx", "Payment Terms"): section}
    list(engine.reply("What do you think of the payment terms clause?", []))
    assert engine.gave and not set(map(id, engine.gave)) & set(map(id, section))


A_TURN = [{"role": "user", "content": "What do you think of the payment ledger?"},
          {"role": "assistant", "content": "It counts one payment twice."}]


@pytest.mark.parametrize("said, before, told", [
    ("Okay, thank you. I'll pass it on. Anything else I should add?", A_TURN, True),    # the test puck, 31 December
    ("Anything else?", A_TURN, True),
    ("Yes, tell me more.", A_TURN, True),
    ("Anything else I should know about the ledger?", [], False),       # she has said nothing yet
    ("How much was paid on the ledger?", A_TURN, False),
    ("Is it more than the agreement finances?", A_TURN, False),
])
def test_asked_for_anything_else_she_is_told_to_say_only_what_is_new_or_that_there_is_nothing(rule, capsys, said, before, told):
    engine = engine_with(rule, Model(), a_ledger_and_others())
    list(engine.reply(said, list(before)))
    asked = " ".join(last_of(messages) for messages, _settings in engine._llm.asked)
    assert (rule.ONLY_WHAT_IS_NEW in asked) == told
    assert ("She was told to say only what she has not said yet" in capsys.readouterr().out) == told
    assert rule.NOTHING_ELSE in rule.ONLY_WHAT_IS_NEW


@pytest.mark.parametrize("said, asks", [
    ("Anything else?", True), ("Is there something else I should know?", True), ("What else does it say?", True),
    ("Tell me more.", True), ("Go on.", True),
    # what is said to be something else is no request for more
    ("Even if the creation is not related to the company is something else.", False),
    ("What if the work was something else entirely?", False), ("That's something else.", False)])
def test_what_is_said_to_be_something_else_does_not_ask_for_more(rule, said, asks):
    """The test puck, 1 January: "... is not related to the company is something else", a question of his own,
    was answered "There's nothing else to add."."""
    assert bool(rule.ASKS_WHAT_ELSE.search(said)) is asks


def test_a_question_that_says_something_else_is_answered_as_a_question(rule):
    engine = engine_with(rule, Model(["Work made in your own time is covered only if it relates to the business."]),
                         a_ledger_and_others())
    said = "".join(engine.reply("Even if the creation is not related to the company is something else.", list(A_TURN)))
    assert rule.ONLY_WHAT_IS_NEW not in last_of(engine._llm.asked[0][0]) and "covered" in said


@pytest.mark.parametrize("writes, says", [
    (["It counts one payment twice. ", "The last page is unsigned."], ["The last page is unsigned."]),     # left out, and she goes on
    (["It counts one payment twice. ", "This is a risk to you."], ["There's nothing else to add."]),       # ... with what was said of it
    (["It counts one payment twice."], ["There's nothing else to add."]),
    (["It is also unsigned. ", "It counts one payment twice."], ["It is also unsigned."]),
    (["There is nothing else to add."], ["There's nothing else to add."]),
    (["It is also unsigned. ", "There is nothing else to add."], ["It is also unsigned."]),
])
def test_what_she_has_said_is_not_said_again_and_with_nothing_new_she_says_so(rule, writes, says):
    """The test puck, 31 December: asked "Anything else?" three times, she said two sentences word for word three times."""
    engine = engine_with(rule, Model(writes), a_ledger_and_others())
    assert list(engine.reply("Anything else?", list(A_TURN))) == says
    assert not rule.gpu_lock.locked()


def test_a_sentence_she_has_begun_is_said_to_its_end(rule, monkeypatch):
    """The test puck, 31 December: the second part of a long sentence had been said before, and she stopped at its comma."""
    engine = engine_with(rule, Model(), a_ledger_and_others())
    monkeypatch.setattr(engine, "_writes", lambda *_a, **_k: (one for one in [
        "It is also unsigned by either of the two,", "It counts one payment twice.", "It counts one payment twice."]))
    assert list(engine.reply("Anything else?", list(A_TURN))) == [
        "It is also unsigned by either of the two,", "It counts one payment twice."]


def test_asked_again_after_nothing_else_she_says_it_at_once(rule):
    engine = engine_with(rule, Model(), a_ledger_and_others())
    turns = A_TURN + [{"role": "user", "content": "Anything else?"}, {"role": "assistant", "content": rule.NOTHING_ELSE}]
    assert list(engine.reply("What else?", turns)) == [rule.NOTHING_ELSE] and not engine._llm.asked
    list(engine.reply("What else does the financing agreement say?", list(turns)))
    assert engine._llm.asked, "that asks for something of its own"


@pytest.mark.parametrize("said", ["What else does the ledger say?", "Is there anything more on the ledger?", "Is there anything else on it?",
                                  "What else is in the ledger?"])
def test_asked_what_else_a_thing_says_she_is_told_to_look_for_it(rule, said):
    """The test puck, 31 December: of an invoice's due date alone she had told, and said there was nothing else on it."""
    engine = engine_with(rule, Model(), a_ledger_and_others())
    list(engine.reply(said, list(A_TURN)))
    asked = last_of(engine._llm.asked[-1][0])
    its = rule.WHAT_ELSE_IT_SAYS.split("{")[0].strip()
    assert its in asked and rule.ONLY_WHAT_IS_NEW not in asked and rule.NOTHING_ELSE not in asked
    # ... and that there may be nothing more she is told once he has asked so before
    list(engine.reply(said, A_TURN + [{"role": "user", "content": "What else does it say?"}, {"role": "assistant", "content": "It is unsigned."}]))
    asked = last_of(engine._llm.asked[-1][0])
    assert its in asked and rule.NOTHING_ELSE in asked


def test_a_question_that_asks_for_something_may_be_answered_as_before(rule):
    engine = engine_with(rule, Model(["It counts one payment twice."]), a_ledger_and_others())
    assert list(engine.reply("What is wrong with the ledger?", list(A_TURN))) == ["It counts one payment twice."]


@pytest.mark.parametrize("said, told", [
    ("What is the principal subject and key takeaway of the Payment Ledger?", True),
    ("What is the gist of the financing agreement?", True),
    ("What are the main points of the interview?", True),
    ("What is the interview about?", True),
    ("What are my documents about?", False),            # names no one document
    ("What is the key takeaway of the minutes?", False),  # names none of those found
    ("How much was paid on the ledger?", False),         # asks one thing of it
    ("Summarize the payment ledger.", False),           # a summary starts broad
])
def test_only_what_asks_what_one_named_document_is_about_is_told_so(rule, said, told):
    engine = engine_with(rule, Model(), a_ledger_and_others())
    engine._search.common = {NOTICE.lower()}
    list(engine.reply(said, []))
    given = last_of(engine._llm.asked[0][0])
    assert (rule.WHAT_IT_SAYS in given) is told
    assert (NOTICE in given) is not told, "the sentence many documents have is left out only so"


def test_what_is_answered_from_a_map_is_not_told_what_one_document_says(rule):
    from llm import about
    engine = engine_with(rule, Model(), [passage("What it is about, in short.", file="Interview.pdf", heading=about.WHOLE_HEADING, score=0.8),
                                         *a_ledger_and_others()[3:]])
    list(engine.reply("What is the interview about?", []))
    assert rule.WHAT_IT_SAYS not in last_of(engine._llm.asked[0][0])


@pytest.mark.parametrize("said, told", [
    ("What evidence supports the claim that the loan was repaid?", True),
    ("Does the current record conclusively establish what he owes?", True),
    ("Which documents establish the loan and what was paid on it?", True),
    ("What is known about the loan, and what remains unproven?", True),
    ("Is it proven that he was given a schedule?", True),
    ("What do my documents say about the loan?", True),
    ("How much was the loan?", False),                  # one thing: answered as before
    ("Who signed the agreement?", False),
    ("When was the company established?", False),       # "established" is no question of what is established
    ("Where is my proof of insurance?", False),
    ("Which documents do I have?", False),
    ("Summarize the loan.", False),                     # a summary starts broad
])
def test_only_what_asks_what_they_establish_is_told_so(rule, said, told):
    engine = engine_with(rule, Model(), records_of_a_loan())
    list(engine.reply(said, []))
    assert (rule.RECORD_BY_RECORD in last_of(engine._llm.asked[0][0])) is told


def test_a_word_of_the_name_of_the_document_it_names_does_not_ask_what_they_establish(rule):
    """"What is the key takeaway of the Digital Evidence Forensic Note?" asks for one document, which has
    "evidence" in its name."""
    files = ["Digital Evidence Forensic Note.pdf", "Payment Ledger.pdf"]
    assert not rule.asks_what_they_establish("What is the key takeaway of the Digital Evidence Forensic Note?", files)
    assert rule.asks_what_they_establish("What evidence is there in the Payment Ledger?", files)
    assert rule.asks_what_they_establish("What evidence is there of a payment?", files)
    assert not rule.asks_what_they_establish("What was paid in December?", files)


def test_she_is_not_told_so_of_one_document_nor_with_nothing_found_nor_when_that_is_switched_off(rule, monkeypatch):
    asked = "What do the records show about the loan?"
    one = [passage("The agreement finances 18,000 over 24 months.", file="Financing Agreement.pdf", score=0.71),
           passage("The rate cannot be read in this copy.", file="Financing Agreement.pdf", score=0.66)]
    engine = engine_with(rule, Model(), one)
    list(engine.reply(asked, []))
    assert rule.RECORD_BY_RECORD not in last_of(engine._llm.asked[0][0])
    engine = engine_with(rule, Model(), [])
    list(engine.reply(asked, []))
    assert "record that bears on it" not in last_of(engine._llm.asked[0][0])
    monkeypatch.setattr(rule, "RECORD_BY_RECORD", None)
    engine = engine_with(rule, Model(), records_of_a_loan())
    list(engine.reply(asked, []))
    assert "record that bears on it" not in last_of(engine._llm.asked[0][0])


def test_asked_yes_or_no_of_what_several_records_bear_on_she_is_told_to_say_what_points_the_other_way(rule, capsys):
    """The case file of 29 December: "Was Daniel Cho paid for event work?" was answered "No, the documents
    do not show that" and what one record says, where the payroll, the volunteer sheet and what none of
    them settles were in front of her too."""
    engine = engine_with(rule, Model(), records_of_a_loan())
    list(engine.reply("Did he repay the loan?", []))
    said = last_of(engine._llm.asked[0][0])
    assert rule.OTHER_SIDE in said and rule.RECORD_BY_RECORD not in said
    assert said.index("He does not recall") < said.index(rule.OTHER_SIDE) < said.index("[My question is:")
    for words in ("do not settle it", "points the other way or is claimed", "what is missing that would settle it"):
        assert words in rule.OTHER_SIDE
    assert "[llm_engine] She was told to say what points the other way" in capsys.readouterr().out


@pytest.mark.parametrize("said, told", [
    ("Did he repay the loan?", True),
    ("Was the schedule given to him?", True),
    ("So is the rate in the agreement?", True),
    ("Has the balance been paid?", True),
    ("Do you think he repaid it?", False),              # asked of her
    ("Did I sign the agreement?", False),               # of the user
    ("Is there a schedule?", False),                    # whether there is something
    ("How much was the loan?", False),                  # no yes or no
    ("Who signed the agreement?", False),
    ("Is it proven that he was given a schedule?", False),     # record by record instead
])
def test_only_a_yes_or_no_of_the_records_is_told_to_say_what_points_the_other_way(rule, said, told):
    engine = engine_with(rule, Model(), records_of_a_loan())
    list(engine.reply(said, []))
    assert (rule.OTHER_SIDE in last_of(engine._llm.asked[0][0])) is told


def test_what_points_the_other_way_is_not_asked_of_one_document_nor_when_that_is_switched_off(rule, monkeypatch):
    one = [passage("The agreement finances 18,000 over 24 months.", file="Financing Agreement.pdf", score=0.71),
           passage("The rate cannot be read in this copy.", file="Financing Agreement.pdf", score=0.66)]
    engine = engine_with(rule, Model(), one)
    list(engine.reply("Did he repay the loan?", []))
    assert rule.OTHER_SIDE not in last_of(engine._llm.asked[0][0])
    monkeypatch.setattr(rule, "OTHER_SIDE", None)
    engine = engine_with(rule, Model(), records_of_a_loan())
    list(engine.reply("Did he repay the loan?", []))
    assert "points the other way" not in last_of(engine._llm.asked[0][0])


def test_record_by_record_is_not_in_the_instructions(engine_module):
    """It is said beside the passages of what asks so: in the instructions it would be read with
    everything said to her, and a yes or no that was whole in two sentences got longer and less sound."""
    for words in ("record that bears on it", "Four sentences"):
        assert words not in engine_module.INSTRUCTIONS


def test_a_month_that_is_named_without_its_year_is_the_one_he_means(rule, monkeypatch, capsys):
    """His workbook has a sheet "December-January" and no year anywhere. Asked for this month's in
    December 2026 with that sheet before it, the 4B said that December 2026 "is not included", that
    there is "no specific breakdown" for it, and "I did not find it in your documents"; told that the part
    named for December is the one he means, and asked again with the month alone, it gave that sheet's
    total and how the sheet is named."""
    on(rule, monkeypatch, 2026, 12, 15)
    asked = "Summarize my expenses for this month."
    march, april, _may, _other = a_workbook()
    december = sheet("December-January", "Invoice number: 1; Cost: 5\nInvoice number: 2; Cost: 6\nCost: 11", 9)
    engine = engine_with(rule, Model(), [april, december, march])
    list(engine.reply(asked, []))
    said = last_of(engine._llm.asked[0][0])
    note = rule.THAT_MONTH_WITHOUT_ITS_YEAR.format(month="December")
    assert note in said and "do not answer that you did not find it" in note
    assert rule.NOT_OF_THAT_TIME.format(time="December 2026") not in said
    assert said.endswith("[My question is: Summarize my expenses for this month. (December)]"), "the month alone"
    assert "She was told that the passages name the month that was asked about, without its year" in capsys.readouterr().out
    # a passage that names the year too: nothing is told, and the question is said again with the year
    dated = sheet("December 2026", "Invoice number: 1; Cost: 5", 9)
    assert rule.that_month_without_its_year(asked, [april, dated]) == ""
    engine = engine_with(rule, Model(), [dated])
    list(engine.reply(asked, []))
    assert last_of(engine._llm.asked[0][0]).endswith("[My question is: Summarize my expenses for this month. (December 2026)]")
    # a month that no passage names, a year, no time, nothing found, or switched off: nothing is told
    assert rule.that_month_without_its_year(asked, [april, march]) == ""
    assert rule.that_month_without_its_year("What did I spend last year?", [december]) == ""
    assert rule.that_month_without_its_year("Summarize my expenses.", [december]) == ""
    assert rule.that_month_without_its_year(asked, []) == ""
    monkeypatch.setattr(rule, "THAT_MONTH_WITHOUT_ITS_YEAR", None)
    assert rule.that_month_without_its_year(asked, [december]) == ""


# ── What was counted of a document as a whole ────────────────────────────────

COUNTED = {"kind": "conversation", "title": "Tobias Renner", "messages": 1430, "by": [["Tobias Renner", 720], ["Mara Lind", 710]],
           "first": "2025-06-14", "last": "2026-09-26", "months": [["2025-06", 72], ["2026-09", 61]]}
THE_COUNT = ('[Counted for you: messages.html is a conversation named "Tobias Renner" of 1,430 messages, from 14 June 2025 to '
             '26 September 2026: 720 from Tobias Renner and 710 from Mara Lind.')


def of_the_conversation(count=3):
    return [passage(f"4 March, 18:0{number}, Tobias Renner: Message {number}.", file="messages.html", heading="March 2026",
                    score=0.7 - number / 100) for number in range(count)]


def test_what_was_counted_of_a_conversation_comes_with_its_passages(rule, capsys):
    """The Orin NX, 15 December: given seven pieces of a conversation of about 1,400 messages and asked
    to summarise it, she said that there were twenty-eight messages."""
    engine = engine_with(rule, Model(), of_the_conversation())
    engine._search.counted = {"messages.html": COUNTED}
    list(engine.reply("Summarize my conversation with Tobias.", []))
    said = last_of(engine._llm.asked[0][0])
    assert THE_COUNT + " What is above is only a small part of it: count nothing in it yourself.]" in said
    assert said.index("Message 2.") < said.index("[Counted for you:") < said.index("[My question is:")
    out = capsys.readouterr().out
    assert "[llm_engine] What was counted of 1 conversation(s) is given with them" in out
    # the log has that it was given, and nothing of what was counted: neither the names nor the numbers
    assert "Tobias Renner" not in out and "1,430" not in out and "720" not in out


def test_what_asks_of_a_conversations_times_is_given_them_worked_out(rule, capsys):
    engine = engine_with(rule, Model(), of_the_conversation())
    engine._search.counted = {"messages.html": COUNTED}
    list(engine.reply("When was my conversation with Tobias busiest?", []))
    said = last_of(engine._llm.asked[0][0])
    assert ("[Worked out for you, of messages.html: the busiest month is June 2025 (72 messages), the quietest September 2026 "
            "(61); no messages at all in July 2025 to August 2026;") in said
    assert said.index("[Counted for you:") < said.index("[Worked out for you, of messages.html") < said.index("[My question is:")
    assert "72" not in capsys.readouterr().out
    list(engine.reply("Summarize my conversation with Tobias.", []))
    assert "[Worked out for you, of" not in last_of(engine._llm.asked[1][0]), "only what asks of its times"


# ── What asks what a document is as a whole is given its map in short ────────

IN_SHORT = ("What it is about: Two people write to each other about a boat they bought.\n"
            "June 2025: They buy the boat for 6,400.\nMay 2026: She is launched on 9 May.")


BOARDS = ["LedgerAI QC Investor Whitepaper v08.2025.pdf", "messages.html", "Third Life Player Guide.pdf", "Updated_Invoice_Summary.xlsx"]
HOUSEHOLD = ["car_insurance.pdf", "home_insurance.txt", "garden_notes.txt", "household_notes.txt", "boiler_manual.pdf"]


@pytest.mark.parametrize("said, files, named", [
    ("summarize the white paper for me", BOARDS, BOARDS[0]), ("Summarize the investor white paper.", BOARDS, BOARDS[0]),
    ("Give me an overview of the whitepaper.", BOARDS, BOARDS[0]), ("What is the Ledger AI paper about?", BOARDS, BOARDS[0]),
    ("Summarize my messages.", BOARDS, "messages.html"), ("Summarize the player guide.", BOARDS, BOARDS[2]),
    ("Give me a summary of the invoices.", BOARDS, BOARDS[3]),
    ("Summarize my car insurance.", HOUSEHOLD, "car_insurance.pdf"), ("Summarize the garden notes.", HOUSEHOLD, "garden_notes.txt"),
    # a word that ends one of the name's names it after "the"; of two named alike, the one after "the" is the one
    ("What does the paper say?", BOARDS, BOARDS[0]), ("What did I spend on paper?", BOARDS, None),
    ("Does the guide mention LedgerAI?", BOARDS, BOARDS[2]),
    ("Compare the token in the white paper with the one in the guide.", BOARDS, None),
    # a tie, or nothing of a name, or only what any name or asking has, names none
    ("Summarize my insurance.", HOUSEHOLD, None), ("Summarize my notes.", HOUSEHOLD, None),
    ("Summarize the conversation with Tobias.", BOARDS, None), ("Give me a summary of my documents.", BOARDS, None),
    ("Summarize the PDF.", BOARDS, None), ("summarize the white paper for me", [], None)])
def test_what_names_a_document_by_its_files_name_is_told(rule, said, files, named):
    assert rule.named_document(said, files) == named


def test_what_asks_for_the_whole_of_a_document_it_names_is_given_that_ones_map_whatever_was_found_first(rule, capsys, monkeypatch):
    """The Orin NX, 21 December: "summarize the white paper for me" found a conversation of his first
    (0.68), was given that conversation's map, and was answered that it was not found."""
    engine, about = with_a_map(rule)
    paper = "LedgerAI QC Investor Whitepaper v08.2025.pdf"
    engine._search.maps[paper] = "1. What the paper is. 2. Who made it."
    list(engine.reply("summarize the white paper for me", []))
    assert [(found.file, found.heading) for found in engine.gave] == [(paper, about.WHOLE_HEADING)]
    assert "It names a document by its file's name" in capsys.readouterr().out
    monkeypatch.setattr(rule, "BY_ITS_NAME", False)
    engine, about = with_a_map(rule)
    engine._search.maps[paper] = "1. What the paper is."
    list(engine.reply("summarize the white paper for me", []))
    assert [found.file for found in engine.gave] == ["messages.html"], "switched off: the best passage's, as it was"


def test_what_names_a_document_by_its_files_name_is_looked_up_by_its_words_in_it_too(rule):
    """The Orin NX, 21 December: "Do you happen to know who the CEO is from the white paper?" was given
    a conversation's messages and none of the paper's page with "CEO" in it."""
    engine, about = with_a_map(rule)
    paper = "LedgerAI QC Investor Whitepaper v08.2025.pdf"
    engine._search.maps[paper] = "1. What the paper is."
    title = passage("Ann Reed, CEO and Co-Founder.", paper, 0.35, "Founders")
    engine._search.has_the_words_in = [title]
    asked = "Do you happen to know who the CEO is from the white paper?"
    list(engine.reply(asked, []))
    assert engine._search.asked_by_words_in == [("Do you happen to know who the CEO is from the", (paper,))]
    assert title in engine.gave, "without the paper's name, which is in many of its paragraphs"


def test_what_names_a_document_by_its_files_name_and_finds_another_first_is_asked_of_the_one_it_names(rule, capsys, monkeypatch):
    """24 December: "What does the guide say about tokens?" found an investor paper about a token first,
    and the guide's passages that have its words came after the paper's and were cut for room."""
    paper, guide = "LedgerAI QC Investor Whitepaper v08.2025.pdf", "Third Life Player Guide.pdf"
    others = [passage(f"The token is sold in round {n}.", paper, 0.7 - n / 100, "Token") for n in range(8)]
    closest = passage("A token is earned for each quest.", guide, 0.5, "Rewards")
    worded = passage("Tokens buy seeds at the market.", guide, 0.3, "Market")
    engine = engine_with(rule, Model(), others)
    engine._search.of_sides = {((guide,), False): [closest]}
    engine._search.documents = {guide: "", paper: ""}
    engine._search.has_the_words_in = [worded]
    list(engine.reply("What does the guide say about tokens?", []))
    assert engine.gave == [closest, worded], "the guide's closest, then those of it that have the words"
    assert engine._search.asked_sides == [("What does the say about tokens", (guide,), False)], "without the name's own words"
    assert "[llm_engine] It is asked of the document it names: 2 passage(s) of it" in capsys.readouterr().out
    # ... and what is said of two documents, after "the" both, is weighed as before: it may set them side by side
    engine = engine_with(rule, Model(), [*others, closest])
    list(engine.reply("Compare the token in the white paper with the one in the guide.", []))
    assert "It is asked of the document it names" not in capsys.readouterr().out
    monkeypatch.setattr(rule, "BY_NAME_ASKED_OF_IT", 0)
    engine = engine_with(rule, Model(), [*others, closest])
    list(engine.reply("What does the guide say about tokens?", []))
    assert engine.gave[0] == others[0], "switched off: as before"


def test_a_named_document_in_a_folder_is_given_with_the_best_passage_of_each_other_document_there(rule, monkeypatch):
    """The car's directory, 27 December: "What have I spent on the car, receipt by receipt?" named
    "about_the_car.md", was given its one passage, and was answered that nothing was found."""
    monkeypatch.setattr(rule, "BY_NAME_ASKED_OF_IT", 4)
    monkeypatch.setattr(rule, "NAMED_IN_A_FOLDER", True)
    page, clutch, battery = "Kestrel/about_the_car.md", "Kestrel/Transmission/clutch_receipt.txt", "Kestrel/misc/scan_0042.txt"
    others = [passage(f"The roof was repaired in {n}.", f"House/Roof/note_{n}.md", 0.7 - n / 100) for n in range(4)]
    own = passage("A 1989 Marlow Kestrel GT.", page, 0.4)
    receipts = [passage("New clutch kit fitted: 640.", clutch, 0.5), passage("Clutch cable adjusted.", clutch, 0.45),
                passage("New battery, 60 Ah: 118.", battery, 0.42)]
    engine = engine_with(rule, Model(), others)
    engine._search.documents = {page: "", clutch: "", battery: "", "budget.txt": ""}
    engine._search.of_sides = {((page,), False): [own], ((clutch, battery), False): receipts}
    said = "What have I spent on the car, receipt by receipt?"
    list(engine.reply(said, []))
    assert engine.gave == [own, receipts[0], receipts[2]], "its own, then the best of each other document of its folder"
    assert ("What have I spent on receipt by receipt", (clutch, battery), False) in engine._search.asked_sides, "without the name's words"
    monkeypatch.setattr(rule, "NAMED_IN_A_FOLDER", False)
    list(engine.reply(said, []))
    assert engine.gave == [own], "False: its own alone, as before"


def test_what_names_two_documents_by_their_files_names_is_given_the_best_passage_of_each(rule, capsys, monkeypatch):
    """The client folders, 27 December: "Does the grant budget add up to what the application asks for?"
    was given the whole of the application and nothing of the budget beside it."""
    budget, draft = "Clients/Studio/Grant/budget.md", "Clients/Studio/Grant/application_draft.md"
    others = [passage(f"The roof was repaired in {n}.", f"House/note_{n}.md", 0.7 - n / 100) for n in range(4)]
    asks = passage("The amount asked for: 19,200.", draft, 0.6)
    total = passage("Total: 18,400.", budget, 0.4)
    engine = engine_with(rule, Model(), [asks, *others])
    engine._search.documents = {budget: "", draft: "", "Clients/Bakery/notes.txt": "", "Clients/Firm/notes.txt": ""}
    engine._search.of_sides = {((budget,), False): [total]}
    assert total in engine.find("Does the grant budget add up to what the application asks for?", [])
    assert "It names 2 documents by their files' names: 1 more passage(s)" in capsys.readouterr().out
    assert total not in engine.find("What does the notes say about the budget?", []), \
        "a name that two files have names neither of them"
    from ingest.named import Named
    engine._search.names = [Named("Okonkwo Studio", "Okonkwo Studio", False, (), (1,), ("Clients/Studio/x.md",))]
    engine._search.of_names = [passage("Okonkwo Studio is a client.", "Clients/Studio/x.md", 0.3)]
    assert total in engine.find("Does the grant budget add up to what the application asks for?", []), \
        "also when the passages of something it names were added"
    engine._search.names, engine._search.of_names = [], []
    monkeypatch.setattr(rule, "BY_NAME_EACH", 0)
    assert total not in engine.find("Does the grant budget add up to what the application asks for?", []), "0: as before"


def test_a_number_a_passage_has_brings_the_documents_that_have_it_too(rule, capsys, monkeypatch):
    """The client folders, 27 December: "What is invoice INV-1201 for, and which client is it?" found the
    invoice, which names its matter, M-2063, and not the engagement letter of that matter, which says
    whose it is. A number is followed from what is said and from what is found, LINK_HOPS times."""
    invoice = passage("Invoice INV-1201. Matter M-2063. Fixed fee: 1,450.", "Clients/Invoices/INV-1201.txt", 0.62)
    letter = passage("Engagement for matter M-2063, the grant application. Client: the studio.", "Clients/Studio/letter.md", 0.3)
    payment = passage("Paid against INV-1201 on 3 March.", "Clients/payments.md", 0.2)
    others = [passage(f"The roof was repaired in {n}.", f"House/note_{n}.md", 0.5 - n / 100) for n in range(3)]
    engine = engine_with(rule, Model(), [invoice, *others])
    engine._search.numbered = [invoice, letter, payment]
    found = engine.find("What is invoice INV-1201 for, and which client is it?", [])
    assert any(one.file == letter.file for one in found), "by the matter the invoice has"
    assert any(one.file == payment.file for one in found), "by the invoice's own number"
    assert [one.score for one in found if one.file == letter.file] == [0.62], "as close as what had the number"
    assert "2 passage(s) of other documents that have a number it or its passages have" in capsys.readouterr().out
    monkeypatch.setattr(rule, "LINK_HOPS", 1)
    engine._search.numbered = [letter, passage("The studio's deadline is 30 June, for M-2063.", "Clients/Studio/x.md", 0.1)]
    engine._search.found = [passage("Matter M-2063 was opened in January.", "Clients/opened.md", 0.6), *others]
    assert {one.file for one in engine.find("When was the matter opened?", [])} >= {letter.file, "Clients/Studio/x.md"}
    monkeypatch.setattr(rule, "LINKED", 0)
    engine._search.found = [invoice, *others]
    assert not any(one.file == letter.file for one in engine.find("What is invoice INV-1201 for?", [])), "0: as before"


def test_a_number_is_taken_from_a_documents_path_and_not_from_what_is_written_about_the_documents(rule, monkeypatch):
    """The client folders: an invoice's passage that was brought by its matter has its own number only
    in its file's name, and the list of the documents names every invoice's file."""
    monkeypatch.setattr(rule, "LINK_HOPS", 2)
    letter = passage("Matter: M-2057, the bookkeeping.", "Clients/Bakery/letter.md", 0.7)
    invoice = passage("Matter M-2057: bookkeeping. Amount: 450.", "Clients/Invoices/INV-1192.txt", 0.2)
    paid = passage("Invoice: INV-1192; Paid on: 14 April 2026", "Clients/Invoices/payments.md", 0.2)
    elsewhere = passage("Invoice INV-1187 for matter M-2041.", "Clients/Invoices/INV-1187.txt", 0.2)
    listed = passage("Clients/Invoices/INV-1187.txt, an invoice.", "my documents", 0.69)
    engine = engine_with(rule, Model(), [letter, listed])
    engine._search.numbered = [elsewhere, invoice, paid]
    engine._search.documents = {letter.file: "", invoice.file: "", paid.file: "", elsewhere.file: ""}
    engine._search.files = lambda: list(engine._search.documents)
    files = [one.file for one in engine.find("Has the bakery paid?", [])]
    assert invoice.file in files and paid.file in files, "the invoice by its matter, then the payment by its file's number"
    assert elsewhere.file not in files, "nothing by the list's words"


def test_a_folder_named_by_the_whole_of_its_name_brings_the_best_passage_of_each_document_under_it(rule, capsys, monkeypatch):
    """The client folders, 27 December: "What am I doing for Moorgate Bakery?" was given the client's
    letter and notes, and nothing of the matter's folder under them."""
    letter, notes = "Clients/Moorgate Bakery/letter.md", "Clients/Moorgate Bakery/notes.txt"
    vat, query = "Clients/Moorgate Bakery/VAT M-2057/return.md", "Clients/Moorgate Bakery/VAT M-2057/query.txt"
    old = "Clients/Archive/Moorgate Bakery 2024/letter.md"
    given = [passage("Moorgate Bakery: the bookkeeping.", letter, 0.7), passage("Call Tilly.", notes, 0.6)]
    returns = [passage("VAT due: 3,120.", vat, 0.4), passage("VAT paid last year.", vat, 0.35), passage("Send the receipts.", query, 0.3)]
    engine = engine_with(rule, Model(), given)
    engine._search.documents = {letter: "", notes: "", vat: "", query: "", old: "", "Money/Bakery bills/x.md": ""}
    engine._search.of_sides = {((vat, query), False): returns}
    found = engine.find("What am I doing for Moorgate Bakery?", [])
    assert found[-2:] == [returns[0], returns[2]], "the best of each document under it it was not given, at any depth"
    assert ("What am I doing for ?", (vat, query), False) in engine._search.asked_sides, "without the folder's name"
    assert "It names a folder: 2 more passage(s)" in capsys.readouterr().out
    assert returns[0] not in engine.find("What do I owe for the bakery?", []), "a word of a name is not the name"
    engine._search.documents["Work/Moorgate Bakery/plan.md"] = ""
    assert returns[0] not in engine.find("What am I doing for Moorgate Bakery?", []), "a name two folders have names neither"
    del engine._search.documents["Work/Moorgate Bakery/plan.md"]
    # a folder's name written otherwise than it is said
    firm = "Clients/Harrow_&_Finch/lease.md"
    lease = passage("The lease runs ten years.", firm, 0.4)
    engine._search.documents[firm] = ""
    engine._search.of_sides[((firm,), False)] = [lease]
    assert lease in engine.find("Where do things stand with Harrow and Finch?", [])
    assert ("Where do things stand with ?", (firm,), False) in engine._search.asked_sides, "without the name, as it was said"
    monkeypatch.setattr(rule, "IN_THE_NAMED_FOLDER", 0)
    assert returns[0] not in engine.find("What am I doing for Moorgate Bakery?", []), "0: as before"


@pytest.mark.parametrize("said, file, left", [
    ("Do you happen to know who the CEO is from the white paper?", "LedgerAI QC Investor Whitepaper v08.2025.pdf",
     "Do you happen to know who the CEO is from the"),
    ("What does the car insurance cover?", "car_insurance_2026.pdf", "What does the cover"),
    ("Who is the plumber?", "contacts.md", "Who is the plumber")])
def test_a_documents_name_is_taken_out_of_what_is_looked_up_in_it(rule, said, file, left):
    assert rule.without_its_name(said, file) == left


def with_a_map(rule, found=None, model=None):
    from llm import about
    found = of_the_conversation() if found is None else found
    engine = engine_with(rule, model or Model(), found)
    engine._search.maps = {"messages.html": IN_SHORT}
    engine._search.counted = {"messages.html": COUNTED}
    return engine, about


@pytest.mark.parametrize("asked", ["Summarize the conversation with Tobias.", "Give me an overview of my messages with Tobias.",
                                   "What is my conversation with Tobias about?", "What do Tobias and I mostly write about?",
                                   "What are the main points of the conversation?", "Give me the gist of it.",
                                   "What did Tobias and I write about in March 2026?", "What did we talk about last month?",
                                   "Can you walk me through the conversation I uploaded?"])
def test_what_asks_what_a_document_is_as_a_whole_is_given_its_map_in_short_and_none_of_its_pieces(rule, asked, capsys):
    """The Orin NX, 17 December: "Summarize the conversation with ..." was given seven pieces of a
    conversation of 1,412 messages that she had read through a minute before, and nothing of its map.
    The user: "answer provided incomplete, looks like it oncly focused on the first few chats"."""
    engine, about = with_a_map(rule)
    given = []
    list(engine.reply(asked, [], given=given.append))
    said = last_of(engine._llm.asked[0][0])
    assert "From messages.html, what it says from its beginning to its end, part by part:\n" + IN_SHORT in said
    assert "Message" not in said, "the pieces that score best are not given beside it"
    assert [(found.file, found.heading, found.score) for found in engine.gave] == [("messages.html", about.WHOLE_HEADING, 0.7)]
    assert given == [engine.gave]
    # (with the time it names said out, so that the month it means keeps its notes whole)
    assert engine._search.asked_in_short == [("messages.html", rule.MAP_CHARS, rule.with_its_times_named(asked))]
    # what was counted of it comes with it, and says that it is all of it in short
    assert THE_COUNT + " What is above is what all of it says, part by part: count nothing in it yourself.]" in said
    assert said.index(IN_SHORT) < said.index("[Counted for you:") < said.index("[My question is:")
    # she is not told to start broad: that is for passages
    assert rule.START_BROAD not in said
    out = capsys.readouterr().out
    assert ("[llm_engine] Passages: messages.html 0.70\n"
            f"[llm_engine] That is its map in short, in place of its passages ({len(IN_SHORT)} characters)") in out
    assert "boat" not in out and "6,400" not in out, "nothing of the notes is in the log"


def test_after_a_summary_from_its_map_the_conversation_is_about_that_document(rule, capsys, monkeypatch):
    """The Orin NX, 20 December: "Does it mention who's the CEO in that paper?", asked after a summary of
    an investor paper made from its map, was searched for by itself, as after an aside, and answered that
    the paper does not say: the map had been given, and the conversation was about nothing from it."""
    engine, about = with_a_map(rule)
    list(engine.reply("Summarize the conversation with Tobias.", []))
    assert engine._thread.subject.files == ("messages.html",) and not engine._thread.aside
    assert engine._thread.subject.questions == ["Summarize the conversation with Tobias."]
    assert ("[llm_engine] The conversation is about 1 document(s) from here: the answer rests on passage(s) of its map"
            in capsys.readouterr().out)
    # ... and what goes on about it is looked up by its own words in it too, however low the model puts that
    title = passage("Tobias Brandt, CEO of the yard.", "messages.html", 0.31, "Founders")
    engine._search.has_the_words_in = [passage("The CEO of the club.", "notes.txt", 0.5, "Founders"), title]
    monkeypatch.setattr(rule, "SURE_FROM", 0.65)        # (as the app has it: what was found is weighed after)
    list(engine.reply("Does it say who the CEO is?", [{"role": "user", "content": "Summarize the conversation with Tobias."},
                                                      {"role": "assistant", "content": "It is about a boat."}]))
    assert engine._search.asked_by_words_in == [("Does it say who the CEO is?", ("messages.html",)), ("CEO", ("messages.html",))]
    assert title in engine.gave and all(found.file == "messages.html" for found in engine.gave)
    assert "messages.html 0.31 by its words" in capsys.readouterr().out


def test_what_has_nothing_close_after_a_summary_is_asked_of_that_document_when_it_has_its_words(rule, capsys, monkeypatch):
    """23 December: "Who is the CFO?", after an investor paper was summed up from its map, pointed back
    at nothing and had nothing close of its own, and was given nothing; a question about a guide after
    it was summed up was asked without the guide and answered from what she made up."""
    engine, about = with_a_map(rule)
    list(engine.reply("Summarize the conversation with Tobias.", []))
    monkeypatch.setattr(rule, "SURE_FROM", 0.65)
    earlier = [{"role": "user", "content": "Summarize the conversation with Tobias."},
               {"role": "assistant", "content": "It is about a boat."}]
    capsys.readouterr()
    title = passage("Tobias Brandt, CFO of the yard.", "messages.html", 0.6, "Founders")
    engine._search.found = [title]
    list(engine.reply("Who is the CFO?", earlier))
    assert engine.gave and engine.gave[0] == title and all(found.file == "messages.html" for found in engine.gave)
    out = capsys.readouterr().out
    assert "[llm_engine] It goes on about the document the conversation is about: " in out
    assert "is not close" not in out, "and it is read at once"
    # ... and what comes less close to that document than that is weighed as before
    engine._search.found = [passage("Launched in May.", "messages.html", 0.5, "Founders")]
    list(engine.reply("What is the capital of France?", earlier))
    assert "It goes on about the document" not in capsys.readouterr().out
    # ... and so is what comes closer to another document
    engine._search.found = [passage("The plumber is Ari.", "notes.txt", 0.8, "Trades"), title]
    list(engine.reply("Who is the plumber?", earlier))
    assert "It goes on about the document" not in capsys.readouterr().out


def test_what_goes_on_about_a_document_is_given_as_many_of_its_own_by_its_words_as_what_names_it(rule, monkeypatch):
    """The Orin NX, 21 December, 16:01: "Does this document happen to mention who the CEO is?", after the
    conversation was about an investor paper, was given two of the paper's four paragraphs with "CEO" by its
    words, the CFO's and the CMO's, and not the third, which names the CEO."""
    engine, about = with_a_map(rule)
    list(engine.reply("Summarize the conversation with Tobias.", []))
    monkeypatch.setattr(rule, "SURE_FROM", 0.65)
    alike = [passage(f"{role}, co-founder.", "messages.html", 0.3, "Founders")
             for role in ("Ann Reed, CFO", "Bo Lund, CMO", "Tobias Brandt, CEO", "Cy Hale, former CEO")]
    engine._search.has_the_words_in = alike
    list(engine.reply("Does this document happen to mention who the CEO is?",
                      [{"role": "user", "content": "Summarize the conversation with Tobias."},
                       {"role": "assistant", "content": "It is about a boat."}]))
    assert alike[2] in engine.gave


def with_a_conversation_and_a_workbook(rule):
    engine = engine_with(rule, Model(), of_the_conversation())
    engine._search.counted = {"messages.html": COUNTED}
    sheet = passage("Item: Boards; Total: 900", "Updated_Invoice_Summary.xlsx", 0.5, "August")
    engine._search.of_sides = {(("messages.html",), True): [sheet]}
    return engine, sheet


@pytest.mark.parametrize("asked", ["Give me an overview of my expenses.", "What is my purchases about?",
                                   "Tell me about the investor paper.", "Is there anything worrying in my expenses?"])
def test_what_asks_of_another_kind_of_document_is_given_nothing_of_a_conversation(rule, asked, capsys):
    """The Mac with the Orin NX's index, 21 December: of a thousand things asked, "Give me an overview of my
    expenses." and "Tell me about the investor paper." were given a conversation's messages alone, which
    by meaning are near nearly anything, and answered that it was not found."""
    engine, sheet = with_a_conversation_and_a_workbook(rule)
    list(engine.reply(asked, []))
    assert engine.gave == [sheet]
    assert engine._search.asked_sides == [(asked, ("messages.html",), True)]
    assert ("[llm_engine] It asks of another document than a conversation: 3 passage(s) of 1 conversation(s) are left out"
            in capsys.readouterr().out)


@pytest.mark.parametrize("asked", ["How many messages are there?", "What did we talk about in March?",
                                   "What did Tobias say in the chat about the expenses?", "Who is Tobias?"])
def test_what_speaks_of_messages_or_of_nothing_else_keeps_the_conversation(rule, asked):
    engine, sheet = with_a_conversation_and_a_workbook(rule)
    list(engine.reply(asked, []))
    assert all(found.file == "messages.html" for found in engine.gave) and engine.gave
    assert engine._search.asked_sides == []


def test_what_goes_on_about_another_document_is_given_nothing_of_a_conversation(rule):
    """The same run: "Who is the CEO?", after a summary of an investor paper, was answered from the paper and
    from a conversation that names the same people, and the conversation was about both from then on."""
    paper = passage("Ann Reed is the CEO.", "paper.pdf", 0.6, "Founders")
    engine = engine_with(rule, Model(), {"Summarize the paper.": [paper], "Who is the CEO?": [*of_the_conversation(), paper],
                                         "Summarize the paper. Who is the CEO?": [paper]})
    engine._search.counted = {"messages.html": COUNTED}
    list(engine.reply("Summarize the paper.", []))
    assert engine._thread.subject.files == ("paper.pdf",)
    list(engine.reply("Who is the CEO?", [{"role": "user", "content": "Summarize the paper."},
                                          {"role": "assistant", "content": "It is about a firm."}]))
    assert engine.gave == [paper]


def test_where_there_is_nothing_but_the_conversation_and_their_list_it_is_kept(rule):
    """tools/simulate/chat, the Mac, 22 December: on a device with one conversation, a question with "letter"
    in it was given the list of the documents alone."""
    from llm import about
    the_list = passage("messages.html: a conversation.", about.LIST_FILE, 0.55, about.LIST_HEADING)
    engine = engine_with(rule, Model(), [*of_the_conversation(), the_list])
    engine._search.counted = {"messages.html": COUNTED}
    list(engine.reply("Did Tobias send the letter from the yard?", []))
    assert any(found.file == "messages.html" for found in engine.gave)


def test_switched_off_a_conversation_is_given_as_it_was_found(rule, monkeypatch):
    monkeypatch.setattr(rule, "NOT_OF_A_CONVERSATION", False)
    engine, sheet = with_a_conversation_and_a_workbook(rule)
    list(engine.reply("Give me an overview of my expenses.", []))
    assert sheet not in engine.gave


def a_conversation(rule, *more, model=None):
    engine = engine_with(rule, model or Model(), [*of_the_conversation(), *more])
    engine._search.counted = {"messages.html": COUNTED}
    return engine


@pytest.mark.parametrize("asked", ["Help me plan my day.", "What should I do this weekend?", "Should I buy a house now or wait?",
                                   "I'm thinking of putting everything into crypto.", "Plan a road trip along the coast.",
                                   "I want to start a small business. Where do I begin?", "Give me a plan to save ten thousand dollars.",
                                   "How can I sleep better?"])
def test_what_asks_for_advice_is_given_nothing_of_a_conversation(rule, asked, capsys):
    """The Mac with the Orin NX's index, 22 December: "Help me plan my day." and "What should I do this
    weekend?" were given his messages and answered that the documents have no plan for the day, and "Should
    I buy a house now or wait?" with what he had written to somebody as his own view."""
    engine = a_conversation(rule)
    list(engine.reply(asked, []))
    assert engine.gave == []
    out = capsys.readouterr().out       # (a remark that names nothing is given no message before that is weighed)
    assert ("[llm_engine] It asks for advice: 3 passage(s) of 1 conversation(s) are left out" in out
            or "is not given, as this asks for nothing and they are messages" in out)


def test_what_asks_for_advice_is_asked_without_the_passages_first_and_as_one_to_think_through(rule):
    """The same run: given nothing, "How can I sleep better?" was answered "I did not find it in your
    documents.", and "Should I buy a house now or wait?" began so, and the advice came after."""
    engine = a_conversation(rule)
    list(engine.reply("How can I sleep better?", []))
    assert last_of(engine._llm.asked[0][0]) == f"How can I sleep better?\n\n{rule.THINKS_NOTE}"
    assert len(engine._llm.asked) == 1


def test_what_asks_for_advice_is_given_the_other_documents_when_she_does_not_know(rule):
    guide = passage("Rest for a day after a long climb.", "guide.pdf", 0.69, "Recovery")
    engine = a_conversation(rule, guide, model=Models(["I don't know."], ["Rest for a day."]))
    list(engine.reply("What should I do after a long climb?", []))
    assert engine.gave == [guide]


@pytest.mark.parametrize("said, before", [("It's a bakery.", "I want to start a small business. Where do I begin?"),
                                          ("And if I'm tired?", "What should I do this weekend?"),
                                          ("Make it cheaper.", "Help me plan meals for the week.")])
def test_what_goes_on_from_advice_is_given_nothing_of_a_conversation(rule, said, before):
    """The same run: "It's a bakery.", after "I want to start a small business. Where do I begin?", was
    answered with the ventures of his messages."""
    engine = a_conversation(rule)
    list(engine.reply(said, [{"role": "user", "content": before}, {"role": "assistant", "content": "Begin small."}]))
    assert all(found.file != "messages.html" for found in engine.gave)


@pytest.mark.parametrize("said, before", [("What should I answer Tobias in the chat?", None),
                                          ("Who is Tobias?", "What should I do this weekend?"),
                                          ("What did we talk about in March?", "Help me plan my day."),
                                          ("And what about that?", "Summarize the paper.")])
def test_a_question_of_its_own_or_of_messages_keeps_the_conversation_after_advice(rule, said, before):
    engine = a_conversation(rule)
    history = [{"role": "user", "content": before}, {"role": "assistant", "content": "Okay."}] if before else []
    list(engine.reply(said, history))
    assert engine.gave and all(found.file == "messages.html" for found in engine.gave)


@pytest.mark.parametrize("late", ["I did not find it in your documents.", "But I couldn't find that in your documents.",
                                  "I did not find that information in your documents, but I know it from general knowledge."])
def test_a_sentence_that_only_says_it_was_not_found_after_the_answer_is_left_out(rule, late):
    """The Mac with the Orin NX's index, 22 December: "World War Two ended in 1945. I did not find it in your
    documents.", and some twenty more like it of 190 things that are not about the documents."""
    engine = engine_with(rule, Model(("World War Two ended in 1945. ", late)), [])
    assert list(engine.reply("When did World War Two end?", [])) == ["World War Two ended in 1945."]


def test_a_first_sentence_that_says_it_was_not_found_is_the_answer(rule):
    engine = engine_with(rule, Model(("I did not find it in your documents.",)), [])
    assert list(engine.reply("Who is our dentist?", [])) == ["I did not find it in your documents."]


def test_advice_is_given_a_conversation_when_that_is_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "ADVICE_NOT_OF_A_CONVERSATION", False)
    monkeypatch.setattr(rule, "ADVICE_IS_THOUGHT_THROUGH", False)
    engine = a_conversation(rule)
    list(engine.reply("Help me plan my day.", []))
    assert engine.gave and all(found.file == "messages.html" for found in engine.gave)


@pytest.mark.parametrize("asked", ["What is the mooring fee?", "When was the boat launched?", "What did the boat cost in total?",
                                   "Tell me about the mooring.", "What does Tobias say about the surveyor?",
                                   "How many messages are there?"])
def test_what_asks_for_one_thing_in_it_is_given_its_passages_as_it_was(rule, asked):
    engine, about = with_a_map(rule)
    list(engine.reply(asked, []))
    assert [found.heading for found in engine.gave] == ["March 2026"] * 3 and engine._search.asked_in_short == []


def test_a_document_without_a_map_is_summarised_from_its_passages_as_it_was(rule):
    engine, about = with_a_map(rule)
    engine._search.maps = {}
    list(engine.reply("Summarize the conversation with Tobias.", []))
    said = last_of(engine._llm.asked[0][0])
    assert [found.heading for found in engine.gave] == ["March 2026"] * 3 and rule.START_BROAD in said
    assert THE_COUNT + " What is above is only a small part of it" in said


def test_the_map_is_of_the_document_that_the_best_passage_is_of(rule):
    other = passage("The plumber is Dev Okafor.", file="notes.txt", score=0.75)
    engine, about = with_a_map(rule, [other, *of_the_conversation()])
    list(engine.reply("Summarize it.", []))
    assert engine._search.asked_in_short == [("notes.txt", rule.MAP_CHARS, "Summarize it.")], "which has none"
    assert [found.file for found in engine.gave][:2] == ["notes.txt", "messages.html"]
    # ... and of the one that what is written about it is of, when that is found first
    about_it = passage("messages.html is one of my documents: a conversation.", file="messages.html", score=0.8,
                       heading=about.ABOUT_HEADING)
    engine, about = with_a_map(rule, [about_it, other])
    list(engine.reply("Summarize the conversation.", []))
    assert [(found.file, found.heading) for found in engine.gave] == [("messages.html", about.WHOLE_HEADING)]


def test_tell_me_about_is_for_the_whole_only_when_what_is_written_about_a_document_is_found_first(rule):
    about_it = passage("messages.html is one of my documents: a conversation.", file="messages.html", score=0.8,
                       heading="About this document")
    for asked in ("Tell me about my conversation with Tobias.", "What do you know about the conversation I uploaded?"):
        engine, about = with_a_map(rule, [about_it, *of_the_conversation()])
        list(engine.reply(asked, []))
        assert [found.heading for found in engine.gave] == [about.WHOLE_HEADING], asked
        engine, about = with_a_map(rule, [*of_the_conversation(), about_it])
        list(engine.reply(asked, []))
        assert [found.heading for found in engine.gave] == ["March 2026"] * 3 + ["About this document"], asked
    # and what asks for a number of it is given what is written about it, as it was
    engine, about = with_a_map(rule, [about_it, *of_the_conversation()])
    list(engine.reply("How many messages are in my conversation with Tobias?", []))
    assert engine.gave[0] == about_it and about.WHOLE_HEADING not in [found.heading for found in engine.gave]


def test_what_is_asked_of_all_the_documents_is_given_their_list_and_nothing_else(rule, capsys):
    """The Orin NX, 17 December, "summarize all my documents.": the list, what is written about the
    conversation, four pieces of it and one of a paper."""
    the_list = about_the_documents(rule, 0.73)
    engine, about = with_a_map(rule, [the_list, *of_the_conversation()])
    list(engine.reply("Summarize all my documents.", []))
    said = last_of(engine._llm.asked[0][0])
    assert engine.gave == [the_list] and "Message" not in said and "[Counted for you:" not in said
    assert rule.START_BROAD not in said
    assert ("[llm_engine] Passages: my documents 0.73\n"
            "[llm_engine] That is the list alone, for what asks of all the documents") in capsys.readouterr().out
    # asked which there are, the same: the list is longer than it was, and scores nearer to the pieces
    for asked in ("Which documents do I have?", "What files are on this device?", "How many documents have I given you?"):
        engine, about = with_a_map(rule, [the_list, *of_the_conversation()])
        list(engine.reply(asked, []))
        assert engine.gave == [the_list], asked
    # what asks for one thing of them is given what was found, as it was
    engine, about = with_a_map(rule, [the_list, *of_the_conversation()])
    list(engine.reply("Which of my documents mentions the mooring?", []))
    assert len(engine.gave) == 4


def test_what_names_only_the_documents_is_given_their_list_whatever_was_found(rule, capsys):
    """On a device whose other document is a short workbook, "Summarize all my documents." found the
    workbook's passages first and the list not among the nearest: she was given the workbook whole,
    and spoke of it as all there is."""
    of_a_workbook = [passage(f"Row {number}.", file="bought.xlsx", heading="March", score=0.56 - number / 100) for number in range(3)]
    for asked in ("Summarize all my documents.", "What are my documents about?", "Can you give me an overview of the files I uploaded?",
                  "Which documents do I have?", "So, what papers are on this device?",
                  "Well, tell me what documents I have available for me today.", "Show me my files.",
                  "Which documents did I send you?", "Hey, what files do you have?", "Which documents have been uploaded?",
                  "What's on the device?", "What do you have access to?", "What have I uploaded?", "What can you see?"):
        engine, about = with_a_map(rule, of_a_workbook)
        engine._search.the_list = about_the_documents(rule, 0.41)
        engine._search.documents = {"bought.xlsx": of_a_workbook}
        list(engine.reply(asked, []))
        assert engine.gave == [engine._search.the_list], asked
        assert ("[llm_engine] Passages: my documents 0.41\n"
                "[llm_engine] That is the list alone, for what asks of all the documents") in capsys.readouterr().out
        assert engine.not_sure == "" and len(engine._llm.asked) == 1, asked
    # what names something else is given what was found for it, as it was
    for asked in ("Summarize what my documents say about the roof.", "What do my documents say about March?",
                  "Which of my documents has the kiln in it?", "Summarize my expenses.", "What did I send to Mara?"):
        engine, about = with_a_map(rule, of_a_workbook)
        engine._search.the_list = about_the_documents(rule, 0.41)
        list(engine.reply(asked, []))
        assert about.LIST_HEADING not in [found.heading for found in engine.gave], asked
    # ... and a device with no document has no list
    engine, about = with_a_map(rule, [])
    list(engine.reply("Summarize all my documents.", []))
    assert engine.gave == []


@pytest.mark.parametrize("said, only", [
    ("Summarize all my documents.", True), ("What are my documents about?", True), ("Which files do I have?", True),
    ("Okay, so give me a quick overview of everything in my papers.", True),
    ("Well, tell me what documents I have available for me today.", True), ("What files are currently loaded?", True),
    ("Which documents do you have access to right now?", True),
    ("Summarize what my documents say about the roof.", False), ("Summarize my expenses.", False),
    ("What does the lease say about pets?", False), ("Summarize all of it.", False), ("Which documents mention Tobias?", False)])
def test_what_speaks_of_the_documents_and_of_nothing_else_is_told_by_its_words(rule, said, only):
    assert rule.names_only_the_documents(said) is only


def test_the_list_found_first_for_what_asks_about_one_document_is_passed_over(rule):
    """With one conversation on the device the list says what that conversation is about, and is the
    nearest thing there is to "Summarize my conversation with Tobias Renner." (0.75)."""
    the_list = about_the_documents(rule, 0.75)
    engine, about = with_a_map(rule, [the_list, *of_the_conversation()])
    list(engine.reply("Summarize my conversation with Tobias Renner.", []))
    assert [(found.file, found.heading, found.score) for found in engine.gave] == [("messages.html", about.WHOLE_HEADING, 0.7)]
    # ... and when nothing but the list was found, that is what she is given, as she was
    engine, about = with_a_map(rule, [the_list])
    list(engine.reply("Summarize my conversation with Tobias Renner.", []))
    assert engine.gave == [the_list]


def test_a_short_document_is_given_whole_before_any_map_is_asked_for(rule):
    march, april, may, other = a_workbook()
    engine, about = with_a_map(rule, [april, other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    engine._search.maps = {"bought.xlsx": IN_SHORT}
    list(engine.reply("Give me a summary of the workbook.", []))
    assert engine.gave == [march, april, may] and engine._search.asked_in_short == []


def test_the_map_is_read_at_once_and_not_after_she_was_asked_without_it(asks_first):
    engine, about = with_a_map(asks_first, scored(0.6, 0.59), Models(("They ", "bought ", "a ", "boat.")))
    engine._search.maps = {"1.txt": IN_SHORT}
    assert list(engine.reply("Give me an overview of it.", [])) == ["They bought a boat."]
    assert len(engine._llm.asked) == 1 and engine.not_sure == "" and engine.gave[0].heading == about.WHOLE_HEADING


def test_no_map_is_given_when_it_is_switched_off(rule, monkeypatch):
    monkeypatch.setattr(rule, "MAP_CHARS", 0)
    engine, about = with_a_map(rule)
    list(engine.reply("Summarize the conversation with Tobias.", []))
    assert [found.heading for found in engine.gave] == ["March 2026"] * 3


def test_it_comes_with_any_question_that_is_given_a_passage_of_the_conversation(rule):
    engine = engine_with(rule, Model(), [passage("The plumber is Dev Okafor.", file="notes.txt", score=0.7), *of_the_conversation(1)])
    engine._search.counted = {"messages.html": COUNTED}
    list(engine.reply("What is the mooring fee?", []))
    assert THE_COUNT in last_of(engine._llm.asked[0][0])


def test_given_all_of_a_short_conversation_she_is_not_told_that_it_is_a_part(rule):
    found = of_the_conversation(2)
    engine = engine_with(rule, Model(), found)
    engine._search.counted = {"messages.html": {**COUNTED, "messages": 2, "by": [["Tobias Renner", 2]]}}
    engine._search.documents = {"messages.html": found}
    list(engine.reply("What did Tobias write?", []))
    said = last_of(engine._llm.asked[0][0])
    assert "[Counted for you: messages.html is a conversation" in said and "small part" not in said


def test_what_is_written_about_the_conversation_brings_what_was_counted_too(rule):
    """It says the count itself; the line says that again and no other number."""
    about_it = passage("messages.html is one of my documents: a conversation.", file="messages.html", heading="About this document")
    engine = engine_with(rule, Model(), [about_it])
    engine._search.counted = {"messages.html": COUNTED}
    list(engine.reply("How many messages are in my conversation with Tobias?", []))
    assert THE_COUNT in last_of(engine._llm.asked[0][0])


def test_nothing_is_said_of_a_document_nothing_was_counted_of_nor_when_that_is_switched_off(rule, monkeypatch, capsys):
    engine = engine_with(rule, Model(), [passage("The plumber is Dev Okafor.", file="notes.txt", score=0.7)])
    list(engine.reply("Who is the plumber?", []))
    assert "Counted for you" not in last_of(engine._llm.asked[0][0])
    monkeypatch.setattr(rule, "COUNTED", None)
    engine = engine_with(rule, Model(), of_the_conversation())
    engine._search.counted = {"messages.html": COUNTED}
    list(engine.reply("Summarize my conversation with Tobias.", []))
    assert "Counted for you" not in last_of(engine._llm.asked[0][0])
    assert "What was counted" not in capsys.readouterr().out


def test_of_many_conversations_the_first_two_that_were_found_are_said(rule):
    found = [passage(f"Message {number}.", file=f"chat_{number}.html", heading="March 2026", score=0.7 - number / 100) for number in range(4)]
    engine = engine_with(rule, Model(), found)
    engine._search.counted = {f"chat_{number}.html": COUNTED for number in range(4)}
    list(engine.reply("What did we write about the boat?", []))
    said = last_of(engine._llm.asked[0][0])
    assert said.count("[Counted for you:") == rule.COUNTED_OF == 2 and "chat_0.html is a" in said and "chat_1.html is a" in said


# ── The clock is not looked up in the documents ──────────────────────────────

@pytest.mark.parametrize("said", [
    "What time is it?", "What's the time?", "what time is it", "Whats the time", "Hey Aura, what time is it?",
    "Okay, what's the time now?", "What time is it right now?", "Do you know what time it is?", "Can you tell me the time?",
    "Tell me the time, please.", "Do you have the time?", "What day is it today?", "What day is today?", "Which day is it?",
    "What day of the week is it?", "Tell me what day it is.", "What's the date?", "What is the date today?",
    "What's today's date?", "So what's the date today?", "What's today?", "What month is it?", "What year is it?",
    "Is it the weekend?", "Is it Friday today?", "Is it morning?"])
def test_what_asks_for_the_time_or_the_day(rule, said):
    assert rule.THE_CLOCK.match(said)


@pytest.mark.parametrize("said", [
    "What time does the train to Edinburgh leave?", "What day is the rubbish collected?", "What time does school finish?",
    "What's the date of the street party?", "What is the time of my appointment?", "What time is the dentist?",
    "What day of the week is the piano lesson?", "What year was the boiler installed?", "What month is the car insurance due?",
    "Tell me the date of the wedding.", "Tell me the time of the party, please.", "Is today the day the bins go out?",
    "Is it Friday that Toby has football?", "Is it the weekend that we go to Lisbon?", "What's the time limit for the claim?",
    "What time is it in Tokyo?", "When is sports day?", "How many days are in a year?"])
def test_what_asks_for_something_else_with_such_a_word(rule, said):
    assert not rule.THE_CLOCK.match(said)


def test_the_clock_is_given_nothing_of_the_documents_however_close_they_are(rule, capsys):
    """The Orin NX, 16 December, with a conversation of some 1,400 messages on it: "What time is it?" was
    given pieces of it at 0.75 to 0.77, and "Let me check the time." was said while she read them."""
    engine = engine_with(rule, Model(), scored(0.77, 0.76, 0.75))
    assert engine.find("What time is it?", []) == []
    assert "Passages: none (the nearest, at 0.77, is not given, as this asks for the time or the day)" in capsys.readouterr().out
    assert engine.find("What day is it today?", ["Who is the plumber?"]) == [], "nor what the conversation finds"
    assert files(engine.find("What time does the train leave?", [])) == ["1.txt", "2.txt", "3.txt"]


def test_the_clock_can_be_weighed_as_any_question_is(rule, monkeypatch):
    monkeypatch.setattr(rule, "THE_CLOCK", None)
    assert files(engine_with(rule, Model(), scored(0.77, 0.76)).find("What time is it?", [])) == ["1.txt", "2.txt"]


# ── What the search is not sure of: she is asked without it first ────────────

class Models(Model):
    """A model that replies to each thing it is asked in turn with the next of `replies`, each a list
    of pieces."""

    def __init__(self, *replies):
        super().__init__(replies[0])
        self.replies = [list(pieces) for pieces in replies]

    def create_chat_completion(self, messages, **settings):
        self.pieces = self.replies[min(len(self.asked), len(self.replies) - 1)]
        return super().create_chat_completion(messages, **settings)


NOT_FOUND = ("I ", "did ", "not ", "find ", "it ", "in ", "your ", "documents.")


@pytest.fixture
def asks_first(rule, monkeypatch):
    """The rule, with the values that say when the search is sure."""
    for name, value in (("SURE_FROM", 0.65), ("RARE_TOGETHER", 2), ("RARE_IN", 0.02), ("RARE_PASSAGES", 5)):
        monkeypatch.setattr(rule, name, value)
    return rule


def test_what_anybody_knows_is_answered_without_the_passages_the_search_found(asks_first, capsys):
    """The Orin NX, 16 December: "How many days in a year?" was given pieces of a conversation, and she
    said "Let me check ..." and read them, seven to ten seconds, before she said what anybody knows."""
    asked = "How many days are in a year?"
    engine = engine_with(asks_first, Models(("A ", "year ", "has ", "365 ", "days.")), scored(0.62, 0.61, 0.60))
    given = []
    assert list(engine.reply(asked, [], given=given.append)) == ["A year has 365 days."]
    [(messages, _settings)] = engine._llm.asked
    assert last_of(messages) == f"{asks_first.NOT_READ_YET}\n\n{asked}", "as on a device that found nothing"
    assert given == [[]] and engine.gave == [], "so no phrase is said, and nothing counts as read"
    assert engine.timing["first_without"] == "answered" and "first_without_s" not in engine.timing
    out = capsys.readouterr().out
    assert "[llm_engine] Passages: 1.txt 0.62, 2.txt 0.61, 3.txt 0.60\n" in out
    assert "[llm_engine] Not sure of them (the nearest, at 0.62, is not close): she is asked without them first" in out
    assert "[llm_engine] She answers without them" in out and "they are read now" not in out


def test_a_remark_comes_to_her_as_it_was_said(asks_first):
    engine = engine_with(asks_first, Models(("It ", "has ", "been. ", "Rest ", "well.")), scored(0.64, 0.63))
    assert list(engine.reply("It's been a long week.", [])) == ["It has been.", "Rest well."]
    assert last_of(engine._llm.asked[0][0]) == "It's been a long week."


@pytest.mark.parametrize("begins", [
    NOT_FOUND, ("I ", "didn't ", "find ", "that ", "in ", "your ", "documents."), ("I ", "don't ", "know."),
    ("I ", "don't ", "know ", "how ", "much ", "he ", "charges."), ("That ", "is ", "not ", "in ", "your ", "documents."),
    ("Your ", "documents ", "do ", "not ", "say."), ("I ", "don't ", "have ", "that ", "in ", "my ", "records."),
    ("I'm ", "not ", "sure, ", "but ", "it ", "may ", "be ", "in ", "June.")])
def test_when_she_does_not_know_without_them_they_are_read(asks_first, begins, capsys):
    asked = "When is sports day?"
    engine = engine_with(asks_first, Models(begins, ("It ", "is ", "on ", "12 ", "June.")), scored(0.64, 0.61))
    given = []
    assert list(engine.reply(asked, HISTORY, given=given.append)) == ["It is on 12 June."], "nothing of the first is given"
    first, second = engine._llm.asked
    assert first[0][:-1] == second[0][:-1], "the same instructions and turns, so what was read of them is not read again"
    assert last_of(first[0]) == f"{asks_first.NOT_READ_YET}\n\n{asked}"
    assert last_of(second[0]).startswith(asked + "\n\n[Found in my documents for this:]\n\nFrom 1.txt:\nPassage 1.")
    assert given[0] == [] and files(given[1]) == ["1.txt", "2.txt"] and len(given) == 2, \
        "nothing is given her as she is asked without them, and then they are, once"
    assert files(engine.gave) == ["1.txt", "2.txt"]
    assert engine.timing["first_without"] == "did not know" and engine.timing["first_without_s"] >= 0
    assert engine.timing["first_token_s"] >= engine.timing["first_without_s"], "the wait is counted from when it was asked"
    out = capsys.readouterr().out
    assert re.search(r"\[llm_engine\] Without them she does not know \(\d+\.\d\d s\): they are read now", out)
    assert "She answers without them" not in out


def test_she_is_stopped_as_soon_as_she_begins_as_one_who_does_not_know(asks_first):
    """The model writes ten tokens a second on the board: the rest of the sentence would be a second's wait."""
    model = Models(NOT_FOUND + (" Is ", "there ", "anything ", "else?"), ("It ", "is ", "on ", "12 ", "June."))
    engine = engine_with(asks_first, model, scored(0.64, 0.61))
    assert list(engine.reply("When is sports day?", [])) == ["It is on 12 June."]
    assert model.given == 4 + 5, 'stopped at "I did not find", the fourth piece'


def test_what_she_says_later_in_an_answer_does_not_send_her_to_the_documents(asks_first):
    """Only how she begins: of what was given to the speaker nothing can be taken back. (What says no more
    than that it was not found is left out after an answer, LATE_NOT_FOUND.)"""
    said = ("Hello. ", "I ", "did ", "not ", "find ", "it ", "in ", "your ", "documents ", "about ", "that.")
    engine = engine_with(asks_first, Models(said), scored(0.6, 0.59))
    assert list(engine.reply("Hello there, how are things?", [])) == ["Hello.", "I did not find it in your documents about that."]
    assert len(engine._llm.asked) == 1


def test_a_long_first_sentence_is_still_given_in_two_parts(asks_first):
    pieces = ("The ", "largest ", "planet ", "of ", "them ", "all, ", "by ", "a ", "long ", "way, ", "is ", "Jupiter. ", "Yes.")
    engine = engine_with(asks_first, Models(pieces), scored(0.6, 0.59))
    assert list(engine.reply("What is the largest planet?", [])) == [
        "The largest planet of them all,", "by a long way, is Jupiter.", "Yes."]


@pytest.mark.parametrize("said, found, why", [
    ("What does the winter storage cost?", (0.65, 0.6), "the best passage is close"),
    ("When does my passport expire?", (0.58, 0.57), "a fact of his own is looked up whatever it scores"),
    ("What did I spend?", (0.6, 0.59), "a fact of his own"),
    ("How much is the television licence?", (0.6, 0.59), "two of its rare words stand in one passage"),
])
def test_what_the_search_is_sure_of_is_read_at_once(asks_first, said, found, why, capsys):
    engine = engine_with(asks_first, Models(("It ", "is ", "750 ", "dollars.")), scored(*found))
    engine._search.rare_together = {"How much is the television licence?": 2}
    given = []
    assert list(engine.reply(said, [], given=given.append)) == ["It is 750 dollars."]
    assert len(engine._llm.asked) == 1 and "[Found in my documents for this:]" in last_of(engine._llm.asked[0][0]), why
    assert engine.not_sure == "" and "first_without" not in engine.timing and files(given[0]) == files(engine.gave)
    assert "Not sure of them" not in capsys.readouterr().out


def test_the_rare_words_are_asked_for_as_the_values_say(asks_first):
    engine = engine_with(asks_first, Models(("Yes.",)), scored(0.6, 0.59))
    engine.find("Where is football training?", [])
    assert engine._search.asked_for_rare == [("Where is football training?", 0.02, 5)]
    assert engine.not_sure == "the nearest, at 0.60, is not close"
    engine._search.rare_together = {"Where is football training?": 1}
    engine.find("Where is football training?", [])
    assert engine.not_sure, "one rare word is in some passage for anything that is said"


def test_advice_that_asks_what_one_passage_says_is_read_at_once(asks_first, monkeypatch):
    """The car's directory, 27 December: "What tyre pressures should I run?" was asked without the tyre
    sheet first, at 0.78, and answered "30 psi"."""
    monkeypatch.setattr(asks_first, "ADVICE_IS_THOUGHT_THROUGH", True)
    monkeypatch.setattr(asks_first, "ADVICE_OF_THE_DOCUMENTS", 2)
    said = "What tyre pressures should I run?"
    engine = engine_with(asks_first, Models(("Yes.",)), scored(0.78, 0.77))
    engine._search.rare_together = {said: 2}
    engine.find(said, [])
    assert engine.not_sure == "" and not engine.thinks_with
    engine._search.rare_together = {said: 1}
    engine.find(said, [])
    assert engine.not_sure == "this asks her to think with him", "advice that asks nothing of one passage, as before"
    unsure = engine_with(asks_first, Models(("Yes.",)), scored(0.58, 0.57))
    unsure._search.rare_together = {said: 2}
    unsure.find(said, [])
    assert unsure.thinks_with, "not when the search is not sure of the passage (5,000 notes that say \"plan\")"
    engine._search.rare_together = {"Let's make a plan for the tyres.": 3}
    engine.find("Let's make a plan for the tyres.", [])
    assert engine.thinks_with, "what asks her for a plan is thought through whatever the passages say"
    monkeypatch.setattr(asks_first, "ADVICE_OF_THE_DOCUMENTS", None)
    engine._search.rare_together = {said: 2}
    engine.find(said, [])
    assert engine.not_sure == "this asks her to think with him", "None: as before"


def test_what_goes_on_with_the_conversation_is_read_at_once(asks_first):
    """ "And the electrician's." says nothing without what was said before it, to the search or to her."""
    before, asked = "What is the plumber's number?", "And the electrician's."
    engine = engine_with(asks_first, Models(("It ", "is ", "555 ", "0199.")),
                         {asked: scored(0.55), f"{before} {asked}": scored(0.8, 0.75)})
    engine._search.of_its_words = {asked: 0.0}
    history = [{"role": "user", "content": before}, {"role": "assistant", "content": "It is 555 0142."}]
    assert list(engine.reply(asked, history)) == ["It is 555 0199."]
    assert len(engine._llm.asked) == 1 and engine.not_sure == ""


def test_what_goes_on_from_an_answer_from_the_documents_is_read_at_once(asks_first):
    """Asked "Break down April for me." after her summary of a year's spending, the 7B made April's figure
    of the summary's words, which she has before her as the conversation; the passages have it."""
    history = [{"role": "user", "content": "What was the total?"}, {"role": "assistant", "content": "It was 2,225 dollars."}]
    engine = engine_with(asks_first, Models(("It ", "is ", "750 ", "dollars.")), scored(0.64, 0.61))
    engine.gave = scored(0.7)                   # the answer before this one was read from the documents
    assert list(engine.reply("Break down April for me.", history)) == ["It is 750 dollars."]
    assert len(engine._llm.asked) == 1 and "From 1.txt:" in last_of(engine._llm.asked[0][0]) and engine.not_sure == ""
    assert list(engine.reply("And what does that come to a year?", history)) == ["It is 750 dollars."]
    assert engine.not_sure == "" and files(engine.gave) == ["1.txt", "2.txt"], "it points back"
    # ... and not what is about something new
    assert list(engine.reply("How many days are in a year?", history)) == ["It is 750 dollars."]
    assert engine.not_sure and engine.gave == []
    # ... nor what goes on from an answer that was not read from them, nor what begins a conversation
    assert list(engine.reply("Break down April for me.", history)) == ["It is 750 dollars."]
    assert engine.not_sure and engine.gave == []
    engine.gave = scored(0.7)                   # (what was read for the last thing of another conversation)
    assert list(engine.reply("How many days are in a year?", [])) == ["It is 750 dollars."]
    assert engine.not_sure and engine.gave == []


def test_asked_without_them_she_is_not_shown_the_answers_that_were_read_from_them(asks_first, capsys):
    """A household's questions asked one after another, the 7B: "whats the number for marta lindquist"
    (the name is misspelt, and the search was not sure) came after four answers out of the documents, and
    asked without the passages she made a number up, as one who had known the four before."""
    from collections import defaultdict
    general, of_documents, asked = "How many days are in a year?", "Who is our mortgage with?", "What is the number for Marta Lindquist?"
    # (the number is in another document than the mortgage: it does not go on about that one)
    found = defaultdict(list, {general: scored(0.62), of_documents: scored(0.8),
                               asked: [passage("Marta Lindquist, 555 0123.", "2.txt", 0.55)]})
    engine = engine_with(asks_first, Models(("365.",), ("Westmere.",), NOT_FOUND, ("It ", "is ", "555 ", "0123.")), found)
    engine._search.of_its_words = defaultdict(float)        # nothing is searched for as the conversation
    history = []

    def says(said):
        reply = " ".join(engine.reply(said, list(history)))
        history.extend([{"role": "user", "content": said}, {"role": "assistant", "content": reply}])
        return reply

    assert says(general) == "365." and engine.gave == []
    assert says(of_documents) == "Westmere." and files(engine.gave) == ["1.txt"]
    assert says(asked) == "It is 555 0123."
    without, with_them = engine._llm.asked[2][0], engine._llm.asked[3][0]
    assert [turn["content"] for turn in without[1:-1]] == [general, "365."], "what she said of herself stays"
    assert last_of(without) == f"{asks_first.NOT_READ_YET}\n\n{asked}"
    assert [turn["content"] for turn in with_them[1:-1]] == [general, "365.", of_documents, "Westmere."]
    assert "From 2.txt:" in last_of(with_them)
    out = capsys.readouterr().out
    assert "she is asked without them first, and without 1 answer(s) that were read from the documents" in out
    assert "Lindquist" not in out, "nothing of what was said is in the log"
    # ... and a conversation that has begun anew is shown whole, whatever was read before it
    del history[:]
    assert says(general) == "It is 555 0123." and len(engine._llm.asked[4][0]) == 2


def test_the_whole_of_a_document_is_read_at_once(asks_first):
    march, april, may, other = a_workbook()
    engine = engine_with(asks_first, Models(("Three ", "months.")), [april, other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    engine._search.of_its_words = {"Give me a summary of the workbook.": 1.0}
    assert list(engine.reply("Give me a summary of the workbook.", [])) == ["Three months."]
    assert len(engine._llm.asked) == 1 and engine.not_sure == ""


def test_what_is_written_about_the_documents_is_weighed_as_any_passage_is(asks_first):
    """What says how many messages a conversation has is the nearest passage to "How many months in a year?"
    (0.61 with a conversation of 1,430 messages on the device), which anybody knows."""
    from llm import about
    counted = passage("A conversation of 1,430 messages.", file="messages.html", score=0.61,
                      heading=about.ABOUT_HEADING)
    engine = engine_with(asks_first, Models(("Twelve.",)), [counted])
    assert list(engine.reply("How many months in a year?", [])) == ["Twelve."]
    assert engine.gave == [] and engine.not_sure
    engine = engine_with(asks_first, Models(NOT_FOUND, ("One ", "thousand ", "four ", "hundred ", "and ", "thirty.")), [counted])
    assert list(engine.reply("How many are there?", [])) == ["One thousand four hundred and thirty."]
    assert engine.gave == [counted]
    # ... and what names the document is read at once
    engine = engine_with(asks_first, Models(("One ", "thousand ", "four ", "hundred ", "and ", "thirty.")), [counted])
    assert list(engine.reply("How many messages are there?", [])) == ["One thousand four hundred and thirty."]
    assert engine.gave == [counted] and len(engine._llm.asked) == 1


def test_with_something_he_told_her_of_himself_the_passages_are_read_at_once(asks_first, monkeypatch):
    """She is given what he told her as she is given passages, and the phrase is asked for at once."""
    monkeypatch.setattr(asks_first.told, "about_text", lambda said, earlier="": "[What I told you of myself:]\n- I sail.")
    engine = engine_with(asks_first, Models(("Yes.",)), scored(0.6, 0.59))
    assert list(engine.reply("Is the harbour far from here?", [])) == ["Yes."]
    assert len(engine._llm.asked) == 1 and "[Found in my documents for this:]" in last_of(engine._llm.asked[0][0])


def test_nothing_found_is_asked_once_as_before(asks_first, capsys):
    engine = engine_with(asks_first, Models(("Paris.",)), [])
    given = []
    assert list(engine.reply("What is the capital of France?", [], given=given.append)) == ["Paris."]
    assert len(engine._llm.asked) == 1 and given == [[]] and engine.gave == []
    assert "Not sure of them" not in capsys.readouterr().out and "first_without" not in engine.timing


def test_called_off_while_she_is_asked_without_them_nothing_is_read(asks_first):
    stop = threading.Event()
    stop.set()
    engine = engine_with(asks_first, Models(("A ", "year ", "has ", "365 ", "days.")), scored(0.62, 0.61))
    given = []
    assert list(engine.reply("How many days are in a year?", [], stop, given.append)) == []
    assert len(engine._llm.asked) == 1 and given == [[]] and engine.gave == [], "nothing is given her, and nothing read"


def test_asking_first_can_be_switched_off(asks_first, monkeypatch):
    monkeypatch.setattr(asks_first, "SURE_FROM", None)
    engine = engine_with(asks_first, Models(("A ", "year ", "has ", "365 ", "days.")), scored(0.62, 0.61))
    assert list(engine.reply("How many days are in a year?", [])) == ["A year has 365 days."]
    assert len(engine._llm.asked) == 1 and "From 1.txt:" in last_of(engine._llm.asked[0][0])


def test_the_values_the_engine_has():
    """What the counts in CLAUDE.md were made with."""
    sys.path.insert(0, str(REPO / "aura"))
    try:
        sys.modules.pop("llm.engine", None)
        engine = importlib.import_module("llm.engine")
        assert (engine.SURE_FROM, engine.RARE_TOGETHER, engine.RARE_IN, engine.RARE_PASSAGES) == (0.65, 2, 0.02, 5)
        assert engine.THE_CLOCK is not None
    finally:
        sys.path.remove(str(REPO / "aura"))
        sys.modules.pop("llm.engine", None)


def test_a_figure_asked_of_a_workbook_is_given_the_workbook_and_worked_out_not_asked_without_it(asks_first, capsys):
    """The Mac with the Orin NX's index, 22 December: "What's August plus September?" found nothing close,
    was asked without the passages first, and was answered "five months"."""
    march, april, may, other = a_workbook()
    engine = engine_with(asks_first, Models(("They ", "come ", "to ", "450.75.")), [other])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    assert list(engine.reply("What's March plus April?", [])) == ["They come to 450.75."]
    [(messages, _settings)] = engine._llm.asked
    said = last_of(messages)
    assert "March and April together come to 450.75, and April is 209.75 more than March" in said
    assert "Item: Wheel" in said and "Not sure of them" not in capsys.readouterr().out


@pytest.mark.parametrize("asked", ["What are the biggest risks in the conversation?", "What's your honest opinion of my messages?",
                                   "What is missing from this conversation?", "Would you invest based on the conversation?"])
def test_what_asks_her_to_judge_a_document_is_given_its_map(rule, asked):
    """The Mac with the Orin NX's index, 22 December: "What would you improve in the white paper?" was asked
    without the passages first and answered with "the second section" of a paper she had not read, and
    "What are the risks in the white paper?" with what three pieces of it said."""
    engine, about = with_a_map(rule)
    list(engine.reply(asked, []))
    assert [(found.file, found.heading) for found in engine.gave] == [("messages.html", about.WHOLE_HEADING)], asked
    assert len(engine._llm.asked) == 1


def test_a_document_it_judges_by_its_name_is_given_its_map_when_nothing_was_found(rule):
    engine, about = with_a_map(rule, [])
    list(engine.reply("What would you improve in the messages?", []))
    assert [(found.file, found.heading) for found in engine.gave] == [("messages.html", about.WHOLE_HEADING)]


@pytest.mark.parametrize("asked", ["Who wrote first in the conversation?", "What is the interest rate in the conversation?",
                                   "What is the strongest password?", "How does the berth in the conversation compare with mine?"])
def test_what_asks_one_thing_of_a_document_is_not_given_its_map(rule, asked):
    engine, about = with_a_map(rule)
    list(engine.reply(asked, []))
    assert about.WHOLE_HEADING not in [found.heading for found in engine.gave], asked


def test_what_judges_my_expenses_is_given_the_workbook_and_not_what_was_found_first(rule):
    """The Mac with the Orin NX's index, 22 December: "What are the risks in my expenses?" was given the
    paper, whose passages say "risk", and answered that it was not found."""
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [other, march])
    engine._search.documents = {"bought.xlsx": [march, april, may], "paper.md": [other]}
    list(engine.reply("What are the risks in my expenses?", []))
    assert engine.gave == [march, april, may]


def test_what_judges_a_document_is_told_to_judge_it_from_what_it_is_given(rule):
    """The Mac with the Orin NX's index, 22 December: given the map, "Is there anything worrying in the white
    paper?" was answered that nothing was, and "What is missing from my messages?" that it was not found."""
    engine, about = with_a_map(rule)
    list(engine.reply("Is there anything worrying in the conversation?", []))
    said = last_of(engine._llm.asked[0][0])
    note = rule.JUDGE_NOTE.format(file="messages.html")
    assert note in said and said.index(IN_SHORT) < said.index(note) < said.index("[My question is:")
    list(engine.reply("Summarize the conversation.", []))
    assert "Judge it from that" not in last_of(engine._llm.asked[1][0]), "only what judges"


def test_what_goes_on_judging_keeps_the_document_the_conversation_is_about(rule):
    """"How should I budget the next quarter based on this?" after a question about a workbook, and "What
    would you cut first?" after that, were given nothing and answered of subscriptions he does not have."""
    march, april, may, other = a_workbook()
    engine = engine_with(rule, Model(), [other])
    engine._search.documents = {"bought.xlsx": [march, april, may], "paper.md": [other]}
    engine._thread.subject = types.SimpleNamespace(files=("bought.xlsx",), passages=(), questions=["What's the gist of the workbook?"])
    for asked in ("How should I budget the next quarter based on this?", "What would you cut first?",
                  "What would a regulator worry about here?"):
        assert engine._the_one_it_judges(asked, [other]) == "bought.xlsx", asked
        assert engine._judges(asked), asked
    for asked in ("What is the capital of Norway?", "Who runs the collective in the paper?", "Tell me a joke about the weather today please."):
        assert not engine._judges(asked), asked


def test_a_document_in_a_folder_is_called_by_its_files_name_and_by_its_path_when_another_has_that_name(rule):
    """The user, 26 December: documents are filed in folders, which choose what a summary report is of;
    a spoken question is of every document, wherever it is filed."""
    files = ["Business/Tax/return.pdf", "Home/lease.pdf", "Work/lease.pdf", "notes.txt"]
    assert rule.shown_as(files) == {"Business/Tax/return.pdf": "return.pdf"}
    told = rule.as_shown([{"role": "system", "content": "Be brief."},
                          {"role": "user", "content": "Business/Tax/return.pdf: Income\nIt is 400.\nWork/lease.pdf: Rent"}], rule.shown_as(files))
    assert told[0] == {"role": "system", "content": "Be brief."}
    assert told[1]["content"] == "return.pdf: Income\nIt is 400.\nWork/lease.pdf: Rent"
    # ... and a folder's words are not words of a document's name
    assert rule.named_document("Summarize the return.", files) == "Business/Tax/return.pdf"
    assert rule.named_document("What is in my business documents?", files) is None
    assert rule.without_its_name("When is the return due?", "Business/Tax/return.pdf") == "When is the due"
    # ... and what she is given to answer from calls it so
    engine = engine_with(rule, Model(), [passage("The lease ends in May.", "Home/Repairs/lease.pdf", 0.7)])
    list(engine.reply("When does the lease end?", []))
    told = engine._llm.asked[-1][0]
    assert any("lease.pdf" in message["content"] for message in told)
    assert not any("Home/" in message["content"] or "Repairs" in message["content"] for message in told)


def test_what_was_heard_a_sound_off_of_the_documents_words_is_searched_for_as_they_write_them(rule, capsys, monkeypatch):
    """The Mac with the Orin NX's index, 22 December: "What did I spend in Agust?" and a file's name heard as
    two words were each given another document or nothing."""
    engine = engine_with(rule, Model(), [passage("August: 4,020.52.", "sheet.xlsx", 0.7)])
    monkeypatch.setattr(engine._search, "as_written", lambda question, earlier=None: question.replace("Agust", "August"), raising=False)
    list(engine.reply("What did I spend in Agust?", []))
    assert engine._search.queries[0][0] == "What did I spend in August?"
    out = capsys.readouterr().out
    assert "It has 1 word(s) heard a sound off of the documents' own, searched for as they write them" in out
    assert "Agust" not in out and "August" not in out, "the log has a count, not what was said"
    # ... and she is told how the documents write it, so that she does not look for what was heard
    told = last_of(engine._llm.asked[-1][0])
    assert rule.HEARD_AS.format(heard="Agust", name="August") in told
    assert told.startswith("What did I spend in August?"), "she is asked it as they write it"
    assert rule.rewritten("Summarize the white pepper.", "Summarize the Whitepaper.") == [("white pepper", "Whitepaper")]
    # ... and switched off, it is searched for as it was heard
    monkeypatch.setattr(rule, "AS_WRITTEN", False)
    engine._search.queries.clear()
    list(engine.reply("What did I spend in Agust?", []))
    assert engine._search.queries[0][0] == "What did I spend in Agust?"


def test_a_name_heard_only_spaced_otherwise_is_asked_as_written_and_she_is_not_told_it_was_misheard(rule, monkeypatch):
    """The test puck, 26 December: "Can you summarize the white paper for me?" was asked as "Whitepaper", she
    was told she may have heard a name wrongly, and said she could not summarize it from its headings."""
    engine = engine_with(rule, Model(), [passage("It is about a strategic advisor.", "Whitepaper.pdf", 0.7)])
    monkeypatch.setattr(engine._search, "as_written", lambda question, earlier=None: question.replace("white paper", "Whitepaper"), raising=False)
    list(engine.reply("Can you summarize the white paper for me?", []))
    told = last_of(engine._llm.asked[-1][0])
    assert told.startswith("Can you summarize the Whitepaper for me?"), "she is still asked it as they write it"
    assert "heard a name wrongly" not in told
    for heard, written in (("white paper", "Whitepaper"), ("Hammer-head", "Hammerhead"), ("LEDGER", "ledger")):
        assert rule.only_spaced(heard, written), heard
    for heard, written in (("white pepper", "Whitepaper"), ("Agust", "August"), ("", "")):
        assert not rule.only_spaced(heard, written), heard


@pytest.mark.parametrize("said", ["Good morning.", "Tell me a joke.", "Can you tell me another joke?"])
def test_a_remark_is_given_no_message_of_a_conversation_and_what_asks_to_make_something_up_nothing(rule, said, capsys):
    """The Mac with the Orin NX's index, 24 December: "Good morning." found a conversation's messages at
    0.65 and was given them, and so was "Tell me a joke."."""
    engine = engine_with(rule, Model(), of_the_conversation())
    engine._search.counted = {"messages.html": COUNTED}
    list(engine.reply(said, []))
    assert engine.gave == []
    assert "[llm_engine] Passages: none (the nearest, at 0.70, is not given, as this " in capsys.readouterr().out


def test_what_asks_after_a_conversation_or_to_make_something_of_his_own_is_still_given_it(rule):
    for said in ["Tell me a story from my messages.", "Write a poem about my messages.",
                 "Quick summary of the conversation, please.", "A summary, please."]:
        engine = engine_with(rule, Model(), of_the_conversation())
        engine._search.counted = {"messages.html": COUNTED}
        list(engine.reply(said, []))
        assert engine.gave, said


def test_what_is_worked_out_of_a_workbook_is_worked_out_of_the_question_as_the_documents_write_it(asks_first):
    """The Mac with the Orin NX's index, 24 December: "How much did the jet son boards cost?" was searched
    for as "Jetson", and the rows were picked by the words as they were heard, which no row has."""
    march, april, may, other = a_workbook()
    engine = engine_with(asks_first, Models(("They ", "come ", "to ", "450.75.")), [other])
    engine._search.documents = {"bought.xlsx": [march, april, may]}
    engine._search.as_written = lambda question, earlier=None: question.replace("Mar ch", "March")
    list(engine.reply("What's Mar ch plus April?", []))
    [(messages, _settings)] = engine._llm.asked
    assert "March and April together come to 450.75" in last_of(messages)


@pytest.mark.parametrize("said, title", [("Is the chief executive named in this document?", "CEO"), ("Who is the CFO?", "CFO"),
                                         ("Who is the Chief Marketing Officer?", "CMO"), ("Who is the chief of police?", ""),
                                         ("Who is the marketing chief?", "CMO"), ("Who is the chief?", ""),
                                         ("Tell me about the coo.", ""), ("Who is the plumber?", "")])
def test_a_chiefs_title_is_read_in_short(rule, said, title):
    assert rule.a_title(said) == title


def test_what_asks_after_a_chief_by_the_title_is_also_given_what_has_that_title_alone(rule, capsys):
    """The Mac with the Orin NX's index, 24 December: "Is the chief executive named in this document?" was
    given eight passages of the paper and none of the page that says "CEO" of somebody; asked again, she
    said what she had said."""
    found = [passage(f"The plan for year {n}.", "paper.pdf", 0.66 - n / 100, "Plan") for n in range(4)]
    ceo = passage("Ann Reed, CEO and Co-Founder.", "paper.pdf", 0.5, "Founders")
    engine = engine_with(rule, Model(), found)
    engine._search.has_the_words = [ceo]
    list(engine.reply("Is the chief executive named in this document?", []))
    assert ceo in engine.gave
    assert ("CEO", rule.BY_THE_TITLE + len(engine.gave) - 1, rule.BY_WORDS_WITHIN) in engine._search.asked_by_words
    assert "paper.pdf 0.50 by its words" in capsys.readouterr().out


def a_long_file():
    """A filing that says what it is in its first passages and then quotes other records, which score better."""
    return ([passage(f"Opening {n}: the owner asks for his deposit back.", file="Joint Letter.pdf", score=0.4 + n / 100) for n in range(5)]
            + [passage(f"Quoted record {n}.", file="Joint Letter.pdf", score=0.6 + n / 100) for n in range(20)])


def asked_of_a_long_file(rule, said, found=None, **more):
    engine = engine_with(rule, Model(), found if found is not None else
                         [*sorted(a_long_file()[-5:], key=lambda one: -one.score), passage("Rent is 900.", file="Lease.pdf", score=0.75)])
    engine._search.documents = {"Joint Letter.pdf": a_long_file()}
    for name, value in more.items():
        setattr(engine._search, name, value)
    return [(one.file, one.text) for one in engine.find(said, [])]


def test_asked_what_a_document_comes_to_she_is_given_what_it_opens_with_and_no_more_to_read(rule, capsys):
    """The case file of 29 December: ten of its direct questions were given their document's quotations
    of other records and none of what it says itself, which stands in its first passages."""
    before = asked_of_a_long_file(rule, "What does the joint letter quote?")
    capsys.readouterr()
    given = asked_of_a_long_file(rule, "What is the principal subject and key takeaway of the joint letter?")
    opening = [("Joint Letter.pdf", one.text) for one in a_long_file()[:rule.OPENS_WITH]]
    assert given[:rule.OPENS_WITH] == opening
    assert len(given) == len(before), "as many fewer of its others"
    assert ("Joint Letter.pdf", "Quoted record 19.") in given, "the best of the others stays, the lowest go"
    assert ("Lease.pdf", "Rent is 900.") in given, "another document's passages are not what makes room"
    assert "It asks what a document it names comes to: the 4 passage(s) it opens with come first" in capsys.readouterr().out


@pytest.mark.parametrize("said, opens", [
    ("What is the purpose of the joint letter?", True), ("What's the bottom line in the joint letter?", True),
    ("What kind of document is the joint letter?", True), ("What is the main argument of the joint letter?", True),
    ("Who signed the joint letter?", False), ("What does the joint letter say about the deposit?", False),
    ("What is the bottom line?", False)])
def test_only_what_asks_what_a_document_it_names_comes_to_is_given_its_opening(rule, said, opens):
    given = asked_of_a_long_file(rule, said)
    assert (given[:1] == [("Joint Letter.pdf", "Opening 0: the owner asks for his deposit back.")]) is opens


def test_the_opening_is_not_given_with_the_documents_map_nor_when_that_is_switched_off(rule, monkeypatch):
    said = "What are the main points and the purpose of the joint letter?"
    given = asked_of_a_long_file(rule, said, maps={"Joint Letter.pdf": "It is about a deposit."})
    assert given == [("Joint Letter.pdf", "It is about a deposit.")]
    monkeypatch.setattr(rule, "OPENS_WITH", 0)
    assert "Opening" not in str(asked_of_a_long_file(rule, "What is the purpose of the joint letter?"))


def given_at_most(rule, monkeypatch, at_most):
    """What she is given for a question whose search finds six passages and four more by its words, and which names
    something three passages of other documents have, when she is given no more than `at_most`."""
    monkeypatch.setattr(rule, "PASSAGES_AT_MOST", at_most)
    engine = engine_with(rule, Model(), [passage(f"Clause {n}.", file=f"Contract {n}.pdf", score=0.8 - n / 100)
                                         for n in range(6)])
    engine._search.has_the_words = [passage(f"Word {n}.", file=f"Letter {n}.pdf", score=0.76 - n / 100) for n in range(4)]
    from ingest.named import Named
    engine._search.names = [Named("Brackenfield Cycles", "Brackenfield Cycles", False, (), (1,), ("Lease 0.pdf",))]
    engine._search.of_names = [passage(f"Named {n}.", file=f"Lease {n}.pdf", score=0.3) for n in range(3)]
    return [one.text for one in engine.find("What does Brackenfield Cycles owe under the contracts?", [])]


def test_she_is_given_no_more_than_passages_at_most_and_what_is_left_out_is_the_least_near_of_the_search(
        engine_module, monkeypatch, capsys):
    """The case's hard questions, 30 December: given 16 passages in the middle, her first sentence came after
    10.3 s on the Mac; given 12, after 8.2 s. What was sought for a name, a side, the conversation's document or the
    user stays, however near: the plain first twelve lost the household's "What is the address?" its hotel."""
    every = given_at_most(engine_module, monkeypatch, 0)
    assert len(every) == 13 and every[-3:] == ["Named 0.", "Named 1.", "Named 2."]
    capsys.readouterr()
    given = given_at_most(engine_module, monkeypatch, 9)
    nearest_first = sorted(every[:10], key=lambda text: -{**{f"Clause {n}.": 0.8 - n / 100 for n in range(6)},
                                                           **{f"Word {n}.": 0.76 - n / 100 for n in range(4)}}[text])
    assert given == [text for text in every if text not in nearest_first[6:]]
    assert "13 passage(s) found, 4 of the search alone left out, the least near" in capsys.readouterr().out


def test_what_was_sought_stays_whatever_passages_at_most_is_and_the_search_keeps_passages_always(
        engine_module, monkeypatch):
    given = given_at_most(engine_module, monkeypatch, 1)
    assert given == ["Clause 0.", "Clause 1.", "Named 0.", "Named 1.", "Named 2."]
    assert engine_module.PASSAGES_ALWAYS == 2


def test_passages_at_most_leaves_the_conversations_nearest_however_near_the_question_alone_is(rule, monkeypatch):
    """The household, 31 December: "Is breakfast included?" after the Lisbon hotel had the hotel's passage last of
    its own and first of the conversation's, lost it to the limit and was answered no."""
    own = [passage(f"Passage {number}.", file=f"{number}.txt", score=0.67 - number / 100) for number in range(1, 7)]
    together = [passage("Passage 6.", file="6.txt", score=0.70), passage("Passage 7.", file="7.txt", score=0.69)]
    monkeypatch.setattr(rule, "PASSAGES_AT_MOST", 5)
    engine = engine_with(rule, Model(), {"When is the dentist?": own, DENTIST: together})
    assert files(engine.find("When is the dentist?", EARLIER)) == ["1.txt", "2.txt", "3.txt", "6.txt", "7.txt"]


def a_whole_conversation():
    days = ["14 June 2025", "3 July 2025", "1 March 2026", "2 March 2026", "9 October 2026", "10 October 2026"]
    return [passage(f"{day}, 09:00, Tobias Renner: Message of {day}.", file="messages.html", heading=day[-4:], score=0.0)
            for day in days]


@pytest.mark.parametrize("said, first", [("How did the conversation end?", False), ("What did they talk about at the start?", True),
                                         ("When was the last message?", False), ("When was the first message sent?", True)])
def test_what_asks_how_a_conversation_began_or_ended_is_given_its_first_or_last_passages_first(rule, capsys, said, first):
    """The Mac with the Orin NX's index, 24 December: asked how the conversation ended, and what they
    talked about at the start, she was given passages of its middle and answered from them."""
    engine = engine_with(rule, Model(), of_the_conversation())
    engine._search.counted = {"messages.html": COUNTED}
    engine._search.documents = {"messages.html": a_whole_conversation()}
    list(engine.reply(said, []))
    ends = a_whole_conversation()[:rule.AT_ITS_ENDS] if first else a_whole_conversation()[-rule.AT_ITS_ENDS:]
    assert [passage.text for passage in engine.gave[:len(ends)]] == [passage.text for passage in ends]
    # under a heading that says which end they are and its day, for a message says its day without the year
    heading = ("its first messages, from 14 June 2025, which is when it began" if first
               else "its last messages, up to 26 September 2026, which is when it ended")
    assert {passage.heading for passage in engine.gave[:len(ends)]} == {heading}
    assert f"From messages.html, {heading}:" in last_of(engine._llm.asked[0][0])
    assert all(passage in engine.gave for passage in of_the_conversation())
    assert (f"It asks how a conversation {'began' if first else 'ended'}: {rule.AT_ITS_ENDS} of its "
            f"{'first' if first else 'last'} passage(s) come first") in capsys.readouterr().out


def test_what_asks_of_a_conversation_but_not_how_it_began_or_ended_is_given_no_ends(rule, capsys):
    engine = engine_with(rule, Model(), of_the_conversation())
    engine._search.counted = {"messages.html": COUNTED}
    engine._search.documents = {"messages.html": a_whole_conversation()}
    list(engine.reply("What did Tobias say about the boat?", []))
    assert not any(passage.text == end.text for passage in engine.gave for end in a_whole_conversation())
    assert "It asks how a conversation" not in capsys.readouterr().out


def test_a_long_sentence_written_for_one_document_is_not_written_again_for_another(rule, monkeypatch):
    """Seen on 29 December: the same caution stood in every file of a case, and was a quarter of what was
    read for a question. Written once, where it was first found; a short sentence stays in both."""
    from llm.library import Found
    caution = "This record is a draft and has not been checked against the ledger it summarises."

    def of(file, own):
        text = f"{own} {caution} Yes."
        parts = ((0, 1, 1, 1), (len(own) + 1, 1, 1, 2), (len(own) + len(caution) + 2, 1, 1, 3))
        return Found(file=file, heading="", text=text, score=0.7, parts=parts)
    given = [of("a.pdf", "The roof was paid in May."), of("b.pdf", "The boiler was paid in June.")]
    assert rule._as_passages(given) == (
        "[Found in my documents for this:]\n\nFrom a.pdf:\nThe roof was paid in May. " + caution + " Yes."
        "\n\nFrom b.pdf:\nThe boiler was paid in June. ... Yes.")
    monkeypatch.setattr(rule, "SAID_ONCE_FROM", None)
    assert rule._as_passages(given).count(caution) == 2


# --- Told to go on -------------------------------------------------------------------------------

@pytest.mark.parametrize("said, goes", [
    ("Let's go into a little more detail.", True), ("Let's go in the order you proposed.", True),
    ("Let's go in the order you've mentioned.", True), ("Just start with whatever you recommend.", True),
    ("Could you elaborate on that?", True), ("Start with the first one.", True), ("You choose.", True), ("Next step.", True),
    ("Okay, go ahead, start with the hive frames.", False), ("Let's make a plan.", False), ("Your plan.", False),
    ("Let's go into more detail on the warranty.", False), ("What is the next step for the roof?", False),
    ("The order you proposed is wrong.", False), ("When does it start?", False), ("Start a timer.", False)])
def test_what_tells_her_to_go_on_and_says_nothing_of_with_what(rule, said, goes):
    assert rule.tells_her_to_go_on(said) == goes


def a_guide_talked_of(rule, *subject_files):
    from ingest.memory.thread import Subject
    engine = engine_with(rule, Model(), {"Let's go in the order you proposed.": []})
    turns = [{"role": "user", "content": "Summarize the guide."}, {"role": "assistant", "content": "It is about maps and keys."}]
    engine._search.found = engine._search.found | {"Summarize the guide. Let's go in the order you proposed.": []}
    of_it = [of_a_document(f"Of maps, {n}.", "guide.md", 0.5) for n in range(8)]
    engine._search.of_sides = {(("guide.md",), False): of_it}
    engine._thread.keep_to([])
    engine._thread.subject = Subject(subject_files, (), ["Summarize the guide."])
    engine._thread.keep_to = lambda earlier: None
    return engine, turns, of_it


def test_told_to_go_on_about_a_document_she_is_given_it_and_told_not_to_ask_where_to_begin(rule, capsys):
    """The Orin NX, 1 January: given nothing, she said the same order of steps four times and asked which to begin with."""
    engine, turns, of_it = a_guide_talked_of(rule, "guide.md")
    list(engine.reply("Let's go in the order you proposed.", turns))
    assert engine.gave == of_it[:rule.GOES_FURTHER]
    assert "It is about maps and keys." in [asked[0] for asked in engine._search.asked_sides], "searched for by what she said last"
    asked = last_of(engine._llm.asked[-1][0])
    assert rule.GO_ON_NOTE in asked and rule.THINKS_AID not in asked and rule.THINKS_NOTE not in asked
    assert "She is told to go on: 6 passage(s)" in capsys.readouterr().out


@pytest.mark.parametrize("files", [(), ("guide.md", "other.md")])
def test_told_to_go_on_about_no_one_document_she_has_the_note_alone(rule, files):
    engine, turns, _ = a_guide_talked_of(rule, *files)
    list(engine.reply("Let's go in the order you proposed.", turns))
    assert engine.gave == []
    asked = last_of(engine._llm.asked[-1][0])
    assert asked.endswith(rule.GO_ON_NOTE) and rule.THINKS_NOTE not in asked


def test_told_to_go_on_again_she_is_given_what_she_has_not_worked_through(rule):
    """The test puck, 1 January: given the same passages, she worked the same first step through three times."""
    from ingest.memory.thread import Subject
    engine, turns, of_it = a_guide_talked_of(rule, "guide.md")
    for number, passage in enumerate(of_it, 1):
        object.__setattr__(passage, "id", number)
    engine._thread.subject = Subject(("guide.md",), (1, 2), ["Summarize the guide."])
    turns += [{"role": "user", "content": "You choose."}, {"role": "assistant", "content": "Maps come first."}]
    assert [one.id for one in engine._further("Next step.", turns)[0]] == [3, 4, 5, 6, 7, 8]
    assert [one.id for one in engine._further("Go into more detail.", turns)[0]] == [1, 2, 3, 4, 5, 6], "more of the same"


def test_each_time_he_tells_her_to_go_on_she_is_given_the_next_thing_she_named(rule, capsys):
    """The test puck, 1 January: left to find her place, she worked through the same first step three times."""
    engine, turns, _ = a_guide_talked_of(rule, "guide.md")
    turns[1]["content"] = "This guide covers basic skills like lighting a smoker, winter feeding, and hive rules."
    at = {"Let's go into more detail.": rule.MORE_DETAIL}
    for said, thing in [("Let's go in the order you proposed.", "basic skills like lighting a smoker"), ("Next step.", "winter feeding"),
                        ("Go into more detail.", "winter feeding"), ("You choose.", "hive rules")]:
        at[said] = rule.GO_ON_TO.format(thing=thing)
    for said, note in at.items():
        found, given = engine._further(said, turns)
        assert found and given == note, said
        turns += [{"role": "user", "content": said}, {"role": "assistant", "content": "It is so."}]
    assert engine._further("Next step.", turns)[1] == rule.GO_ON_NOTE, "all of them have been taken up"
    assert "smoker" not in capsys.readouterr().out, "what is in his document is not in the log"


def test_what_is_named_in_order_is_taken_out_of_an_answer(rule):
    assert rule.named_in_order("The guide is a 20-week course for beginners covering basic skills like lighting a smoker, winter feeding, "
                               "and hive rules alongside a summary of an upcoming honey fair in Alder Bay.") == [
        "basic skills like lighting a smoker", "winter feeding", "hive rules", "honey fair in Alder Bay"]
    assert rule.named_in_order("It is due on the first of May.") == []


@pytest.mark.parametrize("said, again", [
    ("Can you go a little deeper on swarming? I want a clear explanation.", True),
    ("Can you explain this in a different way?", True), ("Do you have any other examples to portray what swarming is?", True),
    ("Put it in simpler terms.", True), ("Give me another example.", True), ("I don't understand it.", True),
    ("Are there any other examples in the guide?", False), ("What other examples does the document give?", False),
    ("Is there another way to pay?", False), ("Was it paid in a different way?", False), ("Any other invoices?", False),
    ("Do you have any other examples of what they pay for?", False), ("Can you give me another example of something I bought?", False),
    ("Explain the contract.", False), ("What does the lease say?", False),
])
def test_what_asks_for_an_idea_to_be_explained_again(rule, said, again):
    assert rule.wants_it_explained_again(said) is again


@pytest.mark.parametrize("said, before, about, told", [
    ("Can you explain this in a different way?", A_TURN, "ledger.md", True),
    ("Do you have any other examples to show what the ledger is?", A_TURN, "ledger.md", True),     # and not "only what is new"
    ("Can you explain this in a different way?", [], "ledger.md", False),                           # she has said nothing yet
    ("Can you explain this in a different way?", A_TURN, "expenses.xlsx", False),                   # figures are no idea
    ("How much was paid on the ledger?", A_TURN, "ledger.md", False),
])
def test_asked_to_explain_it_again_she_may_use_what_she_knows(rule, capsys, said, before, about, told):
    """The test puck, 1 January: she said the document's own picture of an idea three times over."""
    from ingest.memory.thread import Subject
    engine = engine_with(rule, Model(), a_ledger_and_others())
    engine._thread.keep_to([])
    engine._thread.subject = Subject((about,), (), ["What is the ledger?"])
    engine._thread.keep_to = lambda earlier: None
    list(engine.reply(said, list(before)))
    asked = " ".join(last_of(messages) for messages, _settings in engine._llm.asked)
    assert (rule.EXPLAIN_AGAIN in asked) == told
    assert ("with an example of her own" in capsys.readouterr().out) == told
    assert not (told and rule.ONLY_WHAT_IS_NEW in asked)


@pytest.mark.parametrize("answer, a_term", [
    ("Either party may end it on or after 1 September 2026 by six months' notice.", True), ("It is replaced within two years.", True),
    ("You spent 4,738.06.", True), ("A rise is capped at four per cent.", True), ("It is due on May 1.", True),
    ("A swarm is a colony that divides, so one hive becomes two.", False),
    ("The guide points to a 1987 paper, and names nine plants.", False), ("It may be one of three things.", False),
])
def test_a_term_is_told_from_an_idea(rule, answer, a_term):
    """Asked to put a lease's notice in a different way, she said "the end of August" for the first of September."""
    assert rule.states_a_term(answer) is a_term


def test_what_states_a_term_is_not_explained_with_a_picture_of_her_own(rule):
    engine = engine_with(rule, Model(), a_ledger_and_others())
    turns = [A_TURN[0], {"role": "assistant", "content": "It is to be paid within thirty days."}]
    list(engine.reply("Can you explain this in a different way?", turns))
    assert rule.EXPLAIN_AGAIN not in " ".join(last_of(messages) for messages, _settings in engine._llm.asked)


def test_asked_what_an_interview_says_she_is_told_that_it_is_what_somebody_said(rule, capsys):
    """The test puck, 1 January: "she says she saw it" came out as "she saw it"."""
    engine = engine_with(rule, Model(), a_ledger_and_others())
    engine._search.accounts = {"Interview.pdf"}
    list(engine.reply("What is the principal subject and key takeaway of the Interview?", []))
    said = last_of(engine._llm.asked[-1][0])
    assert said.index(rule.WHAT_IT_SAYS) < said.index(rule.ACCOUNT_IS_SAID) < said.index("[My question is:")
    assert "She was told that it is what somebody said" in capsys.readouterr().out
    list(engine.reply("What is the principal subject and key takeaway of the Payment Ledger?", []))
    assert rule.ACCOUNT_IS_SAID not in last_of(engine._llm.asked[-1][0])
