// The ten digits, to type a passcode with, and over them a dot for each digit there is to be: filled once
// its digit is in. The digits themselves are never shown. `entered` says the passcode when its last digit
// is typed; whoever has the keypad empties `code` when it is to be typed again.
//     Keypad { digits: 6; onEntered: (code) => ... }
// A key types when the finger is lifted from it. The keys are not glass: there are twelve of them.
import QtQuick

Item {
    id: pad
    property string code: ""
    property int digits: 6
    property bool busy: false                // what was typed is being looked at: the keys type nothing
    signal entered(string code)
    readonly property real key: 100
    readonly property real gap: 20
    width: 3 * key + 2 * gap; height: 60 + 4 * key + 3 * gap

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
    Grid {
        y: 60; columns: 3; spacing: pad.gap
        opacity: pad.busy ? 0.5 : 1
        Repeater {
            model: ["1", "2", "3", "4", "5", "6", "7", "8", "9", "", "0", "back"]
            Rectangle {
                id: one
                required property string modelData
                objectName: modelData === "" ? "" : "key " + modelData
                width: pad.key; height: pad.key; radius: pad.key / 2
                // The place left of the nought is empty, and it is there: a thing that is not visible takes no
                // place in a Grid, and the nought then stood under the four with the key that takes back beside it.
                opacity: modelData === "" ? 0 : 1
                color: Qt.rgba(1, 1, 1, touch.pressed ? 0.38 : modelData === "back" ? 0 : 0.14)
                Type {
                    visible: one.modelData !== "back"
                    anchors.centerIn: parent
                    text: one.modelData; size: Look.title; weight: Look.strong
                }
                Icon {
                    visible: one.modelData === "back"
                    anchors.centerIn: parent
                    name: "delete"; size: Look.icon
                }
                TapHandler {
                    id: touch
                    enabled: !pad.busy && one.modelData !== ""
                    gesturePolicy: TapHandler.ReleaseWithinBounds
                    longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                    onTapped: one.modelData === "back" ? pad.code = pad.code.slice(0, -1) : pad.type(one.modelData)
                }
            }
        }
    }
}
