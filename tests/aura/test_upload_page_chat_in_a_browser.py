"""The upload page's Chat tab as a browser runs it: the conversation, spoken and typed.

The user, 31 December, 19:57: a chat on the dashboard "that behaves just like speaking to the device"; 19:59:
"if typed, reponse should be text only in the dashboard. puck only reponsds when spoken to". What the page is
given and sends is the server's (aura/device/upload.py, Chat, Aura connectivity's: tests/aura/test_upload_chat.py).
The answering is the conversation's (Aura Latency/quality's), and stood in for here by what it says on the bus.
Here the page runs against the real server, in Chrome without a window, let in the way a phone is.

The user, 31 December, 21:59: the chat is let in by her passcode, the one set at the puck, and not by the code on
the screen; and it is answered while she is locked (c994d434). The passcode here is made up, and set with the
lock's own code (boot/passcode.py).

Everything said is made up, and some of it is markup, which must be shown as the characters it is.

Skipped on a machine without Chrome, and so in the Linux container.
"""
import json
import types

import pytest


def upload_module():
    import device.upload
    return device.upload

from test_upload_page_in_a_browser import CHROME, Chrome, chrome, upload, pytestmark     # noqa: F401  the browser, and what skips
from test_upload_page_reports_in_a_browser import PHONE, device                              # noqa: F401  a device let in by the QR code

RUNS = '<img src="x" onerror="window.ran = true">'
PASSCODE = "418205"

# What the Chat tab shows, as somebody reads it.
SAYS = """(() => {
  const seen = id => { const e = document.getElementById(id); return !!e && !e.hidden && e.getClientRects().length > 0; };
  return {
    at: location.hash,
    tab: [...document.querySelectorAll('.tabs button')].filter(b => b.getAttribute('aria-selected') === 'true').map(b => b.textContent.trim()),
    files: seen('files'), reports: seen('reports'), chat: seen('chat'),
    asks: seen('chat-asks'), asked: document.getElementById('chat-asks-said').textContent,
    by: !document.getElementById('chat-by').disabled, none: seen('chat-none'), field: seen('chat-line'),
    tabs: seen('tab-files'), out: document.querySelector('#leaving p').textContent,
    turns: [...document.getElementById('turns').children].map(e =>
      [e.className, e.querySelector('.dots') ? '...' : e.textContent]),
    send: !document.getElementById('chat-send').disabled,
    said: document.getElementById('chat-said').textContent,
    made: [...document.querySelectorAll('#turns *')].map(e => e.tagName).filter(tag => !['DIV', 'SPAN', 'I'].includes(tag)),
    ran: window.ran === true,
  };
})()"""


