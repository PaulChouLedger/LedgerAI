// The screen is round: black over everything outside the circle. Put it last in a scene.
import QtQuick
import QtQuick.Shapes

Shape {
    anchors.fill: parent
    preferredRendererType: Shape.CurveRenderer
    ShapePath {
        strokeWidth: -1; fillColor: "black"; fillRule: ShapePath.OddEvenFill
        PathRectangle { x: 0; y: 0; width: 1080; height: 1080 }
        PathAngleArc { centerX: 540; centerY: 540; radiusX: 540; radiusY: 540; startAngle: 0; sweepAngle: 360 }
    }
}
