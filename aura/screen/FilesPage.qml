// Files: how documents are sent to the device, and the ones it has. A page of the face (Face.qml), which the
// files control opens; the face gives it what it shows.
//
// Documents are sent from a browser on the same network (aura/device/upload.py), which somebody at this
// screen has to let in. So the page opens on that (`view` "connect"): a QR code for a phone's camera, and
// for a computer the address to type and six digits. Both are good only while they are shown here. When a
// phone or a computer has been let in, the page says so and lists every document on the device (`view`
// "documents") with what became of it: it can be asked about, it is still being read, or nothing could be
// made of it and why. From there another can be let in, and every one that was let in forgotten.
import QtQuick
import LiquidGlass
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string view: ""                 // "connect": what a phone or computer is let in with; "documents": the list
    property string where: ""                // the address that is typed into a browser; "" on no network
    property var qr: []                      // the QR code, row by row, "1" a dark module; none when there is none
    property string code: ""                 // the six digits, as they are read out: "418 205"
    property string connected: ""            // what was let in since the page was opened: "phone", "computer" or ""
    property int paired: 0                   // how many phones and computers are let in, in all
    property string network: ""              // the Wi-Fi network the device is on
    property var documents: []               // each its name, its state ("ready", "reading" or "refused") and what is said of it
    signal backTapped()
    signal connectTapped()                   // where the documents are listed: let another phone or computer in
    signal documentsTapped()                 // where the QR code is: list the documents
    signal forgetTapped()                    // forget every phone and computer that was let in
    signal touched()                         // the list was moved: the page is in use
    readonly property color warm: "#ffb4a8"  // what went wrong is said in this
    readonly property color dim: Qt.rgba(1, 1, 1, 0.6)
    readonly property bool connecting: view === "connect"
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

    // The face is round, with the ring of light 448 from its middle at its thickest: the title stands where
    // the circle is wide enough for it. On the panel, higher up, its ends lay across the ring.
    Type {
        objectName: "title"
        anchors.horizontalCenter: parent.horizontalCenter; y: 132
        text: page.connecting ? "Send documents" : "Files"; size: 44; weight: 500
    }

    // --- What a phone or a computer is let in with: the QR code for a phone on the left, and on the right
    // what is typed on a computer, side by side across the middle of the face, where it is widest. Under
    // them, small, what goes wrong most: another network, and the browser's warning.
    Item {
        id: ways
        anchors.fill: parent
        visible: page.connecting
        readonly property bool scanned: page.where !== "" && page.qr.length > 0
        readonly property bool typed: page.where !== "" && page.code !== ""
        Type {
            objectName: "no network"
            visible: page.where === ""
            anchors.centerIn: parent
            text: "Join a network to send documents"; size: 34; weight: 500; color: page.dim
        }
        // Dark on white with a white margin, and not on glass: a camera needs the contrast.
        Rectangle {
            id: square
            objectName: "qr"
            visible: ways.scanned
            x: 174; y: 272; width: 369; height: 369; radius: 28
            color: "white"
            readonly property int modules: page.qr.length
            // Whole pixels to a module, and four modules of margin at the least.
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
            objectName: "phone"
            visible: square.visible
            anchors.horizontalCenter: square.horizontalCenter; y: 657
            text: "Scan with a phone"; size: 28; color: page.dim
        }
        // Beside the code; in the middle when the code has been used and this is all there is.
        Column {
            id: computer
            visible: ways.typed
            readonly property bool alone: !ways.scanned
            x: alone ? 370 : 567; y: 346; width: 340; spacing: 8
            Type {
                width: parent.width; horizontalAlignment: computer.alone ? Text.AlignHCenter : Text.AlignLeft
                text: computer.alone ? "On a computer, open" : "Or on a computer, open"; size: 28; color: page.dim
            }
            // The address in full: a long one is set smaller, not cut.
            Type {
                objectName: "where"
                width: parent.width; height: 44; horizontalAlignment: computer.alone ? Text.AlignHCenter : Text.AlignLeft
                verticalAlignment: Text.AlignVCenter
                text: page.where; size: 34; weight: 500; textFormat: Text.PlainText
                fontSizeMode: Text.HorizontalFit; minimumPixelSize: 24
            }
            Item { width: 1; height: 8 }
            Type {
                width: parent.width; horizontalAlignment: computer.alone ? Text.AlignHCenter : Text.AlignLeft
                text: "and type"; size: 28; color: page.dim
            }
            // The six digits, each in a place of its own, as they are read out and typed: three and three.
            Row {
                id: digits
                objectName: "code"
                readonly property string text: page.code
                spacing: 6
                Repeater {
                    model: page.code.split("")
                    Item {
                        required property string modelData
                        readonly property bool gap: modelData === " "
                        width: gap ? 10 : 50; height: 72
                        Rectangle {
                            visible: !parent.gap
                            anchors.fill: parent; radius: 14
                            color: Qt.rgba(1, 1, 1, 0.1); border.width: 1; border.color: Qt.rgba(1, 1, 1, 0.16)
                        }
                        Type {
                            anchors.centerIn: parent
                            text: parent.modelData; size: 44; weight: 500; font.features: ({ "tnum": 1 })
                        }
                    }
                }
            }
        }
        Type {
            objectName: "which network"
            visible: page.where !== ""
            anchors.horizontalCenter: parent.horizontalCenter; y: 724
            width: Math.min(implicitWidth, 740); elide: Text.ElideRight
            text: page.network !== "" ? "Phone or computer must be on the Wi-Fi  " + page.network
                                      : "Phone or computer must be on this device's network"
            size: 28; color: page.dim; textFormat: Text.PlainText
        }
        Type {
            objectName: "warning"
            visible: page.where !== ""
            anchors.horizontalCenter: parent.horizontalCenter; y: 762
            text: "The browser warns the first time. Choose to go on"; size: 28; color: page.dim
        }
        GlassButton {
            objectName: "list"
            x: 556; y: 842
            backdrop: page.backdrop; icon: "file-text"; size: 104
            onTapped: page.documentsTapped()
        }
    }

    // --- The documents.
    Item {
        anchors.fill: parent
        visible: !page.connecting
        Type {
            objectName: "connected"
            anchors.horizontalCenter: parent.horizontalCenter; y: 204
            text: page.connected === "phone" ? "A phone is connected"
                : page.connected === "computer" ? "A computer is connected"
                : page.paired === 0 ? "No phone or computer is connected"
                : page.paired === 1 ? "1 phone or computer can send documents"
                : page.paired + " phones and computers can send documents"
            size: 32; weight: 500; color: page.connected !== "" ? "white" : page.dim
        }
        GlassSurface {
            objectName: "documents"
            x: 180; y: 268
            width: 720; height: 430; radius: 60
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            Type {
                objectName: "none"
                visible: page.documents.length === 0
                anchors.centerIn: parent
                text: "No documents yet"; size: 32; color: Qt.rgba(1, 1, 1, 0.5)
            }
            ListView {
                id: list
                objectName: "list"
                anchors.fill: parent; anchors.topMargin: 13; anchors.bottomMargin: 13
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
                    Icon {
                        objectName: "mark"
                        x: 40; anchors.verticalCenter: parent.verticalCenter
                        name: row.state === "refused" ? "file-x" : "file-text"; size: 44
                        color: row.state === "refused" ? page.warm : "white"
                        opacity: row.state === "reading" ? 0.5 : 1
                    }
                    // A document's name is what its owner called it: shown as it is, not as markup.
                    Type {
                        x: 112; y: 16
                        width: parent.width - x - 44; elide: Text.ElideMiddle
                        text: row.name; size: 34; weight: 500; textFormat: Text.PlainText
                    }
                    Type {
                        objectName: "says"
                        x: 112; y: 60
                        width: parent.width - x - 44; elide: Text.ElideRight
                        text: row.says; size: 26; textFormat: Text.PlainText
                        color: row.state === "refused" ? page.warm : Qt.rgba(1, 1, 1, 0.6)
                    }
                    Rectangle {
                        visible: row.index > 0
                        x: 112; width: parent.width - x - 44; height: 1; color: Qt.rgba(1, 1, 1, 0.1)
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
            width: 540; height: 64; radius: 32
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            Type {
                anchors.centerIn: parent
                opacity: forgetting.pressed ? 0.5 : 1
                text: "Forget every phone and computer"; size: 28; weight: 500
            }
            TapHandler {
                id: forgetting
                gesturePolicy: TapHandler.ReleaseWithinBounds
                onTapped: page.forgetTapped()
            }
        }
        GlassButton {
            objectName: "connect"
            x: 556; y: 842
            backdrop: page.backdrop; icon: "upload"; size: 104
            onTapped: page.connectTapped()
        }
    }
    GlassButton {
        objectName: "back"
        x: 420; y: 842
        backdrop: page.backdrop; icon: "chevron-left"; size: 104
        onTapped: page.backTapped()
    }
}
