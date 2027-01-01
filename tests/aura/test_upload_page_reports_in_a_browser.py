"""The upload page's Reports view as a browser runs it: the summary reports Aura writes of the documents.

The user, 19 December: a summary of all his documents, written overnight on a schedule he sets while she
is not in use, with a switch for it, read on the upload page ("Report would be visible in file upload
dashboard so separate view or tab is needed"). And his answers of 21:39: the switch off on a new device,
from 1 to 6 at night; when the documents change she asks him whether a new one is wanted and writes none
by herself; nothing of a summary is listed or shown while she is locked.

What the page is given and sends is the server's (aura/device/upload.py, Aura connectivity's: `/digests`
and what is under it, tests/aura/test_digests.py). Here the page runs against that server, in Chrome
without a window, let in the way a phone is. **Nothing writes a summary yet**: the ones here are made up
and put into the server's own store (aura/llm/digest.py), in each state the writing will leave one in.
What she "wrote" in them is made up too, and some of it is markup, which must be shown as the characters
it is: this is the one place where the page shows what her documents say.

Skipped on a machine without Chrome, and so in the Linux container.
"""
import json
import sys
import threading
import types
from datetime import datetime
from pathlib import Path

import pytest

from test_upload_page_in_a_browser import CHROME, Chrome, chrome, upload, pytestmark     # noqa: F401  the browser, and what skips

REPO = Path(__file__).resolve().parents[2]
PHONE = {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True}
EVERY_MS = 200          # how often the page asks about the summaries here: five seconds on a puck

# What she "wrote". Every string the page shows has markup in it somewhere: a tag, a picture that runs a
# script when it fails to load, and an entity.
RUNS = '<img src="x" onerror="window.ran = true">'
TITLE = "The bakery on <b>Harbour Lane</b>"
KIND = "A small bakery &amp; shop"
SECTIONS = [
    {"title": "What stands <i>out</i>",
     "text": "Flour is the largest cost in every month.\n\nThe lease ends on 30 September 2027. " + RUNS + "\n\n"
             "- Three invoices of May are not in the bank statement.\n- The insurance names the old oven."},
    {"title": "", "text": "A part with no title of its own.\n\n\n\n<script>window.ran = true</script>"},
    {"title": "What I would ask you", "text": "Is the new oven insured somewhere else?"},
]
WHY = "the model <u>could not</u> be loaded"

# What the Reports view says, as somebody reads it.
SAYS = """(() => {
  const seen = id => { const e = document.getElementById(id); return !!e && !e.hidden && e.getClientRects().length > 0; };
  const text = id => document.getElementById(id).textContent;
  const buttons = within => [...within.querySelectorAll('button')].filter(b => !b.hidden && b.getClientRects().length).map(b => b.textContent || b.getAttribute('aria-label'));
  return {
    at: location.hash,
    tab: [...document.querySelectorAll('.tabs button')].filter(b => b.getAttribute('aria-selected') === 'true').map(b => b.textContent.trim()),
    mark: seen('tab-mark'),
    files: seen('files'), reports: seen('reports'), list: seen('summaries'), one: seen('summary'),
    locked: seen('summaries-locked') ? text('summaries-locked') : null,
    on: seen('summary-on') ? document.getElementById('summary-on').getAttribute('aria-checked') === 'true' : null,
    hours: seen('summary-from') ? [document.getElementById('summary-from').selectedOptions[0].textContent,
                                   document.getElementById('summary-to').selectedOptions[0].textContent] : null,
    when: seen('summary-when') ? text('summary-when') : '',
    set: text('summary-set'),
    asks: seen('summary-asks') ? [document.querySelector('#summary-asks p').textContent, buttons(document.getElementById('summary-asks'))] : null,
    now: seen('summary-now'), said: text('summary-said'),
    rows: [...document.getElementById('digests').children].filter(row => row.tagName === 'DIV').map(row => ({
      is: row.className, name: row.children[0].textContent, link: (row.querySelector('a') || { hash: '' }).hash,
      says: [...row.querySelectorAll('span')].map(s => s.textContent),
      bar: row.querySelector('.bar i') ? row.querySelector('.bar i').style.width : null,
      taps: buttons(row) })),
    none: (document.querySelector('#digests p') || { textContent: '' }).textContent,
  };
})()"""

# The page a summary is read on.
READS = """(() => {
  const text = id => document.getElementById(id).textContent;
  const seen = id => { const e = document.getElementById(id); return !e.hidden && e.getClientRects().length > 0; };
  return {
    at: location.hash, seen: seen('summary'),
    title: text('summary-title'), about: text('summary-about'), changed: seen('summary-changed'),
    text: [...document.getElementById('summary-text').children].map(e => [e.tagName, e.textContent]),
    left_out: text('summary-left-out'),
    of: seen('summary-of') ? text('summary-of-says') : null,
    documents: [...document.getElementById('summary-documents').children].map(e => e.textContent),
    does: [...document.getElementById('summary-does').children].map(e => e.tagName === 'BUTTON' ? '[' + e.textContent + ']' : e.textContent),
    // Nothing of what she wrote became an element: only what the page itself makes is there.
    made: [...document.querySelectorAll('#summary-text *, #summary-title *, #summary-about *, #summary-documents li *, #digests b *, #digests span *')]
            .map(e => e.tagName).filter(tag => !['H2', 'P', 'A'].includes(tag)),
    ran: window.ran === true,
  };
})()"""


class Settings:
    """The app's settings as the server uses them."""
    def __init__(self):
        self.active_user_name = None
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = value


