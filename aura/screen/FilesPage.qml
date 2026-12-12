// Files: how documents are sent to the device, and the ones it has. A page of the face (Face.qml), which the
// files control opens; the face gives it what it shows.
//
// Documents are sent from a browser on the same network (aura/device/upload.py), which somebody at this
// screen has to let in. The page opens by asking which (`view` "connect", `way` ""): a phone, or a computer.
// A phone is shown a slide, "Room is secure", and a computer a switch with the same words. The QR code
// and the six digits stay off the screen until that is done, so a glance does not give them away. The
// computer's address is shown with the switch. Both are good only while they are shown here. When a phone or a computer
// has been let in, the page says so and lists every document on the device (`view` "documents") with what
// became of it: it can be asked about, it is still being read, or nothing could be made of it and why. From
// there another can be let in, and every one that was let in forgotten. A tap on a document (`removing`)
// shows it alone, with the control that removes it: nothing is removed by one tap.
import QtQuick
import LiquidGlass
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string view: ""                 // "connect": what a phone or computer is let in with; "documents": the list
    property string way: ""                  // of "connect": "" asks which, "phone", "computer"
    property string where: ""                // the address that is typed into a browser; "" on no network
    property var qr: []                      // the QR code, row by row, "1" a dark module; none when there is none
    property string code: ""                 // the six digits, as they are read out: "418 205"
    property string connected: ""            // what was let in since the page was opened: "phone", "computer" or ""
    property int paired: 0                   // how many phones and computers are let in, in all
    property string network: ""              // the Wi-Fi network the device is on
    property var documents: []               // each its name, its state ("ready", "reading" or "refused") and what is said of it
    property string removing: ""             // the document that is shown alone, with the control that removes it
    property bool reveal: false              // a picture shows the code; the slide decides on the device
    property bool room: false                // the room was confirmed here: the code may be shown
    readonly property bool open: room || reveal
    onWayChanged: { room = false; phoneSlide.reset() }
    signal backTapped()
    signal connectTapped()                   // where the documents are listed: let another phone or computer in
    signal phoneTapped()
    signal computerTapped()
    signal documentsTapped()                 // where a phone or a computer is let in: list the documents
    signal forgetTapped()                    // forget every phone and computer that was let in
    signal documentTapped(string name)       // a document in the list
    signal removeTapped()                    // remove the document that is shown alone
    signal touched()                         // the list was moved: the page is in use
    readonly property bool connecting: view === "connect"
    readonly property bool alone: !connecting && removing !== ""
    // What the page says of the document that is shown alone, and whether nothing could be made of it.
    readonly property var shown: {
        for (let i = 0; i < documents.length; i++)
            if (documents[i].name === removing)
                return documents[i]
        return ({ "name": "", "state": "", "says": "" })
    }
    // The list begins at its top each time the page is opened, and stays where the finger left it while its
    // rows change (WifiPage.qml does the same, and says why).
    onVisibleChanged: if (visible) list.positionViewAtBeginning()
    onDocumentsChanged: {
        for (let i = 0; i < documents.length; i++) {
            if (i < rows.count)
                rows.set(i, documents[i])
            else
                rows.append(documents[i])
        }
        if (rows.count > documents.length)
            rows.remove(documents.length, rows.count - documents.length)
    }
    ListModel { id: rows }

    // The dark modules of one row of the QR code, as runs: each where it begins and how many modules it is.
    function runs(row) {
        const found = []
        for (let at = 0; at < row.length; at++) {
            if (row[at] !== "1")
                continue
            let end = at
            while (end + 1 < row.length && row[end + 1] === "1")
                end++
            found.push({ "from": at, "modules": end - at + 1 })
            at = end
        }
        return found
    }

    // "Room is secure", slid to the right as a phone is turned off. The words sit in the track. The knob
    // starts at the left, springs back if it is let go short of the end, and stays there once it arrives.
    component RoomSlide: Item {
        id: slide
        property bool armed: false
        readonly property real span: width - knob.width - 16
        width: 640; height: 88
        function reset() { spring.stop(); knob.x = 8; armed = false }
        Rectangle {
            anchors.fill: parent; radius: height / 2
            color: Look.field; border.width: 2; border.color: Look.rim
        }
        Type {
            objectName: "room"
            anchors.centerIn: parent
            text: "Room is secure"; size: Look.note; weight: Look.strong; color: Look.dim
            opacity: 1 - (knob.x - 8) / Math.max(1, slide.span)
        }
        Rectangle {
            id: knob
            objectName: "knob"
            x: 8; y: 8; width: 72; height: 72; radius: height / 2
            color: Look.light
            Icon { anchors.centerIn: parent; name: "chevron-right"; size: 32; color: Look.dark }
        }
        NumberAnimation {
            id: spring
            target: knob; property: "x"; to: 8; duration: 220
            easing.type: Easing.BezierSpline; easing.bezierCurve: Look.settles
        }
        MouseArea {
            anchors.fill: parent
            preventStealing: true
            property real grab
            onPressed: (mouse) => {
                if (mouse.x < knob.x - 8 || mouse.x > knob.x + knob.width + 8)
                    mouse.accepted = false
                else {
                    spring.stop()
                    grab = mouse.x - knob.x
                    page.touched()
                }
            }
            onPositionChanged: (mouse) => {
                if (!pressed)
                    return
                let x = mouse.x - grab
                if (x < 8) x = 8
                if (x > 8 + slide.span) x = 8 + slide.span
                knob.x = x
            }
            onReleased: {
                if (knob.x >= 8 + slide.span - 12) {
                    knob.x = 8 + slide.span
                    slide.armed = true
                } else {
                    slide.armed = false
                    spring.start()
                }
            }
            onCanceled: { slide.armed = false; spring.start() }
        }
    }

    // The six digits, each in a place of its own, as they are read out and typed: three and three.
    component Digits: Row {
        id: digits
        property string code
        readonly property string text: digits.code
        spacing: 8
        Repeater {
            model: digits.code.split("")
            Item {
                required property string modelData
                readonly property bool gap: modelData === " "
                width: gap ? 14 : 52; height: 76
                Rectangle {
                    visible: !parent.gap
                    anchors.fill: parent; radius: Look.small
                    color: Look.field; border.width: 1; border.color: Look.rim
                }
                Type {
                    anchors.centerIn: parent
                    text: parent.modelData; size: Look.title; weight: Look.strong; font.features: ({ "tnum": 1 })
                }
            }
        }
    }

    // A phone or a computer, as a line, so the two are told apart before they are read.
    component Mark: Item {
        property bool phone: true
        width: 64; height: 64
        Item {
            anchors.centerIn: parent
            width: phone ? 30 : 56; height: phone ? 48 : 36
            Rectangle {
                anchors.fill: parent; radius: Look.small; color: "transparent"
                border.width: 2; border.color: "white"
            }
            Rectangle {
                visible: phone
                anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 5
                width: 10; height: 2; radius: 1.5; color: "white"
            }
        }
        Rectangle {
            visible: !phone
            anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom
            width: 24; height: 2; radius: 1.5; color: "white"
        }
    }

    component Choice: GlassSurface {
        id: choice
        property string label
        property string hint
        property bool phone: true
        signal picked()
        width: 300; height: 268; radius: Look.large
        dark: true; backdropColor: "black"
        Mark { anchors.horizontalCenter: parent.horizontalCenter; y: 28; phone: choice.phone }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 112
            text: choice.label; size: Look.body; weight: Look.strong
        }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 164
            width: 240; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: choice.hint; size: Look.note; color: Look.dim
        }
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; onTapped: choice.picked() }
    }

    // The face is round, with the ring of light 448 from its middle at its thickest. The question is set
    // where the circle is wide enough for two lines of it.
    Type {
        objectName: "title"
        visible: !page.alone
        readonly property bool asking: page.connecting && page.way === "" && page.where !== ""
        anchors.horizontalCenter: parent.horizontalCenter
        y: asking ? 168 : page.connecting ? 150 : 132
        width: asking ? 440 : implicitWidth
        horizontalAlignment: Text.AlignHCenter
        wrapMode: asking ? Text.WordWrap : Text.NoWrap
        text: !page.connecting ? "Files"
            : page.way === "phone" || page.way === "computer" ? "Send documents"
            : page.where !== "" ? "How do you want to send files?" : ""
        size: asking ? Look.body : page.connecting ? Look.note : Look.title
        weight: page.connecting && page.way !== "" ? Look.plain : Look.strong
        color: page.connecting && page.way !== "" ? Look.dim : Look.ink
    }

    // --- How a phone or a computer is let in. First which, then that one.
    Item {
        id: ways
        anchors.fill: parent
        visible: page.connecting
        readonly property bool onANetwork: page.where !== ""
        Type {
            objectName: "no network"
            visible: !ways.onANetwork
            anchors.centerIn: parent
            text: "Join a network to send documents"; size: Look.body; color: Look.dim
        }
        Item {
            anchors.fill: parent
            visible: ways.onANetwork && page.way === ""
            Choice {
                objectName: "phone"
                x: 200; y: 360
                backdrop: page.backdrop; phone: true; label: "Phone"; hint: "Scan a code"
                onPicked: page.phoneTapped()
            }
            Choice {
                objectName: "computer"
                x: 580; y: 360
                backdrop: page.backdrop; phone: false; label: "Computer"; hint: "Open an address"
                onPicked: page.computerTapped()
            }
        }
        // A phone. Until the room is confirmed, only the slide. Then the code, dark on white and not on
        // glass: a camera needs the contrast. The digits are there too, for when the camera does not take it.
        Item {
            anchors.fill: parent
            visible: page.way === "phone"
            RoomSlide {
                id: phoneSlide
                visible: !page.open
                anchors.horizontalCenter: parent.horizontalCenter; y: 456
                onArmedChanged: if (armed) page.room = true
            }
            Rectangle {
                id: square
                objectName: "qr"
                visible: page.open && page.qr.length > 0
                anchors.horizontalCenter: parent.horizontalCenter; y: 196
                width: 360; height: 360; radius: Look.medium
                color: "white"
                readonly property int modules: page.qr.length
                readonly property int module: modules > 0 ? Math.floor(width / (modules + 8)) : 0
                Item {
                    anchors.centerIn: parent
                    width: square.modules * square.module; height: width
                    Repeater {
                        model: page.qr
                        Item {
                            id: line
                            required property int index
                            required property string modelData
                            y: index * square.module
                            Repeater {
                                model: page.runs(line.modelData)
                                Rectangle {
                                    required property var modelData
                                    x: modelData.from * square.module; width: modelData.modules * square.module
                                    height: square.module; color: "black"
                                }
                            }
                        }
                    }
                }
            }
            Type {
                visible: square.visible
                anchors.horizontalCenter: parent.horizontalCenter; y: 568
                text: "Open the camera and scan"; size: Look.note; color: Look.dim
            }
            Type {
                visible: page.open && page.code !== ""
                anchors.horizontalCenter: parent.horizontalCenter; y: square.visible ? 612 : 400
                text: "Or type"; size: Look.note; color: Look.dim
            }
            Digits {
                objectName: "code"
                visible: page.open && page.code !== ""
                anchors.horizontalCenter: parent.horizontalCenter
                y: square.visible ? 648 : 444
                code: page.code
            }
        }
        // A computer. The address, then the switch: the digits come on when it is on. A click, not a drag.
        Item {
            anchors.fill: parent
            visible: page.way === "computer"
            Type {
                anchors.horizontalCenter: parent.horizontalCenter; y: 250
                text: "Open"; size: Look.note; color: Look.dim
            }
            Type {
                objectName: "where"
                anchors.horizontalCenter: parent.horizontalCenter; y: 292
                width: 720; height: page.where.length > 16 ? 56 : 80
                horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                text: page.where; weight: Look.plain; textFormat: Text.PlainText
                size: page.where.length > 16 ? Look.body : Look.title
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 28
            }
            Type {
                visible: page.open
                anchors.horizontalCenter: parent.horizontalCenter; y: 400
                text: "Type"; size: Look.note; color: Look.dim
            }
            Digits {
                objectName: "code"
                visible: page.open && page.code !== ""
                anchors.horizontalCenter: parent.horizontalCenter; y: 444
                code: page.code
            }
            Row {
                anchors.horizontalCenter: parent.horizontalCenter
                y: page.open ? 640 : 468
                spacing: 28
                Type {
                    objectName: "room"
                    anchors.verticalCenter: parent.verticalCenter
                    text: "Room is secure"; size: Look.body; weight: Look.strong; color: Look.ink
                }
                Toggle {
                    objectName: "secure"
                    on: page.open
                    onTapped: { page.touched(); page.room = !page.room }
                }
            }
            Type {
                objectName: "which network"
                anchors.horizontalCenter: parent.horizontalCenter; y: page.open ? 548 : 620
                width: Math.min(implicitWidth, 700); elide: Text.ElideRight
                text: page.network !== "" ? "On " + page.network : "On this device's network"
                size: Look.note; color: Look.dim; textFormat: Text.PlainText
            }
        }
        GlassButton {
            objectName: "list"
            visible: page.way === ""
            x: 556; y: 844
            backdrop: page.backdrop; icon: "file-text"; size: Look.control
            onTapped: page.documentsTapped()
        }
    }

    // --- The documents.
    Item {
        anchors.fill: parent
        visible: !page.connecting && !page.alone
        Type {
            objectName: "connected"
            anchors.horizontalCenter: parent.horizontalCenter; y: 204
            text: page.connected === "phone" ? "A phone is connected"
                : page.connected === "computer" ? "A computer is connected"
                : page.paired === 0 ? "No phone or computer is connected"
                : page.paired === 1 ? "1 phone or computer can send documents"
                : page.paired + " phones and computers can send documents"
            size: Look.note; color: page.connected !== "" ? Look.ink : Look.dim
        }
        GlassSurface {
            objectName: "documents"
            x: 180; y: 268
            width: 720; height: 430; radius: Look.large
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            Type {
                objectName: "none"
                visible: page.documents.length === 0
                anchors.centerIn: parent
                text: "No documents yet"; size: Look.body; color: Look.dim
            }
            ListView {
                id: list
                objectName: "list"
                anchors.fill: parent; anchors.topMargin: 12; anchors.bottomMargin: 12
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: rows
                onMovementStarted: page.touched()
                delegate: Item {
                    id: row
                    required property int index
                    required property string name
                    required property string state
                    required property string says
                    objectName: "document " + name
                    width: list.width; height: 104    // three and most of the fourth are seen: there are more
                    opacity: touch.pressed ? 0.5 : 1
                    Icon {
                        objectName: "mark"
                        x: 40; anchors.verticalCenter: parent.verticalCenter
                        name: row.state === "refused" ? "file-x" : "file-text"; size: Look.icon
                        color: row.state === "refused" ? Look.warm : Look.ink
                        opacity: row.state === "reading" ? 0.5 : 1
                    }
                    // A document's name is what its owner called it: shown as it is, not as markup.
                    Type {
                        x: 112; y: 14
                        width: parent.width - x - 112; elide: Text.ElideMiddle
                        text: row.name; size: Look.body; weight: Look.strong; textFormat: Text.PlainText
                    }
                    Type {
                        objectName: "says"
                        x: 112; y: 56
                        width: parent.width - x - 112; elide: Text.ElideRight
                        text: row.says; size: Look.note; textFormat: Text.PlainText
                        color: row.state === "refused" ? Look.warm : Look.dim
                    }
                    // What a tap on the row leads to: the document alone, with the control that removes it.
                    Icon {
                        objectName: "bin"
                        anchors.right: parent.right; anchors.rightMargin: 44; anchors.verticalCenter: parent.verticalCenter
                        name: "trash"; size: 32; color: Look.faint
                    }
                    Rectangle {
                        visible: row.index > 0
                        x: 112; width: parent.width - x - 44; height: 1; color: Look.line
                    }
                    TapHandler {
                        id: touch
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        onTapped: page.documentTapped(row.name)
                    }
                }
            }
        }
        // Every phone and computer that was let in has to be let in anew. It says what it does: a mark
        // alone, beside a list of documents, would be taken to remove those.
        GlassSurface {
            id: forget
            objectName: "forget"
            visible: page.paired > 0
            x: 270; y: 716
            width: 540; height: 64; radius: Look.medium
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            Type {
                anchors.centerIn: parent
                opacity: forgetting.pressed ? 0.5 : 1
                text: "Forget every phone and computer"; size: Look.note; weight: Look.strong
            }
            TapHandler {
                id: forgetting
                gesturePolicy: TapHandler.ReleaseWithinBounds
                onTapped: page.forgetTapped()
            }
        }
        GlassButton {
            objectName: "connect"
            x: 556; y: 844
            backdrop: page.backdrop; icon: "upload"; size: Look.control
            onTapped: page.connectTapped()
        }
    }

    // --- One document, alone, and the control that removes it (WifiPage.qml shows the network the device
    // is on the same way). The control that goes back, alone under it, leaves the document where it is.
    Item {
        anchors.fill: parent
        visible: page.alone
        Type {
            objectName: "its name"
            anchors.horizontalCenter: parent.horizontalCenter; y: 196
            width: Math.min(implicitWidth, 560); elide: Text.ElideMiddle
            text: page.removing; size: Look.title; weight: Look.strong; textFormat: Text.PlainText
        }
        Type {
            objectName: "what became of it"
            anchors.horizontalCenter: parent.horizontalCenter; y: 264
            width: Math.min(implicitWidth, 620); elide: Text.ElideRight
            text: page.shown.says; size: Look.note; textFormat: Text.PlainText
            color: page.shown.state === "refused" ? Look.warm : Look.dim
        }
        GlassRow {
            objectName: "remove"
            anchors.horizontalCenter: parent.horizontalCenter; y: 400
            backdrop: page.backdrop; icon: "trash"; label: "Remove this document"
            onTapped: page.removeTapped()
        }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 552
            width: 620; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: "It is taken off the device, and Aura no longer answers from it"
            size: Look.note; color: Look.dim
        }
    }
    GlassButton {
        objectName: "back"
        x: page.alone || (page.connecting && page.way !== "") ? (1080 - Look.control) / 2 : 420; y: 844
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
