// Files: how documents are sent to the device, and the ones it has. A page of the face (Face.qml), which the
// files control opens; the face gives it what it shows.
//
// Documents are sent from a browser on the same network (aura/device/upload.py), which somebody at this
// screen has to let in. The page opens by asking which (`view` "connect", `way` ""): a phone, or a computer.
// A phone is shown its QR code, and a computer its address, and both the same slide, "Room is secure".
// The six digits stay off the screen until the slide is at the right: the track turns white and the
// words become "Secure". Both are good only while they are shown here. When a phone or a computer
// has been let in, the page says so and lists every document on the device (`view` "documents") with what
// became of it: it can be asked about, it is still being read, or nothing could be made of it and why. From
// there another can be let in, and every one that was let in forgotten. A tap on a document (`removing`)
// shows it alone, with the control that removes it: nothing is removed by one tap.
//
// Several are removed together. Under the list, while there is a document, is "Select": a tap on it makes the
// page one for choosing (`picking`), in which a tap anywhere on a row chooses it or lets it go: the rows begin
// with a circle, filled for the ones that are chosen, the line over the list says how many there are, and
// where "Select" was one control chooses all of them or none. The control with the bin, at the bottom, asks
// ("Remove 12 documents?", `many`), and the control on that page removes them. The way back leaves everything
// where it is. While they go, their rows say "Being removed"; one that could not be removed stays and says so.
// Each row also ends in a bin, which is a shorter way to the same: a tap on it begins the choosing with that
// document chosen.
//
// The documents are in the folders they were sent in, as the upload page has them: the list is of one folder
// (`within`), its folders first, each saying what is in it, then its documents, each by its own name. A tap on
// a folder opens it, the line over the list names it, and the way back goes up one. A folder is not chosen
// and not removed here; what is chosen is chosen in the folder that is open.
//
// Documents she was told to read through later ("Read them later" on the face) are read while she is asleep.
// While there are any, the top of the list begins with a row that says how many, and a tap on it has her read
// them now (`putOff`, `readNow`), as "Read them now" on the upload page does.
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
    property var documents: []               // the open folder's rows: its folders ("folder"), then its documents, each its name, label, state and what is said of it
    property string within: ""               // the folder that is open, by its path; "" for the top
    property int putOff: 0                   // documents left to be read through while she is asleep
    property bool readNow: false             // she was asked to read them now
    readonly property bool later: putOff > 0 && within === "" && !picking
    property string removing: ""             // the document that is shown alone, with the control that removes it
    property bool picking: false             // the documents are being chosen, to be removed together
    property var picked: []                  // the names of the ones that are chosen
    property bool many: false                // the page asks whether the chosen ones are to be removed
    property string says: ""                 // over the list, in place of what is let in: how many are chosen, what came of it
    property bool summary: false             // a summary report is ready, and has not been opened on a phone or a computer yet
    property bool reveal: false              // a picture shows the code; the slide decides on the device
    property bool room: false                // the room was confirmed here: the code may be shown
    readonly property bool open: room || reveal
    onWayChanged: { room = false; phoneSlide.reset(); computerSlide.reset() }
    signal backTapped()
    signal connectTapped()                   // where the documents are listed: let another phone or computer in
    signal phoneTapped()
    signal computerTapped()
    signal documentsTapped()                 // where a phone or a computer is let in: list the documents
    signal forgetTapped()                    // forget every phone and computer that was let in
    signal documentTapped(string name)       // a document in the list, or a folder: it opens
    signal removeTapped()                    // remove the document that is shown alone, or the ones that were chosen
    signal selectTapped()                    // "Select", under the list: the documents are chosen from now on
    signal pickTapped(string name)           // the bin at the end of a row: the same, with that document chosen
    signal allTapped()                       // choose every document, or none
    signal chosenTapped()                    // the control that removes the chosen ones: the page asks first
    signal readNowTapped()                   // the row at the top of the list: read the documents that were left for later now
    signal touched()                         // the list was moved: the page is in use
    readonly property bool connecting: view === "connect"
    readonly property bool alone: !connecting && removing !== ""
    readonly property bool asking: !connecting && !alone && many
    // How many documents can be chosen here: all but the folders and the ones that are on their way out.
    readonly property int choosable: {
        let count = 0
        for (let i = 0; i < documents.length; i++)
            if (documents[i].state !== "going" && documents[i].state !== "folder")
                count++
        return count
    }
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
    onWithinChanged: list.positionViewAtBeginning()
    onDocumentsChanged: {
        for (let i = 0; i < documents.length; i++) {
            const each = Object.assign({ "label": documents[i].name.split("/").pop() }, documents[i])
            if (i < rows.count)
                rows.set(i, each)
            else
                rows.append(each)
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
    // starts at the left and springs back if it is let go short of the end. At the right the track turns
    // white and the words become "Secure".
    component RoomSlide: Item {
        id: slide
        property bool armed: false
        readonly property bool done: armed || page.open
        readonly property real span: width - knob.width - 16
        width: 640; height: 72
        function reset() { spring.stop(); knob.x = 8; armed = false }
        onDoneChanged: if (done && !touch.pressed) knob.x = 8 + span
        Component.onCompleted: if (page.open) knob.x = 8 + span
        Rectangle {
            anchors.fill: parent; radius: height / 2
            color: slide.done ? Look.light : Look.field
            border.width: slide.done ? 0 : 2; border.color: Look.rim
        }
        Type {
            objectName: "room"
            anchors.centerIn: parent
            text: slide.done ? "Secure" : "Room is secure"; size: Look.note; weight: Look.strong
            color: slide.done ? Look.dark : Look.dim
            opacity: slide.done ? 1 : 1 - (knob.x - 8) / Math.max(1, slide.span)
        }
        Rectangle {
            id: knob
            objectName: "knob"
            x: 8; y: 8; width: 56; height: 56; radius: height / 2
            color: Look.light
            Icon { anchors.centerIn: parent; name: "chevron-right"; size: 28; color: Look.dark }
        }
        NumberAnimation {
            id: spring
            target: knob; property: "x"; to: 8; duration: 220
            easing.type: Easing.BezierSpline; easing.bezierCurve: Look.settles
        }
        MouseArea {
            id: touch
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
                border.width: 2; border.color: Look.ink
            }
            Rectangle {
                visible: phone
                anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom; anchors.bottomMargin: 5
                width: 10; height: 2; radius: 1.5; color: Look.ink
            }
        }
        Rectangle {
            visible: !phone
            anchors.horizontalCenter: parent.horizontalCenter; anchors.bottom: parent.bottom
            width: 24; height: 2; radius: 1.5; color: Look.ink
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
        TapHandler { gesturePolicy: TapHandler.ReleaseWithinBounds; longPressThreshold: 0; onTapped: choice.picked() }
    }

    // A strip of glass with words on it that say what a tap on it does.
    component Strip: GlassSurface {
        id: strip
        property string label
        signal tapped()
        height: 64; radius: Look.medium
        dark: true; backdropColor: "black"
        Type {
            anchors.centerIn: parent
            opacity: held.pressed ? 0.5 : 1
            text: strip.label; size: Look.note; weight: Look.strong
        }
        TapHandler {
            id: held
            gesturePolicy: TapHandler.ReleaseWithinBounds
            longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
            onTapped: strip.tapped()
        }
    }

    // The face is round, with the ring of light 448 from its middle at its thickest. The question is set
    // where the circle is wide enough for two lines of it.
    Type {
        objectName: "title"
        visible: !page.alone && !page.asking
        readonly property bool asking: page.connecting && page.way === "" && page.where !== ""
        anchors.horizontalCenter: parent.horizontalCenter
        y: asking ? 168 : page.connecting ? 150 : 132
        width: asking ? 440 : implicitWidth
        horizontalAlignment: Text.AlignHCenter
        wrapMode: asking ? Text.WordWrap : Text.NoWrap
        text: !page.connecting ? "Files"
            : page.way === "phone" || page.way === "computer" ? "Send documents"
            : page.where !== "" ? "How do you want to send files?" : ""
        display: true
        size: page.connecting && !asking ? Look.note : Look.head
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
        // A phone. The QR code stays off until the slide is at the right. It is dark on white, and not on
        // glass: a camera needs the contrast. A phone is let in by that code alone, so the six digits are
        // not on this page.
        Item {
            anchors.fill: parent
            visible: page.way === "phone"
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
            RoomSlide {
                id: phoneSlide
                anchors.horizontalCenter: parent.horizontalCenter
                y: square.visible ? 640 : 456
                onArmedChanged: if (page.way === "phone") page.room = armed
            }
        }
        // A computer. The address, then the same slide. The digits come on when it is at the right.
        Item {
            anchors.fill: parent
            visible: page.way === "computer"
            Type {
                anchors.horizontalCenter: parent.horizontalCenter; y: 200
                text: "Open"; size: Look.note; color: Look.dim
            }
            Type {
                objectName: "where"
                anchors.horizontalCenter: parent.horizontalCenter; y: 242
                // Whole, and as large as its line has room for: it is read across a room and typed
                // sign by sign. It has no port: the page answers on the ports a browser asks by itself.
                width: 640; height: 80
                horizontalAlignment: Text.AlignHCenter; verticalAlignment: Text.AlignVCenter
                text: page.where; weight: Look.plain; textFormat: Text.PlainText
                size: Look.title
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 28
            }
            Type {
                objectName: "which network"
                anchors.horizontalCenter: parent.horizontalCenter; y: 360
                width: Math.min(implicitWidth, 700); elide: Text.ElideRight
                text: page.network !== "" ? "On " + page.network : "On this device's network"
                size: Look.note; color: Look.dim; textFormat: Text.PlainText
            }
            RoomSlide {
                id: computerSlide
                anchors.horizontalCenter: parent.horizontalCenter; y: 420
                onArmedChanged: if (page.way === "computer") page.room = armed
            }
            Type {
                visible: page.open && page.code !== ""
                anchors.horizontalCenter: parent.horizontalCenter; y: 516
                text: "Type"; size: Look.note; color: Look.dim
            }
            Digits {
                objectName: "code"
                visible: page.open && page.code !== ""
                anchors.horizontalCenter: parent.horizontalCenter; y: 552
                code: page.code
            }
        }
        // A summary report is ready. It is read where the documents are sent from, so this is said where
        // the page asks which of the two that is to be, under them; and over the documents (below).
        Type {
            objectName: "summary"
            visible: page.summary && ways.onANetwork && page.way === ""
            anchors.horizontalCenter: parent.horizontalCenter; y: 676
            width: 560; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: "A summary report is ready to read on your phone or computer"; size: Look.note; color: Look.light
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
        visible: !page.connecting && !page.alone && !page.asking
        Type {
            objectName: "connected"
            anchors.horizontalCenter: parent.horizontalCenter; y: 204
            width: Math.min(implicitWidth, 620); elide: Text.ElideLeft; textFormat: Text.PlainText
            text: page.says !== "" ? page.says
                : page.within !== "" ? page.within.split("/").join(" / ")
                : page.connected === "phone" ? "A phone is connected"
                : page.connected === "computer" ? "A computer is connected"
                : page.summary ? "A summary report is ready to read"
                : page.paired === 0 ? "No phone or computer is connected"
                : page.paired === 1 ? "1 phone or computer can send documents"
                : page.paired + " phones and computers can send documents"
            size: Look.note
            color: page.says !== "" || page.within !== "" || page.connected !== "" ? Look.ink : page.summary ? Look.light : Look.dim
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
                text: page.within !== "" ? "This folder is empty" : "No documents yet"; size: Look.body; color: Look.dim
            }
            ListView {
                id: list
                objectName: "list"
                anchors.fill: parent; anchors.topMargin: 12; anchors.bottomMargin: 12
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: rows
                onMovementStarted: page.touched()
                // The documents left until she is asleep: how many, and a tap has her read them now.
                header: Item {
                    objectName: "later"
                    width: list.width; height: page.later ? 104 : 0
                    visible: page.later
                    opacity: now.pressed ? 0.5 : 1
                    Icon {
                        x: 40; anchors.verticalCenter: parent.verticalCenter
                        name: "timer"; size: Look.icon; color: Look.light
                    }
                    Type {
                        objectName: "later says"
                        x: 112; y: 14
                        width: parent.width - x - 44; elide: Text.ElideRight
                        text: page.readNow ? "Aura was asked to read them"
                            : "Read " + page.putOff + (page.putOff === 1 ? " document now" : " documents now")
                        size: Look.body; weight: Look.strong; color: Look.light
                    }
                    Type {
                        objectName: "later why"
                        x: 112; y: 56
                        width: parent.width - x - 44; elide: Text.ElideRight
                        text: page.readNow ? "She answers nothing while she reads" : "Left for when Aura sleeps"
                        size: Look.note; color: Look.dim
                    }
                    Rectangle {
                        anchors.bottom: parent.bottom
                        x: 112; width: parent.width - x - 44; height: 1; color: Look.line
                    }
                    TapHandler {
                        id: now
                        enabled: page.later && !page.readNow
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                        onTapped: page.readNowTapped()
                    }
                }
                delegate: Item {
                    id: row
                    required property int index
                    required property string name
                    required property string label
                    required property string state
                    required property string says
                    objectName: (folder ? "folder " : "document ") + name
                    readonly property bool chosen: page.picked.indexOf(name) >= 0
                    readonly property bool going: state === "going"
                    readonly property bool folder: state === "folder"
                    width: list.width; height: 104    // three and most of the fourth are seen: there are more
                    opacity: going || folder && page.picking ? 0.4 : touch.pressed || picking.pressed ? 0.5 : 1
                    // While the documents are chosen, a circle where the document's mark is: filled for one that is.
                    Rectangle {
                        objectName: row.chosen ? "chosen" : "not chosen"
                        visible: page.picking && !row.folder
                        x: 40; anchors.verticalCenter: parent.verticalCenter
                        width: Look.icon; height: Look.icon; radius: height / 2
                        color: row.chosen ? Look.light : "transparent"
                        border.width: row.chosen ? 0 : 2; border.color: Look.edge
                        Icon { visible: row.chosen; anchors.centerIn: parent; name: "check"; size: 28; color: Look.dark }
                    }
                    Icon {
                        objectName: "mark"
                        visible: !page.picking || row.folder
                        x: 40; anchors.verticalCenter: parent.verticalCenter
                        name: row.folder ? "folder" : row.state === "refused" ? "file-x" : "file-text"; size: Look.icon
                        color: row.state === "refused" ? Look.warm : Look.ink
                        opacity: row.state === "reading" ? 0.5 : 1
                    }
                    // A document's name is what its owner called it: shown as it is, not as markup.
                    Type {
                        x: 112; y: 14
                        width: parent.width - x - 112; elide: Text.ElideMiddle
                        text: row.label; size: Look.body; weight: Look.strong; textFormat: Text.PlainText
                    }
                    Type {
                        objectName: "says"
                        x: 112; y: 56
                        width: parent.width - x - 112; elide: Text.ElideRight
                        text: row.says; size: Look.note; textFormat: Text.PlainText
                        color: row.state === "refused" || row.state === "kept" ? Look.warm : Look.dim
                    }
                    Rectangle {
                        visible: row.index > 0
                        x: 112; width: parent.width - x - 44; height: 1; color: Look.line
                    }
                    // A tap on the row shows the document alone, with the control that removes it; while the
                    // documents are chosen it chooses this one, or lets it go, and then the whole row takes it.
                    Item {
                        width: parent.width - (bin.visible ? bin.width : 0); height: parent.height
                        TapHandler {
                            id: touch
                            enabled: !row.going && !(row.folder && page.picking)
                            gesturePolicy: TapHandler.ReleaseWithinBounds
                            longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                            onTapped: page.documentTapped(row.name)
                        }
                    }
                    // The bin at the row's end is a control of its own, as wide as the row is high: it chooses
                    // this document, and the others can then be chosen with it.
                    Item {
                        id: bin
                        objectName: "choose " + row.name
                        visible: !page.picking && !row.going && !row.folder
                        anchors.right: parent.right
                        width: 112; height: parent.height
                        Icon {
                            objectName: "bin"
                            anchors.right: parent.right; anchors.rightMargin: 44; anchors.verticalCenter: parent.verticalCenter
                            name: "trash"; size: 32; color: Look.dim
                        }
                        TapHandler {
                            id: picking
                            gesturePolicy: TapHandler.ReleaseWithinBounds
                            longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                            onTapped: page.pickTapped(row.name)
                        }
                    }
                }
            }
        }
        // Under the list, one line of controls that say what they do. "Select" begins the choosing of
        // documents to remove; it is there while there is one to choose, and says it in a word: the bin at
        // a row's end was not taken for it (the user at a puck, 15 December: "no select feature yet").
        // The line is as wide as the list at the most, which is what the ring leaves room for there.
        Strip {
            id: select
            objectName: "select"
            visible: !page.picking && page.choosable > 0
            x: forget.visible ? 190 : 440; y: 716
            width: 200
            backdrop: page.backdrop; label: "Select"
            onTapped: page.selectTapped()
        }
        // Every phone and computer that was let in has to be let in anew. It says what it does: a mark
        // alone, beside a list of documents, would be taken to remove those.
        Strip {
            id: forget
            objectName: "forget"
            visible: page.paired > 0 && !page.picking
            x: select.visible ? 410 : 270; y: 716
            width: select.visible ? 480 : 540
            backdrop: page.backdrop; label: "Forget every phone and computer"
            onTapped: page.forgetTapped()
        }
        // While the documents are chosen: all of them at one tap, and none when all are.
        Strip {
            objectName: "all"
            visible: page.picking
            x: 270; y: 716
            width: 540
            backdrop: page.backdrop
            label: page.picked.length > 0 && page.picked.length >= page.choosable ? "Select none" : "Select all"
            onTapped: page.allTapped()
        }
        GlassButton {
            objectName: "connect"
            visible: !page.picking
            x: 556; y: 844
            backdrop: page.backdrop; icon: "upload"; size: Look.control
            onTapped: page.connectTapped()
        }
        // Where another phone is let in otherwise: remove the ones that are chosen. Lit once there is one.
        GlassButton {
            objectName: "discard"
            visible: page.picking
            x: 556; y: 844
            backdrop: page.backdrop; icon: "trash"; size: Look.control; lit: page.picked.length > 0
            onTapped: page.chosenTapped()
        }
    }

    // --- Several documents, and the control that removes them: the page asks, and says how many. The way
    // back, alone under it, leaves them all where they are, and chosen.
    Item {
        anchors.fill: parent
        visible: page.asking
        Type {
            objectName: "how many"
            anchors.horizontalCenter: parent.horizontalCenter; y: 196
            text: "Remove " + page.picked.length + " documents?"; size: Look.title; weight: Look.strong
        }
        GlassRow {
            objectName: "confirm"
            anchors.horizontalCenter: parent.horizontalCenter; y: 400
            backdrop: page.backdrop; icon: "trash"; label: "Remove " + page.picked.length + " documents"
            onTapped: page.removeTapped()
        }
        Type {
            anchors.horizontalCenter: parent.horizontalCenter; y: 552
            width: 620; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap
            text: "They are taken off the device, and Aura no longer answers from them"
            size: Look.note; color: Look.dim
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
            text: page.removing.split("/").pop(); size: Look.title; weight: Look.strong; textFormat: Text.PlainText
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
        x: page.alone || page.asking || (page.connecting && page.way !== "") ? (1080 - Look.control) / 2 : 420; y: 844
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