@pytest.fixture
def device(upload, tmp_path, monkeypatch):
    """A device with the upload page and three documents, the real store of summaries, and what the server
    said on the app's bus."""
    from core.bus import bus
    from llm import digest

    monkeypatch.setattr(upload, "DIGESTS_EVERY_MS", EVERY_MS)
    data = tmp_path / "data"
    (data / "input").mkdir(parents=True)
    for name, size in (("invoices_2026.xlsx", 5200), ("lease_harbour_lane.pdf", 8100), ("<b>bank<b>_march.pdf", 2900)):
        (data / "input" / name).write_bytes(b"x" * size)
    upload.create_certificate(data / "upload_cert.pem", data / "upload_key.pem")
    server = upload.UploadServer(("127.0.0.1", 0), "correct-horse-battery", data / "input", data,
                                 upload.tls_settings(data / "upload_cert.pem", data / "upload_key.pem"),
                                 lambda: [{"name": file.name, "passages": 3} for file in sorted((data / "input").iterdir())], Settings())
    said = []
    for event in ("digest.now", "digest.remove", "digest.seen"):
        bus.on(event, lambda event=event, **about: said.append((event, about)))
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    documents = lambda: digest.documents_in(data / "input")     # noqa: E731

    def ready(when=datetime(2026, 12, 19, 1, 14), **more) -> str:
        """A summary of the documents as they are, finished half an hour after it was begun, and opened already
        unless `seen=False` says it has not been."""
        id = server.digests.begin(documents(), when)
        server.digests.update(id, **{"state": "ready", "made": when.replace(minute=52).isoformat(timespec="minutes"), "kind": KIND,
                                     "title": TITLE, "sections": SECTIONS, "left_out": 2, "seen": True, **more})
        return id

    yield types.SimpleNamespace(server=server, input=data / "input", settings=server.settings, store=server.digests, said=said,
                                documents=documents, ready=ready, at=f"https://127.0.0.1:{server.server_address[1]}")
    bus.clear()
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)


@pytest.fixture
def page(chrome, device):
    """The page, in a browser that was let in by the key in the QR code. It opens on the files."""
    session = chrome.page()
    chrome.ask("Network.clearBrowserCookies", session)
    device.server.pairing.open()
    chrome.ask("Page.navigate", session, url=device.at + "/p/" + device.server.pairing.shown()["key"])
    chrome.until(session, "location.pathname === '/' && typeof showSummaries === 'function' && sums !== null", "the page, after the QR code's address")
    chrome.run(session, "window.print = () => { window.printed = (window.printed || 0) + 1; }")
    page = types.SimpleNamespace(
        says=lambda: chrome.run(session, SAYS), reads=lambda: chrome.run(session, READS),
        run=lambda script: chrome.run(session, script),
        until=lambda script, what: chrome.until(session, script, what),
        tap=lambda what: chrome.run(session, "document.querySelector(%s).click()" % json.dumps(what)),
        ask=lambda method, **about: chrome.ask(method, session, **about))

    def tap_words(within: str, words: str) -> None:
        """The thing to tap in `within` that says `words`."""
        assert chrome.run(session, "(() => { const b = [...document.querySelectorAll(%s)].find(b => b.textContent === %s && b.getClientRects().length);"
                                   " if (b) b.click(); return !!b; })()" % (json.dumps(within + " button"), json.dumps(words))), words

    def reports() -> None:
        """The Reports view, drawn from what the puck says of the summaries now."""
        page.run("sumsDrawn = null")
        page.tap("#tab-reports")
        page.until("!document.getElementById('reports').hidden && sumsDrawn !== null", "the reports")

    def opened(id: str) -> None:
        page.until("opened === %s && document.getElementById('summary-does').children.length > 0" % json.dumps(id), "the summary, fetched")

    page.tap_words, page.reports, page.opened = tap_words, reports, opened
    before = len(chrome.errors())
    yield page
    try:
        chrome.ask("Target.closeTarget", targetId=chrome.ask("Target.getTargetInfo", session)["targetInfo"]["targetId"])
    except RuntimeError:
        pass
    assert chrome.errors()[before:] == [], "the page's script threw"


def row_says(page, words: str) -> None:
    page.until("[...document.querySelectorAll('#digests span')].some(s => s.textContent === %s)" % json.dumps(words), words)


# --- the two views -------------------------------------------------------------------

def test_the_page_opens_on_the_files_and_reports_is_a_view_beside_them(page):
    """The address in the QR code brings a browser to the files, which is what it was scanned for."""
    said = page.says()
    assert (said["tab"], said["files"], said["reports"], said["at"]) == (["Files"], True, False, "#files")
    page.reports()
    said = page.says()
    assert (said["tab"], said["files"], said["reports"], said["list"], said["one"]) == (["Reports"], False, True, True, False)
    assert said["at"] == "#reports", "which is shown is in the address"
    page.tap("#tab-files")
    page.until("!document.getElementById('files').hidden", "the files again")
    assert page.run("document.getElementById('reports').hidden && document.getElementById('documents').children.length") == 3


def test_the_browsers_own_way_back_goes_from_the_reports_to_the_files(page):
    page.reports()
    page.run("history.back()")
    page.until("!document.getElementById('files').hidden && document.getElementById('reports').hidden", "the files, by the browser's back")
    page.run("history.forward()")
    page.until("!document.getElementById('reports').hidden", "and forward again")


def test_opened_at_the_reports_address_the_page_shows_the_reports(page, device):
    device.ready()
    page.run("location.hash = 'reports'; location.reload()")
    page.until("typeof showSummaries === 'function' && sumsDrawn !== null && !document.getElementById('reports').hidden", "the page, loaded anew")
    assert [row["name"] for row in page.says()["rows"]] == [TITLE]


# --- a new device ----------------------------------------------------------------------

