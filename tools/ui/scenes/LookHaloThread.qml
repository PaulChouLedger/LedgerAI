// Look 10, "HaloThread": the Halo look with Thread's conversation on it. A dark face, Aura a ring of light at the
// edge that pulses while she listens, a small clock, what was said and her answer as two bubbles, and the controls.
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

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 92; text: face.clock; size: 124; weight: 200; font.letterSpacing: -4 }
    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 240; text: face.day; size: 30; weight: 500; color: Qt.rgba(1, 1, 1, 0.55) }

    // What was said: light glass, on the right.
    GlassSurface {
        objectName: "heard"
        backdrop: backdrop; backdropColor: "black"; dark: false; radius: 56
        width: said.width + 96; height: 112; x: 950 - width; y: 318
        Type { id: said; anchors.centerIn: parent; text: face.heard; size: 44; weight: 600; color: "#101326" }
    }
    // Aura's answer: dark glass, on the left. While she listens the answer is still to come, and the dots move.
    GlassSurface {
        objectName: "answer"
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 56
        x: 130; y: 462; width: face.awake ? 220 : 690; height: face.awake ? 112 : reply.height + 64
        Type {
            id: reply
            visible: !face.awake
            x: 48; y: 32; width: 594; wrapMode: Text.WordWrap; maximumLineCount: 3; elide: Text.ElideRight
            text: face.answer; size: 44; weight: 500
        }
        Row {
            visible: face.awake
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

    Row {
        anchors.horizontalCenter: parent.horizontalCenter; y: 748; spacing: 48
        GlassButton { objectName: "files"; anchors.verticalCenter: parent.verticalCenter; backdrop: backdrop; icon: "folder-open"; size: 104 }
        GlassButton { objectName: "mute"; backdrop: backdrop; icon: "mic-off"; label: "MUTE"; size: 164 }
        GlassButton { objectName: "settings"; anchors.verticalCenter: parent.verticalCenter; backdrop: backdrop; icon: "settings"; size: 104 }
    }
    RoundScreen {}
}
