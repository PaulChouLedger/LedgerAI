"""A phone or computer is let in to the upload page by somebody at the device, and by nothing else.

These tests run aura/device/pairing.py with a clock of their own, so five
minutes, a quarter of an hour and two hours take no time. What the upload page does with it over
HTTPS is in test_upload_page.py.
"""

import ast
import hashlib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
MINUTE, HOUR, DAY = 60, 3600, 24 * 3600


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
    return module.Pairing(tmp_path / "upload_sessions.json", timer=clock)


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
        assert not pairing.knows(other) and pairing.ends_in(other) == 0


# --- a stay ends by itself -----------------------------------------------------------
#
# The user, 15 December, of a page that was let in the day before and still listed his documents in the
# morning: "file upload dashboard needs to timeout and exit back to screen requesting code".

def test_how_long_a_stay_lasts(module):
    """A quarter of an hour without anything done, and two hours at the most: nothing lasts a night."""
    assert module.STAY_UNUSED_S == 15 * MINUTE and module.STAY_AT_MOST_S == 2 * HOUR
    assert not hasattr(module, "TOKEN_LASTS_S"), "the thirty days are gone"


def test_a_stay_ends_a_quarter_of_an_hour_after_the_last_thing_done_with_it(pairing, clock, capsys):
    token = let_in(pairing)
    for _ in range(5):
        clock.now += 15 * MINUTE - 1
        assert pairing.knows(token), "used again in time, it goes on"
    clock.now += 15 * MINUTE
    assert not pairing.knows(token)
    assert pairing.shown()["paired"] == 0
    assert capsys.readouterr().out == "[upload] A phone or computer has to be let in anew: nothing was done from it for 15 minutes\n"
    clock.now -= DAY
    assert not pairing.knows(token), "once it is over it is gone, whatever the clock says later"


def test_what_a_page_asks_by_itself_keeps_no_stay_alive(pairing, clock):
    """A page left open asks every half minute whether it is still let in: that is nobody doing anything."""
    token = let_in(pairing)
    for _ in range(29):
        clock.now += 30
        assert pairing.knows(token, used=False) and pairing.ends_in(token) > 0
    assert pairing.ends_in(token) == 30
    clock.now += 30
    assert not pairing.knows(token, used=False) and pairing.ends_in(token) == 0
    assert not pairing.knows(token), "and nothing done after brings it back"


def test_a_stay_ends_two_hours_after_it_began_whatever_is_done_with_it(pairing, clock, capsys):
    """Whoever had the cookie of a stay could otherwise keep it for ever by using it."""
    token = let_in(pairing)
    for _ in range(11):
        clock.now += 10 * MINUTE
        assert pairing.knows(token)
    assert pairing.ends_in(token) == 10 * MINUTE, "the two hours, and not a quarter of an hour from now"
    clock.now += 10 * MINUTE - 1
    assert pairing.knows(token)
    clock.now += 1
    assert not pairing.knows(token)
    assert capsys.readouterr().out == "[upload] A phone or computer has to be let in anew: it was let in 2 hours ago\n"


def test_how_long_a_stay_has_left_is_told_without_touching_it(pairing, clock):
    token = let_in(pairing)
    assert pairing.ends_in(token) == 15 * MINUTE
    clock.now += 5 * MINUTE
    assert pairing.ends_in(token) == 10 * MINUTE and pairing.ends_in(token) == 10 * MINUTE
    assert pairing.knows(token)
    assert pairing.ends_in(token) == 15 * MINUTE


def test_what_the_screen_counts_is_what_can_send_documents_at_that_moment(pairing, clock):
    """"2 phones and computers can send documents", of which neither could: the number is of stays that hold."""
    first = let_in(pairing)
    clock.now += 10 * MINUTE
    second = let_in(pairing)
    assert pairing.shown()["paired"] == 2
    clock.now += 5 * MINUTE
    assert pairing.shown()["paired"] == 1, "the first is over, though nobody asked with its token"
    assert not pairing.knows(first) and pairing.knows(second)
    clock.now += 15 * MINUTE
    assert pairing.forget_all() == 0 and pairing.erased() == 0, "what is over is not counted as forgotten"


def test_the_log_says_which_address_has_to_be_let_in_anew(pairing, clock, capsys):
    token = let_in(pairing)
    pairing.counts_once(token, "", "192.168.1.20")
    clock.now += 15 * MINUTE
    assert pairing.shown()["paired"] == 0
    assert capsys.readouterr().out == "[upload] 192.168.1.20 has to be let in anew: nothing was done from it for 15 minutes\n"