def test_on_a_new_device_it_is_off_from_one_to_six_and_there_is_none(page, device):
    """His answer of 19 December, 21:39: the switch off on a new device, 01:00 to 06:00."""
    page.reports()
    said = page.says()
    assert (said["on"], said["hours"]) == (False, ["1:00 AM", "6:00 AM"])
    assert said["when"] == "Off. She writes one only when you ask for it here."
    assert (said["rows"], said["none"]) == ([], "No summary report yet")
    assert (said["asks"], said["mark"], said["locked"]) == (None, False, None)
    assert said["now"] is True and said["said"] == "", '"Write one now" is there to be tapped'
    assert device.settings.values == {}, "looking sets nothing"


def test_the_hours_are_every_hour_of_the_day_said_as_the_puck_says_the_time(page):
    page.reports()
    hours = page.run("[...document.getElementById('summary-from').options].map(o => o.textContent)")
    assert len(hours) == 24 and hours[:2] == ["12:00 AM", "1:00 AM"] and hours[11:14] == ["11:00 AM", "12:00 PM", "1:00 PM"] and hours[23] == "11:00 PM"
    assert page.run("[...document.getElementById('summary-to').options].map(o => o.value)") == [str(hour) for hour in range(24)]


# --- the switch and the hours ------------------------------------------------------------

def test_the_switch_turns_it_on_and_off_on_the_puck(page, device):
    page.reports()
    page.tap("#summary-on")
    page.until("document.getElementById('summary-on').getAttribute('aria-checked') === 'true'", "on")
    assert device.settings.values == {"digest_on": True}
    assert page.says()["when"] == ("She writes it in these hours, while nobody is using her. When your documents change after that, "
                                   "she asks you before she writes a new one.")
    page.tap("#summary-on")
    page.until("document.getElementById('summary-on').getAttribute('aria-checked') === 'false'", "off")
    assert device.settings.values == {"digest_on": False} and page.says()["when"].startswith("Off.")


def test_each_hour_is_set_by_itself_and_may_run_past_midnight(page, device):
    page.reports()
    for which, hour in (("summary-from", 22), ("summary-to", 5)):
        page.run("(() => { const s = document.getElementById(%s); s.value = %s; s.dispatchEvent(new Event('change')); })()" % (json.dumps(which), json.dumps(str(hour))))
        page.until("sums.%s === %d" % ("from" if which == "summary-from" else "to", hour), "the puck has it")
    assert device.settings.values == {"digest_from": 22, "digest_to": 5}, "and the switch was not touched"
    assert page.says()["hours"] == ["10:00 PM", "5:00 AM"] and page.says()["set"] == ""


def test_what_is_set_on_the_puck_by_another_browser_shows_here_without_a_tap(page, device):
    page.reports()
    device.settings.values.update(digest_on=True, digest_from=23, digest_to=4)
    page.until("document.getElementById('summary-on').getAttribute('aria-checked') === 'true'", "on, as the puck has it")
    assert page.says()["hours"] == ["11:00 PM", "4:00 AM"]


def test_a_setting_the_puck_does_not_take_is_said_and_the_page_shows_what_the_puck_has(page, device):
    """She was locked between the page's last look and the tap: the puck refuses, and the page says so."""
    page.reports()
    page.run("clearTimeout(sumsAgain)")
    device.server.pairing.she_is_locked(True)
    page.tap("#summary-on")
    page.until("document.getElementById('summary-set').textContent !== ''", "why not")
    assert page.run("document.getElementById('summary-set').textContent") == "Not changed: Aura is locked"
    assert device.settings.values == {}
    page.until("!document.getElementById('summaries-locked').hidden", "and the page has found that she is locked")


# --- a row a summary ----------------------------------------------------------------------

def test_a_row_says_what_is_becoming_of_each_summary_and_its_day_newest_first(page, device):
    failed = device.store.begin(device.documents()[:2], datetime(2026, 12, 17, 1, 2))
    device.store.update(failed, state="failed", why=WHY)
    ready = device.ready()
    writing = device.store.begin(device.documents(), datetime(2026, 12, 20, 13, 0))
    device.store.update(writing, step="write", done=40.9)
    page.reports()
    rows = page.says()["rows"]
    assert [row["is"] for row in rows] == ["writing", "ready", "failed"]
    assert rows[0] == {"is": "writing", "name": "Summary report", "link": "", "bar": "40%", "taps": ["Remove Summary report"],
                       "says": ["Being written, 40%", "Sunday 20 December, 1:00 PM"]}, "it has no title until she has given it one"
    assert rows[1] == {"is": "ready", "name": TITLE, "link": "#reports/" + ready, "bar": None, "taps": ["Remove " + TITLE],
                       "says": ["Ready to read", "Saturday 19 December, 1:52 AM"]}, "the day it was finished"
    assert rows[2] == {"is": "failed", "name": "Summary report", "link": "", "bar": None, "taps": ["Remove Summary report"],
                       "says": ["Could not be finished: " + WHY, "Thursday 17 December, 1:02 AM"]}
    assert page.says()["now"] is False, 'nothing to ask for while one is being written'
    # How far she is never says more than she has done, whatever the puck gives for it.
    assert page.run("[40.9, 99.99, 140, -3, 'far', undefined].map(done => percent({ done: done }))") == [40, 99, 100, 0, 0, 0]


