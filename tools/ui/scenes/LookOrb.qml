// Look 1, "Orb": Aura herself in the middle, and little else. For choosing a direction; the app does not use it.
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
    readonly property bool awake: mode !== "idle"
    property real wake: awake ? 1 : 0        // 0 asleep to 1 awake, eased
    Behavior on wake { NumberAnimation { duration: 450; easing.type: Easing.OutCubic } }
    NumberAnimation on t { running: face.moving; from: 0; to: 3600; duration: 3600000; loops: Animation.Infinite }

    Rectangle { anchors.fill: parent; color: "black" }
    Item {
        id: backdrop
        anchors.fill: parent
        ColourField { anchors.fill: parent; t: face.t; strength: 0.16 + 0.14 * face.wake; groundTop: "#070914"; groundBottom: "#010103" }
        // What is inside the orb: the same clouds, small, bright, and quicker once she is awake.
        ColourField {
            x: 540 - 280; y: 400 - 280; width: 560; height: 560
            t: face.t * 2.4 + 11; strength: 0.6 + 0.4 * face.wake; reach: 0.72 + 0.1 * face.wake
            groundTop: "transparent"; groundBottom: "transparent"
        }
    }

    Halo { x: 540 - width / 2; y: 400 - height / 2; size: 560 + 40 * face.wake; thickness: 3 + 5 * face.wake; turn: face.t * 30; glow: 0.25 + 0.75 * face.wake; opacity: 0.35 + 0.65 * face.wake }
    GlassSurface {
        objectName: "orb"
        backdrop: backdrop; backdropColor: "black"; dark: true; tintAmount: 12
        x: 540 - 215; y: 400 - 215; width: 430; height: 430; radius: 215
    }

    Type { visible: !face.awake; anchors.horizontalCenter: parent.horizontalCenter; y: 668; text: face.clock; size: 104; weight: 300; font.letterSpacing: -3 }
    Column {
        visible: face.awake
        anchors.horizontalCenter: parent.horizontalCenter; y: 672; spacing: 10
        Type { anchors.horizontalCenter: parent.horizontalCenter; text: "Listening"; size: 30; weight: 600; font.letterSpacing: 4; font.capitalization: Font.AllUppercase; color: Qt.rgba(1, 1, 1, 0.6) }
        Type { anchors.horizontalCenter: parent.horizontalCenter; text: "“" + face.heard + "”"; size: 46; weight: 500 }
    }

    Row {
        anchors.horizontalCenter: parent.horizontalCenter; y: 838; spacing: 46
        GlassButton { objectName: "mute"; backdrop: backdrop; icon: "mic-off"; size: 112 }
        GlassButton { objectName: "files"; backdrop: backdrop; icon: "folder-open"; size: 112 }
        GlassButton { objectName: "settings"; backdrop: backdrop; icon: "settings"; size: 112 }
    }
    RoundScreen {}
}
