"""The upload page's Reports view by its words: the markup, the styles and the script (aura/device/upload.py).

The view shows the summary reports Aura writes of the user's documents (his word of 19 December), and is
the one place where the page shows what his documents say, in her words. tests/aura/
test_upload_page_reports_in_a_browser.py runs it in Chrome, with markup in every string she "wrote", and
is skipped where there is no Chrome, so in the Linux container. What is held here needs no browser: that
nothing in the page's script can read a string as markup, which addresses it asks and how, and what the
page looks like on paper.
"""
import re
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(scope="module")
def upload():
    sys.path.insert(0, str(REPO / "aura"))
    from device import upload as module
    yield module
    sys.path.remove(str(REPO / "aura"))


@pytest.fixture(scope="module")
def page(upload) -> str:
    return upload.page_html()


@pytest.fixture(scope="module")
def script(page) -> str:
    return page[page.index("<script>"):page.index("</script>")]


@pytest.fixture(scope="module")
def reports(script) -> str:
    """The part of the script that is the summary reports', and the views' (the chat's between is not)."""
    return script[script.index("// --- The summary reports"):script.index("// --- The chat")] + script[script.index("// Which of the views is shown"):]


@pytest.fixture(scope="module")
def style(page) -> str:
    return page[page.index("<style>"):page.index("</style>")]


def test_nothing_in_the_script_reads_a_string_as_markup(script):
    """Her words are about his documents and may quote one. Whatever a document says, it is characters: the
    script has no way at all of making markup, or a script, from a string."""
    for way in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "DOMParser", "createContextualFragment",
                "srcdoc", "eval(", "new Function", "setTimeout('", 'setTimeout("', "javascript:", ".html(", "createHTML"):
        assert way not in script, way
    # What the script makes itself is made by name, and every name is a plain element's.
    assert set(re.findall(r"createElement\('(\w+)'\)", script)) <= {"div", "b", "span", "i", "p", "button", "footer", "a", "h2", "li", "option", "input", "details", "summary", "ul"}
    assert not re.findall(r"createElement\((?!')", script), "never an element whose name is given"
    assert not re.findall(r"setAttribute\('(on\w+|href|src|style)'", script)


def test_each_thing_she_wrote_is_put_in_as_text(reports):
    for line in ("link.textContent = titleOf(d);", "name.textContent = titleOf(d);", "says.textContent = stateSays(d);",
                 "h.textContent = String(section.title).trim();", "p.textContent = lines;", "li.textContent = name;",
                 "el('summary-title').textContent = one === null ? '' : typeof one === 'string' ? 'Summary report' : titleOf(one);",
                 "el('summary-about').textContent = [String(one.kind || '').trim(), String(one.folder || '') ? 'From the folder ' + folderSays(String(one.folder)) : '',",
                 "of.textContent = 'From the folder ' + folderSays(String(d.folder));"):
        assert line in reports, line
    # The one address the script makes from something the puck said is a summary's own, after the `#` and
    # encoded: it goes nowhere but to this page.
    assert re.findall(r"\.href = (.*);", reports) == ["'#reports/' + encodeURIComponent(d.id)"]
    assert "window.open" not in reports and "location.href" not in reports and "location.assign" not in reports


def test_the_script_asks_the_pucks_addresses_for_the_summaries_and_no_other(reports):
    assert re.findall(r"'(/digests[^']*)'", reports) == ["/digests/settings", "/digests/now", "/digests/not_now", "/digests",
                                                         "/digests/remove?id=", "/digests/one?id="]
    assert "tell('/digests/remove?id=' + encodeURIComponent(id))" in reports
    assert "fetch(location.origin + '/digests/one?id=' + encodeURIComponent(id), { cache: 'no-store' })" in reports
    assert "fetch(location.origin + '/digests', { cache: 'no-store' })" in reports
    assert "body === undefined ? { method: 'POST' } : { method: 'POST', body: JSON.stringify(body) }" in reports
    assert reports.count("fetch(") == 3 and "XMLHttpRequest" not in reports and "http" not in reports.replace("https", "")


def test_nothing_of_a_summary_is_kept_in_the_browser_or_said_to_its_console(reports):
    for kept in ("localStorage", "sessionStorage", "indexedDB", "document.cookie", "caches", "console."):
        assert kept not in reports, kept


def test_how_often_the_page_asks_about_the_summaries(upload, page, reports):
    assert upload.DIGESTS_EVERY_MS == 5000
    assert "if (shown().reports && !document.hidden) sumsAgain = setTimeout(showSummaries, 5000);" in page
    assert reports.count("setTimeout(") == 1 and "setInterval" not in reports, "asked on from that one place"
    # Only in a browser that is let in to her documents: her passcode alone opens no summary.
    assert "if (at.reports && filesIn === true) showSummaries(); else clearTimeout(sumsAgain);" in reports
    assert "document.addEventListener('visibilitychange', () => { if (!document.hidden && filesIn === true) showSummaries(); });" in reports
    assert "__" not in page


