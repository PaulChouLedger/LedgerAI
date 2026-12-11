// Look 5, "Band": the words on a band of glass across the widest part of the round screen, the time above, mute below.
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
        ColourField { anchors.fill: parent; t: face.t; strength: 0.7 + 0.3 * face.wake }
    }

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 118; text: face.clock; size: 200; weight: 300; font.letterSpacing: -6 }
    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 366; text: face.day; size: 36; weight: 500; color: Qt.rgba(1, 1, 1, 0.72) }

    // The words: Aura's last answer at rest, what she hears while she listens.
    GlassSurface {
        objectName: "words"
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 105
        x: 60; y: 452; width: 960; height: 210
        Rectangle {
            x: 40; anchors.verticalCenter: parent.verticalCenter; width: 130; height: 130; radius: 65
            color: Qt.rgba(1, 1, 1, 0.12 + 0.8 * face.wake)
            Icon { anchors.centerIn: parent; name: face.awake ? "mic" : "volume-2"; size: 60; color: face.awake ? "#101326" : "white" }
        }
        Column {
            x: 206; anchors.verticalCenter: parent.verticalCenter; spacing: 6
            Type { text: face.awake ? "LISTENING" : "AURA"; size: 22; weight: 600; font.letterSpacing: 3; color: Qt.rgba(1, 1, 1, 0.6) }
            Type {
                width: 690; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
                text: face.awake ? "“" + face.heard + "”" : face.answer
                size: 44; weight: face.awake ? 600 : 500; color: Qt.rgba(1, 1, 1, face.awake ? 1 : 0.86)
            }
        }
    }

    Row {
        anchors.horizontalCenter: parent.horizontalCenter; y: 722; spacing: 48
        GlassButton { objectName: "files"; anchors.verticalCenter: parent.verticalCenter; backdrop: backdrop; icon: "folder-open"; size: 108 }
        GlassButton { objectName: "mute"; backdrop: backdrop; icon: "mic-off"; label: "MUTE"; size: 176 }
        GlassButton { objectName: "settings"; anchors.verticalCenter: parent.verticalCenter; backdrop: backdrop; icon: "settings"; size: 108 }
    }
    RoundScreen {}
}
