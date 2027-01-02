// The ten digits, to type a passcode with, and over them a dot for each digit there is to be: filled once
// its digit is in. The digits themselves are never shown. `entered` says the passcode when its last digit
// is typed; whoever has the keypad empties `code` when it is to be typed again.
//     Keypad { digits: 6; onEntered: (code) => ... }
// A key types when the finger is lifted from it. The keys are not glass: there are twelve of them.
// A key is 116 across (100 until 1 January: the user, "make passcode touchpad buttons larger"), and it is
// touched anywhere in its share of the pad, the gaps around it included, so a finger between two keys types
// the nearer one. The pad is no taller than before: the gaps are narrower up and down than across.
import QtQuick

Item {
    id: pad
    property string code: ""
    property int digits: 6
    property bool busy: false                // what was typed is being looked at: the keys type nothing
    signal entered(string code)
    readonly property real key: 116
    readonly property real across: 30         // between two keys side by side
    readonly property real down: 12           // between two rows
    readonly property real below: 40          // from the top of the dots to the first row
    width: 3 * key + 2 * across; height: below + 4 * key + 3 * down

    function type(digit) {
        if (busy || code.length >= digits)
            return
        code += digit
        if (code.length === digits)
            entered(code)
    }

    Row {
        anchors.horizontalCenter: parent.horizontalCenter; spacing: 20
        Repeater {
            model: pad.digits
            Rectangle {
                required property int index
                readonly property bool typed: index < pad.code.length
                objectName: "dot"
                width: 24; height: 24; radius: 12
                color: typed ? Look.ink : "transparent"
                border.width: 2; border.color: typed ? Look.ink : Look.edge
            }
        }
    }
    // Each key stands in the middle of its cell, and the cells touch: half of every gap is the key's.
    Grid {
        x: -pad.across / 2; y: pad.below - pad.down / 2; columns: 3
        opacity: pad.busy ? 0.5 : 1
        Repeater {
            model: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "", "0", "back"]
            Item {
                id: cell
                required property string modelData
                width: pad.key + pad.across; height: pad.key + pad.down
                Rectangle {
                    id: one
                    objectName: cell.modelData === "" ? "" : "key " + cell.modelData
                    anchors.centerIn: parent
                    width: pad.key; height: pad.key; radius: pad.key / 2
                    // The place left of the nought is empty, and it is there: a thing that is not visible takes no
                    // place in a Grid, and the nought then stood under the four with the key that takes back beside it.
                    opacity: cell.modelData === "" ? 0 : 1
                    color: Qt.rgba(1, 1, 1, touch.pressed ? 0.38 : cell.modelData === "back" ? 0 : 0.14)
                    Type {
                        visible: cell.modelData !== "back"
                        anchors.centerIn: parent
                        text: cell.modelData; size: Look.title; weight: Look.strong
                    }
                    Icon {
                        visible: cell.modelData === "back"
                        anchors.centerIn: parent
                        name: "delete"; size: Look.icon
                    }
                }
                TapHandler {
                    id: touch
                    enabled: !pad.busy && cell.modelData !== ""
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                    onTapped: cell.modelData === "back" ? pad.code = pad.code.slice(0, -1) : pad.type(cell.modelData)
                }
            }
        }
    }
}
