// A network's sign-in page: a hotel's, a café's, that lets the device on and holds the internet back until
// the page is confirmed in a browser. A page of the face (Face.qml), which the Wi-Fi page's lit row opens.
//
// The page is shown in a browser on the face itself (PortalView.qml): confirmed on a phone, it lets the phone
// through and not the puck. The browser is there only while the page is up (`shown`), and nothing it is
// given is kept. The keys under it type into whichever field of the page was tapped last; the control
// beside the one that goes back puts them up and away. Going back asks the app whether the network lets
// the device through now, and so does every page the browser loads (`loaded`); once it does, the face goes
// back to the Wi-Fi page by itself.
//
// The browser is loaded from a file of its own, so the face is drawn where Qt WebEngine is not there (the
// page then says the screen cannot show it). On the board the install brings it (PySide6-Addons).
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string url: ""                  // the page to confirm
    property bool shown: false               // the page is the one up: the browser runs only then
    property bool keying: false              // the keys are up
    signal loaded()
    signal backTapped()
    signal touched()
    onShownChanged: keying = false

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 112
        text: "Sign in"; display: true; size: Look.head
    }
    // Its corners are inside the ring; the page covers any rounding of them. With the keys up it is the strip
    // over them, where the page has the field that was tapped.
    Rectangle {
        id: frame
        objectName: "frame"
        anchors.horizontalCenter: parent.horizontalCenter; y: page.keying ? 180 : 210
        width: page.keying ? 480 : 560; height: page.keying ? 148 : 460
        color: "white"; clip: true
        Loader {
            id: browser
            objectName: "browser"
            anchors.fill: parent
            active: page.shown && page.url !== ""
            source: "PortalView.qml"
            onLoaded: item.url = Qt.binding(() => page.url)
        }
        Connections {
            target: browser.item
            ignoreUnknownSignals: true
            function onPageLoaded() { page.loaded() }
        }
        // A finger anywhere on the page: it is in use. A PointHandler only watches; the browser has the touch.
        PointHandler { onActiveChanged: if (active) page.touched() }
        Type {
            objectName: "cannot"
            visible: page.shown && (browser.status === Loader.Error || (browser.item !== null && browser.item.failed))
            anchors.centerIn: parent; width: 560
            horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: "This screen cannot show the page"; size: Look.body; color: Look.dark
        }
    }
    Keyboard {
        id: keys
        objectName: "keys"
        visible: page.keying
        anchors.horizontalCenter: parent.horizontalCenter; y: 340
        enter: "Done"
        onTextChanged: {
            if (page.keying && browser.item)
                browser.item.type(text)
            page.touched()
        }
        onEntered: page.keying = false
    }
    Row {
        anchors.horizontalCenter: parent.horizontalCenter; y: 768
        spacing: 32
        GlassButton {
            objectName: "back"
            backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
            onTapped: page.backTapped()
        }
        GlassButton {
            objectName: "keyboard"
            backdrop: page.backdrop; icon: "keyboard"; size: Look.control; lit: page.keying
            onTapped: { keys.text = ""; page.keying = !page.keying; page.touched() }
        }
    }
}
