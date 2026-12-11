// A ring of light in turning colours, with its glow.
//     Halo { anchors.centerIn: parent; size: 1040; thickness: 10; turn: face.t * 30; glow: 0.8 }
import QtQuick
import QtQuick.Shapes
import QtQuick.Effects

Item {
    id: halo
    property real size: 400                  // outer diameter
    property real thickness: 8
    property real turn: 0                    // degrees
    property real glow: 0.6                  // 0 none, 1 strong
    property var colours: ["#3d7bff", "#b04bff", "#ff4f8b", "#22d3c5"]
    width: size; height: size

    Shape {
        id: ring
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        visible: false
        layer.enabled: true
        ShapePath {
            strokeWidth: -1; fillRule: ShapePath.OddEvenFill
            fillGradient: ConicalGradient {
                centerX: halo.size / 2; centerY: halo.size / 2; angle: halo.turn
                GradientStop { position: 0.00; color: halo.colours[0] }
                GradientStop { position: 0.25; color: halo.colours[1] }
                GradientStop { position: 0.50; color: halo.colours[2] }
                GradientStop { position: 0.75; color: halo.colours[3] }
                GradientStop { position: 1.00; color: halo.colours[0] }
            }
            PathAngleArc { centerX: halo.size / 2; centerY: halo.size / 2; radiusX: halo.size / 2 - 40; radiusY: radiusX; startAngle: 0; sweepAngle: 360 }
            PathAngleArc { centerX: halo.size / 2; centerY: halo.size / 2; radiusX: halo.size / 2 - 40 - halo.thickness; radiusY: radiusX; startAngle: 0; sweepAngle: 360 }
        }
    }
    MultiEffect {                            // the glow: the ring again, blurred
        anchors.fill: parent
        source: ring
        visible: halo.glow > 0
        opacity: halo.glow
        blurEnabled: true; blur: 1; blurMax: 64
        brightness: 0.15
    }
    MultiEffect { anchors.fill: parent; source: ring }
}
