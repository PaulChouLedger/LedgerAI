// Erasing everything of the user's, so that she starts again as a new device: the way back when neither her
// voice nor the passcode opens her, and what is done before the device is given to somebody else. A page of
// the face (Face.qml), which the lock's page and the Power page open. It says what is lost, and its one
// control does nothing unless it is held: the face then asks the app, which counts ten seconds more on the
// face, where a tap calls it off (boot/reset.py).
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    signal eraseHeld()
    signal backTapped()
    signal touched()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 176
        text: "Erase everything"; display: true; size: Look.head
    }
    Type {
        objectName: "what is lost"
        anchors.horizontalCenter: parent.horizontalCenter; y: 268
        width: 640; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; lineHeight: 1.15
        text: "Every document, the voice, the passcode, both names, the saved Wi-Fi networks and every phone and computer that was let in."
        size: Look.body
    }
    Type {
        objectName: "what comes of it"
        anchors.horizontalCenter: parent.horizontalCenter; y: 478
        width: 640; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; lineHeight: 1.15
        text: "It cannot be undone. Aura starts again as a new device, with no Wi-Fi."
        size: Look.note; color: Look.dim
    }
    HoldButton {
        objectName: "hold"
        anchors.horizontalCenter: parent.horizontalCenter; y: 620
        backdrop: page.backdrop; icon: "trash"; label: "Hold to erase"
        onHeld: page.eraseHeld()
        onTouched: page.touched()
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