def test_the_views_are_chosen_at_the_top_and_the_files_are_as_they_were(page):
    """Chat first, which the page opens on (the user, 1 January). None is marked or shown in the markup: the
    script does both once her passcode is given."""
    tabs = page.split('<nav class="tabs"')[1].split("</nav>")[0]
    assert re.findall(r'id="(tab-\w+)" aria-selected="(\w+)" aria-controls="(\w+)">(\w+)', tabs) == [
        ("tab-chat", "false", "chat", "Chat"), ("tab-files", "false", "files", "Files"), ("tab-reports", "false", "reports", "Reports")]
    assert '<main class="sheet" id="files" hidden>' in page and '<main class="reports" id="reports" hidden>' in page
    assert re.findall(r'<main class="[^"]+" id="([\w-]+)"( hidden)?>', page) == [
        ("gate", " hidden"), ("code", " hidden"), ("files", " hidden"), ("reports", " hidden"), ("chat", " hidden")]
    assert page.index('id="files"') < page.index('id="who"') < page.index('id="reports"'), "the name is with the files"
    assert page.index("</nav>") < page.index("</header>"), "under AuraVision's name, in the page's top"


def test_what_the_view_says_before_anything_is_fetched(page):
    view = page.split('<main class="reports"')[1].split("</main>")[0]
    assert "<h1>Summary reports</h1>" in view
    assert ('<p class="about" id="summaries-about">Aura reads all your documents and writes what they show as a whole: what stands out, '
            "what is missing, what she suggests and what she would ask you.</p>") in view
    assert '<p class="locked" id="summaries-locked" hidden>Aura is locked. Open her at her screen to see the summary reports.</p>' in view
    assert '<div id="summaries-open" hidden>' in view, "nothing of the schedule is shown until the puck has said that she is not locked"
    assert '<button type="button" class="switch" role="switch" id="summary-on" aria-checked="false" aria-labelledby="summary-on-says">' in view
    assert '<label for="summary-from">From</label>' in view and '<label for="summary-to">to</label>' in view
    asks = view.split('id="summary-asks" hidden>')[1].split("</div>")[0]
    assert "<p>Your documents have changed since the last summary report. Write a new one?</p>" in asks
    assert re.findall(r'<button type="button"(?: class="(\w+)")? id="([\w-]+)">([^<]+)</button>', asks) == [
        ("lit", "summary-yes", "Write a new one"), ("", "summary-no", "Not now")]
    assert '<button type="button" id="summary-now">Write one now</button>' in view
    assert '<article class="summary" id="summary" hidden>' in view


def test_what_a_row_says_of_each_state(reports):
    says = reports.split("function stateSays(d) {")[1].split("\n}")[0]
    for line in ("d.state === 'ready' ? (d.unread === true ? 'Ready to read, not opened yet' : 'Ready to read')", "d.state === 'writing' ? 'Being written, ' + percent(d) + '%'",
                 "d.state === 'stopped' ? 'Stopped at ' + percent(d) + '%. ' + goesOn(d)",
                 "d.state === 'failed' ? 'Could not be finished' + (d.why ? ': ' + d.why : '')"):
        assert line in says, line
    assert "since.textContent = 'Your documents have changed since.';" in reports
    assert "none.textContent = 'No summary report yet';" in reports


def test_on_paper_it_is_her_words_in_black_on_white(style, reports):
    printed = style.split("@media print {")[1].split("\n  }")[0]
    assert ".top, .does, .back, #files, #summaries, #chat { display: none !important; }" in printed
    assert ":root { color-scheme: light; --ink: black; --muted: dimgray; --panel: white; --rule: silver; --ember: black; --ember-glow: white; }" in printed
    assert "html, body { background: white; }" in printed
    assert style.count("@media print") == 1
    assert "button('Print or save', 'lit', () => window.print())" in reports
    assert "window.addEventListener('beforeprint', () => { el('summary-of').open = true; });" in reports


def test_the_switch_is_what_a_finger_moves_and_stands_still_for_whoever_asked_for_less_motion(style):
    assert "@media (prefers-reduced-motion: reduce) { .switch, .switch i { transition: none; } }" in style
    assert ".switch::after { content: \"\"; position: absolute; inset: -8px; }" in style, "as large as a finger"


def test_the_icons_are_the_screens_own(upload, page):
    assert upload._icon("chevron-left") in page and upload._icon("lock") in page
    assert "mask: var(--back) center / contain no-repeat;" in page and "mask: var(--lock) center / contain no-repeat;" in page
