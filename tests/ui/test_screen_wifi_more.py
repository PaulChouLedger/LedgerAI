"""The Wi-Fi page through the real screen and the app's Wi-Fi (aura/device/wifi.py), for the networks the list
alone does not join: an office network, which wants a user name as well as a password; a network that does
not say its name, joined from the list's last row; and a network that wants its page confirmed in a browser
first, which the face shows in a browser of its own (PortalPage.qml, PortalView.qml).

It runs the Wi-Fi screen test's script (test_screen.py) with more of nmcli stood in for: `connection add`
and `connection up` for the office network, a hidden network, and the internet's check, which says "portal"
until the made-up sign-in page, served here, has been confirmed. Every name, user name and password is made up.
"""
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).parent))
import test_screen  # noqa: E402
from test_screen import REPO, run  # noqa: E402

pytestmark = pytest.mark.skipif(not test_screen.PYTHON.exists(), reason="needs the environment tools/ui/setup.sh makes")

NMCLI_MORE = r'''"networking connectivity check")
    cat "$here/online" 2>/dev/null || echo full ;;
"connection add"*)
    echo "${16}:${18}" > "$here/made" ;;
*"connection up id"*)
    sleep "$(cat "$here/joining_takes")"
    if [ "$(cat "$here/made" 2>/dev/null)" = "guest.42:plum-tree-42" ]; then
        echo "$6" > "$here/joined"
    else        # as nmcli says what an 802.1X network refused
        echo "Error: Connection activation failed: (7) Secrets were required, but not provided."
    fi ;;'''

MORE = r'''
import http.server, threading, urllib.parse
import device.wifi
served = []
SIGN_IN = """<!doctype html><html><head><title>Harbour Guest Wi-Fi</title><style>
body { margin: 0 } input { position: fixed; top: 0; left: 0; width: 100%; height: 40%; font-size: 40px }
button { position: fixed; bottom: 0; left: 0; width: 100%; height: 40% }
</style></head><body><form action="/accepted"><input name="room"><button>Connect</button></form></body></html>"""

class SignIn(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        served.append(self.path)
        if self.path.startswith("/accepted"):     # the network lets the device through from now on
            (folder / "online").write_text("full\n")
        page = (SIGN_IN if self.path == "/" else "<title>Thank you</title>You are online.").encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)
    def log_message(self, *_):
        pass

sign_in = http.server.ThreadingHTTPServer(("127.0.0.1", 0), SignIn)
threading.Thread(target=sign_in.serve_forever, daemon=True).start()
device.wifi.portal_at = lambda *_, **__: ("portal", f"http://127.0.0.1:{sign_in.server_address[1]}/")

def tap_the_page(down):
    """A finger on the sign-in page, `down` of the way down the browser's frame."""
    frame = the("frame")
    QTest.mouseClick(shown.view, Qt.LeftButton, Qt.NoModifier,
                     frame.mapToScene(QPointF(frame.property("width") / 2, frame.property("height") * down)).toPoint())

def the_network_wants_its_page_confirmed():
    (folder / "online").write_text("portal\n")

EXTRA = {"tap the page": tap_the_page, "the network wants its page confirmed": the_network_wants_its_page_confirmed}

def more():
    browser = the("browser").property("item") if named("browser") else None
    return {name: face.property(name) for name in ("step", "hidden", "signIn", "online", "portal")} | {
        "title": next((item.property("text") for item in on_the_face() if item.property("text") in ("Wi-Fi", "Other network")), None),
        "signs_in": "signin" in named("signin"), "others": "other" in named("other"),
        "loaded": browser.property("title") if browser else None, "cannot": "cannot" in named("cannot"),
        "keying": named("keys") == ["keys"], "served": list(served), "reach_frame": reach("frame", 0)}
'''


def script() -> str:
    wifi = test_screen.WIFI
    for old, new in (('"networking connectivity check")\n    echo full ;;', NMCLI_MORE),
                     ('if [ "$6" = AlderGuest ] || [ "$8" = plum-tree-42 ]; then',
                      'if [ "$6" = AlderGuest ] || [ "$6" = Attic ] || [ "$8" = plum-tree-42 ]; then'),
                     ('    done < "$here/street" ;;',       # the hidden network the device is on is listed without a name
                      '    done < "$here/street"\n    grep -q ":$joined\\$" "$here/street" || [ -z "$joined" ] || echo "yes:55::" ;;'),
                     # Asked for its child items, the browser ends the process (PySide6 6.8); nothing of the face is in it.
                     ('            yield from on_the_face(child)',
                      '            if not child.inherits("QQuickWebEngineView"):\n                yield from on_the_face(child)'),
                     ('"wifi.switch", "files.look"', '"wifi.switch", "wifi.check", "files.look"'),
                     ('    elif what != "wait":', '    elif what in EXTRA:\n        EXTRA[what](*about)\n    elif what != "wait":'),
                     ('"heard": list(heard),', '"heard": list(heard), **more(),'),
                     ('QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))',
                      MORE + 'QTimer.singleShot(0, lambda: step(json.loads(sys.argv[2])))')):
        assert wifi.count(old) == 1, old
        wifi = wifi.replace(old, new)
    return wifi