def test_the_bar_of_one_being_written_is_a_thin_bar_and_not_a_row_of_the_list(page, device):
    """The user's picture of 26 December: the bar under "Being written, 0%" was a grey box with half a
    document's mark in it, cut off at its foot. It is a div of the list, and the list's rows are its divs."""
    writing = device.store.begin(device.documents(), datetime(2026, 12, 26, 3, 28))
    device.store.update(writing, step="write", done=0)
    page.reports()
    bar = page.run("""(() => { const bar = document.querySelector('#digests .bar'), row = bar.parentElement;
      const style = getComputedStyle(bar), b = bar.getBoundingClientRect(), r = row.getBoundingClientRect();
      return { tall: b.height, padding: style.padding, mark: getComputedStyle(bar, '::before').content,
               line: getComputedStyle(bar, '::after').content, within: b.bottom <= r.bottom && b.left >= r.left && b.right <= r.right }; })()""")
    assert bar == {"tall": 4, "padding": "0px", "mark": "none", "line": "none", "within": True}


def test_one_being_written_has_a_circle_that_turns(page, device):
    """The user, 26 December, 14:10: "add a spinning circle on summary report view as well so that static bar
    and percentage don't appear as being stuck". A step of the 9B takes minutes, and the bar stands still."""
    writing = device.store.begin(device.documents(), datetime(2026, 12, 26, 3, 28))
    device.store.update(writing, step="gather", done=17)
    page.reports()
    look = """(() => { const turns = document.querySelector('#digests .turns'); if (!turns) return null;
      const says = turns.parentElement, style = getComputedStyle(turns), t = turns.getBoundingClientRect(), s = says.getBoundingClientRect();
      return { first: says.firstChild === turns, words: says.textContent, hidden: turns.getAttribute('aria-hidden'),
               turns: style.animationName, every: style.animationDuration, wide: turns.offsetWidth, tall: turns.offsetHeight,
               on_the_line: t.top >= s.top - 1 && t.bottom <= s.bottom + 1 }; })()"""
    assert page.run(look) == {"first": True, "words": "Being written, 17%", "hidden": "true", "turns": "turns", "every": "0.9s",
                              "wide": 14, "tall": 14, "on_the_line": True}
    # Turning: it is not where it was a moment ago.
    turned = page.run("""new Promise(done => { const turns = document.querySelector('#digests .turns');
      const at = () => getComputedStyle(turns).transform; const first = at(); setTimeout(() => done(first !== at()), 300); })""")
    assert turned is True
    # One that stopped does not turn: that would say it goes on.
    device.store.update(writing, state="stopped")
    page.reports()
    assert page.run(look) is None and page.says()["rows"][0]["says"][0].startswith("Stopped at 17%.")
    # Less motion asked for: slower, and not still, which would say the very thing it is there to deny.
    device.store.update(writing, state="writing")
    page.run("""(() => { const sheet = [...document.styleSheets].find(s => [...s.cssRules].some(r => r.media && r.conditionText
      && r.conditionText.includes('prefers-reduced-motion') && r.cssText.includes('.turns')));
      const rule = [...sheet.cssRules].find(r => r.media && r.cssText.includes('.turns'));
      sheet.insertRule(rule.cssRules[0].cssText, sheet.cssRules.length); })()""")
    page.reports()
    assert page.run(look)["every"] == "3s"


def test_one_that_stopped_says_when_it_goes_on(page, device):
    stopped = device.store.begin(device.documents(), datetime(2026, 12, 20, 1, 0))
    device.store.update(stopped, state="stopped", step="write", done=62)
    page.reports()
    row = page.says()["rows"][0]
    assert (row["is"], row["bar"], row["link"]) == ("stopped", "62%", "")
    assert row["says"][0] == "Stopped at 62%. She goes on with it the next night.", "the overnight one, as the server's row says"
    device.store.update(stopped, asked_now=True)
    page.reports()
    assert page.says()["rows"][0]["says"][0] == "Stopped at 62%. She goes on with it when she is open again."
    # The user, 26 December, 03:34: one he had asked for here said "the next night", and it went on when she
    # was opened (connectivity's 6e5cbd5e). Said as the row has it, when it has it.
    said = page.run("[{asked_now: true}, {asked_now: false}, {folder: 'Business'}, {asked_now: false, folder: 'Business'}]"
                    ".map(d => goesOn(d))")
    assert said == ["She goes on with it when she is open again.", "She goes on with it the next night.",
                    "She goes on with it when she is open again.", "She goes on with it when she is open again."]


def test_the_rows_follow_the_writing_without_a_tap(page, device):
    """The page asks on while the reports are shown: how far she is, and that she is done."""
    writing = device.store.begin(device.documents(), datetime(2026, 12, 20, 1, 0))
    device.store.update(writing, step="gather", done=5)
    page.reports()
    row_says(page, "Being written, 5%")
    device.store.update(writing, step="write", done=71)
    row_says(page, "Being written, 71%")
    device.store.update(writing, state="ready", made="2026-12-20T01:48", title=TITLE, sections=SECTIONS)
    row_says(page, "Ready to read, not opened yet")
    assert page.says()["mark"] is True, "one finished and not opened: the light beside Reports"
    assert page.says()["rows"][0]["link"] == "#reports/" + writing and page.says()["now"] is True


def test_the_page_asks_on_only_while_the_reports_are_shown(page, device):
    """On the files it asked once, for the mark beside "Reports". Asking is not doing something, so what
    it does ask keeps no stay alive (the server's own tests hold that)."""
    asked = []
    as_it_is = device.server.digests.every
    device.server.digests.every = lambda: (asked.append(1), as_it_is())[1]
    page.run("new Promise(done => setTimeout(done, %d))" % (EVERY_MS * 4))
    assert asked == [], "not while the files are shown"
    page.reports()
    page.until("true", "a moment")
    page.run("new Promise(done => setTimeout(done, %d))" % (EVERY_MS * 4))
    assert len(asked) >= 3, "and again and again while the reports are"
    page.tap("#tab-files")
    page.run("new Promise(done => setTimeout(done, %d))" % EVERY_MS)
    so_far = len(asked)
    page.run("new Promise(done => setTimeout(done, %d))" % (EVERY_MS * 4))
    assert len(asked) == so_far, "and no longer on the files"


