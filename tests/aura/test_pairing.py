"""A phone or computer is let in to the upload page by somebody at the device, and by nothing else.

These tests run aura/device/pairing.py with a clock of their own, so five
minutes and thirty days take no time. What the upload page does with it over
HTTPS is in test_upload_page.py.
"""

import hashlib
import json
import stat
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
DAY = 24 * 3600


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self) -> float:
        return self.now


@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend(str(REPO / "aura"))
    from device import pairing
    return pairing


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def pairing(module, tmp_path, clock):
    return module.Pairing(tmp_path / "upload_sessions.json", clock=clock, timer=clock)


# --- the key and the code ----------------------------------------------------------

def test_there_is_nothing_to_be_let_in_with_until_the_page_is_opened(pairing):
    assert pairing.shown() == {"key": "", "code": "", "let_in": "", "paired": 0}
    assert pairing.take_key("") == ""
    assert pairing.take_code("") == ("", "closed")
    assert pairing.take_code("000000") == ("", "closed")


def test_opening_the_page_makes_a_key_of_128_bits_and_six_digits_new_each_time(pairing):
    seen = set()
    for _ in range(20):
        pairing.open()
        shown = pairing.shown()
        assert len(shown["key"]) == 22 and set(shown["key"]) <= set("ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_")
        assert len(shown["code"]) == 6 and shown["code"].isdigit()
        seen.add((shown["key"], shown["code"]))
    assert len({key for key, _code in seen}) == 20
    assert len({code for _key, code in seen}) > 15


def test_the_key_lets_the_first_one_in_and_nobody_after(pairing):
    pairing.open()
    key = pairing.shown()["key"]
    token = pairing.take_key(key)
    assert token and pairing.knows(token)
    assert pairing.take_key(key) == "", "a photograph of the screen is worth nothing afterwards"
    assert pairing.shown()["key"] == ""


def test_a_wrong_key_lets_nobody_in_and_leaves_the_key_as_it_is(pairing):
    pairing.open()
    key = pairing.shown()["key"]
    for wrong in ("", key[:-1], key + "A", key.swapcase(), "é", "A" * 22):
        assert pairing.take_key(wrong) == ""
    assert pairing.take_key(key)


def test_the_key_and_the_code_die_when_the_page_is_closed(pairing):
    pairing.open()
    shown = pairing.shown()
    pairing.close()
    assert pairing.shown() == {"key": "", "code": "", "let_in": "", "paired": 0}
    assert pairing.take_key(shown["key"]) == ""
    assert pairing.take_code(shown["code"]) == ("", "closed")


def test_the_key_and_the_code_die_five_minutes_after_the_page_was_opened_whatever_happens(pairing, clock):
    pairing.open()
    shown = pairing.shown()
    clock.now += 299.9
    assert pairing.shown()["key"] == shown["key"] and pairing.shown()["code"] == shown["code"]
    clock.now += 0.1
    assert pairing.take_key(shown["key"]) == ""
    assert pairing.take_code(shown["code"]) == ("", "closed")
    assert pairing.shown() == {"key": "", "code": "", "let_in": "", "paired": 0}
    pairing.open()
    assert pairing.take_key(pairing.shown()["key"]), "the page opened again has a key again"


def test_the_right_code_is_not_taken_until_the_room_is_confirmed(pairing):
    pairing.open()
    code = pairing.shown()["code"]
    assert pairing.take_code(code, confirmed=False) == ("", "room")
    assert pairing.shown()["code"] == code and pairing.shown()["let_in"] == ""
    assert pairing.take_code(wrong_code(pairing), confirmed=False) == ("", "wrong")
    token, why = pairing.take_code(code, confirmed=True)
    assert token and why == "" and pairing.knows(token)


def test_the_code_lets_one_in_once_and_the_key_is_still_good_for_another(pairing):
    pairing.open()
    shown = pairing.shown()
    token, why = pairing.take_code(shown["code"])
    assert token and why == "" and pairing.knows(token)
    assert pairing.take_code(shown["code"]) == ("", "closed")
    assert pairing.shown()["let_in"] == "computer"
    other = pairing.take_key(shown["key"])
    assert other and other != token
    assert pairing.shown() == {"key": "", "code": "", "let_in": "phone", "paired": 2}


def wrong_code(pairing) -> str:
    return "%06d" % ((int(pairing.shown()["code"]) + 1) % 1_000_000)


def test_four_wrong_codes_and_then_the_right_one_is_let_in(pairing):
    pairing.open()
    code = pairing.shown()["code"]
    for _ in range(4):
        assert pairing.take_code(wrong_code(pairing)) == ("", "wrong")
    assert pairing.shown()["code"] == code
    assert pairing.take_code(code)[0]


