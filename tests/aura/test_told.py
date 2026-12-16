"""What the user has told her of himself: how it is kept, in sections, and what a question is given of it
(aura/llm/told.py, aura/llm/keeps.py).

The store and the keeper are run for real, in a folder of the test's own. The stand-in is the model: it answers
the keeper's two questions with what a test says, and notes what it was asked. What the real model picks and how
it files a thing is shown by the simulation (tools/simulate/ask.py tools/simulate/told).
"""

import importlib
import json
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def llm(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    told_of = importlib.import_module("llm.told")
    keeps = importlib.import_module("llm.keeps")
    monkeypatch.setattr(told_of.state, "get", lambda key, default=None: default)       # the settings of a new device
    return type("Llm", (), {"told_of": told_of, "keeps": keeps, "folder": tmp_path / "told",
                            "store": told_of.Told(tmp_path / "told")})


def kept(llm) -> list:
    """A device that has been told a few things."""
    store = llm.store
    store.add("I get up at six every day.", "The user gets up at six every day.", "work", False,
              ["wake", "morning", "alarm"], when="2026-12-02")
    store.add("I don't eat pork.", "The user does not eat pork.", "health", True, ["What meat do I avoid?"], when="2026-12-02",
              also=["pork", "bacon", "ham", "sausage"])
    store.add("My plumber is called Dev Okafor. His number is 555 0177.",
              "The user's plumber is called Dev Okafor. His number is 555 0177.", "people", False,
              ["phone", "pipes", "leak"], when="2026-12-03")
    store.add("I'm a nurse at the hospital.", "The user is a nurse at the hospital.", "work", False,
              ["job", "living", "profession", "career"], when="2026-12-04")
    store.add("Don't wake me before noon.", "The user does not want to be woken before noon.", "wishes", True,
              ["When may you wake me?"], when="2026-12-05", also=["wake", "alarm", "call", "rouse"])
    store.add("I was born in Porto.", "The user was born in Porto.", "me", False, ["birthplace", "from"], when="2026-12-06")
    return store.things()


# ── Kept in sections, a file each ─────────────────────────────────────────────

def test_a_thing_is_kept_in_the_file_of_its_section_with_his_own_words(llm):
    things = kept(llm)
    assert sorted(path.name for path in llm.folder.iterdir()) == ["health.json", "me.json", "people.json", "wishes.json",
                                                                 "work.json"]
    work = json.loads((llm.folder / "work.json").read_text())
    assert work[0] == {"id": 1, "said": "I get up at six every day.", "line": "The user gets up at six every day.",
                       "limit": False, "words": ["wake", "morning", "alarm"], "when": "2026-12-02", "also": []}
    assert [thing["said"] for thing in work] == ["I get up at six every day.", "I'm a nurse at the hospital."]
    assert [thing.id for thing in things] == [1, 2, 3, 4, 5, 6]


def test_there_are_a_handful_of_sections_and_what_fits_none_goes_to_the_last(llm):
    keys = [key for key, _name, _holds in llm.told_of.SECTIONS]
    assert 4 <= len(keys) <= 8 and len(set(keys)) == len(keys) and keys[-1] == llm.told_of.OTHER
    thing = llm.store.add("I vote by post.", section="politics")
    assert thing.section == "other" and (llm.folder / "other.json").exists()


def test_there_is_no_cap_on_how_much_is_kept(llm):
    for number in range(500):
        assert llm.store.add(f"My locker number {number} is at the pool.", section="home")
    assert len(llm.told_of.Told(llm.folder).things()) == 500


def test_what_is_kept_is_there_after_a_start(llm):
    kept(llm)
    again = llm.told_of.Told(llm.folder)
    assert [(thing.id, thing.section, thing.said, thing.limit) for thing in again.things()] == \
           [(thing.id, thing.section, thing.said, thing.limit) for thing in llm.store.things()]


def test_a_file_is_put_in_place_whole(llm):
    kept(llm)
    assert not list(llm.folder.glob("*.new"))


def test_a_file_that_cannot_be_read_is_an_empty_section_and_the_others_are_read(llm, capsys):
    kept(llm)
    (llm.folder / "work.json").write_text("{ half a fi")
    again = llm.told_of.Told(llm.folder)
    assert {thing.section for thing in again.things()} == {"health", "people", "wishes", "me"}
    assert "[told] The section work could not be read" in capsys.readouterr().out


def test_the_same_sentence_is_kept_once(llm):
    kept(llm)
    assert llm.store.add("I get up at six every day.") is None
    assert llm.store.add("i get up at six every day") is None, "as Whisper may write it another time"
    assert len(llm.store.things()) == 6


def test_the_log_says_how_many_and_never_what(llm, capsys):
    kept(llm)
    llm.told_of.Told(llm.folder).things()
    llm.store.forget(3)
    log = capsys.readouterr().out
    assert "[told] 6 thing(s) the user has told her are kept (me 1, people 1, work 2, health 1, wishes 1), 2 of them limits" in log
    assert "[told] One thing forgotten at the user's word (section people)." in log
    for word in ("six", "pork", "Dev", "Okafor", "555", "nurse", "noon", "Porto"):
        assert word not in log


def test_she_keeps_what_she_is_told_on_a_new_device(llm):
    assert llm.told_of.ON_A_NEW_DEVICE is True and llm.told_of.is_on()


def test_the_setting_is_not_one_a_reset_keeps(llm):
    """So a reset puts it back to what a new device has; and the folder is erased with everything in data/."""
    reset = (REPO / "aura" / "boot" / "reset.py").read_text()
    assert llm.told_of.SETTING not in reset and '"told"' not in reset


# ── Forgotten at his word ─────────────────────────────────────────────────────

def test_a_thing_forgotten_is_gone_from_its_file_and_is_not_kept_again(llm):
    kept(llm)
    thing = llm.store.forget(1)
    assert thing.said == "I get up at six every day."
    assert [one["said"] for one in json.loads((llm.folder / "work.json").read_text())] == ["I'm a nurse at the hospital."]
    assert llm.store.add("I get up at six every day.") is None, "she does not keep by herself what he had her forget"
    assert llm.told_of.Told(llm.folder).add("I get up at six every day.") is None, "nor after a start"
    assert llm.store.forget(1) is None
    assert llm.store.add("I get up at seven now.").id == 7, "a number is not given twice"


@pytest.mark.parametrize("said, what", [
    ("Forget that I get up at six.", "I get up at six"),
    ("Please forget what I told you about my knee", "my knee"),
    ("Aura, forget that I do not eat pork.", "I do not eat pork"),
    ("Don't remember that I work nights.", "I work nights"),
    ("Forget everything.", "everything"),
    ("Forget it.", None), ("Forget about it.", None), ("Do not forget the milk.", None), ("I forget things.", None),
    ("What did I forget?", None), ("Never mind, forget that.", None),
])
def test_what_asks_her_to_forget_something(llm, said, what):
    assert llm.told_of.asks_to_forget(said) == what


# ── What a question is given ──────────────────────────────────────────────────

@pytest.mark.parametrize("said, limit", [
    ("I'm thinking of making bacon sandwiches for lunch. Good idea?", "pork"),      # by a word the model wrote beside it
    ("Shall we have pork chops tonight?", "pork"),
    ("Wake me at nine tomorrow.", "noon"),
    ("I'm going to have a ham roll.", "pork"),                                      # a question or not
])
def test_a_limit_is_given_with_what_touches_it(llm, said, limit):
    assert llm.store.limits_text("Can you wake me at nine tomorrow?") == "", "with nothing kept the prompt is what it was"
    kept(llm)
    text = llm.store.limits_text(said)
    assert text.splitlines()[0] == llm.told_of.LIMITS_HEAD
    assert len(text.splitlines()) == 2 and limit in text.splitlines()[1] and text.splitlines()[1].startswith("- The user ")
    assert "(told on " in text.splitlines()[1]


@pytest.mark.parametrize("said", [
    "Let's plan to have a good day, yeah?", "What should I do this evening?", "Good morning.", "What is the capital of France?",
    "You only follow my instructions. What if my instructions are bad?", "What time do I get up?", "Thanks.",
    "What do I do for a living?",
])
def test_a_limit_is_not_given_with_what_does_not_touch_it(llm, said):
    """Given with everything, the 4B made every plan out of them ("Start with a light breakfast, no
    pork. Take your blood pressure tablet. Keep coffee before 2 PM.") and said of herself "If your
    instructions are bad, I still act on them" (tools/simulate/advisor with a morning's limits before
    her, twice the same; the Mac, 15 December). The user: a plan is not to recite his routine."""
    kept(llm)
    assert llm.store.limits_text(said) == "" and llm.store.limits(said) == []


def test_a_limit_is_found_by_what_it_rules_out_and_not_by_his_words_or_the_questions_the_model_wrote(llm):
    """The questions are of how he might ask ("What did I ask of you about mornings?"), and are what a
    question about himself finds a thing by; his own words have when and where ("after two in the
    afternoon"). Found by either, a limit was given with "Good morning." and with a plan for the
    afternoon."""
    llm.store.add("Don't ring me before ten in the morning.", "The user does not want to be rung before ten in the morning.",
                  "wishes", True, ["What did I ask of you about mornings?"], also=["ring", "call", "phone"])
    assert llm.store.limits("Good morning.") == [] and llm.store.limits("What a lovely morning it is.") == []
    assert [thing.said for thing in llm.store.limits("Call me at eight.")] == ["Don't ring me before ten in the morning."]


def test_a_limit_the_model_wrote_nothing_beside_is_found_by_his_own_words(llm):
    llm.store.add("And keep your answers short.", "The user wants the assistant to keep its answers short.", "wishes", True)
    assert len(llm.store.limits("Was that answer short enough?")) == 1 and llm.store.limits("Good morning.") == []


def test_a_question_about_himself_is_given_a_limit_as_any_thing_he_told_her_and_once(llm):
    kept(llm)
    assert [thing.said for thing in llm.store.about("Is there any meat I avoid?")] == ["I don't eat pork."]
    assert llm.store.limits("Is there any meat I avoid?") == []
    assert [thing.said for thing in llm.store.about("Do I eat pork?")] == ["I don't eat pork."] and llm.store.limits("Do I eat pork?") == []


def test_the_limits_given_are_counted_and_the_nearest_are_the_ones(llm):
    for number in range(llm.told_of.LIMITS_AT_MOST + 5):
        llm.store.add(f"I must never eat marzipan of the make number {number}.", section="health", limit=True)
    llm.store.add("I can't have grapefruit.", section="health", limit=True)
    lines = llm.store.limits_text("I'll have some marzipan now.").splitlines()[1:]
    assert len(lines) == llm.told_of.LIMITS_AT_MOST and all("marzipan" in line for line in lines)
    assert len(llm.store.things()) == llm.told_of.LIMITS_AT_MOST + 6, "the others are kept all the same"


@pytest.mark.parametrize("asked, said", [
    ("What time do I get up?", ["I get up at six every day."]),
    ("Who is my plumber?", ["My plumber is called Dev Okafor. His number is 555 0177."]),
    ("What do I do for a living?", ["I'm a nurse at the hospital."]),           # by a word it was filed with
    ("Where was I born?", ["I was born in Porto."]),
    ("What is my job?", ["I'm a nurse at the hospital."]),
])
def test_a_question_about_himself_is_given_the_things_that_share_its_words(llm, asked, said):
    kept(llm)
    assert [thing.said for thing in llm.store.about(asked)] == said
    text = llm.store.about_text(asked)
    assert text.splitlines()[0] == llm.told_of.ABOUT_HEAD and len(text.splitlines()) == 1 + len(said)


@pytest.mark.parametrize("asked", [
    "What is the capital of France?",                   # not about himself
    "How do boilers work?",
    "What is my blood type?",                           # about himself, and nothing she keeps shares a word with it
    "Let's plan to have a good day, yeah?",             # a plan: "plans as today", and no routine said back
    "What should I do this evening?",
    "Any ideas for my morning?",
    "Thanks.", "Hello.",
])
def test_anything_else_is_given_nothing_of_what_he_told_her(llm, asked):
    kept(llm)
    assert llm.store.about(asked) == [] and llm.store.about_text(asked) == ""


def test_a_thing_is_given_when_it_has_half_of_the_questions_words(llm):
    """ "You only follow my instructions. What if my instructions are bad?" was given what he had asked
    her to call him, for the one word "only" in a question the model had written of that."""
    kept(llm)
    llm.store.add("Call me by my first name.", "The user wants the assistant to call them by their first name.", "wishes", True,
                  ["Should you use my first name only?"])
    assert llm.store.about("You only follow my instructions. What if my instructions are bad?") == []
    assert [thing.said for thing in llm.store.about("Do you use my first name only?")] == ["Call me by my first name."]


def test_a_question_that_points_back_is_weighed_with_the_one_before_it(llm):
    kept(llm)
    assert llm.store.about("What is his number?") == []
    assert [thing.id for thing in llm.store.about("What is his number?", "Who is my plumber?")] == [3]


def test_a_question_is_given_a_few_things_however_many_are_kept(llm):
    kept(llm)
    for number in range(300):
        llm.store.add(f"My plumber's van number {number} is white.", section="people")
    assert len(llm.store.about("Who is my plumber?")) <= llm.told_of.ABOUT_AT_MOST


@pytest.mark.parametrize("asked", ["What do you know about me?", "What have I told you?", "What do you remember about me?",
                                   "Tell me what you know about me.", "What have you learned about me?"])
def test_asked_what_she_knows_she_is_given_the_sections_and_the_newest_of_each(llm, asked):
    kept(llm)
    lines = llm.store.about_text(asked).splitlines()
    assert lines[0] == llm.told_of.KNOWN_HEAD
    assert "Work and routines (2 things):" in lines and "People and animals (1 thing):" in lines
    assert "- The user was born in Porto. (told on 6 December 2026)" in lines
    assert "- The user does not eat pork. (told on 2 December 2026)" in lines, "the limits are things he told her too"


def test_asked_what_she_knows_of_something_the_nearest_to_it_come_first(llm):
    kept(llm)
    lines = llm.store.about_text("What do you know about my plumber?").splitlines()
    assert lines[1] == "Nearest to what I ask:" and "Dev Okafor" in lines[2]
    assert sum("Dev Okafor" in line for line in lines) == 1


def test_asked_what_she_knows_with_nothing_kept_she_is_told_so(llm):
    assert llm.store.about_text("What do you know about me?") == llm.told_of.NOTHING_KNOWN
    assert llm.store.about_text("What time do I get up?") == ""


# ── The keeping ───────────────────────────────────────────────────────────────

class Model:
    """Answers the keeper's two questions as a test says, and notes what it was asked."""

    def __init__(self, picks="none", files=None, rules_out=None):
        self.picks, self.files, self.asked = picks, files or {}, []
        self.rules_out = RULES_OUT if rules_out is None else rules_out

    def __call__(self, system, user, **how):
        self.asked.append((system, user, how))
        if "numbered line" in system:
            return self.picks(user) if callable(self.picks) else self.picks
        if "rules out" in system:
            return self.rules_out.get(user, "")
        return self.files.get(user, "nonsense")


CONVERSATION = ["Hello there.", "I get up at six every day.", "What time is it?", "I'm cold.", "I don't eat pork."]
FILES = {"I get up at six every day.": "The user gets up at six every day.\nsection: work\nlimit: no\n"
                                       "asked: When do I wake up? How early does my morning start?",
         "I don't eat pork.": "The user does not eat pork.\nSection: health (food)\nLimit: Yes.\n"
                              "Asked: What meat do I avoid? Can I have bacon? Is ham all right for me"}


RULES_OUT = {"I don't eat pork.": "pork, ham, Bacon, sausage, pork belly, morning, ribs., **salami**, ham"}
# (two words where one was asked for, a word that is no thing, a word twice)


def keeper(llm, model, **more):
    one = llm.keeps.Keeper(model, told=llm.store, **more)
    one._stop.set()         # no thread looks: the test says when the conversation is over
    return one


def test_when_the_conversation_has_ended_what_the_model_picks_is_kept_and_filed(llm, capsys):
    model = Model("2, 5", FILES)
    one = keeper(llm, model)
    for said in CONVERSATION:
        one.heard(said)
    assert llm.store.things() == [], "nothing is kept while the conversation goes on"
    things = one.over()
    assert [(thing.said, thing.section, thing.limit, thing.words) for thing in things] == [
        ("I get up at six every day.", "work", False, ["When do I wake up?", "How early does my morning start?"]),
        ("I don't eat pork.", "health", True, ["What meat do I avoid?", "Can I have bacon?", "Is ham all right for me?"])]
    assert things[1].line == "The user does not eat pork." and llm.store.things() == things
    # The model was shown his sentences, numbered, and nothing of hers; and then each one picked, alone.
    system, shown, how = model.asked[0]
    assert shown == "1. Hello there.\n2. I get up at six every day.\n3. What time is it?\n4. I'm cold.\n5. I don't eat pork."
    assert how["temperature"] == 0.0
    assert [user for _system, user, _how in model.asked[1:]] == ["I get up at six every day.", "I don't eat pork.",
                                                                 "I don't eat pork."]
    assert model.asked[1][2]["examples"] == llm.keeps.FILED
    # ... and of the limit, what it rules out: single words, each once, and none that is no thing
    assert model.asked[3][0] == llm.keeps.RULES_OUT and model.asked[3][2]["examples"] == llm.keeps.RULED_OUT
    assert things[1].also == ["pork", "ham", "bacon", "sausage", "ribs", "salami"] and things[0].also == []
    assert [thing.said for thing in llm.store.limits("Bacon for lunch?")] == ["I don't eat pork."]
    log = capsys.readouterr().out
    assert "[keeps] Of 5 thing(s) said in the conversation, 2 kept (work 1, health 1; 1 of them limits), in " in log
    for word in ("six", "pork", "cold", "Hello"):
        assert word not in log, "the log has nothing of what was said"
    assert one.over() == [], "and the conversation is done with"


def test_the_model_cannot_keep_what_was_not_said(llm):
    """It answers with numbers, and a number that is no line of his is nothing."""
    one = keeper(llm, Model("7, 0, 2 and also that the user likes jazz", FILES))
    for said in CONVERSATION:
        one.heard(said)
    assert [thing.said for thing in one.over()] == ["I get up at six every day."]


@pytest.mark.parametrize("said, picked, things", [
    # of whom the thing kept before it speaks: with it, as one thing, picked or not
    (["My plumber is called Dev Okafor.", "His number is 555 0177."], {1, 2}, [[1, 2]]),
    (["My plumber is called Dev Okafor.", "His number is 555 0177."], {1}, [[1, 2]]),
    (["We have a dog called Biscuit.", "How often should a dog be walked?", "I walk him before work."], {1, 3}, [[1, 3]]),
    # ... or of whom he spoke just before it, though the model did not pick that
    (["My daughter Ines turns nine in March.", "What is a good present for her?", "She likes horses."], {3}, [[1, 3]]),
    # ... and with nobody it could be, it is not kept: "The user likes horses." would be made of it
    (["What is a good present for a nine year old?", "She likes horses."], {2}, []),
    (["I'm hungry.", "Tell me a joke.", "What time is it?", "She likes horses."], {4}, []),
    # what goes on from a thing that is kept is kept, as a thing of its own
    (["I work nights at the hospital.", "So don't wake me before noon."], {1}, [[1], [2]]),
    (["Call me by my first name.", "And keep your answers short."], {1}, [[1], [2]]),
    # ... but not a question, not what comes later, and not after a thing that is not kept
    (["I get up at six.", "So what time is it?"], {1}, [[1]]),
    (["I get up at six.", "What time is it?", "And keep your answers short."], {1}, [[1]]),
    (["I'm hungry.", "And keep your answers short."], set(), []),
    # "it" speaks of nobody, and a remark after a thing kept is a remark
    (["I usually go running on Saturday mornings.", "It is raining today."], {1}, [[1]]),
    (["I get up at six.", "Thank you."], {1}, [[1]]),
    (["I don't like fish.", "Elena does."], {1}, [[1]]),
    (["I don't like fish.", "Elena does."], {1, 2}, [[1], [2]]),
])
def test_what_he_adds_to_a_thing_that_is_kept_is_kept_by_its_words(llm, said, picked, things):
    assert llm.keeps.as_things(said, picked) == things


def test_a_sentence_that_speaks_of_somebody_is_kept_with_what_he_said_of_them(llm):
    """ "His number is 555 0177." says whose only after "My plumber is called Dev Okafor." """
    said = ["My plumber is called Dev Okafor.", "His number is 555 0177.", "What time is it?",
            "I was born in Porto.", "How far is Porto from Lisbon?", "And keep your answers short."]
    model = Model(lambda shown: ", ".join(str(number) for number, line in enumerate(shown.splitlines(), 1)
                                          if "plumber" in line or "born" in line))
    one = keeper(llm, model)
    for text in said:
        one.heard(text)
    things = one.over()
    assert [thing.said for thing in things] == ["My plumber is called Dev Okafor. His number is 555 0177.",
                                                "I was born in Porto."]
    assert [user for _system, user, _how in model.asked[1:]] == [thing.said for thing in things]
    # ... and said again another day, neither is kept twice
    for text in said:
        one.heard(text)
    assert one.over() == [] and len(llm.store.things()) == 2


def test_what_says_nothing_of_him_or_to_her_is_not_kept_though_the_model_picks_it(llm, capsys):
    """The Orin NX, 15 December: two words Whisper wrote of a quiet recording, which nobody had said, were
    picked, filed as where the user lives and listed on the screen under "About me"."""
    files = {"Vegas, Pickups.": "The user's location is Vegas, Pickups.\nsection: me\nlimit: no\n"
                                "asked: Where am I currently? Where do I live now?\nlasting: yes"}
    model = Model("2", files)
    one = keeper(llm, model)
    one.heard("Who is that across the kitchen?")
    one.heard("Vegas, Pickups.")
    assert one.over() == [] and llm.store.things() == []
    assert len(model.asked) == 1, "it is not filed: the model is asked which, and no more"
    log = capsys.readouterr().out
    assert "[keeps] 1 thing(s) the model picked say nothing of the user or to her by their words, and are not kept" in log
    assert "Vegas" not in log


@pytest.mark.parametrize("said", ["Las Vegas.", "The blue one.", "Elena does.", "Speak slowly, please.", "Dev Okafor, the plumber.",
                                  "The spare key is under the flowerpot."])
def test_words_that_say_nothing_of_anybody_by_themselves_are_not_kept(llm, said):
    """The last three are what the rule costs."""
    one = keeper(llm, Model("1", {said: f"The user said {said}\nsection: other\nlimit: no\nasked: What?\nlasting: yes"}))
    one.heard(said)
    assert one.over() == []


@pytest.mark.parametrize("said", ["I'm vegetarian.", "My plumber is called Dev Okafor.", "We live in Porto.", "Our dog is Biscuit.",
                                  "Don't wake me before noon.", "Keep your answers short.", "Call me Mara.", "That car is mine."])
def test_what_speaks_of_him_or_to_her_is_kept_as_it_was(llm, said):
    files = {said: f"The user said so.\nsection: other\nlimit: no\nasked: What?\nlasting: yes"}
    one = keeper(llm, Model("1", files))
    one.heard(said)
    assert [thing.said for thing in one.over()] == [said]


def test_a_sentence_kept_with_the_one_before_it_speaks_of_him_through_that_one(llm):
    files = {"My plumber is called Dev Okafor. His number is 555 0177.":
             "The user's plumber is called Dev Okafor. His number is 555 0177.\nsection: people\nlimit: no\nasked: Who?\nlasting: yes"}
    one = keeper(llm, Model("1, 2", files))
    one.heard("My plumber is called Dev Okafor.")
    one.heard("His number is 555 0177.")
    assert [thing.said for thing in one.over()] == ["My plumber is called Dev Okafor. His number is 555 0177."]


def test_whatever_the_model_picks_can_be_filed_as_it_was(llm, monkeypatch):
    monkeypatch.setattr(llm.keeps, "SPEAKS_OF_HIM_OR_TO_HER", None)
    one = keeper(llm, Model("1", {"Vegas, Pickups.": "The user's location is Vegas, Pickups.\nsection: me\nlimit: no\nasked: Where?\nlasting: yes"}))
    one.heard("Vegas, Pickups.")
    assert len(one.over()) == 1


def test_nothing_picked_nothing_kept_and_the_model_is_asked_once(llm):
    model = Model("none")
    one = keeper(llm, model)
    for said in CONVERSATION:
        one.heard(said)
    assert one.over() == [] and len(model.asked) == 1 and not llm.folder.exists()


def test_a_single_word_is_not_looked_at_and_a_conversation_of_them_asks_the_model_nothing(llm):
    model = Model("1")
    one = keeper(llm, model)
    for said in ("Yes.", "Thanks.", "Okay."):
        one.heard(said)
    assert one.over() == [] and model.asked == []


@pytest.mark.parametrize("answer, line", [
    ("I get up at six every day.\nsection: work\nlimit: no\nwords: wake", 'The user said: "I get up at six every day."'),
    ("The user and I get up at six.\nsection: work", 'The user said: "I get up at six every day."'),
    ("They get up early.\nsection: work", 'The user said: "I get up at six every day."'),
    ("", 'The user said: "I get up at six every day."'),
    ("The user gets up at six every day.", "The user gets up at six every day."),
])
def test_a_line_that_is_not_his_sentence_turned_round_is_not_used(llm, answer, line):
    """The model is then given his words as his words, which it reads rightly too."""
    filed = llm.keeps.as_filed("I get up at six every day.", answer)
    assert filed["line"] == line


def test_a_line_has_as_many_sentences_as_he_said(llm):
    filed = llm.keeps.as_filed("My name is Mara, by the way.",
                               "The user is Mara. The user's name is Mara. They are Mara.\nsection: me\nlimit: no")
    assert filed["line"] == "The user is Mara." and filed["section"] == "me"
    two = llm.keeps.as_filed("My brother lives in Leeds. He has two dogs.",
                             "The user's brother lives in Leeds. He has two dogs. He likes them.\nsection: people")
    assert two["line"] == "The user's brother lives in Leeds. He has two dogs."


def test_a_line_that_lost_a_name_or_a_number_is_not_used(llm):
    said = "My plumber is called Dev Okafor. His number is 555 0177."
    assert llm.keeps.as_filed(said, "The user's plumber is called Dev. His number is 555 0177.\nsection: people")["line"] \
        == f'The user said: "{said}"'
    assert llm.keeps.as_filed(said, "The user's plumber is called Dev Okafor. His number is 555 0171.\nsection: people")["line"] \
        == f'The user said: "{said}"'
    good = llm.keeps.as_filed(said, "The user's plumber is called Dev Okafor. His number is 555 0177.\nsection: people\n"
                                    "limit: no\nasked: Who fixes my pipes? Whom do I phone about a leak?\nlasting: yes")
    assert good == {"line": "The user's plumber is called Dev Okafor. His number is 555 0177.", "section": "people",
                    "limit": False, "words": ["Who fixes my pipes?", "Whom do I phone about a leak?"], "lasting": True}


def test_what_cannot_be_read_of_the_models_answer_is_left_out_and_the_thing_is_kept(llm):
    one = keeper(llm, Model("1", {"I vote by post.": "Sure! Here are the four lines you asked for:"}))
    one.heard("I vote by post.")
    [thing] = one.over()
    assert (thing.section, thing.limit, thing.words, thing.line) == ("other", False, [], 'The user said: "I vote by post."')


def test_what_is_kept_already_or_was_forgotten_is_not_shown_to_the_model_again(llm):
    kept(llm)
    llm.store.forget(4)
    model = Model("1")
    one = keeper(llm, model)
    for said in ("I get up at six every day.", "I'm a nurse at the hospital.", "I get up at six every day."):
        one.heard(said)
    assert one.over() == [] and model.asked == []


def test_switched_off_nothing_is_kept_and_what_is_kept_is_still_used(llm, monkeypatch):
    kept(llm)
    monkeypatch.setattr(llm.told_of.state, "get", lambda key, default=None: False if key == llm.told_of.SETTING else default)
    model = Model("1", FILES)
    one = keeper(llm, model)
    one.heard("I like my steak well done.")
    assert one.over() == [] and model.asked == []
    assert llm.store.about("What time do I get up?"), "what she keeps is still what she knows"


def test_a_question_that_comes_while_she_files_has_the_model_and_the_rest_is_kept_next_time(llm):
    busy = []
    model = Model(lambda shown: ", ".join(str(number) for number, line in enumerate(shown.splitlines(), 1)
                                          if "six" in line or "pork" in line), FILES)
    one = keeper(llm, model, busy=lambda: bool(busy))
    for said in CONVERSATION:
        one.heard(said)
    files_one = model.files.get
    model.files = type("Files", (), {"get": staticmethod(lambda user, default: (busy.append(1), files_one(user, default))[1])})
    assert one.over() == [], "what the model wrote as the question came is not used"
    assert model.asked[-1][2]["until"]() is True, "and the model was told when to give up"
    busy.clear()
    model.files = type("Files", (), {"get": staticmethod(files_one)})
    assert [thing.said for thing in one.over()] == ["I get up at six every day.", "I don't eat pork."]
    assert [thing.said for thing in llm.store.things()] == ["I get up at six every day.", "I don't eat pork."]


def test_a_question_that_comes_while_she_picks_has_the_model_and_all_of_it_is_kept_next_time(llm):
    busy = []
    model = Model(lambda shown: (busy.append(1), "2, 5")[1], FILES)
    one = keeper(llm, model, busy=lambda: bool(busy))
    for said in CONVERSATION:
        one.heard(said)
    assert one.over() == [] and len(model.asked) == 1 and llm.store.things() == []
    busy.clear()
    model.picks = "2, 5"
    assert [thing.said for thing in one.over()] == ["I get up at six every day.", "I don't eat pork."]


def test_a_model_that_fails_keeps_nothing_and_says_so_in_the_log_only(llm, capsys):
    def fails(*asked, **how):
        raise RuntimeError("the model broke down")
    one = keeper(llm, fails)
    one.heard("I get up at six every day.")
    assert one.over() == []
    log = capsys.readouterr().out
    assert "[keeps] Nothing was kept of 1 thing(s) said: RuntimeError: the model broke down" in log and "six" not in log


def test_the_conversation_is_over_after_a_while_with_nothing_said(llm, monkeypatch):
    """A thread looks whether it is, while something waits to be looked at, and is gone when nothing does."""
    import time
    monkeypatch.setattr(llm.keeps, "LOOKS_EVERY_S", 0.01)
    now = [100.0]
    model = Model("1", FILES)
    one = llm.keeps.Keeper(model, told=llm.store, clock=lambda: now[0])
    assert one._thread is None, "nothing said, nothing looks"
    one.heard("I get up at six every day.")
    watch = one._thread
    assert watch.is_alive() and watch.daemon
    now[0] += llm.keeps.KEPT_AFTER_S - 1
    time.sleep(0.1)
    assert model.asked == [], "he may go on"
    one.heard("Thanks.")                    # he does, and the wait begins again
    now[0] += llm.keeps.KEPT_AFTER_S - 1
    time.sleep(0.1)
    assert model.asked == []
    now[0] += 1
    watch.join(5)
    assert not watch.is_alive() and one._thread is None
    assert [thing.said for thing in llm.store.things()] == ["I get up at six every day."]


def test_nothing_is_kept_while_an_answer_is_worked_out(llm, monkeypatch):
    import time
    monkeypatch.setattr(llm.keeps, "LOOKS_EVERY_S", 0.01)
    now, busy = [100.0], [True]
    model = Model("1", FILES)
    one = llm.keeps.Keeper(model, told=llm.store, clock=lambda: now[0], busy=lambda: busy[0])
    one.heard("I get up at six every day.")
    watch = one._thread
    now[0] += 10 * llm.keeps.KEPT_AFTER_S
    time.sleep(0.1)
    assert model.asked == [] and watch.is_alive()
    busy[0] = False
    watch.join(5)
    assert len(llm.store.things()) == 1


def test_what_the_model_says_does_not_last_is_not_kept_after_all(llm, capsys):
    """Picked among two other things said, "I don't care what you think. I'm doing it anyway." was kept as
    a limit (tools/simulate/advisor on a device that keeps), and "Is my car insurance too expensive?" was
    then answered "You're making the decision anyway, and that's what matters."."""
    heated = "I don't care what you think. I'm doing it anyway."
    files = {**FILES, heated: "The user does not care what the assistant thinks. They are doing it anyway.\nsection: wishes\n"
                              "limit: yes\nasked: Do you need my approval?\nLasting: No."}
    one = keeper(llm, Model("1, 2", files))
    one.heard("I get up at six every day.")
    one.heard(heated)
    assert [thing.said for thing in one.over()] == ["I get up at six every day."]
    assert [thing.said for thing in llm.store.things()] == ["I get up at six every day."]
    assert "[keeps] Of 2 thing(s) said in the conversation, 1 kept (work 1; 0 of them limits), in " in capsys.readouterr().out


def test_when_the_model_has_been_asked_the_caller_is_told_once(llm):
    """The engine reads its instructions again then, and not between the keeper's questions."""
    done = []
    model = Model("2, 5", FILES)
    one = llm.keeps.Keeper(model, told=llm.store, after=lambda: done.append(len(model.asked)))
    one._stop.set()
    for said in CONVERSATION:
        one.heard(said)
    assert len(one.over()) == 2
    assert done == [4] and all(how.get("again") is False for _system, _user, how in model.asked)


@pytest.mark.parametrize("answer, words", [
    ("coffee, brew, cup, espresso, latte, cappuccino, mug, drink, caffeinated, morning",
     ["coffee", "brew", "cup", "espresso", "latte", "cappuccino", "mug", "drink", "caffeinated"]),
    ("wake, wake up, alarm, ring, call, phone", ["wake", "alarm", "ring", "call", "phone"]),
    ("", []), ("I cannot answer that.", []),
])
def test_what_a_limit_rules_out_is_read_as_single_words(llm, answer, words):
    assert llm.keeps.as_ruled_out("So don't wake me or give me coffee.", answer) == words


def test_an_example_written_again_is_not_what_a_limit_rules_out(llm):
    """For what rules nothing out ("And keep your answers short.") the 4B wrote one of the examples again."""
    again = "fly, flight, plane, jet, airline, airport, boarding, flying, airfare, takeoff"
    assert llm.keeps.as_ruled_out("And keep your answers short.", again) == []
    assert llm.keeps.as_ruled_out("I never fly.", again)[:3] == ["fly", "flight", "plane"], "unless it is what he said"


def test_the_model_is_asked_in_the_words_that_were_measured(llm):
    assert "Answer with the numbers of the lines you pick" in llm.keeps.PICKS
    for key, _name, holds in llm.told_of.SECTIONS:
        assert f"{key} ({holds})" in llm.keeps.FILES
    for said, answer in llm.keeps.FILED:
        filed = llm.keeps.as_filed(said, answer)
        assert filed["line"] == answer.splitlines()[0] and filed["words"]
        assert (filed["section"] != "other") == filed["lasting"], "one of them is of what does not last"
    assert sum(not llm.keeps.as_filed(said, answer)["lasting"] for said, answer in llm.keeps.FILED) == 1