# --- the stays are in the app's memory alone -----------------------------------------

def test_no_stay_is_kept_across_a_start_of_the_app(module, pairing, tmp_path, clock):
    token = let_in(pairing)
    assert list(tmp_path.iterdir()) == [], "nothing is written, of a token or of its hash"
    again = module.Pairing(tmp_path / "upload_sessions.json", timer=clock)
    assert not again.knows(token) and again.shown()["paired"] == 0


@pytest.mark.parametrize("content", ['{"tokens": {"62a8": 1797285490.97, "f532": 1797287050.79}}', "", "not json"])
def test_the_file_of_the_app_before_is_removed_and_lets_nobody_in(module, tmp_path, clock, content, capsys):
    """The Orin NX had two stays of 14 December in it, both the user's Mac: they are gone with the file."""
    path = tmp_path / "upload_sessions.json"
    path.write_text(content)
    pairing = module.Pairing(path, timer=clock)
    assert not path.exists() and pairing.shown()["paired"] == 0
    assert capsys.readouterr().out == ("[upload] upload_sessions.json of the app before was removed: "
                                       "every phone and computer has to be let in anew, and none is kept across a start\n")
    assert module.Pairing(path, timer=clock).shown()["paired"] == 0
    assert capsys.readouterr().out == "", "said once, when there was one"
    assert module.Pairing(timer=clock).shown()["paired"] == 0, "and one that is given no file looks for none"


def test_a_file_of_before_that_cannot_be_removed_is_not_read_either(module, tmp_path, clock, capsys):
    path = tmp_path / "upload_sessions.json"
    path.mkdir()
    (path / "inside").write_text("x")           # a folder that is not empty: unlink fails
    pairing = module.Pairing(path, timer=clock)
    assert pairing.shown()["paired"] == 0
    log = capsys.readouterr().out
    assert log.startswith("[upload] upload_sessions.json of the app before could not be removed (") and "nothing is read from it" in log


def test_the_pairing_reads_and_writes_no_file_and_no_clock_that_is_set(module):
    """By its source: what it keeps is in memory, and its times are the timer's."""
    tree = ast.parse(Path(module.__file__).read_text())
    called = {ast.unparse(node.func) for node in ast.walk(tree) if isinstance(node, ast.Call)}
    assert not {name for name in called if name.split(".")[-1] in
                ("open", "read_text", "write_text", "read_bytes", "write_bytes", "replace", "dump", "dumps", "load", "loads", "fdopen")}
    imported = {alias.name for node in ast.walk(tree) if isinstance(node, (ast.Import, ast.ImportFrom)) for alias in node.names}
    assert not imported & {"json", "os", "pickle", "shelve", "sqlite3"}
    assert "time.time" not in ast.unparse(tree)


# --- one that is forgotten, and one that is let in again -------------------------------

def test_one_is_forgotten_and_the_others_stay(pairing):
    first, second, third = (let_in(pairing) for _ in range(3))
    assert pairing.forget(second) is True
    assert pairing.knows(first) and not pairing.knows(second) and pairing.knows(third)
    assert pairing.shown()["paired"] == 2
    # What is nobody's forgets nobody.
    for other in ("", second, first[:-1], first + "A", "é", hashlib.sha256(first.encode()).hexdigest()):
        assert pairing.forget(other) is False
    assert pairing.shown()["paired"] == 2


def test_an_address_that_is_let_in_again_counts_once(pairing):
    """One Mac let in twice, in another browser or by the device's other name, shows no cookie the
    second time. To the person who counts them it is one computer: the stay of before ends."""
    first = let_in(pairing)
    assert pairing.counts_once(first, "", "192.168.1.20") is False, "the first of that address ends nothing"
    second = let_in(pairing)
    assert pairing.shown()["paired"] == 2, "until the page says where it was let in from"
    assert pairing.counts_once(second, "", "192.168.1.20") is True
    assert not pairing.knows(first) and pairing.knows(second)
    assert pairing.shown()["paired"] == 1