def test_five_wrong_codes_make_a_new_one_and_none_is_taken_for_half_a_minute(pairing, clock):
    pairing.open()
    first = pairing.shown()["code"]
    for _ in range(5):
        assert pairing.take_code(wrong_code(pairing)) == ("", "wrong")
    second = pairing.shown()["code"]
    assert second != first and len(second) == 6
    assert pairing.take_code(first) == ("", "wait")
    assert pairing.take_code(second) == ("", "wait"), "not even the right one"
    clock.now += 29.9
    assert pairing.take_code(second) == ("", "wait")
    clock.now += 0.1
    assert pairing.take_code(first) == ("", "wrong"), "the old one is no code any more"
    assert pairing.take_code(second)[0]


def test_opening_the_page_again_does_not_end_the_pause(pairing, clock):
    pairing.open()
    for _ in range(5):
        pairing.take_code(wrong_code(pairing))
    pairing.close()
    pairing.open()
    assert pairing.take_code(pairing.shown()["code"]) == ("", "wait")
    clock.now += 30
    assert pairing.take_code(pairing.shown()["code"])[0]


def test_a_key_that_crossed_the_network_in_the_clear_is_dead_and_the_code_is_not(pairing):
    pairing.open()
    shown = pairing.shown()
    pairing.spoil("something else")
    assert pairing.shown()["key"] == shown["key"]
    pairing.spoil(shown["key"])
    assert pairing.shown()["key"] == "" and pairing.take_key(shown["key"]) == ""
    assert pairing.take_code(shown["code"])[0]


# --- while she is locked ------------------------------------------------------------

def test_while_she_is_locked_opening_the_page_makes_nothing_to_be_let_in_with(pairing):
    pairing.she_is_locked(True)
    pairing.open()
    assert pairing.locked and pairing.shown() == {"key": "", "code": "", "let_in": "", "paired": 0}
    for given in ("", "000000", "418205"):
        assert pairing.take_code(given) == ("", "locked"), "and no code is counted as a wrong one"
    assert pairing.take_key("") == "" and pairing.take_key("A" * 22) == ""


def test_a_key_and_a_code_that_are_there_die_when_she_is_locked(pairing):
    """The page open, a phone held up to it, and she goes to sleep."""
    pairing.open()
    shown = pairing.shown()
    pairing.she_is_locked(True)
    assert pairing.take_key(shown["key"]) == ""
    assert pairing.take_code(shown["code"]) == ("", "locked")
    assert pairing.shown()["paired"] == 0


def test_opened_she_has_nothing_to_be_let_in_with_until_the_page_is_opened_anew(pairing):
    pairing.open()
    shown = pairing.shown()
    pairing.she_is_locked(True)
    pairing.she_is_locked(False)
    assert not pairing.locked
    assert pairing.take_key(shown["key"]) == "" and pairing.take_code(shown["code"]) == ("", "closed"), \
        "what was shown before she was locked is not good again"
    pairing.open()
    token, why = pairing.take_code(pairing.shown()["code"])
    assert token and why == "" and pairing.knows(token)


def test_what_was_let_in_before_is_still_let_in_while_she_is_locked(pairing):
    token = let_in(pairing)
    pairing.she_is_locked(True)
    assert pairing.knows(token) and pairing.shown()["paired"] == 1


def test_the_pause_after_wrong_codes_does_not_say_she_is_open(pairing):
    pairing.open()
    for _ in range(5):
        pairing.take_code(wrong_code(pairing))
    assert pairing.take_code("000000") == ("", "wait")
    pairing.she_is_locked(True)
    assert pairing.take_code("000000") == ("", "locked")


# --- the tokens ---------------------------------------------------------------------

def let_in(pairing) -> str:
    pairing.open()
    token = pairing.take_key(pairing.shown()["key"])
    pairing.close()
    return token


def test_only_a_token_that_was_given_out_is_known(pairing):
    token = let_in(pairing)
    assert len(token) == 43, "32 random bytes"
    assert pairing.knows(token)
    for other in ("", token[:-1], token + "A", token.swapcase(), "é", hashlib.sha256(token.encode()).hexdigest()):
        assert not pairing.knows(other)


def test_a_token_is_good_while_it_is_used_once_in_thirty_days(pairing, clock):
    token = let_in(pairing)
    for _ in range(5):
        clock.now += 29 * DAY
        assert pairing.knows(token)
    clock.now += 30 * DAY + 1
    assert not pairing.knows(token)
    clock.now -= 60 * DAY
    assert not pairing.knows(token), "once it is too old it is gone, whatever the clock says later"
    assert pairing.shown()["paired"] == 0


def test_the_file_is_the_accounts_alone_and_no_token_can_be_made_from_it(pairing, tmp_path):
    token = let_in(pairing)
    path = tmp_path / "upload_sessions.json"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    kept = path.read_text()
    assert token not in kept
    assert json.loads(kept) == {"tokens": {hashlib.sha256(token.encode()).hexdigest(): 1_800_000_000.0}}
    assert sorted(entry.name for entry in tmp_path.iterdir()) == ["upload_sessions.json"], "nothing left beside it"


def test_what_was_let_in_is_still_let_in_after_the_app_starts_again(module, pairing, tmp_path, clock):
    token = let_in(pairing)
    again = module.Pairing(tmp_path / "upload_sessions.json", clock=clock, timer=clock)
    assert again.knows(token) and again.shown()["paired"] == 1
    assert again.shown()["key"] == "" and again.shown()["code"] == "", "the key and the code are not kept"


