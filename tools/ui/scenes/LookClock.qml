// Look 2, "Clock": the time first, colour behind, Aura as a line of glass when she is spoken to.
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
    Behavior on wake { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
    NumberAnimation on t { running: face.moving; from: 0; to: 3600; duration: 3600000; loops: Animation.Infinite }

    Rectangle { anchors.fill: parent; color: "black" }
    Item {
        id: backdrop
        anchors.fill: parent
        ColourField { anchors.fill: parent; t: face.t; strength: 0.85 + 0.15 * face.wake }
    }

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 205 - 20 * face.wake; text: face.clock; size: 270; weight: 300; font.letterSpacing: -9 }
    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 505 - 20 * face.wake; text: face.day; size: 40; weight: 500; color: Qt.rgba(1, 1, 1, 0.72) }

    GlassSurface {
        objectName: "heard"
        visible: face.wake > 0.01; opacity: face.wake
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 64
        x: 190; y: 590; width: 700; height: 128
        Rectangle {
            x: 22; anchors.verticalCenter: parent.verticalCenter; width: 84; height: 84; radius: 42; color: Qt.rgba(1, 1, 1, 0.92)
            Icon { anchors.centerIn: parent; name: "mic"; size: 42; color: "#101326" }
        }
        Column {
            x: 132; anchors.verticalCenter: parent.verticalCenter; spacing: 2
            Type { text: "LISTENING"; size: 22; weight: 600; font.letterSpacing: 3; color: Qt.rgba(1, 1, 1, 0.6) }
            Type { text: "“" + face.heard + "”"; size: 42; weight: 600 }
        }
    }

    GlassSurface {
        objectName: "dock"
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 62
        x: 345; y: 800; width: 390; height: 124
        Row {
            anchors.centerIn: parent; spacing: 28
            Repeater {
                model: ["mic-off", "folder-open", "settings"]
                Rectangle {
                    required property string modelData
                    width: 84; height: 84; radius: 42; color: Qt.rgba(1, 1, 1, 0.12)
                    Icon { anchors.centerIn: parent; name: parent.modelData; size: 42 }
                }
            }
        }
    }
    RoundScreen {}
}