def test_a_row_says_when_the_documents_have_changed_since(page, device):
    device.ready()
    page.reports()
    assert page.says()["rows"][0]["says"] == ["Ready to read", "Saturday 19 December, 1:52 AM"]
    (device.input / "bank_april.pdf").write_bytes(b"x" * 3000)
    row_says(page, "Your documents have changed since.")
    assert page.says()["rows"][0]["says"] == ["Ready to read", "Saturday 19 December, 1:52 AM", "Your documents have changed since."]


# --- she asks whether a new one is wanted ------------------------------------------------------

def changed(device) -> str:
    """A summary, and then a document more: the puck says that he is to be asked."""
    id = device.ready()
    (device.input / "bank_april.pdf").write_bytes(b"x" * 3000)
    return id


def test_when_the_documents_changed_the_page_asks_whether_a_new_one_is_wanted(page, device):
    """His answer of 19 December, 21:39: "Ask user if new summary is needed when change in documents is
    detected". None is written again by itself."""
    page.until("document.getElementById('documents').children.length === 3", "the files")
    changed(device)
    page.run("showDocuments()")         # as the page does when a document has been sent from it
    page.until("!document.getElementById('tab-mark').hidden", "a mark beside Reports, seen from the files, where the document was sent")
    page.reports()
    said = page.says()
    assert said["asks"] == ["Your documents have changed since the last summary report. Write a new one?", ["Write a new one", "Not now"]]
    assert said["mark"] is True and said["now"] is False, 'the question has "Write a new one": "Write one now" is not beside it'
    assert device.said == [], "and nothing was asked of her"


def test_not_now_is_told_to_the_puck_and_the_question_goes_until_they_change_again(page, device):
    changed(device)
    page.reports()
    page.tap("#summary-no")
    page.until("document.getElementById('summary-asks').hidden", "the question is gone")
    said = page.says()
    assert (said["asks"], said["mark"], said["now"], said["said"]) == (None, False, True, "")
    assert device.said == [] and device.store.asks(device.documents()) is False
    assert said["rows"][0]["says"][-1] == "Your documents have changed since.", "which the row still says"
    (device.input / "bank_may.pdf").write_bytes(b"x" * 3100)
    page.until("!document.getElementById('summary-asks').hidden", "asked again, of the documents as they now are")


def test_write_a_new_one_asks_her_for_it_and_the_page_says_that_she_will(page, device):
    changed(device)
    page.reports()
    page.tap("#summary-yes")
    page.until("document.getElementById('summary-said').textContent !== ''", "what came of it")
    said = page.says()
    assert device.said == [("digest.now", {"folder": ""})]
    assert said["said"] == "Asked for. She begins when nobody has used her for a while."
    assert (said["asks"], said["mark"], said["now"]) == (None, False, False), "asked once: nothing is left to tap for it"
    # She begins: the row says so, and the line has said what it had to.
    writing = device.store.begin(device.documents(), datetime(2026, 12, 20, 14, 0))
    row_says(page, "Being written, 0%")
    assert page.says()["said"] == "" and page.says()["rows"][0]["is"] == "writing"
    device.store.update(writing, state="ready", made="2026-12-20T14:40", title="The newer one", sections=SECTIONS)
    page.until("document.querySelector('#digests b').textContent === 'The newer one'", "she has written it")
    said = page.says()
    assert (said["asks"], said["now"], [row["name"] for row in said["rows"]]) == (None, True, ["The newer one", TITLE])


def test_write_one_now_asks_her_for_one_whatever_the_hour_and_the_switch(page, device):
    page.reports()
    page.tap("#summary-now")
    page.until("document.getElementById('summary-said').textContent !== ''", "what came of it")
    assert device.said == [("digest.now", {"folder": ""})] and device.settings.values == {}
    assert page.says()["said"] == "Asked for. She begins when nobody has used her for a while." and page.says()["now"] is False


# --- a summary, read -------------------------------------------------------------------------

def test_a_tap_on_a_summary_that_is_ready_opens_it_as_a_page_to_read(page, device):
    id = device.ready()
    page.reports()
    page.tap("#digests a")
    page.opened(id)
    read = page.reads()
    assert read["at"] == "#reports/" + id and read["seen"] is True
    assert page.says()["list"] is False and page.says()["tab"] == ["Reports"]
    assert read["title"] == TITLE
    assert read["about"] == KIND + " · Saturday 19 December, 1:52 AM · 3 documents"
    assert read["text"] == [
        ["H2", "What stands <i>out</i>"],
        ["P", "Flour is the largest cost in every month."],
        ["P", "The lease ends on 30 September 2027. " + RUNS],
        ["P", "- Three invoices of May are not in the bank statement.\n- The insurance names the old oven."],
        ["P", "A part with no title of its own."],
        ["P", "<script>window.ran = true</script>"],
        ["H2", "What I would ask you"],
        ["P", "Is the new oven insured somewhere else?"]], "her parts and paragraphs, her lines as she broke them"
    assert read["left_out"] == "2 sentences were left out: they had figures that Aura did not find in your documents."
    assert read["of"] == "Written from 3 documents"
    assert read["documents"] == ["<b>bank<b>_march.pdf", "invoices_2026.xlsx", "lease_harbour_lane.pdf"]
    assert read["does"] == ["[Print or save]", "[Remove]"] and read["changed"] is False


