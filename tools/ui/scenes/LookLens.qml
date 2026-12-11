// Look 8, "Lens": one large lens of glass in the middle holds the words; Aura is the ring of light round it.
import QtQuick
import LiquidGlass
import AuraKit

Item {
    id: face
    width: 1080; height: 1080
    property real t: 0
    property bool moving: true
    property string mode: "idle"             // idle, listening
    property string clock: "9:41"
    property string heard: "Who is the plumber?"
    property string answer: "The plumber is Dev Okafor. His number is 555 0177."
    readonly property bool awake: mode !== "idle"
    property real wake: awake ? 1 : 0
    Behavior on wake { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
    NumberAnimation on t { running: face.moving; from: 0; to: 3600; duration: 3600000; loops: Animation.Infinite }

    Rectangle { anchors.fill: parent; color: "black" }
    Item {
        id: backdrop
        anchors.fill: parent
        ColourField { anchors.fill: parent; t: face.t; strength: 0.22 + 0.18 * face.wake; groundTop: "#070914"; groundBottom: "#010103" }
        // What is inside the lens: the same clouds, brighter, and quicker once she listens.
        ColourField {
            x: 540 - 330; y: 530 - 330; width: 660; height: 660
            t: face.t * 2 + 7; strength: 0.4 + 0.3 * face.wake; reach: 0.8
            groundTop: "transparent"; groundBottom: "transparent"
        }
    }

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 62; text: face.clock; size: 108; weight: 300; font.letterSpacing: -3 }

    Halo { x: 540 - width / 2; y: 530 - height / 2; size: 708 + 24 * face.wake; thickness: 4 + 10 * face.wake; turn: face.t * 30; glow: 0.25 + 0.75 * face.wake; opacity: 0.4 + 0.6 * face.wake }
    GlassSurface {
        objectName: "lens"
        backdrop: backdrop; backdropColor: "black"; dark: true; tintAmount: 30
        x: 540 - 300; y: 530 - 300; width: 600; height: 600; radius: 300
        Row {
            anchors.horizontalCenter: parent.horizontalCenter; y: 112; spacing: 12
            Icon { anchors.verticalCenter: parent.verticalCenter; name: face.awake ? "mic" : "volume-2"; size: 30; color: Qt.rgba(1, 1, 1, 0.7) }
            Type { text: face.awake ? "LISTENING" : "AURA"; size: 24; weight: 600; font.letterSpacing: 3; color: Qt.rgba(1, 1, 1, 0.65) }
        }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 170
            width: 470; height: 290; wrapMode: Text.WordWrap; maximumLineCount: 4; elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            text: face.awake ? "“" + face.heard + "”" : face.answer
            size: face.awake ? 60 : 48; weight: face.awake ? 600 : 500; color: Qt.rgba(1, 1, 1, face.awake ? 1 : 0.88)
        }
    }

    GlassButton { objectName: "files"; backdrop: backdrop; icon: "folder-open"; size: 104; x: 70; y: 530 - 52 }
    GlassButton { objectName: "settings"; backdrop: backdrop; icon: "settings"; size: 104; x: 1080 - 70 - 104; y: 530 - 52 }
    GlassButton { objectName: "mute"; backdrop: backdrop; icon: "mic-off"; label: "MUTE"; size: 150; x: 540 - 75; y: 872 }
    RoundScreen {}
}
