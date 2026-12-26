"""The phrase said while an answer is worked out: the test a phrase must
pass, and the small model's process (aura/llm/filler.py).

The process is run for real: `python -m llm.filler`, started by the app's own
code, asked over its pipe. The stand-in is the model: a `llama_cpp` of the
test's own, which the process imports in place of the real one. It notes
how it was loaded and what it was given, writes a phrase from the question,
and falls, hangs or fails when the question says so.

Limit: nothing here loads the model, so what it writes for a question is
not tested here. That was measured (CLAUDE.md, "A phrase while the answer
is worked out").
"""

import importlib
import json
import subprocess
import sys
import threading
import time
from pathlib import Path

import re

import pytest

REPO = Path(__file__).resolve().parents[2]

LLAMA_CPP = '''
import json, os, signal, time

NOTES = os.environ["FILLER_TEST_NOTES"]


def note(**what):
    with open(NOTES, "a") as notes:
        notes.write(json.dumps(what) + "\\n")


def llama_synchronize(ctx):
    note(waited_for="the GPU")


class _Context:
    ctx = "the context"

    def kv_cache_seq_rm(self, seq_id, p0, p1):
        note(removed=seq_id)

    def decode(self, batch):
        pass


class Llama:
    def __init__(self, **how):
        self._ctx = _Context()
        note(loaded=how, sees_the_gpu=os.environ.get("CUDA_VISIBLE_DEVICES", "as the app does"), pid=os.getpid())

    def create_chat_completion(self, messages, **how):
        question = messages[-1]["content"]
        note(asked=messages, how=how)
        self._ctx.kv_cache_seq_rm(-1, 0, -1)                # as llama-cpp-python does before it reads a prompt
        self._ctx.decode("a batch")
        if question == "Fall.":
            os.kill(os.getpid(), signal.SIGSEGV)
        if question == "Hang.":
            time.sleep(60)
        if question == "Fail.":
            raise RuntimeError("out of memory")
        if question == "Who am I?":
            text = "You are Elena Marsh."
        else:
            text = "Let me check " + question.rstrip("?").split(" is ")[-1] + "."
        return {"choices": [{"message": {"content": " " + text + "\\n"}}]}
'''


@pytest.fixture
def small(monkeypatch, tmp_path):
    """The filler's module, with a model file that is there and the stand-in for llama_cpp in the process's way."""
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "llm.filler", raising=False)
    module = importlib.import_module("llm.filler")
    (tmp_path / "stand_in" / "llama_cpp").mkdir(parents=True)
    (tmp_path / "stand_in" / "llama_cpp" / "__init__.py").write_text(LLAMA_CPP)
    (tmp_path / "models").mkdir()
    (tmp_path / "models" / module.FILLER_MODEL_FILE).write_bytes(b"stand-in for the small model\n")
    monkeypatch.setattr(module, "MODELS_DIR", tmp_path / "models")
    monkeypatch.setenv("PYTHONPATH", str(tmp_path / "stand_in"))
    monkeypatch.setenv("FILLER_TEST_NOTES", str(tmp_path / "notes"))
    monkeypatch.delenv("CUDA_VISIBLE_DEVICES", raising=False)

    class Small:
        def __init__(self):
            self.module, self.fillers = module, []

        def filler(self):
            self.fillers.append(module.Filler())
            return self.fillers[-1]

        def notes(self, key):
            if not (tmp_path / "notes").exists():
                return []
            return [note for note in map(json.loads, (tmp_path / "notes").read_text().splitlines()) if key in note]

        def phrase_for(self, filler, question, wait=10.0):
            """What `then` was called with for `question`, or None when it was not called in time."""
            written, got = threading.Event(), []
            assert filler.ask(question, lambda *about: (got.append(about), written.set()))
            return got[0] if written.wait(wait) else None

        def falls(self, filler):
            """The process is asked the question it falls at, and has ended. Whether a phrase came of it."""
            got = []
            assert filler.ask("Fall.", lambda *about: got.append(about))
            program = filler._program
            for _ in range(200):
                if filler._program is not program:
                    break
                time.sleep(0.05)
            assert filler._program is not program, "the process did not end"
            return bool(got)

    small = Small()
    yield small
    for filler in small.fillers:
        filler.stop()