def test_one_not_opened_yet_has_a_light_on_its_row_and_beside_reports_until_it_is_opened(page, device):
    id = device.ready(seen=False)
    page.reports()
    row_says(page, "Ready to read, not opened yet")
    lights = "[...document.querySelectorAll('#digests .new')].filter(i => i.getClientRects().length).length"
    assert page.run(lights) == 1 and page.says()["mark"] is True
    assert page.says()["asks"] is None, "the light beside Reports is for the summary: she asks nothing"
    page.tap("#digests a")
    page.opened(id)
    assert ("digest.seen", {"id": id}) in device.said, "the puck is told it was opened: the face's light goes"
    page.run("history.back()")
    row_says(page, "Ready to read")
    assert page.run(lights) == 0 and page.says()["mark"] is False


def test_all_of_a_ready_row_opens_it(page, device):
    """The name is the link, and the link lies over the row: a finger need not find the words."""
    id = device.ready()
    page.reports()
    at = page.run("(() => { const r = document.querySelector('#digests .ready').getBoundingClientRect();"
                  " const e = document.elementFromPoint(r.left + 24, r.bottom - 10); return e.tagName + ' ' + (e.hash || ''); })()")
    assert at == "A #reports/" + id, "the row's lower left, where nothing is written"
    bin = page.run("(() => { const r = document.querySelector('#digests .ready .remove').getBoundingClientRect();"
                   " return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).className; })()")
    assert bin == "remove", "but for the bin, which is its own"


def test_nothing_she_wrote_is_ever_read_as_markup(page, device):
    """Her words are about his documents and may quote them: a tag in them is characters. Held for the
    title, the kind, each part's title and text, the documents' names, and why one could not be finished."""
    failed = device.store.begin(device.documents(), datetime(2026, 12, 17, 1, 2))
    device.store.update(failed, state="failed", why=WHY + RUNS, title=RUNS)
    id = device.ready(title=TITLE + RUNS, kind=KIND + RUNS)
    page.reports()
    listed = page.reads()
    assert (listed["made"], listed["ran"]) == ([], False), "in the list"
    assert page.says()["rows"][1]["says"][0] == "Could not be finished: " + WHY + RUNS
    page.tap("#digests a")
    page.opened(id)
    read = page.reads()
    assert (read["made"], read["ran"]) == ([], False), "and on the page it is read on"
    assert read["title"] == TITLE + RUNS and read["about"].startswith(KIND + RUNS + " · ")
    assert page.run("document.querySelectorAll('#summary img, #summary script, #summary b, #summary i, #digests img, #digests u').length") == 0


def test_the_way_back_from_a_summary_is_the_list(page, device):
    id = device.ready()
    page.reports()
    page.tap("#digests a")
    page.opened(id)
    page.tap("#summary-back")
    page.until("!document.getElementById('summaries').hidden && document.getElementById('summary').hidden", "the list")
    assert page.says()["at"] == "#reports" and page.reads()["text"] == [], "and her words are put away"
    page.run("history.back()")
    page.opened(id)
    page.run("history.back()")
    page.until("!document.getElementById('summaries').hidden", "the list, by the browser's back")
    assert page.reads()["title"] == ""


def test_a_summary_read_says_when_the_documents_have_changed_since(page, device):
    id = changed(device)
    page.reports()
    page.tap("#digests a")
    page.opened(id)
    assert page.reads()["changed"] is True
    assert page.run("document.getElementById('summary-changed').textContent") == "Documents were added, removed or changed after this was written."
    assert page.reads()["of"] == "Written from 3 documents", "the ones it was written from, not the ones there are"


def test_one_sentence_left_out_is_said_as_one_and_none_is_not_said(page, device):
    one = device.ready(datetime(2026, 12, 18, 1, 0), left_out=1)
    none = device.ready(datetime(2026, 12, 19, 1, 0), left_out=0, kind="", title="")
    page.run("location.hash = 'reports/%s'" % one)
    page.opened(one)
    assert page.reads()["left_out"] == "One sentence was left out: it had a figure that Aura did not find in your documents."
    page.run("location.hash = 'reports/%s'" % none)
    page.opened(none)
    read = page.reads()
    assert read["left_out"] == "" and read["title"] == "Summary report", "one she gave no title"
    assert read["about"] == "Saturday 19 December, 1:52 AM · 3 documents", "and no kind"


@pytest.mark.parametrize("id", ["2020-01-01_0000", "no such thing", "../app_settings", "%"])
def test_a_summary_that_is_no_longer_kept_says_so(page, device, id):
    """The ten newest are kept: an address kept from before may name one that is gone."""
    device.ready()
    page.run("location.hash = 'reports/' + %s" % json.dumps(id))
    page.until("document.getElementById('summary-about').textContent !== '' || !document.getElementById('summaries').hidden", "what the puck said of it")
    read = page.reads()
    if read["seen"]:
        assert (read["title"], read["about"]) == ("Summary report", "This summary report is no longer kept.")
        assert read["text"] == [] and read["does"] == [], "and there is nothing to print or remove"
    else:
        assert id == "%", "what is no name at all is the list"


def test_print_or_save_is_the_browsers_own_printing_with_nothing_but_her_words(page, device):
    """Kept as a file by the browser, which saves a PDF: black on white, no controls, and the documents it
    was written from."""
    id = device.ready()
    page.reports()
    page.tap("#digests a")
    page.opened(id)
    page.tap_words("#summary-does", "Print or save")
    assert page.run("window.printed") == 1
    page.run("window.dispatchEvent(new Event('beforeprint'))")
    page.ask("Emulation.setEmulatedMedia", media="print")
    shown = page.run("""(() => {
      const seen = what => [...document.querySelectorAll(what)].some(e => e.getClientRects().length > 0);
      const of = (what, which) => getComputedStyle(document.querySelector(what))[which];
      return { top: seen('.top'), tabs: seen('.tabs'), back: seen('#summary-back'), does: seen('#summary-does'), list: seen('#summaries'),
               title: seen('#summary-title'), text: seen('#summary-text p'), documents: seen('#summary-documents li'),
               ink: of('#summary-text p', 'color'), ground: of('body', 'backgroundColor'), heading: of('#summary-text h2', 'color') };
    })()""")
    page.ask("Emulation.setEmulatedMedia", media="")
    assert shown == {"top": False, "tabs": False, "back": False, "does": False, "list": False,
                     "title": True, "text": True, "documents": True,
                     "ink": "rgb(0, 0, 0)", "ground": "rgb(255, 255, 255)", "heading": "rgb(0, 0, 0)"}


