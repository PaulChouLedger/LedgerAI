"""She writes the summary report: what she is asked step by step, what is kept of it, and when she begins.

aura/llm/digest_writer.py is run as it is, with a stand-in for the model (it answers each kind of
call as the model might, a made-up figure among them) and for the ingest's documents. Whether the
9B's summaries are any good is not shown here: tools/simulate/digest_score.py counts that, on the two
sets made for it.
"""

import importlib
import json
import sys
from datetime import datetime
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]

PASSAGES = {
    "invoices.md": ["Harlow & Pike Café, invoice 102 of 1,240.00, due 2025-01-31, paid 2025-03-13.",
                    "Ferncastle Hotels pays on the 28th of each month."],
    "figures.md": ["Turnover 2024: 412,600. Turnover 2025: 462,100."],
    "prices.md": ["Strong white flour: 0.80 per kg in 2025, 0.96 per kg in 2026."],
}

PLAN = """KIND: a small bakery's accounts
TOPIC: who pays late | invoices.md
TOPIC: what flour costs | prices.md
TOPIC: how turnover changed | figures.md; nothing.md"""


@pytest.fixture
def modules(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    for name in ("llm.digest_writer",):
        monkeypatch.delitem(sys.modules, name, raising=False)
    from core.bus import bus
    bus.clear()
    writer = importlib.import_module("llm.digest_writer")
    from llm import digest
    yield writer, digest, bus
    bus.clear()


class Documents:
    """The ingest's documents as the writer asks for them."""

    def __init__(self, passages=PASSAGES):
        from ingest.records import Found
        self.found = {name: [Found(name, "", text, 0.0, (), n) for n, text in enumerate(texts)]
                      for name, texts in passages.items()}
        self.within_asked = []

    def files(self):
        return {name: {"size": 10, "mtime_ns": 1, "counted": {}} for name in self.found}

    def every(self):
        return [p for name in sorted(self.found) for p in self.found[name]]

    def within(self, question, files, most):
        self.within_asked.append((question, files))
        return [p for name in files for p in self.found.get(name, [])][:most]

    def settled(self):
        return True


class Model:
    """Answers each kind of call; notes what it was asked."""

    def __init__(self, writer, plan=PLAN):
        self.w, self.plan, self.asked = writer, plan, []

    def __call__(self, system, user, max_tokens=0, temperature=0.0, again=False, until=None, thinking=0, refused=None):
        self.asked.append(system)
        self.thinking = thinking
        if system == self.w.WHAT_THEY_ARE:
            return self.plan
        if system == self.w.FINDINGS:
            if "invoices.md" in user:
                return ("FINDING: Harlow & Pike Café paid invoice 102 of 1,240.00 on 2025-03-13, due 2025-01-31. | invoices.md\n"
                        "FINDING: Harlow & Pike Café owes 9,870.00 in all. | invoices.md")      # a figure no passage has
            if "prices.md" in user:
                return "FINDING: Flour went from 0.80 to 0.96 per kg. | prices.md"
            return "FINDING: Turnover went from 412,600 to 462,100. | figures.md"
        return ("Turnover went from 412,600 to 462,100, up 12%. Flour rose to 0.96 per kg. "
                "A loss of 7,450 was made in the summer.")     # the last sentence has a figure of nothing


def a_writer(modules, tmp_path, ask=None):
    w, digest, _bus = modules
    model = ask or Model(w)
    said = []
    writer = w.Writer(lambda system, user, tokens: model(system, user, tokens), Documents(), tmp_path, lambda s, d: said.append((s, d)))
    return writer, model, said


# --- The writing -------------------------------------------------------------------------

def test_a_summary_is_planned_gathered_worked_out_written_and_checked(modules, tmp_path):
    w, digest, _bus = modules
    writer, model, said = a_writer(modules, tmp_path)
    kept = writer.write({"state": digest.WRITING})
    assert kept["state"] == digest.READY and kept["kind"] == "a small bakery's accounts"
    assert [t["what"] for t in kept["topics"]] == ["who pays late", "what flour costs", "how turnover changed"]
    assert kept["topics"][2]["documents"] == ["figures.md"], "a document that is not there is left out"
    says = [f["says"] for f in kept["findings"]]
    assert not any("9,870" in s for s in says), "a finding with a figure its passages do not have is thrown away"
    assert any("1,240.00" in s for s in says)
    assert "12%" in kept["worked_out"] and "20%" in kept["worked_out"]
    assert [s["title"] for s in kept["sections"]] == [title for title, _how in w.SECTIONS]
    first = kept["sections"][0]["text"]
    assert "up 12%" in first and "7,450" not in first
    asked_again = (len(w.SECTIONS) - 1) * (w.SECTION_TRIES - 1)    # a section nothing is left of is asked again
    assert kept["left_out"] == len(w.SECTIONS) + asked_again, "one sentence of each answer had a figure of nothing"
    assert [s["text"] for s in kept["sections"][1:]] == [""] * (len(w.SECTIONS) - 1), "the same again is said once"
    assert kept["drafted"] == 2 * (len(w.SECTIONS) - 1) * w.SECTION_TRIES
    assert "given" not in kept, "what she was given of the documents is not kept"
    assert said[-1] == ("writing", 100) and [d for _s, d in said] == sorted(d for _s, d in said)
    assert model.asked.count(w.WHAT_THEY_ARE) == 1 and model.asked.count(w.FINDINGS) == 3


def test_a_summary_that_gives_way_goes_on_from_where_it_was(modules, tmp_path):
    w, digest, _bus = modules
    model, calls = Model(w), []

    def stops_at_the_third(system, user, tokens):
        calls.append(system)
        return None if len(calls) == 3 else model(system, user, tokens)

    writer = w.Writer(stops_at_the_third, Documents(), tmp_path)
    assert writer.write({"state": digest.WRITING}) is None
    so_far = writer.kept
    assert [t["done"] for t in so_far["topics"]] == [True, False, False]
    again = w.Writer(lambda s, u, t: (calls.append(s), model(s, u, t))[1], Documents(), tmp_path)
    kept = again.write(so_far)
    assert kept["state"] == digest.READY
    assert calls.count(w.WHAT_THEY_ARE) == 1, "what the documents are is not asked again"
    assert calls.count(w.FINDINGS) == 4, "the first thing is not gathered again; the one that gave way is"


def test_documents_she_cannot_tell_what_to_look_into_fail_with_why(modules, tmp_path):
    w, digest, _bus = modules
    writer = w.Writer(lambda s, u, t: Model(w, plan="KIND: papers\nTOPIC: one thing | invoices.md")(s, u, t), Documents(), tmp_path)
    kept = writer.write({})
    assert kept["state"] == digest.FAILED and kept["why"] == "she could not tell what to look into"


def test_no_documents_fail_with_why(modules, tmp_path):
    w, digest, _bus = modules
    kept = w.Writer(lambda s, u, t: "", Documents({}), tmp_path).write({})
    assert kept["state"] == digest.FAILED and "no documents" in kept["why"]


def test_figures_are_compared_as_numbers(modules):
    w, _digest, _bus = modules
    assert w.grounded("It cost 4,820 and 0.8 per kg.", "4,820.00 and 0.80")
    assert not w.grounded("Up 12%.", "12 months")
    assert w.figures("3 days, 28th, 1,240.00, 12%, 2025") == ["1240", "12%", "2025"]
    assert w.checked("It was 1,240.00. It was 9,999. It was late.", "1,240.00")[1] == 1


# --- When she begins ---------------------------------------------------------------------

class Settings:
    def __init__(self, on=True, from_hour=1, to_hour=6):
        self.values = {"digest_on": on, "digest_from": from_hour, "digest_to": to_hour}

    def get(self, key, default=None):
        return self.values.get(key, default)


class Clock:
    def __init__(self):
        self.t = 10_000.0

    def __call__(self):
        return self.t


def a_digester(modules, tmp_path, settings=None, hour=2, reading=False, model=None, documents=None):
    w, digest, bus = modules
    data = tmp_path / "data"
    (data / "input").mkdir(parents=True, exist_ok=True)
    for name in PASSAGES:
        (data / "input" / name).write_text("x")
    clock = Clock()
    model = model or Model(w)
    heard = []
    for event in ("digest.begin", "digest.ready", "digest.asks", "digest.end", "digest.progress"):
        bus.on(event, lambda event=event, **about: heard.append((event, about)))
    d = w.Digester(model, data, settings=settings or Settings(), reading=lambda: reading,
                   documents=lambda folder: documents or Documents(), clock=clock,
                   now=lambda: datetime(2026, 12, 20, hour, 14))
    clock.t += w.QUIET_S + 1
    return d, clock, heard, data, model


def test_it_is_begun_only_when_on_in_his_hours_quiet_open_and_nothing_is_read_through(modules, tmp_path):
    w, digest, bus = modules
    assert a_digester(modules, tmp_path / "a", Settings(on=False))[0].due() == "it is switched off"
    assert a_digester(modules, tmp_path / "b", hour=12)[0].due() == "it is not in his hours"
    assert a_digester(modules, tmp_path / "c", Settings(from_hour=22, to_hour=6), hour=23)[0].due() == ""
    assert a_digester(modules, tmp_path / "d", reading=True)[0].due() == "a document is being read through"
    d, clock, *_ = a_digester(modules, tmp_path / "e")
    assert d.due() == ""
    bus.emit("listener.state", state="listening")
    bus.emit("listener.state", state="waiting")
    assert d.due() == "somebody spoke to her a while ago"
    clock.t += w.QUIET_S + 1
    assert d.due() == ""
    bus.emit("lock.state", locked=True)
    assert d.due() == "she is locked"


def test_asked_for_now_it_is_begun_outside_his_hours_and_switched_off(modules, tmp_path):
    w, digest, bus = modules
    d, *_ = a_digester(modules, tmp_path, Settings(on=False), hour=14)
    bus.emit("digest.now")
    assert d.due() == ""


def test_the_first_is_written_and_said_to_be_ready(modules, tmp_path, capsys):
    w, digest, bus = modules
    d, clock, heard, data, _model = a_digester(modules, tmp_path)
    id = d.look()
    kept = digest.Digests(digest.folder(data)).one(id)
    assert kept["state"] == digest.READY and kept["title"] == "What your documents say, 20 December"
    assert [e for e, _a in heard if e != "digest.progress"] == ["digest.begin", "digest.ready", "digest.end"]
    assert _model.thinking == w.THINKS_TOKENS > 0, "she thinks before each call"
    out = capsys.readouterr().out
    assert f"[digest] The summary report {id} is ready" in out
    for words in ("Harlow", "Turnover", "flour", "invoices.md"):
        assert words not in out, "the log has no word of the documents"


def test_when_the_documents_change_she_asks_once_and_writes_when_he_says_yes(modules, tmp_path):
    w, digest, bus = modules
    d, clock, heard, data, _model = a_digester(modules, tmp_path)
    first = d.look()
    heard.clear()
    assert d.look() is None, "the documents are as they were: nothing"
    (data / "input" / "lease.md").write_text("y")
    assert d.look() is None and d.look() is None
    assert [e for e, _a in heard] == ["digest.asks"], "asked once, not at every look"
    bus.emit("digest.now")
    second = d.look()
    assert second and second != first
    assert digest.Digests(digest.folder(data)).one(second)["state"] == digest.READY


def test_asked_for_now_it_is_kept_across_a_start_of_the_app(modules, tmp_path):
    w, digest, bus = modules
    d, *_ = a_digester(modules, tmp_path, Settings(on=False), hour=14)
    bus.emit("digest.now")
    bus.clear()
    again, *_ = a_digester(modules, tmp_path, Settings(on=False), hour=14)
    assert again.due() == "", "the app started again in between: he still asked for it"
    id = again.look()
    store = digest.Digests(digest.folder(tmp_path / "data"))
    assert store.one(id)["state"] == digest.READY and not store.wanted()


def test_a_spoken_no_and_her_marks_reach_the_store(modules, tmp_path):
    w, digest, bus = modules
    d, clock, heard, data, _model = a_digester(modules, tmp_path)
    id = d.look()
    store = digest.Digests(digest.folder(data))
    bus.emit("digest.said", id=id)
    assert store.one(id)["said_aloud"] is True and store.to_say() is None
    (data / "input" / "lease.md").write_text("y")
    now = digest.documents_in(data / "input")
    bus.emit("digest.asked")
    assert store.to_ask(now) is False and store.asks(now) is True
    bus.emit("digest.not_now")
    assert store.asks(now) is False
    heard.clear()
    assert d.look() is None and heard == [], "he said no: nothing is asked and nothing is written"


def test_at_a_start_the_face_is_told_of_a_summary_not_yet_opened(modules, tmp_path):
    w, digest, bus = modules
    d, clock, heard, data, _model = a_digester(modules, tmp_path)
    id = d.look()
    heard.clear()
    d.start()
    d.stop()
    assert heard == [("digest.ready", {"id": id})]
    digest.Digests(digest.folder(data)).seen(id)
    heard.clear()
    d.start()
    d.stop()
    assert heard == []


def test_she_gives_way_when_spoken_to_and_makes_the_call_again(modules, tmp_path):
    w, digest, bus = modules
    calls = []

    def model(system, user, max_tokens=0, temperature=0.0, again=False, until=None, thinking=0, refused=None):
        calls.append(system)
        if len(calls) == 2:
            bus.emit("listener.state", state="listening")     # he speaks to her while she gathers
            assert until(), "the model is given up at its next token"
            bus.emit("listener.state", state="waiting")
        return Model(w)(system, user, max_tokens)

    d, clock, heard, data, _model = a_digester(modules, tmp_path, model=model)
    original = w.SETTLES_S
    w.SETTLES_S = -1.0
    try:
        id = d.look()
    finally:
        w.SETTLES_S = original
    assert digest.Digests(digest.folder(data)).one(id)["state"] == digest.READY
    assert calls.count(w.FINDINGS) == 4, "the call that gave way was made again"


def test_a_report_of_one_folder_is_written_of_that_folders_documents(modules, tmp_path):
    w, digest, bus = modules
    passages = {
        "Business/lease.md": ["The lease of the workshop is with Brackenfield."],
        "Business/tax.md": ["Tax for 2025 is filed."],
        "home.md": ["The plumber is Dev Okafor."],
    }
    data = tmp_path / "data"
    (data / "input" / "Business").mkdir(parents=True)
    for name in passages:
        (data / "input" / name).write_text("x")
    model = Model(w, plan="KIND: a folder\nTOPIC: the lease | Business/lease.md\n"
                  "TOPIC: the tax | Business/tax.md\nTOPIC: both | Business/lease.md; Business/tax.md")
    clock = Clock()
    d = w.Digester(model, data, settings=Settings(on=False), reading=lambda: False,
                   documents=lambda folder: Documents(passages), clock=clock,
                   now=lambda: datetime(2026, 12, 20, 14, 14), listens=True)
    clock.t += w.QUIET_S + 1
    bus.emit("digest.now", folder="Business")
    id = d.look()
    kept = digest.Digests(digest.folder(data)).one(id)
    assert kept["folder"] == "Business" and kept["state"] == digest.READY
    assert [d["name"] for d in kept["documents"]] == ["Business/lease.md", "Business/tax.md"]
    assert "home.md" not in json.dumps(kept.get("topics"))


def test_asked_for_now_with_the_switch_off_goes_on_while_she_is_locked(modules, tmp_path):
    """The user, 26 December, 07:33: a report goes on even if locked. With the overnight switch off
    it still finishes: he asked for it now."""
    w, digest, bus = modules
    calls = []

    def model(system, user, max_tokens=0, temperature=0.0, again=False, until=None, thinking=0, refused=None):
        calls.append(system)
        if len(calls) == 3:
            bus.emit("lock.state", locked=True)
        return Model(w)(system, user, max_tokens)

    d, clock, heard, data, _model = a_digester(modules, tmp_path, Settings(on=False), hour=14, model=model)
    bus.emit("digest.now")
    id = d.look()
    kept = digest.Digests(digest.folder(data)).one(id)
    assert kept["state"] == digest.READY and kept.get("asked_now") is True
    assert calls.count(w.WHAT_THEY_ARE) == 1
    assert d.due() == "she is locked", "a new one is still not begun while she is locked"


def test_locked_while_she_writes_it_goes_on(modules, tmp_path):
    w, digest, bus = modules
    calls = []

    def model(system, user, max_tokens=0, temperature=0.0, again=False, until=None, thinking=0, refused=None):
        calls.append(system)
        if len(calls) == 3:
            bus.emit("lock.state", locked=True)
        return Model(w)(system, user, max_tokens)

    d, clock, heard, data, _model = a_digester(modules, tmp_path, model=model)
    id = d.look()
    assert digest.Digests(digest.folder(data)).one(id)["state"] == digest.READY
    assert calls.count(w.WHAT_THEY_ARE) == 1


def test_a_summary_that_stopped_goes_on_while_she_is_locked(modules, tmp_path):
    w, digest, bus = modules
    d, clock, heard, data, _model = a_digester(modules, tmp_path)
    store = digest.Digests(digest.folder(data))
    id = store.begin(digest.documents_in(data / "input"))
    store.update(id, state=digest.STOPPED, asked_now=True)
    bus.emit("lock.state", locked=True)
    clock.t += w.SETTLES_S + 0.1
    assert d.due() == ""
    assert d.look() == id
    assert store.one(id)["state"] == digest.READY


def test_a_stopped_summary_that_goes_on_reads_writing_and_the_log_says_so(modules, tmp_path, capsys):
    """The user, 26 December, 13:30, on the Reports page: "says stopped but still going?"."""
    w, digest, bus = modules
    seen = []

    def model(system, user, max_tokens=0, temperature=0.0, again=False, until=None, thinking=0, refused=None):
        seen.append(store.one(id)["state"])
        return Model(w)(system, user, max_tokens)

    d, clock, heard, data, _model = a_digester(modules, tmp_path, model=model)
    store = digest.Digests(digest.folder(data))
    id = store.begin(digest.documents_in(data / "input"))
    store.update(id, state=digest.STOPPED, asked_now=True, done=17)
    row = digest.as_row(store.one(id), digest.documents_in(data / "input"))
    assert row["state"] == digest.STOPPED and row["asked_now"] is True
    assert d.look() == id
    assert seen and set(seen) == {digest.WRITING}, "while it is written again, the record says so"
    assert store.one(id)["state"] == digest.READY
    assert f"[digest] The summary report {id} goes on, at 17%" in capsys.readouterr().out


def test_while_the_lock_is_at_its_page_the_writing_gives_way(modules, tmp_path):
    """The lock's page is up: she speaks, and a voice is compared. The writing waits, as for a conversation."""
    import threading
    import time
    w, digest, bus = modules
    calls = []
    clock_box = []

    def page_down():
        bus.emit("lock.state", locked=True, asked=False)
        clock_box[0].t += w.SETTLES_S + 0.1

    def model(system, user, max_tokens=0, temperature=0.0, again=False, until=None, thinking=0, refused=None):
        calls.append(system)
        if len(calls) == 3:
            bus.emit("lock.state", locked=True, asked=True)
            threading.Timer(0.25, page_down).start()
        if until:
            started = time.monotonic()
            while time.monotonic() - started < 3:
                if until():
                    return ""
                time.sleep(0.02)
        return Model(w)(system, user, max_tokens)

    d, clock, heard, data, _model = a_digester(modules, tmp_path, model=model)
    clock_box.append(clock)
    id = d.look()
    kept = digest.Digests(digest.folder(data)).one(id)
    assert kept["state"] == digest.READY
    assert calls.count(w.WHAT_THEY_ARE) == 1


def test_a_new_overnight_summary_is_not_begun_while_she_is_locked(modules, tmp_path):
    w, digest, bus = modules
    d, *_ = a_digester(modules, tmp_path)
    bus.emit("lock.state", locked=True)
    assert d.due() == "she is locked" and d.look() is None


def test_one_removed_while_it_is_written_is_not_said_to_be_ready(modules, tmp_path):
    w, digest, bus = modules
    calls = []

    def model(system, user, max_tokens=0, temperature=0.0, again=False, until=None, thinking=0, refused=None):
        calls.append(system)
        if len(calls) == 2:
            bus.emit("digest.remove", id=d.writing)
            digest.Digests(digest.folder(data)).remove(d.writing)
        return Model(w)(system, user, max_tokens)

    d, clock, heard, data, _model = a_digester(modules, tmp_path, model=model)
    assert d.look() is None
    assert "digest.ready" not in [e for e, _a in heard]
    assert digest.Digests(digest.folder(data)).every() == []


# --- The model thinks first (llm/engine.py, chat_direct's `thinking`) ----------------------

class Completions:
    """llama-cpp-python's model as chat_direct's thinking uses it: a prompt in, text streamed out."""

    def __init__(self, *replies):
        self.replies, self.prompts = list(replies), []

    def tokenize(self, text, special=True):
        return [0] * (len(text) // 4)       # a token every four bytes

    def create_completion(self, prompt, max_tokens, temperature, top_p, stop, stream):
        self.prompts.append((prompt, max_tokens, stop))
        pieces, finish = self.replies.pop(0)
        for n, piece in enumerate(pieces):
            yield {"choices": [{"text": piece, "finish_reason": finish if n == len(pieces) - 1 else None}]}


class Formatter:
    def __call__(self, messages):
        return type("Made", (), {"prompt": f"<|im_start|>user\n{messages[-1]['content']}<|im_end|>\n"
                                           "<|im_start|>assistant\n<think>\n\n</think>\n\n"})()


@pytest.fixture
def engine(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    monkeypatch.delitem(sys.modules, "llm.engine", raising=False)
    module = importlib.import_module("llm.engine")

    def made(*replies, formatter=True):
        one = module.LLMEngine()
        one._llm, one._loaded = Completions(*replies), True
        one._formatter = Formatter() if formatter else None
        one._instructions_again = lambda: None
        return one
    return made


def test_she_thinks_and_only_what_follows_the_thought_is_given_back(engine):
    one = engine((["Two documents ", "disagree."], "stop"), (["TOPIC: the times"], "stop"))
    assert one.chat_direct("Plan.", "The list.", max_tokens=50, thinking=900) == "TOPIC: the times"
    (first, most, stop), (second, then_most, _stop) = one._llm.prompts
    assert first.endswith("assistant\n<think>\n") and "</think>" not in first, "the thought is left open"
    assert most == 900 and "</think>" in stop
    assert second == first + "Two documents disagree.\n</think>\n\n" and then_most == 50


def test_a_thought_that_runs_out_is_ended_for_her_and_she_answers_from_it(engine):
    one = engine((["And then ", "and then"], "length"), (["FINDING: late"], "stop"))
    assert one.chat_direct("Find.", "Passages.", thinking=200) == "FINDING: late"
    second = one._llm.prompts[1][0]
    assert second.endswith("and then" + "\n\nConsidering the limited time by the user, I have to give the solution "
                           "based on the thinking directly now.\n</think>\n\n")


def test_a_thought_given_up_gives_nothing(engine):
    one = engine((["Hm", "m"], "stop"))
    assert one.chat_direct("Find.", "Passages.", thinking=100, until=lambda: True) == ""
    assert len(one._llm.prompts) == 1


def test_without_thinking_nothing_changes(engine):
    one = engine(formatter=False)
    calls = []
    one._llm.create_chat_completion = lambda **how: calls.append(how) or {"choices": [{"message": {"content": " Hi. "}}]}
    assert one.chat_direct("Greet.", "Go.", thinking=100) == "Hi.", "a model without its own template does not think"
    assert one.chat_direct("Greet.", "Go.") == "Hi." and len(calls) == 2


def test_the_thought_is_kept_within_the_context(engine, monkeypatch):
    import llm.engine as module
    monkeypatch.setattr(module, "N_CTX", 1000)
    one = engine((["Hm."], "stop"), (["Yes."], "stop"))
    one._formatter = lambda messages: type("Made", (), {"prompt": "x" * 2000 + "<think>\n\n</think>\n\n"})()
    assert one.chat_direct("S.", "U.", max_tokens=100, thinking=2048) == "Yes."
    (_first, most, _stop), _second = one._llm.prompts
    assert most == 1000 - len("x" * 2000 + "<think>\n\n</think>\n\n") // 4 - 100 - 48, "it thinks only as far as the context has room"


def test_with_too_little_room_she_answers_without_thinking_and_with_none_not_at_all(engine, monkeypatch, capsys):
    import llm.engine as module
    monkeypatch.setattr(module, "N_CTX", 1000)
    one = engine((["Yes."], "stop"))
    one._formatter = lambda messages: type("Made", (), {"prompt": "x" * 3000 + "<think>\n\n</think>\n\n"})()
    assert one.chat_direct("S.", "U.", max_tokens=100, thinking=2048) == "Yes."
    [(prompt, most, _stop)] = one._llm.prompts
    assert prompt.endswith("<think>\n\n</think>\n\n") and most == 100
    one = engine()
    one._formatter = lambda messages: type("Made", (), {"prompt": "x" * 4000 + "<think>\n\n</think>\n\n"})()
    assert one.chat_direct("S.", "U.", max_tokens=100, thinking=2048) == "" and one._llm.prompts == []
    assert "a prompt that leaves no room for its answer is not asked" in capsys.readouterr().out


def test_a_sentence_cut_off_by_the_token_limit_is_not_shown(modules):
    w, _digest, _bus = modules
    assert w.checked("It was late. Suggestion 1: ask the", "") == ("It was late.", 0)


def test_a_finding_that_says_a_document_lacks_something_is_thrown_away(modules):
    """The user, 26 December, 14:15: a report said twice that a paper names nobody in its leadership,
    which names its founders each in a paragraph. She is given a few of a document's passages."""
    w, _digest, _bus = modules
    given = "[paper.pdf] The founders are A. Lee and B. Ruiz.\n\n[invoice.xlsx] Grand Total 4020.52"
    answer = ("FINDING: The whitepaper does not list specific individual names for the leadership team | paper.pdf\n"
              "FINDING: The paper contains no mentions of real estate | paper.pdf\n"
              "FINDING: The invoice does not explicitly link items to projects | invoice.xlsx\n"
              "FINDING: The founders are A. Lee and B. Ruiz | paper.pdf\n"
              "FINDING: The invoice gives a Grand Total of 4020.52 | invoice.xlsx")
    found = w.findings_of(answer, given, ["paper.pdf", "invoice.xlsx"])
    assert [f["says"] for f in found if not f.get("dropped")] == [
        "The founders are A. Lee and B. Ruiz", "The invoice gives a Grand Total of 4020.52"]
    assert sum(1 for f in found if f.get("dropped")) == 3, "counted with those whose figure is in nothing"
    for kept in ("Sales did not rise in May.", "The rent is not paid by the tenant but by the firm.",
                 "No payment was made in March.", "He says he does not want the boat sold."):
        assert not w.says_it_lacks(kept), kept


def test_her_drafting_and_what_was_said_already_are_left_out_of_a_section(modules):
    """The 9B on the user's four documents, 26 December: "Suggestions" ran on into "Wait, I need to
    check the sentence count. That draft is 6 sentences. 1. ...", and "What could not be told" began
    with the suggestions again."""
    w, _digest, _bus = modules
    before = "The invoice gives a total of 4020.52. Suggestion one is to check the tax."
    text = ("The invoice gives a total of 4020.52. The findings leave open how the budget was set. "
            "The findings leave open how the budget was set. Wait, I need to check the sentence count. "
            "That draft is 6 sentences. 1. The plan is late.")
    assert w.undrafted(text, before) == ("The findings leave open how the budget was set.", 6)
    assert w.undrafted("Let me check the constraints again. It is late.", "") == ("", 2)
    assert w.undrafted("Sales rose in May. Draft one went to the bank.", "")[0] == "Sales rose in May."
    assert w.undrafted("The rent was paid. I will see.", "")[1] == 1
    plain = "The workbook has two sheets, each with its own total. The berth costs 300 a month."
    assert w.undrafted(plain, "") == (plain, 0)


def test_a_workbooks_float_tail_is_written_as_two_decimals_and_a_fragment_is_no_finding(modules):
    """The same run: "a Subtotal (excl. tax) of 3714.099999999999", and a finding "biomed_27 stated a"."""
    w, _digest, _bus = modules
    assert w.tidied("A subtotal of 3714.099999999999 and tax of 306.42, in 2026.") == \
        "A subtotal of 3714.10 and tax of 306.42, in 2026."
    assert w.findings_of("FINDING: Kim stated a | a.md\nFINDING: Kim paid the rent late. | a.md", "", ["a.md"]) == \
        [{"says": "Kim paid the rent late.", "file": "a.md"}]


def test_a_section_is_given_what_each_document_is_about(modules, tmp_path):
    w, digest, _bus = modules
    writer, model, _said = a_writer(modules, tmp_path)
    asked = []
    writer._asked = lambda system, user, tokens: asked.append(user) or model(system, user, tokens)
    writer.write({"state": digest.WRITING})
    sections = [user for user in asked if user.startswith("[")]
    assert len(sections) == len(w.SECTIONS) + (len(w.SECTIONS) - 1) * (w.SECTION_TRIES - 1)
    assert all("What each document is about:\n- " in user and "Findings:\n" in user for user in sections)


def test_each_document_is_looked_into_on_its_own_beside_a_few_comparisons(modules):
    """The 9B on the user's four documents, 26 December, set every document beside another of a
    different matter (a game's guide and a hardware invoice) and looked into none alone."""
    w, _digest, _bus = modules
    names = ["guide.pdf", "invoice.xlsx", "chat.html", "paper.pdf"]
    answer = ("KIND: a startup's papers\n"
              "MATTER: a game | guide.pdf\nMATTER: hardware bought | invoice.xlsx\n"
              "MATTER: the company and its plans | chat.html; paper.pdf\n"
              "OWN: guide.pdf | What does a plot cost?\nOWN: invoice.xlsx | What was bought, and for how much?\n"
              "OWN: chat.html | What did they decide?\n"
              + "".join(f"TOPIC: Thing {n}? | guide.pdf; invoice.xlsx\n" for n in range(6)))
    assert w.matters_of(answer, names) == [("a game", ["guide.pdf"]), ("hardware bought", ["invoice.xlsx"]),
                                           ("the company and its plans", ["chat.html", "paper.pdf"])]
    kind, topics = w.topics_of(answer, names)
    assert kind == "a startup's papers"
    assert topics[:4] == [("What did they decide?", ["chat.html"]), (w._OF_ITS_OWN.format(name="paper.pdf"), ["paper.pdf"]),
                          ("What does a plot cost?", ["guide.pdf"]), ("What was bought, and for how much?", ["invoice.xlsx"])], \
        "a document with no line of its own is given one; those no comparison names come first"
    assert [what for what, _documents in topics[4:]] == [f"Thing {n}?" for n in range(w.COMPARED_MOST)]


def test_of_many_documents_those_no_comparison_names_are_looked_into_first(modules):
    w, _digest, _bus = modules
    names = [f"d{n}.md" for n in range(12)]
    answer = "KIND: x\n" + "".join(f"OWN: d{n}.md | Own {n}?\n" for n in range(12)) + \
             "".join(f"TOPIC: Thing {n}? | d{n}.md; d{n + 1}.md\n" for n in range(6))
    _kind, topics = w.topics_of(answer, names)
    assert len(topics) == w.TOPICS_MOST
    compared = topics[-w.COMPARED_MOST:]
    assert [what for what, _documents in compared] == [f"Thing {n}?" for n in range(w.COMPARED_MOST)]
    assert [documents[0] for _what, documents in topics[:-w.COMPARED_MOST]] == [f"d{n}.md" for n in range(5, 11)]


def test_a_day_a_scale_or_a_range_is_not_worked_out_as_a_change(modules):
    """The same run: "from 17 February to 18 March" was "up 6%", and "from 50k to 10-12M" "down 80%"."""
    w, _digest, _bus = modules
    for says in ("Messages from 17 February to 18 March.", "Buildings cost from 50k to 10–12M.",
                 "From the 3rd of May to the 9th of June.",
                 "The fleet's revenue ranges from $60,000 to $120,000 a month."):
        assert w.worked_out([{"says": says, "file": ""}]) == [], says
    assert w.worked_out([{"says": "From 1,200 in May to 1,500 in June.", "file": ""}])[0]["figure"] == "25%"


def test_a_finding_that_says_none_is_not_a_finding(modules):
    w, _digest, _bus = modules
    answer = ("FINDING: NONE regarding whether the totals align with the budgets. | a.md\nFINDING: None. | a.md\n"
              "FINDING: Nonetheless the rent rose. | a.md")
    assert [f["says"] for f in w.findings_of(answer, "", ["a.md"])] == ["Nonetheless the rent rose."]


def test_what_she_is_asked_does_not_set_documents_of_other_matters_against_each_other(modules):
    """The same report held a game's land price against a hardware invoice, and called two sheets'
    totals a discrepancy."""
    w, _digest, _bus = modules
    assert "Not one thing a document" not in w.WHAT_THEY_ARE
    assert "never set a document against one about another matter" in w.WHAT_THEY_ARE
    assert "\nMATTER: " in w.WHAT_THEY_ARE and "\nOWN: " in w.WHAT_THEY_ARE, "the lines topics_of reads"
    assert "different totals in them are not a disagreement" in w.FINDINGS
    assert "not one message after another" in w.FINDINGS
    how = dict(w.SECTIONS)
    assert "kind of document would show it" not in how["What could not be told"]
    assert "documents about the same matter" in how["What stands out"]


def test_the_times_of_the_findings_are_put_in_the_order_of_the_clock_by_code(modules):
    w, _digest, _bus = modules
    [line] = w.times_in_order([{"says": "Rosa Delgado saw him at 10.05 in the evening."},
                               {"says": "The receipt is timed 21:32, for 12.50."},
                               {"says": "Colin Ashby saw him at about 9.15 in the evening."},
                               {"says": "The shop opens at 7.30 am."}])
    said = line["says"]
    assert [said.index(at) for at in ("07:30", "21:15", "21:32", "22:05")] == \
        sorted(said.index(at) for at in ("07:30", "21:15", "21:32", "22:05"))
    assert "12:50" not in said, "a price is not a time"
    assert w.times_in_order([{"says": "It was paid at 9.15 pm."}]) == [], "one time has no order"


def test_the_order_of_the_clock_is_given_to_the_sections(modules, tmp_path):
    w, digest, _bus = modules
    user_of = []

    def model(system, user, tokens):
        if system == w.FINDINGS and "invoices.md" in user:
            return ("FINDING: Ferncastle pays at 22:05. | invoices.md\n"
                    "FINDING: Harlow & Pike Café paid invoice 102 of 1,240.00 at 21:15. | invoices.md")
        if system not in (w.WHAT_THEY_ARE, w.FINDINGS):
            user_of.append(user)
        return Model(w)(system, user, tokens)

    kept = w.Writer(model, Documents(), tmp_path).write({})
    assert kept["state"] == digest.READY
    assert "in the order of the clock (worked out): 21:15" in user_of[0]


def test_importing_the_writer_writes_nothing_whatever_is_said_on_the_bus(modules, tmp_path, monkeypatch):
    """The app's own writer hears the bus from its start (aura.py), not from being imported: these
    tests once left not_now.json, wanted.json and asked_aloud.json in the checkout's data/digests/."""
    w, digest, bus = modules
    from core import config
    monkeypatch.setattr(config, "DATA_DIR", tmp_path / "data")
    for event in ("digest.now", "digest.not_now", "digest.asked"):
        bus.emit(event)
    bus.emit("digest.said", id="2026-12-20_0114")
    assert not (tmp_path / "data").exists()
    w.digester.listen()
    bus.emit("digest.now")
    assert (tmp_path / "data" / "digests" / "wanted.json").exists(), "started, it does hear"


def test_a_plan_written_under_headings_is_read(modules):
    """The 9B's plan for the bakery, 26 December: "OWN:" alone on a line and a document a line under
    it, and MATTER lines with ; where | was asked for. Read as it was, she could not tell what to look into."""
    w, _digest, _bus = modules
    names = ["annual_figures.md", "bank_2025.xlsx", "lease_summary.txt", "loan_agreement.md", "trade_invoices_2025.md"]
    answer = """KIND: A bakery's financial records and business contracts.

MATTER:
Annual Profitability & Budgeting; annual_figures.md
Fixed Costs & Debt; lease_summary.txt; loan_agreement.md

OWN:
annual_figures.md | What is the profit growth between 2024 and 2025?
**trade_invoices_2025.md** | Are all invoices paid within the thirty-day terms, and which customers are late?

TOPIC:
1. Is the loan repayment schedule affecting the monthly bank balance more than expected? | loan_agreement.md; bank_2025.xlsx
- 2025 and 2026 figures: do they agree? | annual_figures.md"""
    assert w.matters_of(answer, names) == [("Annual Profitability & Budgeting", ["annual_figures.md"]),
                                           ("Fixed Costs & Debt", ["lease_summary.txt", "loan_agreement.md"])]
    kind, topics = w.topics_of(answer, names)
    assert kind == "A bakery's financial records and business contracts"
    assert ("What is the profit growth between 2024 and 2025?", ["annual_figures.md"]) in topics
    assert ("Are all invoices paid within the thirty-day terms, and which customers are late?", ["trade_invoices_2025.md"]) in topics
    assert ("Is the loan repayment schedule affecting the monthly bank balance more than expected?",
            ["loan_agreement.md", "bank_2025.xlsx"]) in topics
    assert {documents[0] for _what, documents in topics if len(documents) == 1} == set(names), "each looked into alone"


def test_a_documents_own_thing_is_given_its_maps_parts_and_other_things_the_passages(modules, tmp_path):
    """The user, 26 December, 21:08: "ingestion context map being used correctly when generating summary
    reports?" It was not: the plan read each map's whole, and a conversation's own thing was given the
    messages a search found, so the report said single messages and not what happened month by month."""
    w, digest, _bus = modules
    writer, _model, _said = a_writer(modules, tmp_path)
    month = "They agreed to buy the boat and split the berth. " * 9
    writer._made = {"chat.html": {"file": "chat.html", "parts": [{"called": f"month {n}", "about": f"{month}({n})"}
                                                                  for n in range(12)] + [{"called": "last", "about": None}]}}
    calls = writer._given({"what": "What was decided?", "documents": ["chat.html"], "own": True})
    assert len(calls) > 1 and all(len(given) <= w.CALL_CHARS + 2 for given in calls), "as many calls as the parts need"
    joined = "".join(calls)
    assert [joined.index(f"[chat.html, month {n}]") for n in range(12)] == sorted(joined.index(f"[chat.html, month {n}]")
                                                                                 for n in range(12)), "in their order"
    assert "[chat.html, last]" not in joined, "a part with nothing said of it is left out"
    assert writer._given({"what": "who pays late", "documents": ["invoices.md"], "own": True}) == \
        writer._given({"what": "who pays late", "documents": ["invoices.md"]}), "a document with no map: its passages"
    assert writer._given({"what": "What was decided?", "documents": ["chat.html"]}) == [], "not its own: searched"


def test_a_thing_of_several_calls_goes_on_from_the_call_it_gave_way_at(modules, tmp_path):
    w, digest, _bus = modules
    asked, stop = [], {"at": 2}

    def model(system, user, tokens):
        if system == w.FINDINGS:
            asked.append(user)
            if len(asked) == stop["at"]:
                return None
            return f"FINDING: In {user.split('[chat.html, ')[1].split(']')[0]} they agreed on the boat. | chat.html"
        return Model(w)(system, user, tokens)

    writer, _m, _said = a_writer(modules, tmp_path, ask=model)
    writer._made = {"chat.html": {"file": "chat.html", "parts": [{"called": f"month {n}", "about": "x " * 1800}
                                                                  for n in range(3)]}}
    kept = {"state": digest.WRITING, "kind": "k", "topics": [{"what": "What was decided?", "documents": ["chat.html"],
                                                               "own": True, "done": False}], "findings": []}
    assert writer.write(kept) is None
    stop["at"] = 0
    done = writer.write(writer.kept)
    months = [f["says"] for f in done["findings"]]
    assert months == [f"In month {n} they agreed on the boat." for n in range(3)], "none twice, none left out"


def test_documents_named_in_brackets_or_without_their_ending_are_read(modules):
    """The 9B's plan for the trial papers, 26 December: "TOPIC: Does the cinema receipt time conflict with
    the time witnesses saw the suspect? (receipt_fenwick_lane_cinema; statement_colin_ashby)". Read as it
    was, the thing was given all seven documents, and the witnesses' times were lost among them."""
    w, _digest, _bus = modules
    names = ["receipt_fenwick_lane_cinema.txt", "statement_colin_ashby.txt", "statement_rosa_delgado.txt",
             "charge_sheet.md", "police_report.md"]
    answer = ("KIND: a man's papers before a trial\n"
              "OWN: charge_sheet | What is he charged with?\nOWN: police_report.md | Who saw what?\n"
              "TOPIC: Does the receipt's time conflict with the witnesses? (receipt_fenwick_lane_cinema; statement_colin_ashby)\n"
              "TOPIC: Do the witnesses agree on the time? | statement_colin_ashby.txt, statement_rosa_delgado\n")
    _kind, topics = w.topics_of(answer, names)
    assert ("Does the receipt's time conflict with the witnesses?",
            ["receipt_fenwick_lane_cinema.txt", "statement_colin_ashby.txt"]) in topics
    assert ("Do the witnesses agree on the time?", ["statement_colin_ashby.txt", "statement_rosa_delgado.txt"]) in topics
    assert ("What is he charged with?", ["charge_sheet.md"]) in topics
    assert w._named("statement", {n.lower(): n for n in names}) == [], "a word is not a document"


def test_suggestions_questions_and_what_is_open_are_that_and_nothing_else(modules):
    """The 9B on the user's four documents, 26 December: "Suggestions" began with three sentences of what
    the paper says, and "What could not be told" with five."""
    w, _digest, _bus = modules
    said = "The total supply is 1,000 tokens. Check the invoice's grand total against the order. Ask who signs."
    assert w.only_what_it_is_for("Suggestions", said) == "Check the invoice's grand total against the order. Ask who signs."
    assert w.only_what_it_is_for("Suggestions", "You should confirm the date. You are rich.") == "You should confirm the date."
    said = "The game runs on a 20-minute tick. It remains unclear whether the raise will be met. Nobody knows when it opens."
    assert w.only_what_it_is_for("What could not be told", said) == "It remains unclear whether the raise will be met."
    assert w.only_what_it_is_for("Questions for you", "He paid 14.70. Did he go? Was it him?") == "Did he go? Was it him?"
    assert w.only_what_it_is_for("What the documents show", said) == said
    assert w.only_what_it_is_for("In short", said) == said
    assert w.only_what_it_is_for("In short", said + " It costs 300k. It ends in May.") == said


def test_findings_of_a_question_looked_into_in_two_documents_are_given_under_it(modules):
    """The 9B on the case, 26 December: given the receipt's 21:32 and the witness's 9.15 in a row, it said
    both and never that the one is against the other."""
    w, _digest, _bus = modules
    asked = "Does the receipt's time conflict with the sighting?"
    topics = [{"what": "What is the charge?", "documents": ["c.md"]},
              {"what": asked, "documents": ["r.txt", "s.txt"]}]
    findings = [{"says": "The charge is burglary.", "file": "c.md", "topic": "What is the charge?"},
                {"says": "Paid at 21:32.", "file": "r.txt", "topic": asked},
                {"says": "Seen at 9.15.", "file": "s.txt", "topic": asked}]
    assert w.Writer._as_read(findings, topics).splitlines() == [
        "- The charge is burglary. (c.md)", f"Looked into in two documents: {asked}",
        "- Paid at 21:32. (r.txt)", "- Seen at 9.15. (s.txt)"]
    assert w.Writer._as_read(findings).count("Looked into") == 0
    one_answered = [f for f in findings if f["file"] != "s.txt"]
    assert "Looked into" not in w.Writer._as_read(one_answered, topics), "a question one document answered is not shown"


def test_a_section_that_says_a_document_lacks_something_is_without_that_sentence(modules):
    """The 9B on the user's four documents, 26 December: "the whitepaper provides no specific proposed
    value", of a paper she had been given a few passages of."""
    w, _digest, _bus = modules
    text = "The paper sets the supply at 1,000. The whitepaper provides no specific value. It lacks a value anchor."
    assert w.checked(text, "supply 1,000") == ("The paper sets the supply at 1,000.", 2)


def test_days_late_are_worked_out_by_code(modules):
    """The 9B on the bakery, 26 December: two invoices paid six weeks late "remain unpaid"."""
    w, _digest, _bus = modules
    findings = [{"says": "Invoice 102 for Harlow & Pike Café has a Due date of 2025-01-31 and a Paid date of 2025-03-13.",
                 "file": "invoices.xlsx"},
                {"says": "Invoice 104 for Greyfield School has a Due date of 2025-01-31 and a Paid date of 2025-01-24.",
                 "file": "invoices.xlsx"},
                {"says": "The rent was due on 1 March 2025 and paid on 4 March 2025.", "file": "lease.md"}]
    late = w.days_late(findings)
    assert [d["figure"] for d in late] == ["41", "3"]
    assert late[0]["says"] == ("Invoice 102 for Harlow & Pike Café was paid on 2025-03-13, 41 days after it was due "
                               "on 2025-01-31 (worked out).")


def test_her_words_for_her_own_work_and_none_are_not_in_a_section(modules):
    """The 9B, 26 December: "Do the findings leave open the date?", "This section covers a criminal case",
    "the whitepaper states NONE regarding its value", five things the chat said in "What stands out", and
    a "Set aside" ending every list of suggestions, of the charge's date and of unpaid invoices."""
    w, _digest, _bus = modules
    assert w.only_what_it_is_for("In short", "This section covers a case file. It is long.") == \
        "These documents cover a case file. It is long."
    assert w.only_what_it_is_for("Questions for you", "Do the findings leave open the date? Who paid?") == "Who paid?"
    assert w.only_what_it_is_for("What could not be told", "The findings leave open whether he went.") == \
        "It is not clear whether he went."
    assert w.only_what_it_is_for("What the documents show", "The paper states NONE of it. It sets 1,000.") == "It sets 1,000."
    said = " ".join(f"Don stated on {n} May that he buys {n} things." for n in range(1, 5))
    assert w.only_what_it_is_for("What stands out", said + " Rent is late.") == \
        "Don stated on 1 May that he buys 1 things. Don stated on 2 May that he buys 2 things. Rent is late."
    assert w.only_what_it_is_for("Suggestions", "Set aside the charge date. Chase the recording.") == "Chase the recording."
    assert w.findings_of("FINDING: The paper states NONE regarding its value. | p.pdf", "", ["p.pdf"]) == []


def test_a_section_nothing_is_left_of_is_asked_again_once(modules, tmp_path):
    """The 9B on the bakery, 26 December: the last two sections were drafting and nothing else."""
    w, digest, _bus = modules
    writer, model, _said = a_writer(modules, tmp_path)
    answers = {}

    def drafts_first(system, user, tokens):
        if not user.startswith("["):
            return model(system, user, tokens)
        answers[system] = answers.get(system, 0) + 1
        return "Wait, let me draft this." if answers[system] == 1 else f"Ask whether {len(answers)} things are open?"

    writer._asked = drafts_first
    kept = writer.write({"state": digest.WRITING})
    assert all(s["text"] for s in kept["sections"])
    assert set(answers.values()) == {2}


def test_a_time_of_the_twelve_hours_is_given_with_its_twenty_four(modules):
    """The 9B on the case, 26 December: "21:32 occurs before the sightings at 9.15 and 10.05 in the evening"."""
    w, _digest, _bus = modules
    assert w.clocked("Seen at about 9.15 in the evening, paid at 21:32.") == \
        "Seen at about 9.15 in the evening (21:15), paid at 21:32."
    assert w.clocked("Opens at 8:30 am and shuts at 5.45 pm.") == "Opens at 8:30 am (08:30) and shuts at 5.45 pm (17:45)."
    assert w.clocked("It cost 9.15 in all.") == "It cost 9.15 in all."
    assert w.clocked("Back at 8:30 p.m. on Friday.") == "Back at 8:30 p.m. (20:30) on Friday."


def test_a_finding_cut_off_at_the_token_limit_is_no_finding(modules):
    w, _digest, _bus = modules
    answer = "FINDING: Kim paid the rent late in May. | a.md\nFINDING: messages.html details a financial arrangement where Don agrees"
    assert [f["says"] for f in w.findings_of(answer, "", ["a.md"])] == ["Kim paid the rent late in May."]


# --- Many documents (30 December: the report of 108 was not asked, its first prompt 1,441 tokens over) -----

FOLDERS = ["01_pleadings", "02_contracts", "03_letters", "04_money", "05_witnesses", "06_discovery"]


def many_documents(count=108):
    """`count` documents in six folders, as a case file has them, each of three passages."""
    return {f"case/{FOLDERS[n % 6]}/DOC{n:03d}_record_of_the_matter.pdf":
            [f"Record {n} sets out what was agreed about item {n} and who signed it. " * 4,
             f"The sum of {1000 + n}.50 was due in the month after.", "It was countersigned."] for n in range(count)}


WINDOW = 8192


class Counting:
    """The engine as the writer meets it: a prompt that leaves no room in the window for its answer is
    not asked, and the writer is told by how much (a token every three characters here, which is
    less than the 9B gives a name)."""

    def __init__(self, w, window=WINDOW, topics=10):
        self.w, self.window, self.topics, self.asked, self.refused = w, window, topics, [], []

    def __call__(self, system, user, tokens):
        over = (len(system) + len(user)) // 3 + tokens + 48 - self.window
        if over > 0:
            self.refused.append(over)
            raise self.w.TooLong(over)
        self.asked.append((system, user))
        if system in (self.w.WHAT_THEY_ARE, self.w.WHAT_THEY_ARE_MANY):
            return ("KIND: a person's papers before a trial\n"
                    + "".join(f"TOPIC: Do the records of affair {t} agree on what was due? | {t * 6 + 1}-{t * 6 + 3}; {t * 6 + 5}\n"
                              for t in range(self.topics))
                    + "MATTER: the pleadings | 1-40\nMATTER: the money | 41; 42; 43-108\n")
        if system == self.w.FINDINGS:
            files = [line[1:line.index("]")] for line in user.splitlines() if line.startswith("[")]
            return "".join(f"FINDING: It was countersigned by both of them in the end. | {file}\n" for file in files[:3])
        return f"Ask whether affair {len(self.asked)} was ever settled between them?"


def test_a_few_documents_are_listed_as_they_were_and_are_not_many(modules):
    w, _digest, _bus = modules
    about = {f"d{n}.md": f"Document {n} is about thing {n}. " * 20 for n in range(21)}
    names = sorted(about)
    assert not w.is_many(names, about), "a household's twenty-one"
    assert w.listed(names, about, w.ABOUT_CHARS) == "\n".join(f"- {name}: {about[name][:214]}" for name in names)
    assert w.listed(names, about, w.SECTION_ABOUT_CHARS) == "\n".join(f"- {name}: {about[name][:200]}" for name in names)
    case = {name: " ".join(texts) for name, texts in many_documents().items()}
    assert w.is_many(sorted(case), case)
    assert not w.is_many(sorted(case)[:20], case) and w.is_many(sorted(case)[:40], case)


def test_many_documents_are_listed_by_number_folder_by_folder_in_the_room_there_is(modules):
    w, _digest, _bus = modules
    about = {name: " ".join(texts) for name, texts in many_documents().items()}
    names = sorted(about)
    listing = w.listed_many(names, about, w.ABOUT_MANY_CHARS)
    lines = listing.splitlines()
    assert len(listing) <= w.ABOUT_MANY_CHARS
    assert lines[0] == "In the folder case/01_pleadings:" and lines[1].startswith("1. DOC000_record_of_the_matter.pdf: Record 0 sets out")
    assert sum(1 for line in lines if line.startswith("In the folder ")) == 6, "a folder is said once, not with every name"
    assert "case/01_pleadings/DOC" not in listing
    numbered = [line for line in lines if not line.startswith("In ")]
    assert [int(line.split(".")[0]) for line in numbered] == list(range(1, 109)), "in the order of the names"
    of_each = {len(line.split(": ", 1)[1]) for line in numbered}
    assert max(of_each) - min(of_each) <= 1 and min(of_each) >= w.ABOUT_EACH_LEAST, "each is given as much as the others"
    short = w.listed_many(names, about, 6000)
    assert "Record" not in short and "\n108. DOC" in short, "with no room for what they are about, they are listed by name alone"
    flat = w.listed_many(["a.md", "b.md"], {"a.md": "One.", "b.md": "Two."}, 1000)
    assert flat == "1. a.md: One.\n2. b.md: Two.", "no folders, no lines for them"
    mixed = w.listed_many(["a.md", "x/b.md"], {"a.md": "One.", "x/b.md": "Two."}, 1000)
    assert mixed == "In no folder:\n1. a.md: One.\nIn the folder x:\n2. b.md: Two."


def test_a_document_of_many_is_named_by_its_number_a_run_of_numbers_or_its_name(modules):
    w, _digest, _bus = modules
    names = sorted(many_documents(30))
    lower = w.called(names)
    assert w._named("3; 5-7; documents 9 to 10; #12; doc 14.", lower) == [names[n - 1] for n in (3, 5, 6, 7, 9, 10, 12, 14)]
    assert w._named("DOC000_record_of_the_matter.pdf; doc006_record_of_the_matter; " + names[2], lower) == [names[0], names[1], names[2]]
    assert w._named("31; 0; 29-400; 2019", lower) == [names[28], names[29]], "a number that is no document's is none"
    twice = w.called(["a/x.md", "b/x.md", "b/y.md"])
    assert "x.md" not in twice and twice["y.md"] == "b/y.md", "a name two folders have says neither"
    # ... and where they are not numbered, a number is not a document
    assert w._named("3; 2019-2020; notes.md", {"notes.md": "notes.md", "2019.md": "2019.md"}) == ["notes.md"]
    assert w._named("2019", {"notes.md": "notes.md", "2019.md": "2019.md"}) == ["2019.md"], "by its name without the ending, as before"


def test_the_plan_of_many_documents_is_its_topics_and_its_matters_by_number(modules):
    w, _digest, _bus = modules
    names = sorted(many_documents(30))
    answer = ("KIND: a person's papers before a trial.\n"
              "TOPIC: Do the two ledgers of 2019 agree on what was paid? | 4; 5\n"
              "TOPIC: Was the notice sent before the deadline | 7-9\n"
              "TOPIC: Who signed the loan? | DOC012_record_of_the_matter.pdf\n"
              "TOPIC: What is still owed?\n"
              "MATTER: the pleadings | 1-10\nMATTER: the money | 8; 11-30\n"
              "OWN: 3 | what it is for\n")
    kind, topics = w.topics_of_many(answer, names)
    assert kind == "a person's papers before a trial"
    assert topics == [("Do the two ledgers of 2019 agree on what was paid?", [names[3], names[4]]),
                      ("Was the notice sent before the deadline", names[6:9]),
                      ("Who signed the loan?", [names[2]]),
                      ("What is still owed?", names)], "one that names none is looked into in all of them; no document for its own sake"
    assert len(w.topics_of_many(answer + "TOPIC: More? | 1\n" * 20, names)[1]) == w.TOPICS_MOST
    assert w.matters_of(answer, names, w.called(names)) == [("the pleadings", names[:10]), ("the money", names[10:])], \
        "each document in the first matter that names it"


CASE = ["case/01/DOC001_Civil_Complaint.pdf", "case/01/DOC002_Answer.pdf", "case/04/DOC033_Ledger_Maya_Reed.pdf",
        "case/04/DOC033_Ledger_Maya_Reed.xlsx", "case/05/DOC043_Interview_Maya_Reed.pdf", "case/05/DOC044_Interview_Daniel_Cho.pdf",
        "case/09/A1_notes.md", "case/09/A1_other.md", "case/09/2019_minutes.md"]


def test_a_document_of_many_is_named_by_the_code_its_name_begins_with(modules):
    """The 9B named every one of the case's 108 so, 31 December ("DOC001; DOC002"), and none was found."""
    w, _digest, _bus = modules
    lower = w.called(CASE)
    assert w._named("DOC001; doc044; DOC033", lower) == [CASE[0], CASE[5], CASE[2], CASE[3]], \
        "a code the PDF and the workbook of one ledger begin with is both"
    assert w._named("A1", lower) == [], "a code two documents of different names begin with is neither"
    assert "2019" not in lower and w._named("2019", lower) == [], "a figure alone is a number, and no code"
    assert w._named("8", lower) == [CASE[7]], "the list's numbers are as they were"


def test_a_topic_line_that_asks_several_things_is_as_many_topics(modules):
    """The 9B, the case's 108, 31 December: its ten things to find out on one TOPIC line, each followed by its
    documents, and the report failed as "she could not tell what to look into"."""
    w, _digest, _bus = modules
    answer = ("KIND: A simulated legal case file set.\n\n"
              "TOPIC: Do the allegations in the complaint align with the answers?; DOC001; DOC002; "
              "Do the payments made to plaintiffs match the ledgers?; DOC033; Do the witness interviews agree?; "
              "DOC043; DOC044; What is still owed?\n\n"
              "MATTER: The alignment between the complaint and the defenses. DOC001; DOC002\n"
              "The interviews of the plaintiffs. DOC043; DOC044\n")
    kind, topics = w.topics_of_many(answer, CASE)
    assert topics == [("Do the allegations in the complaint align with the answers?", CASE[:2]),
                      ("Do the payments made to plaintiffs match the ledgers?", CASE[2:4]),
                      ("Do the witness interviews agree?", CASE[4:6]),
                      ("What is still owed?", CASE)]
    assert w.matters_of(answer, CASE, w.called(CASE)) == [
        ("The alignment between the complaint and the defenses", CASE[:2]), ("The interviews of the plaintiffs", CASE[4:6])], \
        "a document after the words and a space is a document"
    one = "TOPIC: Who signed; and when, the loan? | DOC001\n"
    assert w.topics_of_many(one, CASE)[1] == [("Who signed; and when, the loan?", [CASE[0]])], "a line that asks one thing is as it was"


def test_a_summary_of_108_documents_is_written_and_no_call_is_too_long(modules, tmp_path):
    w, digest, _bus = modules
    model = Counting(w)
    documents = Documents(many_documents())
    kept = w.Writer(model, documents, tmp_path).write({"state": digest.WRITING})
    assert kept["state"] == digest.READY and model.refused == []
    plan = [user for system, user in model.asked if system == w.WHAT_THEY_ARE_MANY]
    assert len(plan) == 1 and not any(system == w.WHAT_THEY_ARE for system, _user in model.asked)
    assert plan[0].startswith("In the folder case/01_pleadings:\n1. DOC000") and len(plan[0]) <= w.ABOUT_MANY_CHARS
    names = sorted(many_documents())
    assert len(kept["topics"]) == 10 and kept["topics"][0]["documents"] == [names[0], names[1], names[2], names[4]]
    assert not any(topic.get("own") or topic.get("query") for topic in kept["topics"]), "none is looked into for its own sake"
    assert [(m["what"], len(m["documents"])) for m in kept["matters"]] == [("the pleadings", 40), ("the money", 68)]
    assert documents.within_asked[0] == ("Do the records of affair 0 agree on what was due?", tuple(kept["topics"][0]["documents"]))
    sections = [user for system, user in model.asked if user.startswith("[a person's papers before a trial]")]
    assert len(sections) == len(w.SECTIONS) and all(section["text"] for section in kept["sections"])
    for user in sections:
        assert "These are 108 documents. The matters they are about:\n- the pleadings: 40 document(s)\n- the money: 68 document(s)\n" in user
        assert "What each document is about" not in user
        about = user.split("What the documents of the findings are about:\n")[1].split("\n\nFindings:\n")[0]
        assert 0 < len(about) <= w.SECTION_ABOUT_MANY_CHARS
        assert {line[2:].split(": ")[0] for line in about.splitlines()} == {f["file"] for f in kept["findings"]}, \
            "of the documents, those the findings are of"
    hows = {system for system, user in model.asked if user.startswith("[")}
    assert w.A_SECTION.format(how=w.SECTIONS_MANY["In short"]) in hows and w.A_SECTION.format(how=w.SECTIONS[0][1]) not in hows
    assert w.A_SECTION.format(how=w.SECTIONS[3][1]) in hows, "the other sections are told what they are always told"
    most = max((len(system) + len(user)) // 3 for system, user in model.asked)
    assert most < WINDOW - 2048 - 480, "with room for the whole of her thought, by this count"


def test_a_summary_of_many_that_gave_way_goes_on_as_one_of_many(modules, tmp_path):
    w, digest, _bus = modules
    model, calls = Counting(w), []

    def stops_at_the_fourth(system, user, tokens):
        calls.append(system)
        return None if len(calls) == 4 else model(system, user, tokens)

    writer = w.Writer(stops_at_the_fourth, Documents(many_documents()), tmp_path)
    assert writer.write({"state": digest.WRITING}) is None
    kept = w.Writer(model, Documents(many_documents()), tmp_path).write(writer.kept)
    assert kept["state"] == digest.READY
    assert sum(1 for system, _user in model.asked if system == w.WHAT_THEY_ARE_MANY) == 1, "the plan is not asked again"
    assert any("These are 108 documents." in user for _system, user in model.asked)


def test_a_prompt_the_engine_does_not_ask_is_made_shorter_and_asked_again(modules, tmp_path, capsys):
    """The list is counted in characters and the window is of tokens: names of many tokens a character."""
    w, digest, _bus = modules
    model = Counting(w, window=5200)
    kept = w.Writer(model, Documents(many_documents()), tmp_path).write({"state": digest.WRITING})
    assert kept["state"] == digest.READY
    assert len(model.refused) == 1, "made shorter by as much as it was over, and some: once is enough"
    plan = [user for system, user in model.asked if system == w.WHAT_THEY_ARE_MANY]
    assert len(plan) == 1 and len(plan[0]) < w.ABOUT_MANY_CHARS - 3 * model.refused[0]
    assert "\n108. DOC107_record_of_the_matter.pdf" in plan[0], "every document is still in it"
    assert f"[digest] What she was given was {model.refused[0]} tokens too long for her to be asked: it is made shorter" in capsys.readouterr().out


def test_documents_too_many_to_be_listed_fail_as_that_and_not_as_nothing_to_look_into(modules, tmp_path, capsys):
    w, digest, _bus = modules
    model = Counting(w)
    kept = w.Writer(model, Documents(many_documents(900)), tmp_path).write({"state": digest.WRITING})
    assert kept["state"] == digest.FAILED
    assert kept["why"] == "the list of the 900 documents is longer than she can take in at once"
    assert model.asked == [] and len(model.refused) == 1, "by name alone already, it can be made no shorter: not tried again"
    assert "tokens more than she can be asked" in capsys.readouterr().out


def test_a_prompt_that_is_not_asked_fails_the_summary_as_too_long_whatever_the_call(modules, tmp_path):
    """The puck, 30 December: "a prompt that leaves no room for its answer is not asked (1441 tokens
    over)", and the summary failed as "she could not tell what to look into"."""
    w, digest, _bus = modules

    def refuses_the_plan(system, user, tokens):
        raise w.TooLong(1441)

    kept = w.Writer(refuses_the_plan, Documents(), tmp_path).write({"state": digest.WRITING})
    assert kept["state"] == digest.FAILED and kept["why"] == "the list of the 3 documents is longer than she can take in at once"
    model = Model(w)

    def refuses_a_section(system, user, tokens):
        if user.startswith("["):
            raise w.TooLong(188)
        return model(system, user, tokens)

    kept = w.Writer(refuses_a_section, Documents(), tmp_path).write({"state": digest.WRITING})
    assert kept["state"] == digest.FAILED and kept["why"] == "what she was to read for it at once is longer than she can take in"
    assert kept["findings"] and not kept.get("sections"), "not kept as ready with sections of nothing"


def test_the_digester_fails_a_summary_whose_prompt_the_engine_does_not_ask_and_asks_it_once(modules, tmp_path, capsys):
    w, digest, bus = modules
    asked = []

    def model(system, user, max_tokens=0, temperature=0.0, again=False, until=None, thinking=0, refused=None):
        asked.append(system)
        refused(1441)               # as the engine does, and gives nothing
        return ""

    d, _clock, heard, data, _model = a_digester(modules, tmp_path, model=model)
    id = d.look()
    kept = digest.Digests(digest.folder(data)).one(id)
    assert kept["state"] == digest.FAILED and kept["why"] == "the list of the 3 documents is longer than she can take in at once"
    assert asked == [w.WHAT_THEY_ARE], "it is the same however often it is asked"
    assert ("digest.end", {"id": id, "state": digest.FAILED}) in heard
    out = capsys.readouterr().out
    assert "could not be finished: the list of the 3 documents is longer than she can take in at once" in out
    assert "she could not tell what to look into" not in out


def test_the_engine_tells_its_caller_that_a_prompt_was_not_asked_and_by_how_much(engine, monkeypatch):
    import llm.engine as module
    monkeypatch.setattr(module, "N_CTX", 1000)
    one = engine((["Hm."], "stop"), (["Yes."], "stop"))
    over = []
    one._formatter = lambda messages: type("Made", (), {"prompt": "x" * 4000 + "<think>\n\n</think>\n\n"})()
    assert one.chat_direct("S.", "U.", max_tokens=100, thinking=2048, refused=over.append) == ""
    assert over == [len("x" * 4000 + "<think>\n\n</think>\n\n") // 4 + 100 + 48 - 1000] and one._llm.prompts == []
    one._formatter = lambda messages: type("Made", (), {"prompt": "x" * 400 + "<think>\n\n</think>\n\n"})()
    assert one.chat_direct("S.", "U.", max_tokens=100, thinking=200, refused=over.append) == "Yes." and len(over) == 1, \
        "one that is asked is not said to be refused"
    # ... and a model given its chat as ChatML, which llama-cpp-python itself refuses
    one = engine(formatter=False)

    def too_long(**how):
        raise ValueError("Requested tokens (9633) exceed context window of 8192")

    one._llm.create_chat_completion = too_long
    assert one.chat_direct("S.", "U.", refused=over.append) == "" and over[-1] == 1441
    assert one.chat_direct("S.", "U.") == "", "nobody to tell: as it was"