def test_a_second_phone_has_an_address_of_its_own_and_is_counted_beside_the_first(pairing):
    mac, phone = let_in(pairing), let_in(pairing)
    assert pairing.counts_once(mac, "", "192.168.1.20") is False
    assert pairing.counts_once(phone, "", "192.168.1.31") is False
    assert pairing.knows(mac) and pairing.knows(phone) and pairing.shown()["paired"] == 2
    # ... and each let in again takes the place of its own alone.
    mac_again = let_in(pairing)
    assert pairing.counts_once(mac_again, "", "192.168.1.20") is True
    assert not pairing.knows(mac) and pairing.knows(mac_again) and pairing.knows(phone)
    assert pairing.shown()["paired"] == 2


def test_stays_whose_address_is_not_known_are_not_taken_for_one(pairing):
    """No address is no address in common: nothing is ended for want of knowing where it came from."""
    one, other = let_in(pairing), let_in(pairing)
    assert pairing.counts_once(one) is False and pairing.counts_once(other) is False
    assert pairing.knows(one) and pairing.knows(other) and pairing.shown()["paired"] == 2


def test_a_browser_that_shows_the_token_of_a_stay_before_counts_once_whatever_its_address(pairing):
    """A phone that moved from one network's address to another's and scans the QR code again."""
    first = let_in(pairing)
    pairing.counts_once(first, "", "192.168.1.20")
    other = let_in(pairing)
    pairing.counts_once(other, "", "192.168.1.31")
    second = let_in(pairing)
    assert pairing.counts_once(second, first, "192.168.1.44") is True
    assert not pairing.knows(first) and pairing.knows(second) and pairing.knows(other)
    assert pairing.shown()["paired"] == 2


def test_what_is_nobodys_ends_no_stay_when_one_is_let_in(pairing):
    first = let_in(pairing)
    pairing.counts_once(first, "", "192.168.1.20")
    second = let_in(pairing)
    for before in ("", "nobody's", first[:-1], hashlib.sha256(first.encode()).hexdigest()):
        assert pairing.counts_once(second, before, "") is False, "no address ends nothing either"
    assert pairing.counts_once(second, second, "192.168.1.31") is False, "its own token is not one of before"
    assert pairing.knows(first) and pairing.knows(second)
    assert pairing.counts_once("nobody's", first, "192.168.1.20") is False, "and a token nobody gave out ends nothing"
    assert pairing.counts_once("", first, "192.168.1.20") is False
    assert pairing.knows(first) and pairing.shown()["paired"] == 2


def test_one_that_is_forgotten_does_not_end_what_the_page_shows_to_be_let_in_with(pairing):
    token = let_in(pairing)
    pairing.open()
    shown = pairing.shown()
    assert pairing.forget(token)
    after = pairing.shown()
    assert (after["key"], after["code"]) == (shown["key"], shown["code"]) and after["paired"] == 0


def test_forgetting_takes_every_phone_and_computer_away(pairing):
    tokens = [let_in(pairing) for _ in range(3)]
    assert pairing.shown()["paired"] == 3
    assert pairing.forget_all() == 3
    assert not any(pairing.knows(token) for token in tokens)
    assert pairing.shown()["paired"] == 0


def test_a_reset_takes_every_phone_and_computer_away_locked_or_not_and_writes_nothing(pairing, tmp_path):
    """Whatever the reset erased (boot/reset.py), nothing is put there for it to erase again."""
    for locked in (False, True):
        pairing.she_is_locked(False)
        tokens = [let_in(pairing) for _ in range(2)]
        pairing.open()
        pairing.she_is_locked(locked)
        assert pairing.erased() == 2
        assert not any(pairing.knows(token) for token in tokens)
        assert pairing.shown() == {"key": "", "code": "", "let_in": "", "paired": 0}
        assert list(tmp_path.iterdir()) == []


def test_neither_the_key_the_code_nor_a_token_is_printed(pairing, clock, capsys):
    pairing.open()
    shown = pairing.shown()
    pairing.take_code(wrong_code(pairing))
    token = pairing.take_key(shown["key"])
    other, _why = pairing.take_code(shown["code"])
    pairing.knows(token)
    pairing.counts_once(other, token, "192.168.1.20")
    clock.now += 31 * DAY
    pairing.knows(token)
    pairing.forget_all()
    pairing.close()
    assert token and other
    log = capsys.readouterr().out
    assert log == "[upload] 192.168.1.20 has to be let in anew: nothing was done from it for 15 minutes\n"
    for secret in (shown["key"], shown["code"], token, other, hashlib.sha256(other.encode()).hexdigest()):
        assert secret not in log