# --- removing one ---------------------------------------------------------------------------

def test_a_rows_bin_asks_first_and_keep_keeps_it(page, device):
    id = device.ready()
    page.reports()
    page.tap("#digests .remove")
    row = page.says()["rows"][0]
    assert row["says"][0] == "Remove?" and row["taps"] == ["Remove", "Keep"] and "asking" in row["is"]
    assert page.says()["at"] == "#reports", "the tap on the bin did not open it"
    under = page.run("[...document.querySelectorAll('#digests footer button')].map(b => { const r = b.getBoundingClientRect();"
                     " return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2).textContent; })")
    assert under == ["Remove", "Keep"], "a finger on an answer finds the answer, and not the link that lies over the row"
    page.tap_words("#digests", "Keep")
    assert page.says()["rows"][0]["says"][0] == "Ready to read" and page.says()["at"] == "#reports"
    assert device.store.one(id) is not None and device.said == []


def test_remove_takes_it_off_the_puck_and_the_row_is_gone(page, device):
    older = device.ready(datetime(2026, 12, 12, 1, 3), title="The older one")
    id = device.ready()
    page.reports()
    page.tap("#digests .remove")
    page.tap_words("#digests", "Remove")
    page.until("document.querySelectorAll('#digests > div').length === 1", "one row left")
    assert device.store.one(id) is None and device.store.one(older) is not None
    assert device.said == [("digest.remove", {"id": id})]
    assert [row["name"] for row in page.says()["rows"]] == ["The older one"]


def test_one_being_written_can_be_removed_too(page, device):
    writing = device.store.begin(device.documents(), datetime(2026, 12, 20, 1, 0))
    page.reports()
    page.tap("#digests .remove")
    page.tap_words("#digests", "Remove")
    page.until("document.querySelectorAll('#digests > div').length === 0", "no row left")
    assert device.store.one(writing) is None and device.said == [("digest.remove", {"id": writing})]
    assert page.says()["none"] == "No summary report yet" and page.says()["now"] is True


def test_one_that_could_not_be_removed_says_why_in_its_row(page, device, monkeypatch):
    """The puck is made to refuse here, as it does when another browser removed the summary a moment
    before and the page has not yet heard: the row says what the puck said, and has its bin again."""
    id = device.ready()
    page.reports()
    page.tap("#digests .remove")
    monkeypatch.setattr(device.server.digests, "one", lambda asked: None)
    page.tap_words("#digests", "Remove")
    page.until("[...document.querySelectorAll('#digests span')].some(s => s.textContent.startsWith('Not removed'))", "why not")
    monkeypatch.undo()
    row = page.says()["rows"][0]
    assert row["says"][0] == "Not removed: there is no such summary" and row["taps"] == ["Remove " + TITLE]
    assert device.store.one(id) is not None and device.said == []
    # What it said of that is said until the puck is next asked, and no longer.
    row_says(page, "Ready to read")


def test_the_page_a_summary_is_read_on_removes_it_after_asking_and_goes_back_to_the_list(page, device):
    id = device.ready()
    page.reports()
    page.tap("#digests a")
    page.opened(id)
    page.tap_words("#summary-does", "Remove")
    assert page.reads()["does"] == ["Remove this summary report?", "[Remove]", "[Keep]"]
    page.tap_words("#summary-does", "Keep")
    assert page.reads()["does"] == ["[Print or save]", "[Remove]"] and device.store.one(id) is not None
    page.tap_words("#summary-does", "Remove")
    page.tap_words("#summary-does", "Remove")
    page.until("location.hash === '#reports' && !document.getElementById('summaries').hidden", "the list")
    assert device.store.one(id) is None and device.said == [("digest.remove", {"id": id})]
    page.until("document.querySelectorAll('#digests > div').length === 0", "and it is not listed")
    assert page.reads()["text"] == [] and page.reads()["title"] == ""


# --- while she is locked ----------------------------------------------------------------------

def test_while_she_is_locked_the_page_says_so_and_shows_nothing_else(page, device):
    """His answer of 19 December, 21:39: nothing listed nor shown while she is locked. Not the schedule,
    not that there is a summary, not that he is asked."""
    changed(device)
    page.reports()
    assert page.says()["mark"] is True and len(page.says()["rows"]) == 1
    device.server.pairing.she_is_locked(True)
    page.until("!document.getElementById('summaries-locked').hidden", "the page has found that she is locked")
    said = page.says()
    assert said["locked"] == "Aura is locked. Open her at her screen to see the summary reports."
    assert (said["rows"], said["none"], said["on"], said["hours"], said["asks"], said["now"], said["mark"]) == ([], "", None, None, None, False, False)
    assert TITLE not in page.run("document.body.textContent"), "no word of what she wrote is left in the page"
    assert page.run("[...document.querySelectorAll('#reports *')].filter(e => e.getClientRects().length && !e.children.length).map(e => e.textContent)") == [
        "Summary reports", "Aura is locked. Open her at her screen to see the summary reports."], "that she is locked, and nothing else"
    device.server.pairing.she_is_locked(False)
    page.until("document.getElementById('summaries-locked').hidden && document.querySelectorAll('#digests > div').length === 1", "opened: as before")
    assert page.says()["mark"] is True and page.says()["asks"] is not None
    assert page.run("document.getElementById('summaries-about').getClientRects().length") == 1