@pytest.fixture
def page(chrome, device, tmp_path):
    """The page, let in by the key in the QR code, with the server hearing the conversation on the bus and her
    passcode set. The chat is not let in yet: `chat()` types the passcode, as he would."""
    from boot.passcode import Passcode
    from core.bus import bus

    kept = Passcode(tmp_path / "passcode.json", rounds=1)
    kept.set(PASSCODE)
    device.server.passcode = kept
    device.server.chat_stays = upload_module().ChatStays(tmp_path / "chat_stays.json", kept)

    typed = []
    bus.on("chat.typed", lambda **said: typed.append(said))
    device.server.chat.listen()
    session = chrome.page()
    chrome.ask("Network.clearBrowserCookies", session)
    device.server.pairing.open()
    chrome.ask("Page.navigate", session, url=device.at + "/p/" + device.server.pairing.shown()["key"])
    chrome.until(session, "location.pathname === '/' && typeof showChat === 'function'", "the page, after the QR code's address")
    page = types.SimpleNamespace(
        says=lambda: chrome.run(session, SAYS), run=lambda script: chrome.run(session, script),
        until=lambda script, what: chrome.until(session, script, what),
        tap=lambda what: chrome.run(session, "document.querySelector(%s).click()" % json.dumps(what)),
        ask=lambda method, **about: chrome.ask(method, session, **about), bus=bus, typed=typed, server=device.server,
        passcode=kept, session=session, at=device.at)

    def tab() -> None:
        """The Chat tab, as the puck answers it: asking for the passcode, or the conversation."""
        page.run("chatDrawn = null")
        page.tap("#tab-chat")
        page.until("!document.getElementById('chat').hidden && chatIn !== null", "the chat")

    def digits(typed: str) -> None:
        """Typed into the passcode's field one digit at a time, as a phone's keyboard does."""
        for digit in typed:
            page.run("(() => { const f = document.getElementById('chat-passcode'); f.value += %s; f.dispatchEvent(new Event('input')); })()" % json.dumps(digit))

    def chat() -> None:
        """The Chat tab, let in by her passcode."""
        tab()
        if page.run("chatIn") is False:
            digits(PASSCODE)
        page.until("chatIn === true && chatDrawn !== null", "the chat, let in")

    def write(text: str) -> None:
        """Written in the field and sent with Enter, as on a computer."""
        page.run("(() => { const f = document.getElementById('chat-line'); f.focus(); f.value = %s;"
                 " f.dispatchEvent(new Event('input'));"
                 " f.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })); })()" % json.dumps(text))

    def shows(*turns) -> None:
        page.until("JSON.stringify([...document.getElementById('turns').children].map(e => [e.className, e.querySelector('.dots') ? '...' : e.textContent])) === %s"
                   % json.dumps(json.dumps([list(turn) for turn in turns], separators=(",", ":"))), repr(turns))

    page.tab, page.types, page.chat, page.write, page.shows = tab, digits, chat, write, shows
    before = len(chrome.errors())
    yield page
    device.server.chat.close()
    try:
        chrome.ask("Target.closeTarget", targetId=chrome.ask("Target.getTargetInfo", session)["targetInfo"]["targetId"])
    except RuntimeError:
        pass
    assert chrome.errors()[before:] == [], "the page's script threw"


def test_chat_is_a_third_view_beside_the_files_and_the_reports(page):
    page.chat()
    said = page.says()
    assert (said["tab"], said["files"], said["reports"], said["chat"], said["at"]) == (["Chat"], False, False, True, "#chat")
    assert (said["none"], said["field"], said["turns"], said["asks"]) == (True, True, [], False)
    page.run("history.back()")
    page.until("!document.getElementById('files').hidden && document.getElementById('chat').hidden", "the files, by the browser's back")


def test_a_typed_line_is_shown_with_its_answer(page):
    """The lead's task of 31 December, 20:00: a typed line is shown with its answer, which comes sentence by
    sentence, with the dots until its first."""
    page.chat()
    page.write("When does the lease end?")
    page.until("document.getElementById('chat-line').value === ''", "the field, emptied once it is sent")
    page.shows(("asked", "When does the lease end?"), ("answer", "..."))
    assert page.typed == [{"id": 1, "text": "When does the lease end?"}]
    assert page.says()["send"] is False, "not another while she answers"
    page.bus.emit("llm.started", text="When does the lease end?", typed=1)
    page.bus.emit("llm.sentence", text="It ends on 31 August 2027.")
    page.shows(("asked", "When does the lease end?"), ("answer", "It ends on 31 August 2027."))
    page.bus.emit("llm.sentence", text="Notice is three months.")
    page.bus.emit("llm.finished")
    page.shows(("asked", "When does the lease end?"), ("answer", "It ends on 31 August 2027. Notice is three months."))
    page.until("!document.getElementById('chat-send').disabled", "Send, once she is done")
    assert page.says()["none"] is False


def test_a_turn_spoken_at_the_puck_comes_in_and_says_so(page):
    page.chat()
    page.bus.emit("llm.started", text="Who is the plumber?")
    page.shows(("asked", "Who is the plumber?"), ("by", "Said at Aura"), ("answer", "..."))
    page.bus.emit("llm.sentence", text="Dev Okafor.")
    page.bus.emit("llm.finished")
    page.shows(("asked", "Who is the plumber?"), ("by", "Said at Aura"), ("answer", "Dev Okafor."))


