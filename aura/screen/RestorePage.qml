// Restore: the page a puck shows when the app cannot be started, or when restore was asked for.
// It is drawn as a page of the face is: the same kit (AuraKit, LiquidGlass), the ring at rest, black
// ground, and RoundScreen. It is copied outside the tree with that kit, so a pack that broke the tree
// can still show it.
//
// look.py draws it as it draws the other pages: 1080 by 1080, `t` and `moving`.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property real t: 0
    property bool moving: true
    property real turned: 0                  // how far round the face was left, so this page is read the same way
    property string status: "Install the latest signed update"
    property bool ready: true                // Restore can be tapped
    signal restoreTapped()

    Timer {
        interval: 16; running: page.moving; repeat: true
        onTriggered: page.t += 0.016
    }

    Rectangle { anchors.fill: parent; color: "black" }
    Item {
        id: dial
        anchors.fill: parent
        rotation: page.turned
        transformOrigin: Item.Center
        Item {
            id: backdrop
            anchors.fill: parent
            Rectangle { anchors.fill: parent; color: "black" }
            // The ring as the face has it at rest, while a page is up: thin, and turning.
            Halo {
                objectName: "ring"
                anchors.centerIn: parent; size: 1134; turn: page.t * 30
                thickness: 5; glow: 0.35; opacity: 0.55
            }
        }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 176
            text: "Restore"; display: true; size: Look.head
        }
        Type {
            objectName: "status"
            anchors.horizontalCenter: parent.horizontalCenter; y: 300
            width: 580; wrapMode: Text.WordWrap; horizontalAlignment: Text.AlignHCenter; lineHeight: 1.2
            text: page.status.replace(/\.$/, "").replace(". ", ".\n"); size: Look.body
        }
        GlassRow {
            objectName: "restore"
            anchors.horizontalCenter: parent.horizontalCenter; y: 520
            backdrop: backdrop; icon: "upload"; label: "Restore"; lit: page.ready
            width: 640; height: 100
            onTapped: if (page.ready) page.restoreTapped()
        }
    }
    RoundScreen {}
}
