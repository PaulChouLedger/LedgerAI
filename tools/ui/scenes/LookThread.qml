// Look 7, "Thread": the conversation itself is the face, what was said on one side and Aura's answer on the other.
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
        ColourField { anchors.fill: parent; t: face.t; strength: 0.55 + 0.3 * face.wake; groundTop: "#090c1c"; groundBottom: "#020308" }
    }

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 84; text: face.clock; size: 112; weight: 300; font.letterSpacing: -3 }

    // What was said: light glass, on the right.
    GlassSurface {
        objectName: "heard"
        backdrop: backdrop; backdropColor: "black"; dark: false; radius: 56
        width: said.width + 96; height: 112; x: 968 - width; y: 262
        Type { id: said; anchors.centerIn: parent; text: face.heard; size: 44; weight: 600; color: "#101326" }
    }
    // Aura's answer: dark glass, on the left. While she listens, the answer is still to come.
    GlassSurface {
        objectName: "answer"
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 56
        x: 112; y: 410; width: face.awake ? 220 : 700; height: face.awake ? 112 : reply.height + 64
        Type {
            id: reply
            visible: !face.awake
            x: 48; y: 32; width: 604; wrapMode: Text.WordWrap; maximumLineCount: 4; elide: Text.ElideRight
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
                    color: Qt.rgba(1, 1, 1, 0.45 + 0.5 * Math.max(0, Math.sin(face.t * 5 - index * 0.9)))
                }
            }
        }
    }

    Row {
        anchors.horizontalCenter: parent.horizontalCenter; y: 760; spacing: 48
        GlassButton { objectName: "files"; anchors.verticalCenter: parent.verticalCenter; backdrop: backdrop; icon: "folder-open"; size: 104 }
        GlassButton { objectName: "mute"; backdrop: backdrop; icon: "mic-off"; label: "MUTE"; size: 168 }
        GlassButton { objectName: "settings"; anchors.verticalCenter: parent.verticalCenter; backdrop: backdrop; icon: "settings"; size: 104 }
    }
    RoundScreen {}
}