# ----- The test a phrase must pass -----

@pytest.mark.parametrize("question, phrase", [
    ("Who signed the lease?", "Let me check the lease."),
    ("What is the deductible on my home insurance?", "Let me check the deductible on your home insurance."),
    ("How much do we pay a month for the car insurance?", "Let me check the car insurance."),
    ("What is his number?", "Let me check his number."),
    ("Who is the plumber?", "Let me find out who the plumber is."),
    ("What did the vet say about Luna?", "Let me find what the vet said about Luna."),
    ("Summarize my travel bookings.", "Let me go through your travel bookings."),
    ("When are the bins collected?", "Let me look up when the bins are collected."),
    ("What\u2019s the plumber\u2019s number?", "Let me check the plumber's number."),
    # A word of the question's in another form is the question's: the small model wrote each of these.
    ("When does my passport expire?", "Let me check when your passport expires."),
    ("When does the home insurance renew?", "Let me check the home insurance for the renewal."),
    ("What did I agree to do?", "Let me check what you agreed to do."),
    ("What number do I call to make a claim on the house?", "Let me check the number for making a claim on the house."),
    ("How many people does the lentil soup serve?", "Let me check how many people the lentil soup serves."),
    ("What does she need to bring?", "Let me check what she needs to bring."),
    # What she says she will do is to look, or what was asked for in the user's own word for it. The first is
    # what the Orin NX wrote and did not say on 15 December, when only a phrase of looking was let through.
    ("summarize my expenses.", "Let me summarize your expenses."),
    ("Summarize all my expenses for the company.", "Let me summarize your expenses for the company."),
    ("Name everyone on the team.", "Let me name everyone on the team."),
    ("Give me a summary of the insurance policy.", "Let me summarize the insurance policy."),
    # A form of the question's word that no ending makes.
    ("How much did I spend in September?", "Let me check how much you spent in September."),
    ("What did I buy in August?", "Let me check what you bought in August."),
    ("Which kennels does Biscuit go to?", "Let me check which kennels Biscuit goes to."),
    ("How much electricity did we use in the whole of 2025?", "Let me check how much electricity you used in 2025."),
    # The words for what a question asks for name no fact: the small model wrote each of these, and until
    # 16 December none was said.
    ("When was the car last serviced?", "Let me check the car's last service date."),
    ("What day is the rubbish collected?", "Let me check the date for the rubbish collected."),
    ("How long does the chilli simmer for?", "Let me check the chilli simmer time."),
    ("How much is it a night?", "Let me check the price for a night."),
    ("How much did we pay for the sofa order in all?", "Let me check the total for the sofa order."),
    ("What have I been buying?", "Let me check what you've been buying."),
    # "Can you" is a request, and "your" in the phrase is his "my": that stays.
    ("Can you summarize my expenses?", "Let me summarize your expenses."),
    ("What do you recommend for the roof?", "Let me look at the roof."),
])
def test_a_phrase_of_the_questions_own_words_may_be_said(small, question, phrase):
    assert small.module.fit(question, phrase) == ""


