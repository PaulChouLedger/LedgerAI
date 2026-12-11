// Look 10, "HaloThread": at rest the Halo look, a dark face with the time large and Aura a thin ring of light at
// the edge, with the controls added. While she listens the ring thickens and pulses, the clock goes small, and
// Thread's conversation takes the middle: what was said in one bubble, moving dots in hers.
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
    readonly property bool awake: mode !== "idle"
    property real wake: awake ? 1 : 0
    Behavior on wake { enabled: face.moving; NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
    NumberAnimation on t { running: face.moving; from: 0; to: 3600; duration: 3600000; loops: Animation.Infinite }
    // The ring's pulse while she listens: 0 to 1 and back, once in two seconds.
    readonly property real pulse: 0.5 + 0.5 * Math.sin(face.t * Math.PI)

    Rectangle { anchors.fill: parent; color: "black" }
    Item {
        id: backdrop
        anchors.fill: parent
        ColourField { anchors.fill: parent; t: face.t; strength: 0.08 + 0.3 * face.wake; groundTop: "#04050b"; groundBottom: "#000000"; reach: 1.25 }
        Halo {
            anchors.centerIn: parent; size: 1134; turn: face.t * 30
            thickness: 5 + face.wake * (13 + 10 * face.pulse)
            glow: 0.35 + face.wake * (0.4 + 0.25 * face.pulse)
            opacity: 0.55 + 0.45 * face.wake
        }
    }

    // The time: large in the middle at rest, small at the top while she listens.
    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 236 - 144 * face.wake
        text: face.clock; size: 310 - 186 * face.wake; weight: 200; font.letterSpacing: -12 + 8 * face.wake
    }
    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 584 - 344 * face.wake
        text: face.day; size: 40 - 10 * face.wake; weight: 500; color: Qt.rgba(1, 1, 1, 0.6)
    }

    // What was said: light glass, on the right. The bubble fits the words, and its limits keep it inside the
    // ring and above the controls however much was said.
    SpeechBubble {
        id: heardBubble
        objectName: "heard"
        visible: face.wake > 0.01; opacity: face.wake
        backdrop: backdrop; light: true; words: face.heard
        widest: 716; tallest: 250
        x: 950 - width; y: 318 + 40 * (1 - face.wake)
    }
    // Aura's answer is still to come: dark glass on the left, with dots that move.
    GlassSurface {
        objectName: "answer"
        visible: face.wake > 0.01; opacity: face.wake
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 56
        x: 130; y: heardBubble.y + heardBubble.height + 32; width: 220; height: 112
        Row {
            anchors.centerIn: parent; spacing: 18
            Repeater {
                model: 3
                Rectangle {
                    required property int index
                    width: 22; height: 22; radius: 11
                    color: Qt.rgba(1, 1, 1, 0.4 + 0.6 * Math.max(0, Math.sin(face.t * 5 - index * 0.9)))
                }
            }
        }
    }

    // The controls, at rest and while she listens.
    Row {
        anchors.horizontalCenter: parent.horizontalCenter; y: 748; spacing: 48
        GlassButton { objectName: "files"; anchors.verticalCenter: parent.verticalCenter; backdrop: backdrop; icon: "folder-open"; size: 104 }
        GlassButton { objectName: "mute"; backdrop: backdrop; icon: "mic-off"; label: "MUTE"; size: 164 }
        GlassButton { objectName: "settings"; anchors.verticalCenter: parent.verticalCenter; backdrop: backdrop; icon: "settings"; size: 104 }
    }
    RoundScreen {}
}
