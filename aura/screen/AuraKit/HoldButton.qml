// A wide piece of glass that does its thing only when it is held: the warm colour runs along it from the
// left for as long as a finger, or the mouse, is on it, and `held` is said once, when it has come to the
// right end, `seconds` after the finger came down. Let go of before that, it runs back, and nothing is
// said. For what cannot be taken back, so that a slip does not do it.
//     HoldButton { backdrop: field; icon: "trash"; label: "Hold to erase"; onHeld: ... }
import QtQuick
import LiquidGlass

GlassSurface {
    id: hold
    property string icon
    property string label
    property real seconds: 3                 // how long it has to be held
    property real filled: 0                  // how far the colour has come, 0 to 1
    property bool done: false                // it was held to its end; it is then not held a second time
    signal held()
    signal touched()                         // a finger came down on it
    width: 640; height: 100; radius: Math.min(Look.large, height / 2)
    dark: true
    backdropColor: "black"
    onVisibleChanged: if (!visible) { filling.stop(); falling.stop(); filled = 0; done = false }

    // What is on the glass: warm on the dark part, dark on the part the colour has reached.
    component Ink: Item {
        property color colour
        width: hold.width; height: hold.height
        Row {
            anchors.centerIn: parent; spacing: 20
            Icon { anchors.verticalCenter: parent.verticalCenter; name: hold.icon; size: Look.icon; color: parent.parent.colour }
            Type {
                objectName: "label"
                anchors.verticalCenter: parent.verticalCenter
                text: hold.label; size: Look.body; weight: Look.strong; color: parent.parent.colour
            }
        }
    }
    Ink { colour: Look.warm }
    Item {
        objectName: "filled"
        clip: true
        width: hold.width * hold.filled; height: hold.height
        Item {
            width: hold.width; height: hold.height
            Rectangle { anchors.fill: parent; radius: hold.radius; color: Look.warm }
            Ink { colour: Look.dark }
        }
    }
    SequentialAnimation {
        id: filling
        NumberAnimation { target: hold; property: "filled"; to: 1; duration: 1000 * hold.seconds }
        ScriptAction { script: { hold.done = true; hold.held() } }
    }
    NumberAnimation { id: falling; target: hold; property: "filled"; to: 0; duration: 200 }
    TapHandler {
        id: touch
        gesturePolicy: TapHandler.WithinBounds          // a finger that leaves it has let go of it
        onPressedChanged: {
            if (hold.done)
                return
            if (pressed) {
                falling.stop()
                hold.filled = 0                         // from the start each time: two short holds are not one long one
                filling.restart()
                hold.touched()
            } else {
                filling.stop()
                falling.restart()
            }
        }
    }
}
