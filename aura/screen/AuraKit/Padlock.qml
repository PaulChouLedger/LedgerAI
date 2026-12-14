// A padlock, drawn of its two parts so that it can open: the body, and the shackle, which comes up out of
// it. `opened` is how far: 0 shut, 1 open, with the shackle's short leg clear of the body and the long one
// still in it, as a padlock opens; it then stands a little askew. Shut it is the ink's colour, open the
// light's.
//     Padlock { opened: 0 }
// It is drawn on black: the body is filled with it, which is what hides the legs that are inside.
import QtQuick

Item {
    id: lock
    property real opened: 0
    readonly property real line: 14
    readonly property real far: Math.max(0, Math.min(1.2, opened))
    readonly property color colour: Qt.rgba(Look.ink.r + (Look.light.r - Look.ink.r) * Math.min(1, far),
                                            Look.ink.g + (Look.light.g - Look.ink.g) * Math.min(1, far),
                                            Look.ink.b + (Look.light.b - Look.ink.b) * Math.min(1, far), 1)
    width: 200; height: 250
    scale: 1 + 0.06 * Math.sin(Math.PI * Math.min(1, far))

    // The shackle: an arch on two legs, the left one the longer.
    Item {
        id: shackle
        x: 44; y: 42 - 40 * lock.far
        width: 112; height: 150
        transform: Rotation { origin.x: lock.line / 2; origin.y: 150; angle: -9 * lock.far }
        Item {
            width: parent.width; height: 100; clip: true
            Rectangle {
                width: parent.width; height: 220; radius: width / 2
                color: "transparent"; border.width: lock.line; border.color: lock.colour
            }
        }
        Rectangle { y: 98; width: lock.line; height: 52; color: lock.colour }
    }
    // The body, with its keyhole.
    Rectangle {
        x: 16; y: 122; width: 168; height: 128; radius: 30
        color: "black"; border.width: lock.line; border.color: lock.colour
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter; y: 44
            width: 22; height: 22; radius: 11; color: lock.colour
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter; y: 58
            width: 8; height: 28; radius: 4; color: lock.colour
        }
    }
}