def test_what_is_said_is_shown_as_the_characters_it_is(page):
    page.chat()
    page.write("What is <b>this</b>? " + RUNS)
    page.shows(("asked", "What is <b>this</b>? " + RUNS), ("answer", "..."))
    page.bus.emit("chat.started", id=1, text="ignored")
    page.bus.emit("chat.sentence", text="<script>window.ran = true</script> " + RUNS)
    page.bus.emit("chat.finished")
    page.shows(("asked", "What is <b>this</b>? " + RUNS), ("answer", "<script>window.ran = true</script> " + RUNS))
    said = page.says()
    assert (said["made"], said["ran"]) == ([], False)


def test_a_line_she_does_not_answer_says_why(page):
    page.chat()
    page.write("Hello")
    page.shows(("asked", "Hello"), ("answer", "..."))
    page.bus.emit("chat.refused", id=1, why="She is asleep. Wake her to chat.")
    page.shows(("asked", "Hello"), ("answer refused", "She is asleep. Wake her to chat."))
    page.until("!document.getElementById('chat-send').disabled", "Send again")


def test_a_line_sent_while_she_answers_is_refused_and_the_page_says_so(page):
    """Another page, or the puck, began a turn between this page's last look and the send."""
    page.chat()
    page.write("First")
    page.shows(("asked", "First"), ("answer", "..."))
    page.run("chat = new Map(); chatDrawn = null; drawChat(); clearTimeout(chatAgain)")     # as if it had not seen it
    page.write("Second")
    page.until("document.getElementById('chat-said').textContent !== ''", "what came of it")
    assert page.says()["said"] == "Not sent: She is answering. Send it when she is done."
    assert page.run("document.getElementById('chat-line').value") == "Second", "what he wrote stays, to be sent again"


def test_the_chat_asks_for_her_passcode_and_is_let_in_by_it(page):
    page.tab()
    said = page.says()
    assert (said["asks"], said["field"], said["none"], said["by"]) == (True, False, False, False), "asked, and nothing else shown"
    assert page.run("document.activeElement.id") == "chat-passcode"
    page.types(PASSCODE[:5])
    assert page.says()["by"] is False and page.run("chatIn") is False, "five digits are not sent, nor can be"
    page.types(PASSCODE[5:])
    page.until("chatIn === true", "let in, once the sixth digit is typed")
    said = page.says()
    assert (said["asks"], said["none"], said["field"]) == (False, True, True)
    assert page.passcode.wrong == 0


def test_the_code_on_the_screen_is_not_the_chats_and_the_chat_stays_let_in(page):
    """Let in to the documents by the QR code, the page is still asked for the passcode; let in once, the chat
    holds when the page is loaded anew."""
    page.tab()
    assert page.says()["asks"] is True
    page.types(PASSCODE)
    page.until("chatIn === true", "let in")
    page.run("location.reload()")
    page.until("typeof showChat === 'function' && chatIn === true && !document.getElementById('chat').hidden", "the chat, after a reload")


def test_a_wrong_passcode_is_said_and_the_field_is_empty_again(page):
    page.tab()
    page.types("000000")
    page.until("document.getElementById('chat-asks-said').textContent !== ''", "what the puck said")
    said = page.says()
    assert (said["asks"], said["asked"]) == (True, "That is not her passcode.")
    assert page.run("document.getElementById('chat-passcode').value") == ""
    assert page.passcode.wrong == 1
    page.types("4")
    assert page.says()["asked"] == "", "typing again takes it away"


