"""What the upload page asks before it sends, how it goes on with what was cut short, how long it says the rest
will take, and the control that has a reading that was put off begin now, as a browser runs them.

The lead's tasks of 27 December, 04:20 ("The time remaining on the dashboard") and 15:32 ("The upload page asks
what is there and whether it fits"), and of 28 December, 11:45 and 14:30 (going on with a reading and with
uploads). The server's side is the real one (aura/device/upload.py): `POST /check`, an upload sent with its
SHA-256 and `from=`, `GET /upload/kept`, `POST /reading/go_on`. What it does not serve yet, the `estimate` of
`GET /documents`, is given to the page's own function. Chrome without a window; every name and word is made up.

Skipped on a machine without Chrome, and so in the Linux container.
"""
import hashlib
import json
import math

from test_upload_page_in_a_browser import CHROME, Chrome, chrome, device, page, upload, pytestmark      # noqa: F401  the browser, and what skips
from test_upload_page_directories_in_a_browser import LOT, PLAN, dropped, on_the_puck

DIGESTS = """window.digests = 0; const digest = crypto.subtle.digest.bind(crypto.subtle);
crypto.subtle.digest = (...given) => { window.digests += 1; return digest(...given); };"""
OPENED = """window.opened = []; const open = XMLHttpRequest.prototype.open;
XMLHttpRequest.prototype.open = function (how, url, ...rest) { window.opened.push(url.slice(url.indexOf('/upload'))); return open.call(this, how, url, ...rest); };"""


def listed(page, count):
    page.run("showDocuments()")
    page.until(f"listed.length === {count}", f"the {count} on the puck, listed")


# --- the check before a drop is sent ------------------------------------------------------

def test_a_dropped_folder_is_compared_by_content_and_only_files_of_a_documents_path_and_size_are_hashed(page, device):
    (device.input / "Trip").mkdir()
    (device.input / "Trip" / "day 1.txt").write_text("Day 1 of the trip.\n")
    (device.input / "Trip" / "day 2.txt").write_text("Day 9 of the trip.\n")      # the size of the new one, not its words
    listed(page, 2)
    page.run(DIGESTS)
    plan = dropped(page, {"Trip": {"day 1.txt": "Day 1 of the trip.\n", "day 2.txt": "Day 2 of the trip.\n",
                                   "day 3.txt": "Day 3 of the trip.\n"}})
    assert plan["says"] == "Send 2 documents in 1 folder to Files?"
    assert plan["notes"] == ["1 takes the place of a document of the same name.", "1 is on Aura already, and is not sent again."], \
        "the same size is not the same document"
    assert page.run("window.digests") == 2, "day 3 is no document's path: it is not hashed"
    page.run(OPENED)
    page.run("document.getElementById('plan-go').click()")
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "the two sent")
    assert (device.input / "Trip" / "day 2.txt").read_text() == "Day 2 of the trip.\n"
    assert on_the_puck(device) == ["Trip/", "Trip/day 1.txt", "Trip/day 2.txt", "Trip/day 3.txt"]
    assert [url.split("&sha256=")[0] for url in page.run("window.opened")] == [
        "/upload?name=day%202.txt&folder=Trip", "/upload?name=day%203.txt&folder=Trip"], "each with its SHA-256"
    assert page.run("window.digests") == 3, "day 3 is hashed when it goes, and day 2 not again"


def test_while_it_compares_nothing_can_be_sent_and_cancel_stops_it(page, device):
    (device.input / "Box").mkdir()
    (device.input / "Box" / "a.txt").write_text("A.\n")
    listed(page, 1)
    page.run("""window.held = []; const digest = crypto.subtle.digest.bind(crypto.subtle);
      crypto.subtle.digest = (...given) => new Promise(done => window.held.push(() => done(digest(...given))));""")
    from test_upload_page_directories_in_a_browser import FAKES
    page.run(FAKES)
    page.run("dropTrees(%s)" % json.dumps({"Box": {"a.txt": "A.\n"}}))
    page.until("window.held.length === 1", "the file being hashed")
    plan = page.run(PLAN)
    assert plan["says"] == "Comparing 1 of 1 with what Aura has" and plan["go"] is None and plan["not"] == "Cancel"
    page.run("document.getElementById('plan-not').click()")
    page.run("window.held[0]()")
    page.run("new Promise(done => setTimeout(done, 300))")
    assert page.run(PLAN) is None and page.run(LOT)["all"] is None, "nothing comes of it once cancelled"