def test_a_tokens_use_is_written_down_once_an_hour_not_with_every_request(pairing, tmp_path, clock):
    token = let_in(pairing)
    path = tmp_path / "upload_sessions.json"
    before = path.read_text()
    clock.now += 3599
    for _ in range(50):
        assert pairing.knows(token)
    assert path.read_text() == before
    clock.now += 2
    assert pairing.knows(token)
    assert json.loads(path.read_text())["tokens"] == {hashlib.sha256(token.encode()).hexdigest(): clock.now}


def test_one_is_forgotten_and_the_others_stay(module, pairing, tmp_path, clock):
    first, second, third = (let_in(pairing) for _ in range(3))
    assert pairing.forget(second) is True
    assert pairing.knows(first) and not pairing.knows(second) and pairing.knows(third)
    assert pairing.shown()["paired"] == 2
    kept = json.loads((tmp_path / "upload_sessions.json").read_text())["tokens"]
    assert sorted(kept) == sorted(hashlib.sha256(token.encode()).hexdigest() for token in (first, third))
    again = module.Pairing(tmp_path / "upload_sessions.json", clock=clock, timer=clock)
    assert again.knows(first) and not again.knows(second), "and after the app starts again"
    # What is nobody's forgets nobody, and writes nothing.
    before = (tmp_path / "upload_sessions.json").read_text()
    for other in ("", second, first[:-1], first + "A", "é", hashlib.sha256(first.encode()).hexdigest()):
        assert pairing.forget(other) is False
    assert pairing.shown()["paired"] == 2 and (tmp_path / "upload_sessions.json").read_text() == before


def test_one_that_is_forgotten_does_not_end_what_the_page_shows_to_be_let_in_with(pairing):
    token = let_in(pairing)
    pairing.open()
    shown = pairing.shown()
    assert pairing.forget(token)
    after = pairing.shown()
    assert (after["key"], after["code"]) == (shown["key"], shown["code"]) and after["paired"] == 0


def test_forgetting_takes_every_phone_and_computer_away(module, pairing, tmp_path, clock):
    tokens = [let_in(pairing) for _ in range(3)]
    assert pairing.shown()["paired"] == 3
    assert pairing.forget_all() == 3
    assert not any(pairing.knows(token) for token in tokens)
    assert pairing.shown()["paired"] == 0
    assert json.loads((tmp_path / "upload_sessions.json").read_text()) == {"tokens": {}}
    assert not module.Pairing(tmp_path / "upload_sessions.json", clock=clock, timer=clock).knows(tokens[0])


def test_a_reset_takes_every_phone_and_computer_away_locked_or_not_and_writes_nothing(module, pairing, tmp_path, clock):
    """The reset erased the file (boot/reset.py); one written now it would have to erase again."""
    for locked in (False, True):
        pairing.she_is_locked(False)
        tokens = [let_in(pairing) for _ in range(2)]
        pairing.open()
        pairing.she_is_locked(locked)
        (tmp_path / "upload_sessions.json").unlink()
        assert pairing.erased() == 2
        assert not any(pairing.knows(token) for token in tokens)
        assert pairing.shown() == {"key": "", "code": "", "let_in": "", "paired": 0}
        assert not (tmp_path / "upload_sessions.json").exists(), "and a token that is asked after writes nothing"


def test_tokens_that_are_too_old_are_dropped_when_the_next_is_let_in(pairing, tmp_path, clock):
    let_in(pairing)
    clock.now += 31 * DAY
    token = let_in(pairing)
    assert pairing.shown()["paired"] == 1
    assert list(json.loads((tmp_path / "upload_sessions.json").read_text())["tokens"]) == [
        hashlib.sha256(token.encode()).hexdigest()]


@pytest.mark.parametrize("content", ["", "not json", "[]", '{"tokens": [1]}', '{"tokens": {"abc": "soon"}}', "{}"])
def test_a_file_that_cannot_be_read_lets_nobody_in_and_the_log_says_so(module, tmp_path, clock, content, capsys):
    path = tmp_path / "upload_sessions.json"
    path.write_text(content)
    pairing = module.Pairing(path, clock=clock, timer=clock)
    assert pairing.shown()["paired"] == 0
    log = capsys.readouterr().out
    assert log.startswith("[upload] upload_sessions.json cannot be read (") and "let in anew" in log
    token = let_in(pairing)
    assert pairing.knows(token), "and the next one that is let in is kept"


def test_neither_the_key_the_code_nor_a_token_is_printed(pairing, clock, capsys):
    pairing.open()
    shown = pairing.shown()
    pairing.take_code(wrong_code(pairing))
    token = pairing.take_key(shown["key"])
    other, _why = pairing.take_code(shown["code"])
    pairing.knows(token)
    clock.now += 31 * DAY
    pairing.knows(token)
    pairing.forget_all()
    pairing.close()
    assert token and other
    assert capsys.readouterr().out == ""
