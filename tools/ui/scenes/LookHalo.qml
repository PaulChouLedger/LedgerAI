// Look 4, "Halo": a dark face with the time, and a ring of light at the edge that is Aura.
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
        ColourField { anchors.fill: parent; t: face.t; strength: 0.05 + 0.3 * face.wake; groundTop: "#04050b"; groundBottom: "#000000"; reach: 1.25 }
        Halo { anchors.centerIn: parent; size: 1134; thickness: 5 + 21 * face.wake; turn: face.t * 30; glow: 0.35 + 0.65 * face.wake; opacity: 0.55 + 0.45 * face.wake }
    }

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 290 - 40 * face.wake; text: face.clock; size: 310; weight: 200; font.letterSpacing: -12 }
    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 640 - 40 * face.wake; text: face.day; size: 40; weight: 500; color: Qt.rgba(1, 1, 1, 0.6) }

    GlassSurface {
        objectName: "heard"
        visible: face.wake > 0.01; opacity: face.wake
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 58
        x: 230; y: 716; width: 620; height: 116
        Type { anchors.centerIn: parent; text: "“" + face.heard + "”"; size: 42; weight: 600 }
    }
    // Where the controls are pulled up from.
    Rectangle { anchors.horizontalCenter: parent.horizontalCenter; y: 952; width: 150; height: 10; radius: 5; color: Qt.rgba(1, 1, 1, 0.35 * (1 - face.wake)) }
    RoundScreen {}
}