@pytest.mark.parametrize("question, phrase, why", [
    # A word the user did not say could be a fact, or a guess at one: the model has seen no document.
    ("When does the lease end?", "Let me check the renewal date.", "words of its own: renewal"),
    ("Who is the plumber?", "Let me check Dev Okafor's number.", "words of its own: dev okafor's"),
    ("How much is the rent?", "Let me check the rent of 950 dollars.", "words of its own: 950 dollars"),
    ("How much is the road bike insured for?", "Let me check the road bike insurance.", "words of its own: insurance"),
    ("When was the boat launched?", "Let me check the launch in June.", "words of its own: june"),
    # A name made into "she": a guess at who it is. The Orin NX's of 16 December, in made-up words.
    ("What did Tobias say about the boat?", "Let me check what she's said about the boat.", "words of its own: she's"),
    ("Who is the plumber?", "The plumber is Dev Okafor.", "not the shape"),
    ("Who is the plumber?", "Let me check the plumber. He is Dev Okafor.", "not the shape"),
    ("Who is the plumber?", "Let me check the plumber", "not the shape"),
    ("Thanks.", "Let me know if you need anything else.", "words of its own: know need anything else"),
    ("How much did I spend?", "Let me add up what you spent.", "words of its own: add"),
    ("Who is the plumber?", "Let me tell you who the plumber is.", "words of its own: tell"),
    ("Who is the plumber?", "Sure, let me check the plumber.", "not the shape"),
    ("Who is the plumber?", "Let me check who the plumber is, I am happy to.", "an assistant's word"),
    ("When does our lease end?", "Let me check when our lease ends.", "speaks as the user"),
    ("What is it?", "Let me check what it is.", "names nothing"),
    ("Is the boiler under guarantee and who do we ring about the boiler when it fails at night?",
     "Let me check the boiler and who you ring about the boiler when it fails at night.", "too long"),
    # The question's "you" is her. Said back, it is him. The test puck, 25 December: "What do you recommend?"
    ("What do you recommend?", "Let me check what you recommend.", "asks him what he asked her"),
    ("What do you think?", "Let me check what you think.", "asks him what he asked her"),
    ("What do you recommend for my business?", "Let me check what you recommend for your business.",
     "asks him what he asked her"),
    ("Can you look into your own notes?", "Let me check your own notes.", "asks him what he asked her"),
])
def test_any_other_phrase_is_not_said(small, question, phrase, why):
    assert small.module.fit(question, phrase) == why


@pytest.mark.parametrize("wrote, said", [
    ("Let me check who supplies our water.", "Let me check who supplies your water."),
    ("Let me check where we are staying in Edinburgh.", "Let me check where you are staying in Edinburgh."),
    ("Let me check what Tobias and I write about.", "Let me check what Tobias and you write about."),
    ("Let me check what I was charged in May.", "Let me check what you were charged in May."),
    ("Let me check what I'm owed.", "Let me check what you're owed."),
    ("Let me check when I am due at the court.", "Let me check when you are due at the court."),
    ("Let me check the 9 am train.", "Let me check the 9 am train."),
    ("Let me check my passport.", "Let me check your passport."),
    ("Let me check the lease.", "Let me check the lease."),                 # "Let me" is hers
    ("You are Elena Marsh.", "You are Elena Marsh."),
    ("", ""),
])
def test_a_phrase_that_speaks_as_the_user_is_made_to_speak_to_him(small, wrote, said):
    """The small model writes the question's "we" and "our" back as they were: 11 of 258 phrases for the
    sets' questions (16 December), none of which was said."""
    assert small.module.said_to_the_user(wrote) == said


def test_the_plain_phrases_name_nothing_and_have_the_shape_of_a_phrase(small):
    """They are said without the test: every word of them is a small one, so there is no fact in them, and
    nothing an assistant says."""
    module = small.module
    assert len(module.PLAIN) >= 2, "two questions in a row should not hear the same"
    for phrase in module.PLAIN:
        assert module.fit("What is it?", phrase) == "names nothing", phrase
        assert len(phrase.split()) <= 6, phrase


def test_the_plain_phrases_are_given_one_after_another(small, monkeypatch):
    monkeypatch.setattr(small.module, "OPENINGS", ("Let me",))
    filler = small.filler()
    plain = small.module.PLAIN
    assert [filler.plain() for _ in range(len(plain) + 1)] == [*plain, plain[0]]