@pytest.fixture(scope="module")
def seen(tmp_path_factory):
    ran = run(REPO / "aura", tmp_path_factory.mktemp("wifi_more") / "face.png", script=script(), events=[
        ["the street is", "82:WPA2:Alder Home", "60:WPA2 802.1X:Harbour Office", "40:WPA2:Number 9"],
        ["a page stays", 60], ["the app says", "boot.complete"], ["wait", 1500], ["the list"],
        # The office network: its user name, then its password.
        ["tap", "network Harbour Office"], ["asked for the user name"],
        ["tap", "key enter"], ["no user name"],
        ["type", "guest.42"], ["tap", "key enter"], ["asked for its password"],
        ["type", "plum-tree-4"], ["tap", "key enter"], ["wait", 800], ["refused"],
        ["type", "2"], ["tap", "key enter"], ["wait", 1500], ["joined the office"],
        # A network that does not say its name, which wants no password; and its page to be confirmed.
        ["tap", "other"], ["asked for the name"],
        ["type", "Attic"], ["tap", "key enter"], ["asked for a password if it has one"],
        ["the network wants its page confirmed"], ["tap", "key enter"], ["wait", 2000], ["joined the hidden one"],
        ["tap", "signin"], ["wait", 4000], ["the sign-in page"],
        ["tap the page", 0.2], ["tap", "keyboard"], ["the keys"],
        ["type", "214"], ["wait", 600], ["typed"],
        ["tap", "key enter"], ["wait", 400], ["tap the page", 0.8], ["wait", 4000], ["signed in"],
    ])
    assert ran.returncode == 0, ran.stdout + ran.stderr
    return json.loads(ran.stdout.splitlines()[-1])


def test_the_list_ends_in_a_row_for_a_network_that_does_not_say_its_name(seen):
    listed = seen["the list"]
    assert (listed["page"], listed["rows"], listed["others"]) == ("wifi", ["Alder Home", "Harbour Office", "Number 9"], True)
    assert listed["marks"]["Harbour Office"] == "lock"


def test_an_office_network_asks_for_a_user_name_and_then_for_its_password(seen):
    user, none, password = seen["asked for the user name"], seen["no user name"], seen["asked for its password"]
    assert (user["choosing"], user["step"], user["asked"], user["heard"]) == ("Harbour Office", "user", "User name", [])
    assert (none["step"], none["heard"]) == ("user", []), "without one, nothing goes on"
    assert (password["step"], password["asked"], password["typed"], password["heard"]) == ("password", "Password", "", [])


def test_an_office_network_is_joined_with_both_and_its_refusal_says_which_were_not_accepted(seen):
    refused, joined = seen["refused"], seen["joined the office"]
    assert refused["heard"] == [["wifi.join", "Harbour Office", "plum-tree-4", "guest.42"]]
    assert any(asked.startswith("connection add type wifi con-name Harbour Office") for asked in refused["nmcli"])
    assert (refused["refused"], refused["step"], refused["typed"]) == ("The user name or password was not accepted.", "password", "plum-tree-4")
    assert joined["heard"][0] == ["wifi.join", "Harbour Office", "plum-tree-42", "guest.42"]
    assert (joined["network"], joined["step"], joined["choosing"], joined["typed"]) == ("Harbour Office", "", "", "")


def test_a_hidden_network_is_named_on_the_page_and_joined_without_a_password_if_it_has_none(seen):
    name, password, joined = seen["asked for the name"], seen["asked for a password if it has one"], seen["joined the hidden one"]
    assert (name["step"], name["title"], name["asked"], name["heard"]) == ("name", "Other network", "The network's name, as it is written", [])
    assert (password["step"], password["hidden"], password["choosing"], password["asked"]) == (
        "password", True, "Attic", "Password, if it has one")
    assert joined["heard"][0] == ["wifi.join", "Attic", "", True]
    assert "--wait 90 device wifi connect Attic hidden yes" in joined["nmcli"]
    assert (joined["network"], joined["rows"][0]) == ("Attic", "Attic"), "listed by the name it was given"


def test_a_network_that_wants_its_page_confirmed_says_so_and_has_a_row_that_opens_it(seen):
    joined = seen["joined the hidden one"]
    assert (joined["online"], joined["signIn"], joined["signs_in"]) == ("portal", True, True)
    assert joined["standing"] == "Connected  \u00b7  Sign-in needed"
    assert joined["portal"].startswith("http://127.0.0.1:")


def test_the_sign_in_page_is_shown_on_the_face_inside_the_ring(seen):
    page = seen["the sign-in page"]
    assert (page["page"], page["loaded"], page["cannot"], page["served"][0]) == ("portal", "Harbour Guest Wi-Fi", False, "/")
    assert not any(asked.startswith("/accepted") for asked in page["served"]), "nothing is sent of the page by itself"
    assert 0 < page["reach_frame"] < 448


def test_the_faces_keys_type_into_the_field_that_was_tapped_and_the_page_is_confirmed_by_a_tap(seen):
    assert seen["the keys"]["keying"] is True
    signed_in = seen["signed in"]
    assert "/accepted?room=214" in signed_in["served"]
    assert ["wifi.check"] in signed_in["heard"], "the page loaded after it asked whether the network lets the device through now"
    assert (signed_in["page"], signed_in["online"], signed_in["signIn"]) == ("wifi", "full", False), "back on the list by itself"
    assert signed_in["standing"] == "Connected  \u00b7  192.168.1.20"
