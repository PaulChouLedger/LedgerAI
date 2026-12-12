// A ring of light, with its glow: the ember, in the three tones of it that turn. With `sweep` under 360 it is a part of the ring,
// clockwise from the top, with round ends.
//     Halo { anchors.centerIn: parent; size: 1040; thickness: 10; turn: face.t * 30; glow: 0.8 }
//
// The ring is drawn smaller than `size` and `thickness` say, by size / (size + 128): the glow's blur takes
// 64 of room on every side of the ring's picture, and the ring is drawn from that picture into its own
// place. The glow is where `size` says. At 1134 the ring's outer edge is 474 from the middle, not 527, and
// the glow is a band at the screen's rim. That is the look that was chosen; tests/ui/ holds where the ring is.
import QtQuick
import QtQuick.Shapes
import QtQuick.Effects

Item {
    id: halo
    property real size: 400                  // outer diameter
    property real thickness: 8
    property real sweep: 360                 // degrees of the ring that are drawn
    property real turn: 0                    // degrees
    property real glow: 0.6                  // 0 none, 1 strong
    property var colours: ["#f2a25c", "#ffce70", "#f2a25c", "#c97e3d"]
    width: size; height: size

    readonly property real middle: size / 2
    readonly property real outer: size / 2 - 40
    readonly property real inner: outer - thickness
    readonly property real along: Math.max(0.5, Math.min(360, sweep))      // nothing of it is still a dot of light
    // The middle of the ring's end, `degrees` round from the top.
    function endX(degrees) { return middle + (outer + inner) / 2 * Math.sin(degrees * Math.PI / 180) }
    function endY(degrees) { return middle - (outer + inner) / 2 * Math.cos(degrees * Math.PI / 180) }

    Shape {
        id: ring
        anchors.fill: parent
        preferredRendererType: Shape.CurveRenderer
        visible: false
        layer.enabled: true
        ShapePath {
            strokeWidth: -1; fillRule: ShapePath.WindingFill
            fillGradient: ConicalGradient {
                centerX: halo.middle; centerY: halo.middle; angle: halo.turn
                GradientStop { position: 0.00; color: halo.colours[0] }
                GradientStop { position: 0.25; color: halo.colours[1] }
                GradientStop { position: 0.50; color: halo.colours[2] }
                GradientStop { position: 0.75; color: halo.colours[3] }
                GradientStop { position: 1.00; color: halo.colours[0] }
            }
            // Out along the outer edge and back along the inner one, and a circle at each end.
            PathAngleArc { centerX: halo.middle; centerY: halo.middle; radiusX: halo.outer; radiusY: halo.outer; startAngle: -90; sweepAngle: halo.along }
            PathAngleArc { centerX: halo.middle; centerY: halo.middle; radiusX: halo.inner; radiusY: halo.inner; startAngle: -90 + halo.along; sweepAngle: -halo.along; moveToStart: false }
            PathAngleArc { centerX: halo.endX(0); centerY: halo.endY(0); radiusX: halo.thickness / 2; radiusY: radiusX; startAngle: 0; sweepAngle: 360 }
            PathAngleArc { centerX: halo.endX(halo.along); centerY: halo.endY(halo.along); radiusX: halo.thickness / 2; radiusY: radiusX; startAngle: 0; sweepAngle: 360 }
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
