// Slow clouds of colour on a dark ground: what the glass has to bend.
//     ColourField { anchors.fill: parent; t: face.t; colours: ["#3d7bff", "#b04bff"]; strength: 0.6 }
import QtQuick
import QtQuick.Shapes

Item {
    id: field
    property real t: 0                       // seconds
    property var colours: ["#3d7bff", "#b04bff", "#ff4f8b", "#22d3c5"]
    property color groundTop: "#0b1026"
    property color groundBottom: "#02030a"
    property real strength: 1                // 0 none, 1 full
    property real reach: 1                   // how far from the middle the clouds wander and how big they are

    // One cloud's size, wander and pace; the fourth and later colours go round these again.
    readonly property var paths: [
        { r: 520, ax: 250, ay: 180, px: 0.21, py: 0.17, ox: 0.0, oy: 1.3 },
        { r: 460, ax: 280, ay: 240, px: 0.16, py: 0.23, ox: 2.1, oy: 0.4 },
        { r: 380, ax: 300, ay: 260, px: 0.27, py: 0.19, ox: 4.0, oy: 2.6 },
        { r: 420, ax: 260, ay: 300, px: 0.19, py: 0.29, ox: 5.2, oy: 3.9 },
    ]

    Rectangle {
        anchors.fill: parent
        gradient: Gradient {
            GradientStop { position: 0; color: field.groundTop }
            GradientStop { position: 1; color: field.groundBottom }
        }
    }
    Repeater {
        model: field.colours.length
        Shape {
            required property int index
            readonly property var path: field.paths[index % field.paths.length]
            readonly property color colour: field.colours[index]
            readonly property real r: path.r * field.reach * field.width / 1080
            readonly property real cx: field.width / 2 + path.ax * field.reach * field.width / 1080 * Math.sin(field.t * path.px + path.ox)
            readonly property real cy: field.height / 2 + path.ay * field.reach * field.height / 1080 * Math.cos(field.t * path.py + path.oy)
            x: cx - r; y: cy - r; width: 2 * r; height: 2 * r
            preferredRendererType: Shape.CurveRenderer
            ShapePath {
                strokeWidth: -1
                fillGradient: RadialGradient {
                    centerX: r; centerY: r; centerRadius: r; focalX: r; focalY: r
                    GradientStop { position: 0; color: Qt.alpha(colour, 0.85 * field.strength) }
                    GradientStop { position: 0.55; color: Qt.alpha(colour, 0.28 * field.strength) }
                    GradientStop { position: 1; color: Qt.alpha(colour, 0) }
                }
                PathAngleArc { centerX: r; centerY: r; radiusX: r; radiusY: r; startAngle: 0; sweepAngle: 360 }
            }
        }
    }
}