def test_what_does_not_fit_is_not_sent_and_says_so_in_the_pucks_words(page, device, upload, monkeypatch):
    words = "There is room for 10 bytes on Aura, and these are more."
    monkeypatch.setattr(upload, "room", lambda where, length: {"fits": length == 0, "free_bytes": 10, "kept_free_bytes": 0,
                                                                "error": None if length == 0 else words})
    plan = dropped(page, {"Big": {"one.txt": "The first.\n", "two.txt": "The second.\n"}})
    assert plan["says"] == "Send 2 documents in 1 folder to Files?"
    assert plan["notes"] == [words] and plan["go"] is None and plan["not"] == "Close"
    page.run("document.getElementById('plan-not').click()")
    # Chosen without a plan, the puck refuses the first for room, and the rest are not sent.
    page.choose(["one.txt", 200], ["two.txt", 200], ["three.txt", 200])
    page.until("document.getElementById('all').textContent === 'None of the 3 documents was taken'", "all three refused")
    assert words in page.run(LOT)["notes"] and on_the_puck(device) == []
    assert page.run("[...document.querySelectorAll('#each span')].map(s => s.textContent)") == ["Not sent: " + words] * 3


# --- going on with what was cut short ----------------------------------------------------

def test_a_file_cut_short_goes_on_where_the_puck_has_it_to(page, device, upload):
    words = "The plumber is Dev Okafor.\n\n" * math.ceil(2800 / 28)     # what CHOOSE writes for a file of 2,800
    whole = words.encode()
    sha256 = hashlib.sha256(whole).hexdigest()
    (device.server.temp_dir / f"{upload.PART_PREFIX}{sha256}").write_bytes(whole[:1000])
    page.run(f"localStorage.setItem('aura.cut', JSON.stringify(['{sha256}'])); cut = ['{sha256}']")
    page.run(OPENED)
    page.choose(["notes.txt", 2800])
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "the rest sent")
    assert (device.input / "notes.txt").read_bytes() == whole
    assert page.run("window.opened") == [f"/upload?name=notes.txt&sha256={sha256}&from=1000"], "the rest of it, and no more"
    assert page.run("localStorage.getItem('aura.cut')") is None, "forgotten once it is whole"


def test_a_part_the_puck_no_longer_has_is_sent_from_the_start(page, device, upload):
    words = "The plumber is Dev Okafor.\n\n" * math.ceil(280 / 28)
    sha256 = hashlib.sha256(words.encode()).hexdigest()
    page.run(f"cut = ['{sha256}']")
    page.run(OPENED)
    page.choose(["notes.txt", 280])
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "sent")
    assert page.run("window.opened") == [f"/upload?name=notes.txt&sha256={sha256}"], "nothing kept: from its beginning"
    assert (device.input / "notes.txt").read_text() == words


def test_a_cut_connection_notes_the_file_and_continue_sending_goes_on(page, device):
    page.run("""window.realSend = send;
      send = (f, folder, sent, sha256, from) => { send = window.realSend; sent(0.5);
        return Promise.resolve({ why: 'the connection to Aura was lost', lost: true }); };""")
    page.choose(["one.txt", 300], ["two.txt", 300])
    page.until("!document.getElementById('again').hidden", "the control that goes on")
    assert page.run(LOT)["again"] == "Continue sending the 2 left"
    assert len(json.loads(page.run("localStorage.getItem('aura.cut')"))) == 1, "the one that was going, by its SHA-256"
    page.run("document.getElementById('again').click()")
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "both sent")
    assert on_the_puck(device) == ["one.txt", "two.txt"]


# --- how long it will take ----------------------------------------------------------------

def test_the_estimate_says_how_many_of_how_many_and_how_long_or_why_not(page):
    shown = page.run("""showEstimate({ askable: { done: 1200, waiting: 3800, left_s: 5400, paused: null },
                                       summaries: { done: 40, waiting: 4960, left_s: null, paused: null } })""")
    assert shown is True
    lines = "[...document.querySelectorAll('#estimate p')].map(p => p.textContent)"
    assert page.run(lines) == ["Ready to be asked about: 1,200 of 5,000, about 1 hour 30 minutes left",
                               "Summaries written: 40 of 5,000, working out how long"]
    page.run("""showEstimate({ askable: { done: 10, waiting: 5, left_s: 600, paused: 'conversation' },
                               summaries: { done: 0, waiting: 15, left_s: 7200, paused: 'summary_report' } })""")
    assert page.run(lines) == ["Ready to be asked about: 10 of 15, paused while Aura is spoken to, then about 10 minutes left",
                               "Summaries written: 0 of 15, paused while Aura writes a summary report, then about 2 hours left"]
    assert page.run("showEstimate(undefined)") is False and page.run("document.getElementById('estimate').hidden") is True, \
        "without it the page is as it was"
    assert page.run("showEstimate({ askable: { done: 5, waiting: 0, left_s: 0, paused: null } })") is False, "nothing waits"