def test_what_is_said_while_the_conversation_is_read_names_nothing_and_looks_nothing_up(small):
    """Nothing of the documents is read for it, so it says nothing of looking, and it adds no fact."""
    module, filler = small.module, small.filler()
    assert len(module.THINKS) >= 2, "two replies in a row should not hear the same"
    for phrase in module.THINKS:
        assert not re.search(r"\b(check|look|find|documents?|records?)\b", phrase, re.IGNORECASE), phrase
        assert not re.search(module.ASSISTANT, phrase, re.IGNORECASE) and len(phrase.split()) <= 5, phrase
    assert [filler.thinks() for _ in range(len(module.THINKS) + 1)] == [*module.THINKS, module.THINKS[0]]


def test_what_is_said_does_not_always_begin_with_let_me(small):
    """The user, 21 December: "i dont want fillerts to always start with let me"."""
    module = small.module
    said = [module.opened("Let me check the lease.", turn) for turn in range(len(module.OPENINGS))]
    assert said == ["Let me check the lease.", "I'll check the lease.", "Okay, let me check the lease.",
                    "Give me a moment to check the lease.", "One moment, I'll check the lease.", "Let me just check the lease."]
    assert len({phrase.split(" check")[0] for phrase in said}) == len(said), "no two openings alike"
    assert module.opened("You are Elena Marsh.", 1) == "You are Elena Marsh.", "only what begins as it is tested"
    # The test puck, 25 December: "Give me a moment to summarize the report." sounds as if she were asking him.
    assert module.opened("Let me summarize the report.", 3) != "Give me a moment to summarize the report."
    assert "summarize" in module.opened("Let me summarize the report.", 3)
    for opening in module.OPENINGS:                 # nothing an assistant says, and nothing of the user's
        assert not re.search(module.ASSISTANT, opening, re.IGNORECASE) and len(opening.split()) <= 5, opening


def test_the_openings_go_on_from_one_phrase_to_the_next_written_or_plain(small):
    filler = small.filler()
    assert filler.start()
    first = small.phrase_for(filler, "What is the lease?")
    assert first[:2] == ("Let me check the lease.", "") and filler.wrote["written"] == "Let me check the lease."
    assert filler.plain() == "I'll look into that."
    assert small.phrase_for(filler, "What is the lease?")[0] == "Okay, let me check the lease."
    assert small.phrase_for(filler, "Who am I?")[:2] == ("You are Elena Marsh.", "not the shape"), "refused: as written"
    assert filler.plain() == "Give me a moment to check on that."


@pytest.mark.parametrize("name, value", [("ENABLED", False), ("PLAIN", ())])
def test_no_plain_phrase_when_the_phrases_are_switched_off_or_there_is_none(small, monkeypatch, name, value):
    monkeypatch.setattr(small.module, name, value)
    assert small.filler().plain() == ""


def test_the_examples_the_small_model_is_given_pass_the_test_themselves(small):
    for question, phrase in small.module.EXAMPLES:
        assert small.module.fit(question, phrase) == "", phrase


def test_what_the_small_model_is_given_is_the_question_and_no_document(small):
    """Its instructions, the examples as turns, and the question: it has no fact to say."""
    given = small.module.messages("Who signed the lease?")
    assert given[0] == {"role": "system", "content": small.module.SYSTEM}
    assert given[-1] == {"role": "user", "content": "Who signed the lease?"}
    assert [turn["role"] for turn in given[1:-1]] == ["user", "assistant"] * len(small.module.EXAMPLES)


# ----- The process -----

def test_the_process_writes_a_phrase_for_a_question(small, capsys):
    filler = small.filler()
    assert filler.start() and filler.ready.wait(10)
    phrase, why, took_s = small.phrase_for(filler, "What is the lease?")
    assert (phrase, why) == ("Let me check the lease.", "") and 0 <= took_s < 5
    assert filler.wrote == {"question": "What is the lease?", "phrase": "Let me check the lease.",
                            "written": "Let me check the lease.", "why": "", "took_s": took_s}
    assert f"[filler] The small model is loaded (0.0 s) and has read its instructions (0.00 s): " \
           f"{small.module.FILLER_MODEL_FILE} on the CPU, {small.module.THREADS} threads, process " in capsys.readouterr().out


