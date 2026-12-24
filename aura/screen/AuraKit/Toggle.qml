// A switch: a short bar with a knob that is at its right end, on light, when the thing is on. `tapped` when a
// finger, or the mouse, comes down on it and is lifted again inside it; whoever has it says then whether it is on.
//     Toggle { on: page.radio; onTapped: page.switchTapped(!on) }
import QtQuick

Rectangle {
    id: toggle
    property bool on: false
    signal tapped()
    width: 108; height: 60; radius: height / 2
    color: on ? Look.light : Look.rim
    border.width: on ? 0 : 2; border.color: Look.edge
    opacity: touch.pressed ? 0.5 : 1
    Rectangle {
        objectName: "knob"
        width: 44; height: 44; radius: 22
        anchors.verticalCenter: parent.verticalCenter
        x: toggle.on ? toggle.width - width - 8 : 8
        color: toggle.on ? Look.dark : Look.ink
    }
    TapHandler {
        id: touch
        margin: 14                           // a finger is wider than the bar is high
        gesturePolicy: TapHandler.ReleaseWithinBounds
        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
        onTapped: toggle.tapped()
    }
}