def test_after_too_many_wrong_ones_the_wait_is_counted_down(page):
    from boot import passcode as passcode_module
    page.tab()
    for _ in range(passcode_module.FREE_TRIES):
        page.types("000000")
        page.until("document.getElementById('chat-asks-said').textContent !== '' && document.getElementById('chat-passcode').value === ''", "refused")
        page.run("document.getElementById('chat-asks-said').textContent = ''")
    page.types("000000")
    page.until("/^Try again in [0-9]+ seconds?\\.$/.test(document.getElementById('chat-asks-said').textContent)", "the wait")
    first = page.says()["asked"]
    assert page.says()["by"] is False, "held until the wait is over"
    page.run("new Promise(r => setTimeout(r, 1200))")
    assert page.says()["asked"] != first, "counted down"


def test_with_no_passcode_yet_it_says_where_to_set_one(page):
    page.passcode.forget()
    page.tab()
    page.types("123456")
    page.until("document.getElementById('chat-asks-said').textContent !== ''", "what the puck said")
    assert page.says()["asked"] == "Aura has no passcode yet. Set one at the puck, on the Security page."


def test_while_she_is_locked_the_chat_is_answered(page):
    """The user, 31 December, 21:50: the chat is for when nobody is at the puck, and she is locked then."""
    page.server.pairing.she_is_locked(True)
    page.chat()
    page.write("Who is the plumber?")
    page.shows(("asked", "Who is the plumber?"), ("answer", "..."))
    page.bus.emit("llm.started", text="Who is the plumber?", typed=1)
    page.bus.emit("llm.sentence", text="Dev Okafor.")
    page.bus.emit("llm.finished")
    page.shows(("asked", "Who is the plumber?"), ("answer", "Dev Okafor."))


def test_once_the_codes_stay_is_over_the_page_is_the_chat_alone(page):
    """Let in to the documents for a quarter of an hour and to the chat for longer: after the first, the page
    is not sent to the code's page while the chat holds, and shows nothing but the chat."""
    page.chat()
    page.run("fetch(location.origin + '/leave', { method: 'POST' })")       # the code's stay, over
    page.run("stillLetIn()")
    page.until("onlyChat === true", "the chat alone")
    said = page.says()
    assert (said["chat"], said["files"], said["tabs"], said["at"]) == (True, False, False, "#chat")
    assert said["out"] == "Sign out of the chat? This browser then needs her passcode again."
    page.run("location.hash = ''")
    page.until("location.hash === '#chat' && !document.getElementById('chat').hidden", "still the chat")
    page.run("location.reload()")
    page.until("typeof showChat === 'function' && onlyChat === true && chatIn === true", "the chat alone, after a reload")
    page.write("Hello")
    page.shows(("asked", "Hello"), ("answer", "..."))


def test_signing_out_ends_the_chats_stay_too(page):
    page.chat()
    page.tap("#out")
    page.tap("#leave")
    page.until("location.pathname === '/pair'", "the code's page")
    assert page.run("fetch(location.origin + '/chat?after=0').then(r => r.status)") == 401


def test_an_empty_line_is_not_sent(page):
    page.chat()
    page.write("   ")
    page.run("new Promise(r => setTimeout(r, 300))")
    assert page.typed == [] and page.says()["turns"] == []



def test_on_a_phone_nothing_is_wider_than_the_screen_and_send_is_as_tall_as_a_finger(page):
    page.ask("Emulation.setDeviceMetricsOverride", **PHONE)
    page.chat()
    page.write("a_line_without_a_space_in_it_" * 8)
    page.until("document.querySelectorAll('#turns .asked').length === 1", "the line")
    measured = page.run("""(() => {
      const box = e => e.getBoundingClientRect(), turns = box(document.getElementById('turns'));
      return { wide: document.documentElement.scrollWidth, send: box(document.getElementById('chat-send')).height,
               field: box(document.getElementById('chat-line')).height,
               outside: [...document.querySelectorAll('#turns > div')].filter(e => box(e).right > turns.right + 0.5).length };
    })()""")
    assert measured["wide"] <= 390 and measured["send"] >= 44 and measured["field"] >= 44 and measured["outside"] == 0, measured
    page.ask("Emulation.clearDeviceMetricsOverride")
