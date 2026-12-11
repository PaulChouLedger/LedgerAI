// A trial watch face for the 1080 x 1080 round screen: slow colour behind, glass in front.
// It is here to be looked at and to measure what the board's GPU makes of it. The app does not use it.
import QtQuick
import QtQuick.Shapes
import LiquidGlass
import AuraKit

Item {
    id: face
    width: 1080; height: 1080
    property real t: 0                       // seconds; look.py sets it for a still picture
    property bool moving: true
    property string clock: "9:41"
    property string day: "Thursday 10 December"
    NumberAnimation on t { running: face.moving; from: 0; to: 3600; duration: 3600000; loops: Animation.Infinite }

    Rectangle { anchors.fill: parent; color: "black" }

    // Everything the glass bends: the colour, and the ring that turns while Aura listens.
    Item {
        id: backdrop
        anchors.fill: parent
        Rectangle {
            anchors.fill: parent
            gradient: Gradient {
                GradientStop { position: 0; color: "#0b1026" }
                GradientStop { position: 1; color: "#02030a" }
            }
        }
        Repeater {
            model: [
                { c: "#3d7bff", r: 520, ax: 250, ay: 180, px: 0.21, py: 0.17, ox: 0.0, oy: 1.3 },
                { c: "#b04bff", r: 460, ax: 280, ay: 240, px: 0.16, py: 0.23, ox: 2.1, oy: 0.4 },
                { c: "#ff4f8b", r: 380, ax: 300, ay: 260, px: 0.27, py: 0.19, ox: 4.0, oy: 2.6 },
                { c: "#22d3c5", r: 420, ax: 260, ay: 300, px: 0.19, py: 0.29, ox: 5.2, oy: 3.9 },
            ]
            Shape {
                required property var modelData
                readonly property real cx: 540 + modelData.ax * Math.sin(face.t * modelData.px + modelData.ox)
                readonly property real cy: 540 + modelData.ay * Math.cos(face.t * modelData.py + modelData.oy)
                x: cx - modelData.r; y: cy - modelData.r
                width: 2 * modelData.r; height: 2 * modelData.r
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeWidth: -1
                    fillGradient: RadialGradient {
                        centerX: modelData.r; centerY: modelData.r; centerRadius: modelData.r
                        focalX: centerX; focalY: centerY
                        GradientStop { position: 0; color: Qt.alpha(modelData.c, 0.85) }
                        GradientStop { position: 0.55; color: Qt.alpha(modelData.c, 0.28) }
                        GradientStop { position: 1; color: Qt.alpha(modelData.c, 0) }
                    }
                    PathAngleArc { centerX: modelData.r; centerY: modelData.r; radiusX: modelData.r; radiusY: modelData.r; startAngle: 0; sweepAngle: 360 }
                }
            }
        }
        Item {
            anchors.fill: parent
            rotation: face.t * 40
            Shape {
                anchors.fill: parent
                preferredRendererType: Shape.CurveRenderer
                ShapePath {
                    strokeColor: Qt.rgba(1, 1, 1, 0.55); strokeWidth: 6; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                    PathAngleArc { centerX: 540; centerY: 540; radiusX: 498; radiusY: 498; startAngle: 0; sweepAngle: 70 }
                }
                ShapePath {
                    strokeColor: Qt.rgba(1, 1, 1, 0.25); strokeWidth: 6; fillColor: "transparent"; capStyle: ShapePath.RoundCap
                    PathAngleArc { centerX: 540; centerY: 540; radiusX: 498; radiusY: 498; startAngle: 180; sweepAngle: 40 }
                }
            }
        }
    }

    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 235; text: face.clock; size: 250; weight: 300; font.letterSpacing: -8 }
    Type { anchors.horizontalCenter: parent.horizontalCenter; y: 512; text: face.day; size: 40; weight: 500; color: Qt.rgba(1, 1, 1, 0.72) }

    GlassSurface {
        objectName: "card"
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 52
        x: 210; y: 606; width: 660; height: 170
        Icon { x: 46; anchors.verticalCenter: parent.verticalCenter; name: "calendar"; size: 64; color: Qt.rgba(1, 1, 1, 0.9) }
        Column {
            x: 142; anchors.verticalCenter: parent.verticalCenter; spacing: 4
            Type { text: "NEXT"; size: 24; weight: 600; color: Qt.rgba(1, 1, 1, 0.6); font.letterSpacing: 3 }
            Type { text: "Residents' meeting"; size: 44; weight: 600 }
            Type { text: "Tuesday, 7:30 in the evening"; size: 30; color: Qt.rgba(1, 1, 1, 0.72) }
        }
    }

    GlassSurface {
        objectName: "dock"
        backdrop: backdrop; backdropColor: "black"; dark: true; radius: 60
        x: 300; y: 818; width: 480; height: 120
        Row {
            anchors.centerIn: parent; spacing: 30
            Repeater {
                model: ["house", "folder-open", "wifi", "settings"]
                Rectangle {
                    required property string modelData
                    required property int index
                    width: 80; height: 80; radius: 40
                    color: index === 0 ? Qt.rgba(1, 1, 1, 0.92) : Qt.rgba(1, 1, 1, 0.12)
                    Icon { anchors.centerIn: parent; name: parent.modelData; size: 40; color: parent.index === 0 ? "#0b1026" : "white" }
                }
            }
        }
    }

    // A piece of glass that moves, as the dials of the present face do.
    GlassSurface {
        objectName: "orb"
        backdrop: backdrop; backdropColor: "black"; radius: 66; followsMovement: true
        width: 132; height: 132
        x: 540 - 66 + 250 * Math.sin(face.t * 0.5); y: 96 + 12 * Math.sin(face.t * 1.7)
        Icon { anchors.centerIn: parent; name: "mic"; size: 56; color: "#101326" }
    }

    // The screen is round: nothing shows outside the circle.
    Shape {
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeWidth: -1; fillColor: "black"; fillRule: ShapePath.OddEvenFill
            PathRectangle { x: 0; y: 0; width: 1080; height: 1080 }
            PathAngleArc { centerX: 540; centerY: 540; radiusX: 540; radiusY: 540; startAngle: 0; sweepAngle: 360 }
        }
    }
}
