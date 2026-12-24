// A keyboard to type a password with: the digits and the letters, and behind the "#+=" key every other sign
// a keyboard has. `text` is what has been typed; the key at the bottom right, which says `enter`, says
// `entered` when it is tapped, and can be tapped while `ready`.
//     Keyboard { enter: "Join"; ready: text.length >= 8; onEntered: ... }
// The up arrow makes the next letter a capital, and that one only. With `names` a word begins with one
// by itself, as a person's name does (the arrow takes it away again). A key types when the finger is lifted
// from it, as a telephone's does. The keys are not glass: there are forty of them.
import QtQuick

Item {
    id: keyboard
    property string text: ""
    property string enter: "Enter"
    property bool ready: true
    property bool capital: false             // the next letter is one
    property bool signs: false               // the signs are shown, not the digits and the letters
    property bool names: false               // a name is typed: each word begins with a capital
    // What is typed next begins a word.
    readonly property bool begins: text === "" || text.charAt(text.length - 1) === " "
    onNamesChanged: capital = names && begins
    signal entered()
    readonly property real key: 70           // a key's width
    readonly property real tall: 74
    readonly property real gap: 8
    readonly property var rows: signs ? ["!@#$%^&*()", "-_=+[]{}\\|", ";:'\",.<>/?", "`~"]
                                      : ["1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"]
    width: 10 * key + 9 * gap; height: 5 * tall + 4 * gap

    function type(sign) {
        text += sign
        capital = names && begins
    }

    // (Not "Key": PySide6 takes a thing of that name for Qt's own Key, and Python cannot look at it.)
    component Cap: Rectangle {
        id: one
        property string sign: ""             // what it says
        property string icon: ""             // or shows
        property bool lit: false             // light, with dark ink: what is on, and the key that enters
        property bool dim: false             // it cannot be tapped now
        signal tapped()
        width: keyboard.key; height: keyboard.tall; radius: Look.small
        color: lit ? Qt.alpha(Look.light, touch.pressed ? 0.75 : 1) : Qt.rgba(1, 1, 1, touch.pressed ? 0.38 : 0.14)
        opacity: dim ? 0.35 : 1
        Type {
            anchors.centerIn: parent
            text: one.sign; size: one.sign.length > 1 ? Look.note : Look.body; weight: Look.strong
            color: one.lit ? Look.dark : Look.ink
        }
        Icon {
            visible: one.icon !== ""
            anchors.centerIn: parent
            name: one.icon; size: 36; color: one.lit ? Look.dark : Look.ink
        }
        TapHandler {
            id: touch
            enabled: !one.dim
            gesturePolicy: TapHandler.ReleaseWithinBounds
            longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
            onTapped: one.tapped()
        }
    }
    component Signs: Row {
        property string signs
        spacing: keyboard.gap
        anchors.horizontalCenter: parent.horizontalCenter
        Repeater {
            model: parent.signs.length
            Cap {
                required property int index
                readonly property string lower: parent.signs.charAt(index)
                objectName: "key " + lower
                sign: keyboard.capital ? lower.toUpperCase() : lower
                onTapped: keyboard.type(sign)
            }
        }
    }

    Column {
        spacing: keyboard.gap
        Repeater {
            model: 3
            Item {
                required property int index
                width: keyboard.width; height: keyboard.tall
                Signs { signs: keyboard.rows[parent.index] }
            }
        }
        // The fourth row: the capitals' key, the last of the signs, and the key that takes the last one back.
        Item {
            width: keyboard.width; height: keyboard.tall
            Cap {
                objectName: "key capital"
                x: keyboard.key / 2 + keyboard.gap / 2
                visible: !keyboard.signs
                icon: "arrow-big-up"; lit: keyboard.capital
                onTapped: keyboard.capital = !keyboard.capital
            }
            Signs { signs: keyboard.rows[3] }
            Cap {
                objectName: "key back"
                x: keyboard.width - width - keyboard.key / 2 - keyboard.gap / 2
                icon: "delete"
                onTapped: {
                    keyboard.text = keyboard.text.slice(0, -1)
                    if (keyboard.names)
                        keyboard.capital = keyboard.begins
                }
            }
        }
        // The fifth, as wide as nine keys: the other keys, the space, and the key that enters.
        Row {
            anchors.horizontalCenter: parent.horizontalCenter
            spacing: keyboard.gap
            Cap {
                objectName: "key signs"
                width: 148
                sign: keyboard.signs ? "abc" : "#+="
                onTapped: { keyboard.signs = !keyboard.signs; keyboard.capital = false }
            }
            Cap {
                objectName: "key space"
                width: 320
                onTapped: keyboard.type(" ")
            }
            Cap {
                objectName: "key enter"
                width: 218
                sign: keyboard.enter; lit: true; dim: !keyboard.ready
                onTapped: keyboard.entered()
            }
        }
    }
}