def test_a_summary_that_is_being_read_is_put_away_when_she_is_locked_and_is_back_when_she_is_opened(page, device):
    id = device.ready()
    page.reports()
    page.tap("#digests a")
    page.opened(id)
    device.server.pairing.she_is_locked(True)
    page.until("!document.getElementById('summaries-locked').hidden", "the page has found that she is locked")
    read = page.reads()
    assert (read["seen"], read["title"], read["text"], read["documents"], read["does"]) == (False, "", [], [], [])
    assert "Flour" not in page.run("document.body.textContent") and "Harbour" not in page.run("document.body.textContent")
    assert read["at"] == "#reports/" + id, "the address stays, so that it is there again"
    device.server.pairing.she_is_locked(False)
    page.opened(id)
    assert page.reads()["title"] == TITLE and page.reads()["seen"] is True


def test_opened_at_a_summarys_address_while_she_is_locked_nothing_of_it_is_fetched_into_the_page(page, device):
    id = device.ready()
    device.server.pairing.she_is_locked(True)
    page.run("location.hash = 'reports/%s'" % id)
    page.until("!document.getElementById('summaries-locked').hidden", "locked")
    assert page.reads()["seen"] is False and "Harbour" not in page.run("document.body.textContent")


# --- on a phone ---------------------------------------------------------------------------------

def test_on_a_phone_nothing_is_wider_than_the_screen_and_what_is_tapped_is_as_tall_as_a_finger(page, device):
    failed = device.store.begin(device.documents(), datetime(2026, 12, 17, 1, 2))
    device.store.update(failed, state="failed", why="a_reason_without_a_space_in_it_" * 6)
    id = changed(device)
    page.ask("Emulation.setDeviceMetricsOverride", **PHONE)
    page.reports()
    page.tap("#digests .failed .remove")

    def measured() -> dict:
        return page.run("""(() => {
          const tapped = [...document.querySelectorAll('#reports button, #reports select, .tabs button')].filter(e => e.getClientRects().length);
          const box = e => e.getBoundingClientRect();
          return { wide: document.documentElement.scrollWidth,
                   low: tapped.filter(e => box(e).height < 44 && !e.classList.contains('switch')).map(e => e.id || e.textContent),
                   broken: tapped.filter(e => e.tagName === 'BUTTON' && e.textContent && box(e).height > 60).map(e => e.textContent),
                   switch: document.querySelector('#reports .switch') ? box(document.querySelector('#reports .switch')).height + 16 : 50 };
        })()""")

    list = measured()
    assert list["wide"] <= 390 and list["low"] == [] and list["switch"] >= 44, list
    assert list["broken"] == [], "the words on what is tapped are on one line: the question's two answers, a row's two"
    page.tap_words("#digests", "Keep")
    page.tap("#digests a")
    page.opened(id)
    read = measured()
    assert read["wide"] <= 390 and read["low"] == [] and read["broken"] == [], read
    page.ask("Emulation.clearDeviceMetricsOverride")


def test_on_a_phone_a_documents_row_that_asks_has_its_two_answers_on_one_line(page, device):
    """Found when the reports' rows were drawn, 19 December: "REMOVE" and "KEEP" were broken over two lines
    in the files' rows too, on a phone 390 wide."""
    page.ask("Emulation.setDeviceMetricsOverride", **PHONE)
    page.until("document.querySelector('#documents .remove') !== null", "the files")
    page.tap("#documents .remove")
    heights = page.run("[...document.querySelectorAll('#documents footer button')].map(b => Math.round(b.getBoundingClientRect().height))")
    assert len(heights) == 2 and max(heights) <= 50 and min(heights) >= 44, heights
    assert page.run("document.documentElement.scrollWidth") <= 390
    page.ask("Emulation.clearDeviceMetricsOverride")


# --- a report of one folder -----------------------------------------------------------

def test_a_report_is_asked_for_of_one_folder_and_its_row_and_page_say_which(page, device):
    """The user, 26 December: a report "only on those documents by selecting that directory"."""
    (device.input / "Business").mkdir()
    (device.input / "Business" / "lease.txt").write_text("Made up.\n")
    (device.input / "Empty").mkdir()
    page.run("showDocuments()")
    page.until("JSON.parse(document.getElementById('summary-of-which').dataset.of || '[]').length === 1", "the folders")
    page.reports()
    which = page.run("[...document.getElementById('summary-of-which').options].map(o => [o.value, o.textContent])")
    assert which == [["", "All documents"], ["Business", "Business"]], "only a folder that has a document"
    page.run("document.getElementById('summary-of-which').value = 'Business'")
    page.tap("#summary-now")
    page.until("document.getElementById('summary-said').textContent !== ''", "that it was asked for")
    assert ("digest.now", {"folder": "Business"}) in device.said

    one = device.store.begin(device.documents(), datetime(2026, 12, 26, 4, 30), folder="Business")
    device.store.update(one, state="ready", made="2026-12-26T04:52", title="The business", sections=[{"title": "", "text": "Made up."}], seen=True)
    page.reports()
    row = page.run("[...document.querySelectorAll('#digests > div')][0].querySelector('.of').textContent")
    assert row == "From the folder Business"
    page.run("location.hash = 'reports/' + %s" % json.dumps(one))
    page.opened(one)
    assert page.reads()["about"].startswith("From the folder Business · Saturday 26 December, 4:52 AM")
