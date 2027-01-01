"""The upload page as a browser runs it: what it shows while documents are sent and read, what removes several
at once, and the way out.

tests/aura/test_upload_page.py holds the page's script by its words and never runs it. Here it runs: the
real server (aura/device/upload.py) on this machine, over HTTPS, with the real ingest and index and a
stand-in for the embedding model, and Chrome without a window, let in the way a phone is, by the key in the
QR code. Chrome is driven over a pipe (its DevTools protocol), so nothing is installed for it; on a machine
without Chrome these tests are skipped, and so in the Linux container.

The way out is tried against the device's own `POST /leave`; a stand-in answers in its place only where
a test has the device refuse.
"""

import json
import os
import shutil
import subprocess
import sys
import threading
import time
import types
from pathlib import Path
from urllib.parse import urlsplit

import pytest

REPO = Path(__file__).resolve().parents[2]
CHROME = next((found for found in ["/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                                   shutil.which("google-chrome"), shutil.which("chromium"), shutil.which("chromium-browser")]
               if found and Path(found).exists()), None)
pytestmark = pytest.mark.skipif(CHROME is None or shutil.which("openssl") is None,
                                reason="needs Chrome, to run the page's script, and openssl, for the device's certificate")
PHONE = {"width": 390, "height": 844, "deviceScaleFactor": 1, "mobile": True}
LONG = 20.0             # how long anything is waited for, seconds: a busy machine is slow, and no test waits this long


class Chrome:
    """One Chrome without a window, told what to do over a pipe."""

    def __init__(self, profile: str) -> None:
        to_chrome, from_chrome = os.pipe(), os.pipe()

        def its_ends() -> None:
            os.dup2(to_chrome[0], 3)
            os.dup2(from_chrome[1], 4)

        self._chrome = subprocess.Popen(
            [CHROME, "--headless=new", "--remote-debugging-pipe", "--ignore-certificate-errors", "--hide-scrollbars",
             "--no-first-run", "--no-sandbox", f"--user-data-dir={profile}", "about:blank"],
            preexec_fn=its_ends, pass_fds=(3, 4), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        os.close(to_chrome[0])
        os.close(from_chrome[1])
        self._to, self._from = to_chrome[1], from_chrome[0]
        self._asked = 0
        self._read = b""
        self.events: list[dict] = []

    def _next(self) -> dict:
        while b"\0" not in self._read:
            more = os.read(self._from, 1 << 20)
            if not more:
                raise RuntimeError("Chrome ended")
            self._read += more
        message, _, self._read = self._read.partition(b"\0")
        return json.loads(message)

    def ask(self, method: str, session: str = "", **params) -> dict:
        self._asked += 1
        asked = {"id": self._asked, "method": method, "params": params}
        if session:
            asked["sessionId"] = session
        os.write(self._to, json.dumps(asked).encode() + b"\0")
        while True:
            message = self._next()
            if message.get("id") == self._asked:
                if "error" in message:
                    raise RuntimeError(f"{method}: {message['error']}")
                return message["result"]
            self.events.append(message)

    def page(self) -> str:
        """A new page as wide as a phone; returns its session."""
        target = self.ask("Target.createTarget", url="about:blank")["targetId"]
        session = self.ask("Target.attachToTarget", targetId=target, flatten=True)["sessionId"]
        for method in ("Page.enable", "Runtime.enable", "Network.enable"):
            self.ask(method, session)
        self.ask("Emulation.setDeviceMetricsOverride", session, **PHONE)
        return session

    def run(self, session: str, script: str):
        answer = self.ask("Runtime.evaluate", session, expression=script, returnByValue=True, awaitPromise=True)
        assert "exceptionDetails" not in answer, answer["exceptionDetails"]
        return answer["result"].get("value")

    def until(self, session: str, script: str, what: str):
        """Wait until `script` gives something true, and return it."""
        ends = time.monotonic() + LONG
        while time.monotonic() < ends:
            try:
                found = self.run(session, script)
            except (RuntimeError, AssertionError):      # the page is between two addresses
                found = None
            if found:
                return found
            time.sleep(0.05)
        raise AssertionError(f"not within {LONG:.0f} s: {what}; the page says {self.run(session, SAYS)!r}")

    def network(self, session: str, offline: bool = False, upload_bytes_a_second: int = -1) -> None:
        self.ask("Network.emulateNetworkConditions", session, offline=offline, latency=0, downloadThroughput=-1,
                 uploadThroughput=upload_bytes_a_second)

    def errors(self) -> list[str]:
        """What a page's script threw."""
        return [event["params"]["exceptionDetails"].get("text", "") + " "
                + str(event["params"]["exceptionDetails"].get("exception", {}).get("description", ""))
                for event in self.events if event.get("method") == "Runtime.exceptionThrown"]

    def close(self) -> None:
        try:
            self.ask("Browser.close")
        except Exception:
            pass
        try:
            self._chrome.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self._chrome.kill()


# What the page says, as somebody reads it: the lot's line and bars, each file's row, what is beside
# "Files", and the documents.
SAYS = """(() => {
  const width = id => Math.round(parseFloat(document.getElementById(id).style.width || '0'));
  const rows = id => [...document.getElementById(id).children];
  return {
    at: location.pathname,
    lot: document.getElementById('batch').hidden ? null : document.getElementById('all').textContent,
    far: width('all-far'),
    bars: rows('each').map(row => Math.round(parseFloat(row.children[2].firstChild.style.width || '0'))),
    notes: rows('notes').map(line => line.textContent),
    again: document.getElementById('again').hidden ? null : document.getElementById('again').textContent,
    each: rows('each').map(row => [row.children[0].textContent, row.className, row.children[1].textContent]),
    tools: rows('tools').map(part => part.tagName === 'BUTTON' ? '[' + part.textContent + (part.disabled ? ', off' : '') + ']' : part.textContent),
    files: rows('documents').filter(row => row.tagName === 'DIV').map(row => [
      row.children[0].textContent, row.children[1].textContent,
      row.getAttribute('aria-checked') || (row.querySelector('.remove') ? 'bin' : '')]),
    leaving: !document.getElementById('leaving').hidden, out: !document.getElementById('out').hidden,
    left: document.getElementById('left').textContent,
  };
})()"""

# Files as a person chooses them: put in the page's own field, which then says that it changed. Each of
# about the size given, a sentence to a paragraph (the ingest takes very long over one long paragraph).
CHOOSE = """((files) => {
  const chosen = new DataTransfer();
  const page = size => '<!doctype html><html><head><title>Boiler</title><script>document.title = "ran"</' + 'script></head><body><h1>Boiler</h1>'
    + '<p>The plumber is Dev Okafor.</p>'.repeat(Math.ceil(size / 33)) + '</body></html>';
  for (const [name, size] of files) chosen.items.add(new File([name.endsWith('.docx') ? 'not a Word file'
    : /\\.html?$/i.test(name) ? page(size) : 'The plumber is Dev Okafor.\\n\\n'.repeat(Math.ceil(size / 28))], name));
  const field = document.getElementById('file');
  field.files = chosen.files;
  field.dispatchEvent(new Event('change'));
})(%s)"""

# Everything the lot's line said; whether each file's own bar was seen part of the way while it was sent; and the
# furthest any bar, a file's or the lot's, was seen before its file, or the lot, was ready.
WATCH = """(() => {
  window.seen = { lot: [], part: {}, before: {}, lotBefore: 0, words: {}, apart: [] };
  const look = () => {
    const lot = document.getElementById('all').textContent;
    if (lot && seen.lot[seen.lot.length - 1] !== lot) seen.lot.push(lot);
    if (!/ready$/.test(lot)) seen.lotBefore = Math.max(seen.lotBefore, parseFloat(document.getElementById('all-far').style.width || '0'));
    for (const row of document.getElementById('each').children) {
      const width = parseFloat(row.children[2].firstChild.style.width || '0'), name = row.children[0].textContent;
      if (row.className === 'sending' && width > 0 && width < 30) seen.part[name] = true;
      if (row.className === 'sending' || row.className === 'reading') seen.before[name] = Math.max(seen.before[name] || 0, width);
      // What the row said, one after another, and each time it gave a figure, whether that was the bar's.
      const said = row.children[1].textContent, figure = /, (\\d+)%$/.exec(said), words = said.replace(/, \\d+%$/, '');
      const so_far = seen.words[name] = seen.words[name] || [];
      if (so_far[so_far.length - 1] !== words) so_far.push(words);
      if (figure && Math.abs(Number(figure[1]) - width) > 0.5) seen.apart.push([name, said, width]);
    }
  };
  new MutationObserver(look).observe(document.getElementById('batch'), { subtree: true, childList: true, attributes: true, characterData: true });
})()"""

TAP = "document.querySelector(%s).click()"


@pytest.fixture(scope="module")
def upload():
    sys.path.insert(0, str(REPO / "aura"))
    from device import upload as module
    kept_free, module.KEEP_FREE_BYTES = module.KEEP_FREE_BYTES, 0     # the machine's disk is not what is tested here
    yield module
    module.KEEP_FREE_BYTES = kept_free
    sys.path.remove(str(REPO / "aura"))


@pytest.fixture(scope="module")
def chrome(tmp_path_factory):
    running = Chrome(str(tmp_path_factory.mktemp("chrome")))
    yield running
    running.close()


@pytest.fixture
def device(upload, tmp_path, monkeypatch):
    """A device with the upload page, the real ingest on its data folder, and a note of what is asked of `POST /leave`,
which a test can have refused."""
    from ingest import run
    from ingest_stand_ins import Words
    from llm.library import listing

    data = tmp_path / "data"
    (data / "input").mkdir(parents=True)
    upload.create_certificate(data / "upload_cert.pem", data / "upload_key.pem")
    server = upload.UploadServer(("127.0.0.1", 0), "correct-horse-battery", data / "input", data,
                                 upload.tls_settings(data / "upload_cert.pem", data / "upload_key.pem"),
                                 lambda: listing(data),
                                 # The settings, as far as the page asks for them: nothing is set (the summary reports' schedule).
                                 types.SimpleNamespace(active_user_name=None, get=lambda name, otherwise=None: otherwise))

    ingest = run.Ingest(data, Words())
    leave = types.SimpleNamespace(asked=0, refuses="")
    as_it_is = upload._Handler.do_POST

    def do_post(self):
        if urlsplit(self.path).path != "/leave":
            return as_it_is(self)
        if not self._authorized() or not self._from_this_page():
            return None
        leave.asked += 1
        if leave.refuses:
            return self._json(500, {"error": leave.refuses})
        return as_it_is(self)

    monkeypatch.setattr(upload._Handler, "do_POST", do_post)
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
    thread.start()
    yield types.SimpleNamespace(server=server, input=data / "input", leave=leave, at=f"https://127.0.0.1:{server.server_address[1]}",
                                read=ingest.sync)
    server.shutdown()
    server.server_close()
    thread.join(timeout=5)
    ingest.close()


@pytest.fixture
def page(chrome, device):
    """The page, in a browser that was let in by the key in the QR code."""
    session = chrome.page()
    chrome.ask("Network.clearBrowserCookies", session)
    device.server.pairing.open()
    chrome.ask("Page.navigate", session, url=device.at + "/p/" + device.server.pairing.shown()["key"])
    # (This device has no passcode, so the page asks for none; the files are shown once the puck has said that
    # this browser is let in to them.)
    chrome.until(session, "location.pathname === '/' && typeof showDocuments === 'function' && filesIn === true && !document.getElementById('files').hidden",
                 "the page's files, after the QR code's address")
    chrome.run(session, "localStorage.clear()")
    page = types.SimpleNamespace(
        says=lambda: chrome.run(session, SAYS),
        run=lambda script: chrome.run(session, script),
        tap=lambda what: chrome.run(session, TAP % json.dumps(what)),
        choose=lambda *files: chrome.run(session, CHOOSE % json.dumps([list(file) for file in files])),
        until=lambda script, what: chrome.until(session, script, what),
        until_says=lambda words: chrome.until(session, f"document.getElementById('all').textContent === {json.dumps(words)}", words),
        network=lambda **how: chrome.network(session, **how),
        go=lambda url: chrome.ask("Page.navigate", session, url=url),
        open=lambda: (chrome.ask("Page.navigate", session, url=device.at + "/"),
                      chrome.until(session, "document.readyState === 'complete' && (location.pathname === '/pair' || (typeof showDocuments === 'function' && filesIn !== null))",
                                   "the page again")))
    before = len(chrome.errors())
    yield page
    try:
        chrome.network(session)
        chrome.ask("Target.closeTarget", targetId=chrome.ask("Target.getTargetInfo", session)["targetInfo"]["targetId"])
    except RuntimeError:
        pass
    assert chrome.errors()[before:] == [], "the page's script threw"


def put_on_the_device(device, *names):
    for name in names:
        (device.input / name).write_text("The plumber is Dev Okafor.\n")
    device.read()


# --- sending ------------------------------------------------------------------------

def test_a_lot_has_a_bar_for_all_of_it_and_one_for_each_and_says_when_all_are_ready(page, device):
    """The user, 14 December, after sending twenty-three: "need an overall progress bar for document upload (just
    uploaded many documetns and it was har to tell if it was done) as well as progress bar per document"."""
    assert page.says()["lot"] is None, "nothing is said of a lot before one is chosen"
    page.run(WATCH)
    page.network(upload_bytes_a_second=400_000)             # slow enough for a bar to be seen on its way
    page.choose(["insurance.txt", 300_000], ["boiler.md", 300_000], ["notes.txt", 200])
    received = page.until_says("Aura is reading them: 0 of 3 done")
    said = page.says()
    assert received and (said["far"], said["bars"]) == (30, [30, 30, 30]), \
        "all of it has been sent, which is three tenths of the way: none of it is done, and no bar says so"
    assert said["each"] == [[name, "reading", "Waiting to be read"] for name in ("insurance.txt", "boiler.md", "notes.txt")], \
        "the puck has them and has begun none: until 16 December each said \"Being read\""
    seen = page.run("seen")
    # The user, 16 December, of a row that said "Being read, 50%" over a bar at 65: the same figure as the bar.
    assert seen["words"]["boiler.md"] == ["Waiting", "Sending", "Waiting to be read"] and seen["apart"] == [], \
        "a row that gives a figure gives the bar's"
    assert seen["lot"][:4] == ["Sending 1 of 3", "Sending 2 of 3", "Sending 3 of 3", "Aura is reading them: 0 of 3 done"]
    assert seen["part"].get("insurance.txt") and seen["part"].get("boiler.md"), "a file's own bar was part of the way"
    assert sorted(path.name for path in device.input.iterdir()) == ["boiler.md", "insurance.txt", "notes.txt"]
    # Received is not the end: the lot is done when the puck has read it.
    device.read()
    page.until_says("All 3 documents are ready")
    said = page.says()
    assert (said["far"], said["bars"], said["notes"], said["again"]) == (100, [100, 100, 100], [], None)
    assert [row[1:] for row in said["each"]] == [["ready", "Ready to be asked about"]] * 3
    # The user, 15 December: "document upload progress bars get fully filled before fully read". No bar was
    # further than the sending takes it until the puck had read its file.
    seen = page.run("seen")
    assert seen["before"] == {"insurance.txt": 30, "boiler.md": 30, "notes.txt": 30} and seen["lotBefore"] == 30
    assert [row[:2] for row in said["files"]] == [[name, "Ready to be asked about"] for name in ("boiler.md", "insurance.txt", "notes.txt")]


def test_a_web_page_is_chosen_sent_and_read(page, device):
    """The user, 15 December: "html files still not able to be uploaded?". By either ending, however it is written."""
    page.choose(["sofa order.html", 400], ["old page.HTM", 400], ["nothing in it.html", 0], ["archive.mhtml", 100])
    page.until_says("Aura is reading them: 1 of 4 done")       # the archive was refused here, at once
    assert sorted(path.name for path in device.input.iterdir()) == ["nothing in it.html", "old page.HTM", "sofa order.html"]
    device.read()
    page.until_says("2 of 4 documents are ready")
    said = page.says()
    assert said["each"] == [["sofa order.html", "ready", "Ready to be asked about"],
                            ["old page.HTM", "ready", "Ready to be asked about"],
                            ["nothing in it.html", "unusable", "Cannot be used: there is no text in it"],
                            ["archive.mhtml", "refused", "Not sent: file type not accepted"]]
    assert page.run("document.title") != "ran" and page.says()["at"] == "/", "the page that was sent is nowhere shown"


def test_what_was_not_taken_is_said_with_the_reason_when_the_lot_is_over(page, device):
    page.choose(["holiday.gif", 100], ["notes.txt", 100], ["broken.docx", 100])
    page.until_says("Aura is reading them: 1 of 3 done")       # the picture was refused here, at once
    device.read()
    page.until_says("1 of 3 documents is ready")
    said = page.says()
    assert said["notes"] == ["holiday.gif: not sent, file type not accepted",
                             "broken.docx: cannot be used, it is damaged, or is not a .docx file"]
    assert said["each"] == [["holiday.gif", "refused", "Not sent: file type not accepted"],
                            ["notes.txt", "ready", "Ready to be asked about"],
                            ["broken.docx", "unusable", "Cannot be used: it is damaged, or is not a .docx file"]]
    assert (said["far"], said["bars"], said["again"]) == (100, [100, 100, 100], None), "over: nothing of it is still to come"
    assert sorted(path.name for path in device.input.iterdir()) == ["broken.docx", "notes.txt"]
    # One file alone is spoken of as one.
    page.choose(["more.txt", 100])
    page.until_says("Aura is reading it")
    device.read()
    page.until_says("The document is ready")
    assert [row[0] for row in page.says()["each"]] == ["more.txt"], "a lot chosen after one is over is a new lot"


@pytest.fixture
def lists_often(upload, monkeypatch):
    """A page that asks what became of the documents five times a second, where it asks every two seconds."""
    monkeypatch.setattr(upload, "LISTING_EVERY_MS", 200)


def test_while_aura_reads_a_file_its_bar_goes_as_far_as_the_puck_says_and_is_full_only_when_it_is_ready(lists_often, page, device):
    """The user, 15 December: "it should be progressive as ingestion progress is made and filled once ingestion is
    complete". The puck's listing says nothing yet of how far a file is read (`progress`, 0 to 1, is asked of
    the ingest); here a stand-in puts it into what the real listing says."""
    how_far, as_it_is = {}, device.server.listing
    device.server.listing = lambda: [{**document, "progress": how_far[document["name"]]}
                                     if document["name"] in how_far and not {"passages", "error"} & set(document) else document
                                     for document in as_it_is()]
    row = lambda at: f"document.getElementById('each').children[{at}].children[1].textContent"
    page.run(WATCH)
    page.choose(["long.txt", 2_000], ["short.txt", 100])
    page.until_says("Aura is reading them: 0 of 2 done")
    said = page.says()
    assert (said["far"], said["bars"]) == (30, [30, 30]), "where the sending left them, while the puck says nothing"
    assert [line[2] for line in said["each"]] == ["Waiting to be read", "Waiting to be read"]
    assert [line[1] for line in said["files"]] == ["Waiting to be read", "Waiting to be read"], "and so under Files"
    # Half of it read: half of the rest of the way, and the words have the bar's figure, not the reading's own.
    how_far["long.txt"] = 0.5
    page.until(row(0) + " === 'Being read, 65%'", "the row says how far, as its bar does")
    said = page.says()
    assert (said["bars"], said["far"]) == ([65, 30], 48) and said["lot"] == "Aura is reading them: 0 of 2 done"
    assert said["each"][1][2] == "Waiting to be read", "the puck reads one at a time: the other waits for its turn"
    page.until("document.getElementById('documents').children[1].children[1].textContent === 'Waiting to be read'"
               " && document.getElementById('documents').children[0].children[1].textContent === 'Being read'", "so under Files")
    # An answer that says less than the one before takes nothing back.
    how_far.update({"long.txt": 0.2, "short.txt": 0.1})
    page.until(row(1) + " === 'Being read, 37%'", "the other row says how far")
    said = page.says()
    assert said["bars"] == [65, 37] and said["each"][0][2] == "Being read, 65%"
    page.until("document.getElementById('documents').children[1].children[1].textContent === 'Being read'", "both begun, under Files")
    page.run("document.getElementById('documents').children[0].dataset.made = 'before'")
    # Read to its end by what the puck says, and not yet listed as ready: short of full.
    how_far["long.txt"] = 1.0
    page.until(row(0) + " === 'Being read, 97%'", "read to its end, and not ready")
    assert page.says()["bars"] == [97, 37]
    assert page.run("document.getElementById('documents').children[0].dataset.made") == "before", \
        "the rows under Files are not made anew for it: one made anew under a finger loses the tap"
    assert [line[1] for line in page.says()["files"]] == ["Being read", "Being read"]
    device.read()
    page.until_says("All 2 documents are ready")
    said, seen = page.says(), page.run("seen")
    assert (said["far"], said["bars"]) == (100, [100, 100])
    assert seen["before"] == {"long.txt": 97, "short.txt": 37} and seen["lotBefore"] < 100
    assert seen["apart"] == [], "whenever a row gave a figure, it was its bar's"


def read_through_as(device) -> dict:
    """What the puck's listing says of a document Aura reads through, put into what the real listing says: for
    each name here, how far it is and in how many seconds she will have read it (`read_through`, `ready_in_s`:
    llm/library.py, from the reader's note). The reader itself wants the model."""
    through, as_it_is = {}, device.server.listing
    device.server.listing = lambda: [{**document, "read_through": through[document["name"]][0], "ready_in_s": through[document["name"]][1]}
                                     if document["name"] in through and "passages" in document else document
                                     for document in as_it_is()]
    return through


READS = "document.getElementById('reads').hidden ? null : document.getElementById('reads').textContent"
FILE_SAYS = "document.getElementById('documents').children[%d].children[1].textContent"


def test_a_document_aura_reads_through_says_so_and_that_she_answers_nothing_until_she_has(lists_often, page, device):
    """The user, 16 and 17 December: "Aura should be suspended while ingestion takes place and user should be
    warned aura cannot be used during that time with approximate time needed". She begins some seconds after
    the puck has read the file, and until then the puck lists it as ready: the page asks on, and takes it back."""
    through = read_through_as(device)
    page.run(WATCH)
    page.choose(["long.txt", 2_000], ["short.txt", 100])
    page.until_says("Aura is reading them: 0 of 2 done")
    device.read()
    page.until_says("All 2 documents are ready")
    assert page.run(READS) is None
    # She begins to read the long one through: 324 s were worked out for the conversation the Orin NX read.
    through["long.txt"] = (0.0, 324)
    page.until_says("Aura is reading it through: ready in about 5 minutes")
    said = page.says()
    assert said["each"] == [["long.txt", "through", "Being read through, ready in about 5 minutes"],
                            ["short.txt", "ready", "Ready to be asked about"]]
    assert said["bars"] == [97, 100] and said["far"] < 100, "not full: she cannot be asked about it yet"
    assert said["files"] == [["long.txt", "Being read through, 0%, ready in about 5 minutes", "bin"],
                             ["short.txt", "Ready to be asked about", "bin"]]
    assert page.run(READS) == "Aura is reading a document through and answers nothing meanwhile. She is ready in about 5 minutes."
    # After a part: how far, and when, as the puck then says.
    through["long.txt"] = (0.391, 221)
    page.until(FILE_SAYS % 0 + " === 'Being read through, 39%, ready in about 4 minutes'", "how far it is, under Files")
    page.until_says("Aura is reading it through: ready in about 4 minutes")
    # A second one waits for the first: it says so, and when it will have been read; the page says when she is ready.
    through["short.txt"] = (0.0, 400)
    page.until(FILE_SAYS % 1 + " === 'Waiting to be read through, ready in about 7 minutes'", "the one that waits, under Files")
    page.until_says("Aura is reading them through: ready in about 7 minutes")
    assert page.run(READS) == "Aura is reading 2 documents through and answers nothing meanwhile. She is ready in about 7 minutes."
    assert [line[2] for line in page.says()["each"]] == ["Being read through, ready in about 4 minutes",
                                                         "Waiting to be read through, ready in about 7 minutes"]
    # Told to stop, she reads the rest asleep, and the puck says no seconds of it: she answers, and nothing waits.
    through["long.txt"], through["short.txt"] = (0.6, None), (0.0, None)
    page.until_says("All 2 documents are ready")
    said = page.says()
    assert [line[1] for line in said["files"]] == ["Ready to be asked about", "Ready to be asked about"]
    assert (said["far"], said["bars"], page.run(READS)) == (100, [100, 100], None)
    # And read through to the end: the puck lists it as it lists any other.
    through["long.txt"] = (0.9, 20)
    page.until(FILE_SAYS % 0 + " === 'Being read through, 90%, ready in under a minute'", "read on, after another had her begin again")
    through.clear()
    page.until_says("All 2 documents are ready")
    assert page.run(READS) is None and page.run("seen")["apart"] == [], "no figure stood over a bar that said another"


def test_a_row_that_asks_whether_to_remove_keeps_its_question_while_another_is_read_through(lists_often, page, device):
    put_on_the_device(device, "long.txt", "short.txt")
    through = read_through_as(device)
    through["long.txt"] = (0.1, 300)
    page.open()
    page.until(FILE_SAYS % 0 + " === 'Being read through, 10%, ready in about 5 minutes'", "the one she reads through")
    page.tap("#documents div:nth-child(2) .remove")
    page.until(FILE_SAYS % 1 + " === 'Remove?'", "the question")
    through["long.txt"] = (0.5, 150)
    page.until(FILE_SAYS % 0 + " === 'Being read through, 50%, ready in about 3 minutes'", "read on")
    assert page.run(FILE_SAYS % 1) == "Remove?"


def test_the_page_asks_on_for_a_while_after_all_is_ready_and_then_no_more(lists_often, page, device, upload, monkeypatch):
    """Aura begins to read a long document through some seconds after the puck has read it. Asked for ever, the
    puck would read its index every two seconds for every page that is left open."""
    asked, as_it_is = [], device.server.listing
    device.server.listing = lambda: (asked.append(time.monotonic()), as_it_is())[1]
    monkeypatch.setattr(upload, "ASKS_ON_MS", 1500)
    put_on_the_device(device, "note.txt")
    page.open()
    page.until(FILE_SAYS % 0 + " === 'Ready to be asked about'", "the document")
    began = time.monotonic()
    time.sleep(3.5)
    after = [at - began for at in asked if at > began]
    assert len(after) >= 3 and max(after) < 2.5, after


def test_files_chosen_while_a_lot_is_going_join_it(page, device):
    page.network(upload_bytes_a_second=300_000)
    page.choose(["one.txt", 300_000])
    page.until("document.getElementById('each').children[0].className === 'sending'", "the first is being sent")
    page.choose(["two.txt", 100])
    page.until_says("Aura is reading them: 0 of 2 done")
    device.read()
    page.until_says("All 2 documents are ready")


def test_when_aura_is_not_reached_the_rest_is_kept_and_sent_again_at_a_tap(page, device):
    page.network(offline=True)
    page.choose(["one.txt", 100], ["two.txt", 100])
    page.until_says("None of the 2 documents was sent")
    said = page.says()
    assert said["each"] == [["one.txt", "lost", "Not sent: the connection to Aura was lost"],
                            ["two.txt", "lost", "Not sent: the connection to Aura was lost"]]
    assert said["again"] == "Continue sending the 2 left" and (said["far"], said["bars"]) == (0, [0, 0])
    assert list(device.input.iterdir()) == []
    page.network()
    page.tap("#again")
    page.until_says("Aura is reading them: 0 of 2 done")
    device.read()
    page.until_says("All 2 documents are ready")
    assert page.says()["again"] is None and page.run("localStorage.getItem('aura.unsent')") is None


def test_a_page_closed_in_the_middle_says_once_what_had_not_been_sent(page, device):
    page.network(offline=True)
    page.choose(["one.txt", 100], ["two.txt", 100])
    page.until_says("None of the 2 documents was sent")
    assert json.loads(page.run("localStorage.getItem('aura.unsent')")) == ["one.txt", "two.txt"], "names, and nothing of the files"
    page.network()
    page.open()
    said = page.says()
    assert said["lot"] == "None of the 2 documents was sent" and said["again"] is None, "the files went with the page"
    assert said["each"] == [[name, "lost", "Not sent: the page was closed"] for name in ("one.txt", "two.txt")]
    assert said["notes"][-1] == ("Choose them again to send them. What Aura has already is not sent again, "
                                 "and a file that was cut short goes on where it stopped.")
    page.open()
    assert page.says()["lot"] is None, "said once"


# --- several removed -------------------------------------------------------------------

def test_several_documents_are_chosen_and_removed_after_one_question(page, device):
    """The user, 14 December, with twenty receipts on the puck: "add a select multiple and detele feature"."""
    put_on_the_device(device, "a.txt", "b.txt", "c.txt", " Order 7.txt")
    page.open()
    page.until("document.getElementById('documents').children.length === 4", "the four documents")
    said = page.says()
    assert said["tools"] == ["[Select]", "[New folder]"] and [row[2] for row in said["files"]] == ["bin"] * 4
    assert said["files"][0][0] == " Order 7.txt", "a name that begins with a blank is shown with it"
    page.tap("#tools button")
    said = page.says()
    assert said["tools"] == ["0 selected", "[Select all]", "[Remove, off]", "[Done]"]
    assert [row[2] for row in said["files"]] == ["false"] * 4, "each row is ticked or not, and has no bin"
    page.tap("#documents div:nth-child(1)")
    page.tap("#documents div:nth-child(3)")
    said = page.says()
    assert said["tools"] == ["2 selected", "[Select all]", "[Remove]", "[Done]"]
    assert [row[2] for row in said["files"]] == ["true", "false", "true", "false"]
    page.tap("#tools button:nth-of-type(1)")
    assert page.says()["tools"] == ["4 selected", "[Select none]", "[Remove]", "[Done]"]
    page.tap("#tools button:nth-of-type(1)")
    assert page.says()["tools"] == ["0 selected", "[Select all]", "[Remove, off]", "[Done]"]
    page.tap("#documents div:nth-child(1)")
    page.tap("#documents div:nth-child(3)")
    page.tap("#tools button:nth-of-type(2)")
    assert page.says()["tools"] == ["Remove 2 documents?", "[Remove]", "[Keep]"]
    assert len(list(device.input.iterdir())) == 4, "nothing is removed before the question is answered"
    page.tap("#tools button:nth-of-type(1)")
    page.until("document.getElementById('tools').firstChild.textContent === '2 documents removed'", "that two were removed")
    said = page.says()
    assert said["tools"] == ["2 documents removed", "[Select]", "[New folder]"]
    assert [row[0] for row in said["files"]] == ["a.txt", "c.txt"] and [row[2] for row in said["files"]] == ["bin"] * 2
    assert sorted(path.name for path in device.input.iterdir()) == ["a.txt", "c.txt"]


def test_one_that_is_not_removed_does_not_stop_the_others_and_says_why(page, device, upload, monkeypatch):
    put_on_the_device(device, "a.txt", "b.txt", "c.txt")
    remove = upload.remove_document
    monkeypatch.setattr(upload, "remove_document",
                        lambda folder, name: "it could not be deleted (Read-only file system)" if name == "b.txt" else remove(folder, name))
    page.open()
    page.until("document.getElementById('documents').children.length === 3", "the three documents")
    page.tap("#tools button")
    page.tap("#tools button:nth-of-type(1)")                # all
    page.tap("#tools button:nth-of-type(2)")                # remove
    page.tap("#tools button:nth-of-type(1)")                # yes
    page.until("document.getElementById('tools').firstChild.textContent === '2 documents removed, 1 not'", "what came of it")
    said = page.says()
    assert said["files"] == [["b.txt", "Not removed: it could not be deleted (Read-only file system)", "bin"]]
    assert said["tools"] == ["2 documents removed, 1 not", "[New folder]"], "with one document and no folder there is nothing to choose among"
    assert [path.name for path in device.input.iterdir()] == ["b.txt"]


def test_choosing_is_left_with_nothing_removed(page, device):
    put_on_the_device(device, "a.txt", "b.txt")
    page.open()
    page.until("document.getElementById('documents').children.length === 2", "the two documents")
    page.tap("#tools button")
    page.tap("#documents div:nth-child(2)")
    page.tap("#tools button:nth-of-type(2)")                # remove
    page.tap("#tools button:nth-of-type(2)")                # keep
    assert page.says()["tools"] == ["1 selected", "[Select all]", "[Remove]", "[Done]"]
    page.tap("#tools button:nth-of-type(3)")                # done
    said = page.says()
    assert said["tools"] == ["[Select]", "[New folder]"] and [row[2] for row in said["files"]] == ["bin", "bin"]
    assert len(list(device.input.iterdir())) == 2


# --- the page that asks for the code -------------------------------------------------------------

def what_is_asked_of(upload, monkeypatch):
    """Each request for a page the device gets from here on: its path, and whether it came with the cookie."""
    asked, as_it_is = [], upload._Handler.do_GET

    def do_get(self):
        path = urlsplit(self.path).path
        if path in ("/", "/pair"):
            asked.append((path, "aura=" in self.headers.get("Cookie", "")))
        return as_it_is(self)

    monkeypatch.setattr(upload._Handler, "do_GET", do_get)
    return asked


def test_a_browser_that_is_let_in_and_comes_without_its_cookie_is_not_asked_for_the_code(page, device, upload, monkeypatch):
    """The user, 14 December: "why does file sscreen on puck say 2 phones and computers can send docuemnts?
    I've oly logged in once with mac". A page reached from a link on another site's page comes without the
    cookie (SameSite=Strict), so the device shows the six boxes; a request of the page's own carries it."""
    asked = what_is_asked_of(upload, monkeypatch)
    page.go("data:text/html,<title>another site</title>")
    page.until("document.title === 'another site'", "another site's page")
    page.run(f"location.href = {json.dumps(device.at + '/pair')}; 0")
    page.until("location.pathname === '/' && typeof showDocuments === 'function'", "the upload page, with no code typed")
    assert asked[0] == ("/pair", False), "the device was shown no cookie, and gave the page that asks for the code"
    assert asked[1:] == [("/", True), ("/", True)], "which asked once, with the cookie, and then was the page"
    assert device.server.pairing.shown()["paired"] == 1, "and it is still the one browser"


def test_a_browser_that_is_not_let_in_is_asked_for_the_code_as_before(chrome, device, upload, monkeypatch):
    asked = what_is_asked_of(upload, monkeypatch)
    session = chrome.page()
    chrome.ask("Network.clearBrowserCookies", session)
    before = len(chrome.errors())
    chrome.ask("Page.navigate", session, url=device.at + "/pair")
    chrome.until(session, "document.readyState === 'complete' && document.querySelectorAll('.box').length === 6", "the six boxes")
    deadline = time.monotonic() + 5
    while len(asked) < 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    time.sleep(0.3)
    assert asked == [("/pair", False), ("/", False)], "it asked once"
    assert chrome.run(session, "location.pathname") == "/pair" and chrome.errors()[before:] == []
    chrome.ask("Target.closeTarget", targetId=chrome.ask("Target.getTargetInfo", session)["targetInfo"]["targetId"])


# --- the way out -------------------------------------------------------------------------

# What the page shows in the documents' place, in a browser that is not let in to them: the room and the code.
ASKS_FOR_THE_CODE = ("filesIn === false && !document.getElementById('code').hidden && document.getElementById('files').hidden"
                     " && document.getElementById('reports').hidden")


def test_the_way_out_asks_first_and_then_this_browser_is_asked_for_the_code(page, device):
    """The user, 14 December: "also need a sign out or exit button". Since 1 January the page is then loaded
    anew, which asks for her passcode; this device has none, so it is its files, which ask for the code."""
    said = page.says()
    assert (said["out"], said["leaving"]) == (True, False) and device.server.pairing.shown()["paired"] == 1
    page.tap("#out")
    said = page.says()
    assert (said["out"], said["leaving"], device.leave.asked) == (False, True, 0), "it asks, and nothing has been asked of the device"
    page.tap("#stay")
    assert (page.says()["out"], page.says()["leaving"], device.leave.asked) == (True, False, 0)
    page.tap("#out")
    page.tap("#leave")
    page.until(ASKS_FOR_THE_CODE, "the files, asking for the code")
    assert device.leave.asked == 1 and device.server.pairing.shown()["paired"] == 0, "the device has forgotten it"
    page.open()
    page.until(ASKS_FOR_THE_CODE, "and the documents are not given to this browser any more")
    assert page.says()["files"] == [] and page.run("fetch(location.origin + '/documents').then(r => r.status)") == 401


def test_when_the_device_does_not_let_it_out_the_page_says_so_and_stays(page, device):
    device.leave.refuses = "not now"
    page.tap("#out")
    page.tap("#leave")
    page.until("document.getElementById('left').textContent !== ''", "what the device answered")
    said = page.says()
    assert (said["at"], said["left"], said["leaving"]) == ("/", "Not signed out: not now", True)
    assert device.server.pairing.shown()["paired"] == 1


# --- the stay ends by itself ---------------------------------------------------------------
#
# The user, 15 December: "computer document dashboard stayed up overnight, I can still access it, see documents
# etc. this needs to be secure. whether computer or phone, file upload dashboard needs to timeout and exit back
# to screen requesting code".

def asked_whether_let_in(upload, monkeypatch) -> list:
    """Each time the page asks the device whether it is still let in, from here on."""
    asked, as_it_is = [], upload._Handler.do_GET

    def do_get(self):
        if urlsplit(self.path).path == "/stay":
            asked.append(time.monotonic())
        return as_it_is(self)

    monkeypatch.setattr(upload._Handler, "do_GET", do_get)
    return asked


@pytest.fixture
def asks_often(upload, monkeypatch):
    """The page asks whether it is still let in five times a second, where it asks every half minute."""
    monkeypatch.setattr(upload, "STAY_ASKED_EVERY_MS", 200)


def test_a_page_left_open_asks_for_the_code_when_its_stay_is_over_and_has_nothing_of_the_documents_left(asks_often, page, device, upload, monkeypatch):
    """Nobody touches it. It asks by itself all the while, and that keeps no stay alive. Since 1 January the
    page stays where it is (the chat may still be let in) and is loaded anew, so that nothing is left in it."""
    from device import pairing
    put_on_the_device(device, "boiler.txt")
    page.open()
    page.until("document.getElementById('documents').textContent.includes('boiler.txt')", "the document, listed")
    asked = asked_whether_let_in(upload, monkeypatch)
    began = time.monotonic()
    monkeypatch.setattr(pairing, "STAY_UNUSED_S", 2.0)      # where it is a quarter of an hour
    page.until(ASKS_FOR_THE_CODE, "the room and the code, in the files' place")
    assert time.monotonic() - began >= 1.0, "not before its time"
    assert len(asked) >= 3, "it asked meanwhile, and was let in until it was not"
    assert "boiler.txt" not in page.run("document.documentElement.innerHTML"), "nothing of the documents is left in it"
    assert page.run("listed.length") == 0 and page.says()["files"] == [], "nor in what the script holds"
    assert device.server.pairing.shown()["paired"] == 0, "and the screen's files page counts it no longer"
    page.open()
    page.until(ASKS_FOR_THE_CODE, "the documents are not given to this browser until it is let in again")
    assert "boiler.txt" not in page.run("document.documentElement.innerHTML")


def test_a_page_that_is_looked_at_again_asks_at_once_and_does_not_wait_its_half_minute(page, device, upload, monkeypatch):
    """A computer that slept, a tab that was behind another: what is there when somebody comes back to it."""
    asked = asked_whether_let_in(upload, monkeypatch)
    assert device.server.pairing.forget_all() == 1          # as when its stay is over
    time.sleep(0.5)
    assert page.run("location.pathname") == "/" and asked == [], "it has not asked yet"
    page.run("document.dispatchEvent(new Event('visibilitychange')); 0")
    page.until(ASKS_FOR_THE_CODE, "the room and the code, in the files' place")
    assert asked, "asked at once"


# --- the room and the code, in the documents' place ---------------------------------------------
#
# The user, 1 January: "clking document tab then shows the room secure/code generated by puck in files page
# screen rather than being shown at initial log in". The form is the page's; what it is answered is the
# server's (POST /documents/pair, Aura connectivity's).

CODE_SAYS = """(() => {
  const seen = id => { const e = document.getElementById(id); return !e.hidden && e.getClientRects().length > 0; };
  return { code: seen('code'), files: seen('files'), reports: seen('reports'), of: document.getElementById('code-of').textContent,
           room: document.getElementById('code-room').getAttribute('aria-checked'), by: !document.getElementById('code-by').disabled,
           typed: document.getElementById('code-digits').value, said: document.getElementById('code-said').textContent,
           tabs: [...document.querySelectorAll('.tabs button')].filter(b => b.getClientRects().length).map(b => b.textContent.trim()),
           tab: [...document.querySelectorAll('.tabs button')].filter(b => b.getAttribute('aria-selected') === 'true').map(b => b.textContent.trim()) };
})()"""
TYPE_CODE = "(() => { const f = document.getElementById('code-digits'); f.value += %s; f.dispatchEvent(new Event('input')); })()"


def not_let_in_any_more(page, device) -> None:
    """The documents' stay is over, and the page has seen it."""
    assert device.server.pairing.forget_all() == 1
    page.run("document.dispatchEvent(new Event('visibilitychange')); 0")
    page.until(ASKS_FOR_THE_CODE, "the room and the code, in the files' place")


def test_files_ask_for_the_room_and_the_code_and_the_right_code_opens_them(page, device, upload):
    put_on_the_device(device, "boiler.txt")
    not_let_in_any_more(page, device)
    said = page.run(CODE_SAYS)
    assert (said["code"], said["files"], said["reports"], said["of"]) == (True, False, False, "Files")
    assert (said["tab"], said["tabs"]) == (["Files"], ["Chat", "Files", "Reports"]), "the tabs are as they were"
    assert (said["room"], said["by"], said["said"]) == ("false", False, "")
    # Six digits without the room: not to be sent. The room without six digits: neither.
    page.run(TYPE_CODE % '"000000"')
    assert page.run(CODE_SAYS)["by"] is False
    page.tap("#code-room")
    assert (page.run(CODE_SAYS)["room"], page.run(CODE_SAYS)["by"]) == ("true", True)
    page.run("document.getElementById('code-digits').value = '00000'; document.getElementById('code-digits').dispatchEvent(new Event('input'))")
    assert page.run(CODE_SAYS)["by"] is False
    # A wrong one: the puck says so, in its words, and the field is empty again.
    code = device.server.pairing.shown()["code"]
    page.run("document.getElementById('code-digits').value = ''")
    page.run(TYPE_CODE % json.dumps("".join("1" if digit == "0" else "0" for digit in code)))
    page.tap("#code-by")
    page.until("document.getElementById('code-said').textContent !== ''", "what the puck said")
    said = page.run(CODE_SAYS)
    assert (said["said"], said["typed"], said["code"], said["room"]) == (upload.NOT_LET_IN["wrong"], "", True, "true")
    assert device.server.pairing.shown()["paired"] == 0
    page.run(TYPE_CODE % '"1"')
    assert page.run(CODE_SAYS)["said"] == "", "typing again takes what was said away"
    page.run("document.getElementById('code-digits').value = ''")
    # The right one, sent with Enter (the form's own way).
    page.run(TYPE_CODE % json.dumps(device.server.pairing.shown()["code"]))
    page.run("document.getElementById('code-asks').requestSubmit()")
    page.until("filesIn === true && !document.getElementById('files').hidden && document.getElementById('documents').textContent.includes('boiler.txt')",
               "the files, with what is on the device")
    said = page.run(CODE_SAYS)
    assert (said["code"], said["files"], said["typed"], said["room"]) == (False, True, "", "false")
    assert device.server.pairing.shown()["paired"] == 1
    assert code not in page.run("document.documentElement.innerHTML")


def test_reports_ask_for_the_room_and_the_code_too_and_nothing_is_asked_of_the_summaries(page, device, upload, monkeypatch):
    asked, as_it_is = [], upload._Handler.do_GET

    def do_get(self):
        if urlsplit(self.path).path.startswith("/digests"):
            asked.append(self.path)
        return as_it_is(self)

    not_let_in_any_more(page, device)
    monkeypatch.setattr(upload._Handler, "do_GET", do_get)
    page.tap("#tab-reports")
    page.until("location.hash === '#reports' && document.getElementById('code-of').textContent === 'Reports'", "Reports, asking for the code")
    said = page.run(CODE_SAYS)
    assert (said["code"], said["files"], said["reports"], said["tab"]) == (True, False, False, ["Reports"])
    time.sleep(0.5)
    assert asked == [], "her passcode, or nothing at all, opens no summary"
    device.server.pairing.open()
    page.tap("#code-room")
    page.run(TYPE_CODE % json.dumps(device.server.pairing.shown()["code"]))
    page.tap("#code-by")
    page.until("filesIn === true && !document.getElementById('reports').hidden", "the reports")
    assert page.run(CODE_SAYS)["code"] is False


def test_the_code_is_not_asked_for_where_the_puck_is_not_reached(page, device):
    """A puck that does not answer ends nothing, and what is typed is said not to be sent."""
    not_let_in_any_more(page, device)
    page.tap("#code-room")
    page.run(TYPE_CODE % '"123456"')
    page.network(offline=True)
    page.tap("#code-by")
    page.until("document.getElementById('code-said').textContent !== ''", "what the page said")
    assert page.run(CODE_SAYS)["said"] == "Not sent: the puck is not reached."
    page.network()


def test_a_page_whose_stay_holds_stays_and_one_that_cannot_reach_the_puck_stays_too(asks_often, page, device, upload, monkeypatch):
    asked = asked_whether_let_in(upload, monkeypatch)
    deadline = time.monotonic() + LONG
    while len(asked) < 4 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(asked) >= 4 and page.says()["at"] == "/"
    page.network(offline=True)
    time.sleep(1.0)                                         # five times it asks, and is not answered
    assert page.says()["at"] == "/", "a puck that is not reached ends nothing"
    page.network()
    before = len(asked)
    deadline = time.monotonic() + LONG
    while len(asked) < before + 2 and time.monotonic() < deadline:
        time.sleep(0.05)
    assert len(asked) >= before + 2 and page.says()["at"] == "/", "and it asks on when the puck is there again"
    assert device.server.pairing.shown()["paired"] == 1