def test_the_small_model_is_loaded_for_the_cpu_in_a_process_of_its_own(small):
    """On the Jetson's build a model loaded for the CPU still goes through the GPU's library, where a script
    fell on 14 December: in a process of its own that costs a phrase, and in the app's it would end the app."""
    import os
    filler = small.filler()
    assert filler.start() and filler.ready.wait(10)
    loaded, = small.notes("loaded")
    assert loaded["pid"] != os.getpid()
    assert loaded["loaded"] == {"model_path": str(small.module.MODELS_DIR / small.module.FILLER_MODEL_FILE),
                                "n_gpu_layers": 0, "n_ctx": small.module.N_CTX, "n_threads": small.module.THREADS,
                                "n_threads_batch": small.module.THREADS, "chat_format": "chatml", "verbose": False}
    assert loaded["sees_the_gpu"] == "as the app does"


def test_the_process_has_the_two_mends_of_the_jetsons_build(small):
    """As the app's own model (llm/engine.py): sequence 0 is named where llama-cpp-python says "every sequence",
    which that build takes for a mistake and stops at, and the GPU is waited for after every batch."""
    filler = small.filler()
    assert filler.start() and filler.ready.wait(10)
    assert small.phrase_for(filler, "What is the lease?")
    assert small.notes("removed") and all(note["removed"] == 0 for note in small.notes("removed"))
    assert len(small.notes("waited_for")) == len(small.notes("asked")) == 2


def test_the_instructions_are_read_before_the_first_question(small):
    """llama.cpp reads a prompt on from where it differs from the last: a question waits for its own words only."""
    filler = small.filler()
    assert filler.start() and filler.ready.wait(10)
    first, = small.notes("asked")
    assert first["asked"] == small.module.messages("Hello.") and first["how"]["max_tokens"] == 1
    small.phrase_for(filler, "What is the lease?")
    assert small.notes("asked")[1] == {"asked": small.module.messages("What is the lease?"),
                                       "how": {"max_tokens": small.module.MAX_TOKENS, "temperature": 0.0, "stop": ["\n"]}}


def test_a_question_asked_while_the_model_is_loaded_waits_for_it(small):
    filler = small.filler()
    assert filler.start()
    assert small.phrase_for(filler, "What is the lease?")[0] == "Let me check the lease."


def test_what_the_process_wrote_as_the_user_is_tested_and_given_on_as_said_to_him(small):
    filler = small.filler()
    assert small.phrase_for(filler, "Who supplies our water?")[:2] == ("Let me check Who supplies your water.", "")
    assert filler.wrote["phrase"] == "Let me check Who supplies your water."


def test_a_phrase_that_fails_the_test_comes_with_why(small):
    filler = small.filler()
    assert small.phrase_for(filler, "Who am I?")[:2] == ("You are Elena Marsh.", "not the shape")


def test_a_model_that_fails_writes_no_phrase_and_the_process_goes_on(small):
    filler = small.filler()
    assert small.phrase_for(filler, "Fail.")[:2] == ("", "the small model failed: out of memory")
    assert small.phrase_for(filler, "What is the lease?")[:2] == ("Let me check the lease.", "")
    assert len(small.notes("loaded")) == 1


def test_a_process_that_falls_is_started_again_and_the_app_is_not_touched(small, capsys):
    filler = small.filler()
    assert filler.start() and filler.ready.wait(10)
    assert not small.falls(filler), "the question it fell at has no phrase"
    assert small.phrase_for(filler, "What is the lease?")[:2] == ("Let me check the lease.", "")
    assert len({note["pid"] for note in small.notes("loaded")}) == 2
    assert ("[filler] The small model's process ended by itself (exit -11). It is started again; "
            "the app is not touched by it") in capsys.readouterr().out


