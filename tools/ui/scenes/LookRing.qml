// Look 9, "Ring": the Halo look with a place for the words and a mute button; a dark face, Aura a ring of light at the edge.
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
    property string day: "Thursday 10 December"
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
        ColourField { anchors.fill: parent; t: face.t; strength: 0.1 + 0.3 * face.wake; groundTop: "#04050b"; groundBottom: "#000000"; reach: 1.25 }
        Halo { anchors.centerIn: parent; size: 1134; thickness: 5 + 21 * face.wake; turn: face.t * 30; glow: 0.35 + 0.65 * face.wake; opacity: 0.55 + 0.45 * face.wake }
    }

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 116; text: face.clock; size: 250; weight: 200; font.letterSpacing: -9 }
    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 410; text: face.day; size: 36; weight: 500; color: Qt.rgba(1, 1, 1, 0.6) }

    // The words: Aura's last answer at rest, what she hears while she listens.
    GlassSurface {
        objectName: "words"
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 64
        x: 150; y: 496; width: 780; height: 250
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 36
            text: face.awake ? "LISTENING" : "AURA"; size: 22; weight: 600; font.letterSpacing: 3; color: Qt.rgba(1, 1, 1, 0.6)
        }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 76
            width: 680; height: 140; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
            horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
            text: face.awake ? "“" + face.heard + "”" : face.answer
            size: face.awake ? 54 : 46; weight: face.awake ? 600 : 500; color: Qt.rgba(1, 1, 1, face.awake ? 1 : 0.84)
        }
    }
    // The only control on the face; the others are pulled up from under it.
    GlassButton { objectName: "mute"; backdrop: backdrop; icon: "mic-off"; label: "MUTE"; size: 160; x: 540 - 80; y: 792 }
    RoundScreen {}
}