def test_how_long_is_said_in_minutes_hours_or_days_rounded(page):
    said = page.run("[30, 61, 240, 4800, 10680, 18000, 172800].map(leftSays)")
    assert said == ["under a minute", "about a minute", "about 4 minutes", "about 1 hour 20 minutes", "about 3 hours",
                    "about 5 hours", "about 2 days"]


LARGE_LOT = """(() => {
  batch = Array.from({ length: 600 }, (_, n) => ({ name: 'n' + n, path: 'n' + n, size: 1000000, part: 0, read: 0, told: false, why: '',
    state: n < 240 ? 'reading' : n === 240 ? 'sending' : 'waiting', since: 1e9 }));
  batch[240].part = 0.5;
  sendingSince = Date.now() - 600000; sentSince = 0;
  showBatchNow();
  const said = { all: document.getElementById('all').textContent, far: parseFloat(document.getElementById('all-far').style.width),
                 left: document.getElementById('left').hidden ? null : document.getElementById('left').textContent };
  batch = []; sendingSince = 0; showBatchNow();
  return said; })()"""


def test_a_large_lots_bar_counts_what_its_words_count_and_it_says_how_long_sending_will_take(page):
    """The lead saw the bar at about 12 % over "Sending 241 of 600"."""
    said = page.run(LARGE_LOT)
    assert said["all"] == "Sending 241 of 600, 360 left. Keep this page open until they are sent."
    assert abs(said["far"] - 100 * 240.5 / 600) < 0.01
    assert said["left"] == "about 15 minutes left to send", "359.5 MB to go at 240.5 MB in ten minutes"


# --- a reading that was put off -----------------------------------------------------------

def test_documents_left_to_be_read_while_she_sleeps_can_be_read_now(page, device):
    from core.bus import bus
    heard = []
    bus.on("reading.go_on", lambda **said: heard.append("go on"))
    (device.input / "paper.txt").write_text("The roof was mended in May.\n")
    device.read()
    as_it_is = device.server.listing
    device.server.listing = lambda: [{**d, "read_through": 0.4, "ready_in_s": None} if "passages" in d else d for d in as_it_is()]
    listed(page, 1)
    page.until("!document.getElementById('later').hidden", "the documents left for later")
    assert page.run("document.getElementById('later-says').textContent") == \
        "1 document is left to be read through while Aura is asleep. Read now, she answers nothing until she has read it."
    page.run("document.getElementById('later-go').click()")
    page.until("document.getElementById('later-says').textContent === 'Aura begins reading them through now.'", "her answer")
    assert heard == ["go on"] and page.run("document.getElementById('later-go').hidden") is True
    device.server.listing = as_it_is
    listed(page, 1)
    page.until("document.getElementById('later').hidden", "nothing left for later")


def test_while_she_is_locked_the_control_says_so(page, device):
    (device.input / "paper.txt").write_text("The roof was mended in May.\n")
    device.read()
    as_it_is = device.server.listing
    device.server.listing = lambda: [{**d, "read_through": 0.4, "ready_in_s": None} if "passages" in d else d for d in as_it_is()]
    listed(page, 1)
    device.server.pairing.she_is_locked(True)
    page.run("document.getElementById('later-go').click()")
    page.until("document.getElementById('later-says').textContent.startsWith('Aura is locked')", "the refusal")
    assert page.run("document.getElementById('later-says').textContent") == "Aura is locked. Open her on the puck, then try again."
    device.server.pairing.she_is_locked(False)


def test_a_file_chosen_that_the_puck_has_whole_is_not_sent_again(page, device):
    words = "The plumber is Dev Okafor.\n\n" * math.ceil(280 / 28)
    (device.input / "notes.txt").write_text(words)
    (device.input / "other.txt").write_text(words[:-1] + "!")           # the same size, other words
    listed(page, 2)
    page.run(OPENED)
    page.choose(["notes.txt", 280], ["other.txt", 280])
    page.until("document.getElementById('all').textContent.startsWith('Aura is reading')", "both done with")
    assert [url.split("&sha256=")[0] for url in page.run("window.opened")] == ["/upload?name=other.txt"], \
        "the one that is the same is not sent; the one of the same size with other words is"
    assert (device.input / "other.txt").read_text() == words
