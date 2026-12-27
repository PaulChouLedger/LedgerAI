// Wi-Fi: the networks there are, and joining one. A page of the face (Face.qml), which the settings open;
// the face gives it what it shows and passes on what is done on it.
//
// It is the list of the networks, the one the device is on first, each with its strength and a lock if it
// wants a password. A tap on one that wants none joins it. A tap on one that does (`choosing`) puts a
// keyboard in the list's place, and what is typed is shown as it is typed: the screen is in the user's own
// room, and a password of twenty signs typed blind on keys this small would be typed many times. A tap on
// the one the device is on (`about`) shows it alone, with the control that forgets it. Beside the page's
// name is the switch that turns the Wi-Fi off and on; off, there is no list.
//
// The keys are up for one thing at a time (`step`). An office network asks for a user name before its
// password ("user"). "Other network", under the list, joins one that does not say its name: its name is
// typed ("name"), then its password, which may be none (`hidden`). A network that lets the device on and
// holds the internet back until a page is confirmed in a browser (`signIn`) has a lit row over the list,
// which opens that page on the face (PortalPage.qml): confirmed on a phone, it lets the phone through.
import QtQuick
import QtQuick.Shapes
import LiquidGlass
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property var networks: []                // each its name, its bars (1 to 3), whether it is locked and whether it is joined
    property string network: ""              // the one the device is on
    property string address: ""              // the device's address on it
    property bool radio: true                // the Wi-Fi is switched on
    property bool looking: false             // the networks are being looked for, and none is known yet
    property string choosing: ""             // the network whose password is being typed
    property string step: ""                 // what the keys are up for: "name", "user", "password", or "" (the list)
    property bool hidden: false              // the network was named by the user: it may want no password
    property bool signIn: false              // the network the device is on wants its page confirmed
    property string online: ""               // what the app said of the internet there
    property string about: ""                // the network the device is on, while it is shown alone
    property string joining: ""              // the network that is being joined: a ring turns beside its words
    property real turn: 0                    // how far the ring has turned, in degrees
    property bool setup: false               // the first step of the setup: on from the list, joined or not, and no way back
    property string refused: ""              // why the last one was not joined
    property alias typed: keys.text          // what has been typed of the password
    // Three quarters of a circle that turns while a network is being joined, at the left of the words that say so,
    // as the Update row has it: a join takes some seconds, and words that stand still read as a face that is stuck.
    component Turning: Shape {
        property Item beside
        visible: page.joining !== ""
        anchors.right: beside.left; anchors.rightMargin: 14; anchors.verticalCenter: beside.verticalCenter
        width: 28; height: 28
        rotation: page.turn
        preferredRendererType: Shape.CurveRenderer
        ShapePath {
            strokeColor: Look.dim; strokeWidth: 4
            fillColor: "transparent"; capStyle: ShapePath.RoundCap
            PathAngleArc { centerX: 14; centerY: 14; radiusX: 11; radiusY: 11; startAngle: 0; sweepAngle: 270 }
        }
    }
    signal networkTapped(string name)
    signal joinTapped(string password)
    signal nextTapped(string typed)          // a network's name, or an office network's user name, was typed
    signal goOnTapped()                      // in the setup: on to the puck's name
    signal otherTapped()                     // "Other network"
    signal signInTapped()
    signal forgetTapped()
    signal switchTapped(bool on)             // the switch: what the Wi-Fi is to be
    signal backTapped()
    signal touched()                         // the list was moved or a key typed: the page is in use
    readonly property bool typing: step !== ""
    // Why a network was not joined, as a line of the page: the device says it as a sentence, with its full stop.
    readonly property string why: refused.replace(/\.$/, "")
    // What is typed for one step or network is not kept for the next; a password that was refused stays,
    // to be put right.
    onChoosingChanged: { keys.text = ""; keys.signs = false; keys.capital = false }
    onStepChanged: { keys.text = ""; keys.signs = false; keys.capital = false }
    // The list begins at its top each time the page is opened. While it is shown its rows are changed one by
    // one as the networks are heard again, so it stays where the finger left it.
    onVisibleChanged: if (visible) list.positionViewAtBeginning()
    onNetworksChanged: {
        for (let i = 0; i < networks.length; i++) {
            if (i < rows.count)
                rows.set(i, networks[i])
            else
                rows.append(networks[i])
        }
        if (rows.count > networks.length)
            rows.remove(networks.length, rows.count - networks.length)
    }
    ListModel { id: rows }

    // The list.
    Item {
        anchors.fill: parent
        visible: !page.typing && page.about === ""
        Row {
            anchors.horizontalCenter: parent.horizontalCenter; y: 190; spacing: 28
            Type { anchors.verticalCenter: parent.verticalCenter; text: "Wi-Fi"; display: true; size: Look.head }
            Toggle {
                objectName: "switch"
                anchors.verticalCenter: parent.verticalCenter
                on: page.radio
                enabled: page.joining === ""
                onTapped: page.switchTapped(!page.radio)
            }
        }
        Turning { objectName: "joiningListed"; beside: standing }
        Type {
            id: standing
            objectName: "standing"
            anchors.horizontalCenter: parent.horizontalCenter; y: 264
            width: Math.min(implicitWidth, 600); elide: Text.ElideRight
            text: !page.radio ? "Wi-Fi is off"
                : page.joining !== "" ? "Joining " + page.joining
                : page.refused !== "" ? page.why
                : page.network !== "" && page.signIn ? "Connected  ·  Sign-in needed"
                : page.network !== "" && (page.online === "limited" || page.online === "none") ? "Connected  ·  No internet"
                : page.network !== "" ? (page.address !== "" ? "Connected  ·  " + page.address : "Connected")
                : page.looking ? "Looking for networks"
                : page.setup ? (page.networks.length ? "Join a network, or go on without one" : "No networks found. Go on without one")
                : page.networks.length ? "Not connected" : "No networks found"
            size: Look.note; color: page.radio && page.refused !== "" && page.joining === "" ? Look.warm : Look.dim
            textFormat: Text.PlainText       // a network's name is what its owner made it: shown as it is, not as markup
        }
        GlassRow {
            objectName: "signin"
            visible: page.radio && page.signIn
            anchors.horizontalCenter: parent.horizontalCenter; y: 312
            width: 720; height: 88
            backdrop: page.backdrop; icon: "globe"; label: "Sign in to this network"; lit: true; opens: true
            onTapped: page.signInTapped()
        }
        GlassSurface {
            objectName: "networks"
            visible: page.radio
            anchors.horizontalCenter: parent.horizontalCenter; y: page.signIn ? 412 : 320
            width: 720; height: page.signIn ? 318 : 410; radius: Look.large
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            ListView {
                id: list
                objectName: "list"
                anchors.fill: parent; anchors.topMargin: 12; anchors.bottomMargin: 12
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: rows
                onMovementStarted: page.touched()
                // A network that does not say its name is not in the list: it is joined by the name typed.
                footer: Item {
                    objectName: "other"
                    width: list.width; height: 88
                    opacity: other.pressed || page.joining !== "" ? 0.5 : 1
                    Icon { x: 40; anchors.verticalCenter: parent.verticalCenter; name: "plus"; size: Look.icon; color: Look.dim }
                    Type {
                        x: 112; anchors.verticalCenter: parent.verticalCenter
                        text: "Other network"; size: Look.body; weight: Look.strong; color: Look.dim
                    }
                    Rectangle {
                        visible: rows.count > 0
                        x: 112; width: parent.width - x - 44; height: 1; color: Look.line
                    }
                    TapHandler {
                        id: other
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                        onTapped: page.otherTapped()
                    }
                }
                delegate: Item {
                    id: row
                    required property int index
                    required property string name
                    required property int bars
                    required property bool locked
                    required property bool joined
                    objectName: "network " + name
                    width: list.width; height: 88    // four and a part of the fifth are seen: there are more
                    opacity: touch.pressed || (page.joining !== "" && page.joining !== name) ? 0.5 : 1
                    Icon {
                        x: 40; anchors.verticalCenter: parent.verticalCenter
                        name: row.bars >= 3 ? "wifi" : row.bars === 2 ? "wifi-high" : "wifi-low"; size: Look.icon
                    }
                    Type {
                        x: 112; anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - x - 112; elide: Text.ElideRight
                        text: row.name; size: Look.body; weight: Look.strong; textFormat: Text.PlainText
                    }
                    Icon {
                        objectName: "mark"
                        visible: row.joined || row.locked
                        anchors.right: parent.right; anchors.rightMargin: 44; anchors.verticalCenter: parent.verticalCenter
                        name: row.joined ? "check" : "lock"; size: 32
                        color: row.joined ? Look.ink : Look.faint
                    }
                    Rectangle {
                        visible: row.index > 0
                        x: 112; width: parent.width - x - 44; height: 1; color: Look.line
                    }
                    TapHandler {
                        id: touch
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                        onTapped: page.networkTapped(row.name)
                    }
                }
            }
        }
    }

    // The network the device is on, alone, and the control that forgets it.
    Item {
        anchors.fill: parent
        visible: page.about !== ""
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 196
            width: Math.min(implicitWidth, 560); elide: Text.ElideRight
            text: page.about; size: Look.title; weight: Look.strong; textFormat: Text.PlainText
        }
        Type {
            objectName: "its address"
            anchors.horizontalCenter: parent.horizontalCenter; y: 264
            text: page.address !== "" ? "Connected  ·  " + page.address : "Connected"
            size: Look.note; color: Look.dim
        }
        GlassRow {
            objectName: "forget"
            anchors.horizontalCenter: parent.horizontalCenter; y: 400
            backdrop: page.backdrop; icon: "trash"; label: "Forget this network"
            onTapped: page.forgetTapped()
        }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 552
            width: 620; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: "The device leaves it, and its password is not kept"
            size: Look.note; color: Look.dim
        }
    }

    // The password of the network that was chosen.
    Item {
        anchors.fill: parent
        visible: page.typing
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 140
            width: Math.min(implicitWidth, 400); elide: Text.ElideRight
            text: page.step === "name" ? "Other network" : page.choosing; size: Look.title; weight: Look.strong
            textFormat: Text.PlainText
        }
        Turning { objectName: "joiningTyped"; beside: asked }
        Type {
            id: asked
            objectName: "asked"
            anchors.horizontalCenter: parent.horizontalCenter; y: 200
            text: page.joining !== "" ? "Joining" : page.refused !== "" ? page.why
                : page.step === "name" ? "The network's name, as it is written"
                : page.step === "user" ? "User name"
                : page.hidden ? "Password, if it has one" : "Password"
            size: Look.note; color: page.refused !== "" && page.joining === "" ? Look.warm : Look.dim
        }
        Rectangle {
            objectName: "field"
            anchors.horizontalCenter: parent.horizontalCenter; y: 244
            width: 560; height: 72; radius: Look.medium
            color: Look.field; border.width: 2; border.color: Look.edge
            // Of a password too long for the field, its end: what is being typed.
            Item {
                anchors.fill: parent; anchors.leftMargin: 32; anchors.rightMargin: 32
                clip: true
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    x: Math.min((parent.width - width) / 2, parent.width - width)
                    spacing: 4
                    Type { objectName: "password"; text: keys.text; size: Look.body; weight: Look.strong; textFormat: Text.PlainText }
                    Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 3; height: 40; radius: 1.5; color: Look.ink }
                }
            }
        }
        Keyboard {
            id: keys
            objectName: "keys"
            anchors.horizontalCenter: parent.horizontalCenter; y: 340
            enabled: page.joining === ""
            opacity: enabled ? 1 : 0.5
            enter: page.step === "password" ? "Join" : "Next"
            // The shortest password a network takes is eight signs; one named by the user may have none. A
            // network's name is 32 bytes at the most.
            ready: page.step === "password" ? text.length >= 8 || (page.hidden && text.length === 0)
                 : page.step === "name" ? text.length > 0 && unescape(encodeURIComponent(text)).length <= 32
                 : text.length > 0
            onEntered: page.step === "password" ? page.joinTapped(text) : page.nextTapped(text)
            onTextChanged: page.touched()    // a page that is typed on is in use
        }
    }

    GlassButton {
        objectName: "back"
        visible: !page.setup || page.typing || page.about !== ""
        anchors.horizontalCenter: parent.horizontalCenter; y: 768
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
    GlassButton {
        objectName: "next"
        visible: page.setup && !page.typing && page.about === ""
        enabled: page.joining === ""
        opacity: enabled ? 1 : 0.5
        anchors.horizontalCenter: parent.horizontalCenter; y: 768
        backdrop: page.backdrop; icon: "chevron-right"; size: Look.control
        onTapped: page.goOnTapped()
    }
}