def test_a_process_that_falls_again_and_again_is_given_up(small, capsys):
    filler = small.filler()
    for _ in range(small.module.FALLS_AN_HOUR + 1):
        assert not small.falls(filler)
    assert not filler.ask("What is the lease?", lambda *about: None)
    assert not filler.start()
    assert len(small.notes("loaded")) == small.module.FALLS_AN_HOUR + 1
    assert (f"That is {small.module.FALLS_AN_HOUR + 1} times in an hour: no phrase is said until the app is started "
            "again") in capsys.readouterr().out


def test_a_process_that_writes_nothing_is_ended_at_the_next_question(small, monkeypatch, capsys):
    """It would hold every phrase after it."""
    monkeypatch.setattr(small.module, "STUCK_AFTER_S", 0.5)
    filler = small.filler()
    assert filler.start() and filler.ready.wait(10)
    assert small.phrase_for(filler, "Hang.", wait=0.7) is None
    assert small.phrase_for(filler, "What is the lease?")[:2] == ("Let me check the lease.", "")
    assert len({note["pid"] for note in small.notes("loaded")}) == 2
    assert "[filler] The small model wrote nothing in 0 s, and its process is ended. It is started again" \
        in capsys.readouterr().out


def test_without_the_models_file_no_phrase_is_said_and_the_log_says_so_once(small, capsys):
    (small.module.MODELS_DIR / small.module.FILLER_MODEL_FILE).unlink()
    filler = small.filler()
    assert not filler.start()
    assert not filler.ask("What is the lease?", lambda *about: None)
    assert not filler.ask("What is the lease?", lambda *about: None)
    said = capsys.readouterr().out
    assert said.count("is missing: no phrase is said while an answer is worked out") == 1
    assert "setup/install_board.sh --stage models" in said
    assert small.notes("loaded") == []


def test_switched_off_nothing_is_started(small, monkeypatch):
    monkeypatch.setattr(small.module, "ENABLED", False)
    filler = small.filler()
    assert not filler.start() and not filler.ask("What is the lease?", lambda *about: None)
    assert small.notes("loaded") == []


def test_stopped_the_process_ends_and_is_not_started_again_by_itself(small, capsys):
    filler = small.filler()
    assert filler.start() and filler.ready.wait(10)
    program = filler._program
    filler.stop()
    assert program.wait(5) is not None and not filler.is_running()
    time.sleep(0.3)
    assert len(small.notes("loaded")) == 1
    assert "ended by itself" not in capsys.readouterr().out


def test_the_process_ends_when_the_app_does(small):
    """It reads its questions from the app: when there is nobody to write them, it is over."""
    import os
    program = subprocess.Popen(small.module._command(small.module.MODELS_DIR / small.module.FILLER_MODEL_FILE),
                               cwd=REPO / "aura", stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True,
                               env=dict(os.environ))
    assert json.loads(program.stdout.readline())["ready"] is True
    program.stdin.close()
    assert program.wait(10) == 0


def test_the_process_can_be_kept_from_the_gpu(small, monkeypatch):
    monkeypatch.setattr(small.module, "SEES_THE_GPU", False)
    filler = small.filler()
    assert filler.start() and filler.ready.wait(10)
    assert small.notes("loaded")[0]["sees_the_gpu"] == ""


def test_the_process_imports_nothing_of_the_app_but_the_engines_two_mends():
    """It is its own program: the bus, the speaker and the screen are the app's."""
    source = (REPO / "aura" / "llm" / "filler.py").read_text()
    imported = [line.strip() for line in source.splitlines()
                if line.strip().startswith(("from core", "from llm", "from speech", "from dialog",
                                            "from device", "from boot", "from screen", "import core", "import llm"))]
    assert imported == ["from core.config import MODELS_DIR",
                        "from llm.engine import _name_the_sequence, _wait_for_each_batch"]
