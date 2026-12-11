// The looks one after another, each at rest and then listening, with its name at the bottom.
// For choosing on the panel itself:  look.py tools/ui/scenes/Looks.qml --run 82
import QtQuick
import AuraKit

Item {
    id: show
    width: 1080; height: 1080
    property real t: 0                       // not used: each look keeps its own time
    property bool moving: true
    property real seconds: 4                 // how long each look is shown at rest, and again listening
    property int shown: 0
    property string mode: "idle"
    readonly property var looks: ["Orb", "Clock", "Dials", "Halo", "Band", "Sheet", "Thread", "Lens", "Ring", "HaloThread"]

    Loader {
        id: look
        anchors.fill: parent
        source: "Look" + show.looks[show.shown] + ".qml"
        onLoaded: { item.moving = Qt.binding(() => show.moving); item.mode = Qt.binding(() => show.mode) }
    }
    Timer {
        interval: show.seconds * 1000; running: show.moving; repeat: true
        onTriggered: {
            if (show.mode === "idle") { show.mode = "listening" }
            else { show.mode = "idle"; show.shown = (show.shown + 1) % show.looks.length }
        }
    }
    Rectangle {
        anchors.horizontalCenter: parent.horizontalCenter; y: 984; width: name.width + 56; height: 46; radius: 23
        color: Qt.rgba(0, 0, 0, 0.55); border.color: Qt.rgba(1, 1, 1, 0.25); border.width: 1
        Type { id: name; anchors.centerIn: parent; text: (show.shown + 1) + "  " + show.looks[show.shown]; size: 26; weight: 600 }
    }
}
