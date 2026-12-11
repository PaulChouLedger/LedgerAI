// Files: how documents are sent to the device, and the ones it has. A page of the face (Face.qml), which the
// files control opens; the face gives it what it shows.
//
// Documents are sent from a browser on the same network (aura/device/upload.py): the page says the address
// to open and the device's password, plainly, since this screen is where its owner learns them. Under them
// is every document on the device, with what became of it: it can be asked about, it is still being read,
// or nothing could be made of it and why.
import QtQuick
import LiquidGlass
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string link: ""                 // the address a browser opens to send documents; "" on no network
    property string password: ""             // the password that page asks for
    property var documents: []               // each its name, its state ("ready", "reading" or "refused") and what is said of it
    signal backTapped()
    signal touched()                         // the list was moved: the page is in use
    readonly property color warm: "#ffb4a8"  // what went wrong is said in this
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

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 132
        text: "Files"; size: 48; weight: 600
    }
    Type {
        objectName: "link"
        anchors.horizontalCenter: parent.horizontalCenter; y: 204
        width: Math.min(implicitWidth, 600); elide: Text.ElideRight
        text: page.link !== "" ? page.link : "Join a network to send documents"
        size: 34; weight: 500; color: page.link !== "" ? "white" : Qt.rgba(1, 1, 1, 0.6)
    }
    Type {
        objectName: "upload password"
        visible: page.link !== ""
        anchors.horizontalCenter: parent.horizontalCenter; y: 256
        width: Math.min(implicitWidth, 660); elide: Text.ElideRight
        text: "Password  " + page.password
        size: 30; color: Qt.rgba(1, 1, 1, 0.6); textFormat: Text.PlainText
    }
    GlassSurface {
        objectName: "documents"
        anchors.horizontalCenter: parent.horizontalCenter; y: 320
        width: 720; height: 410; radius: 60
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
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 770
        backdrop: page.backdrop; icon: "chevron-left"; size: 120
        onTapped: page.backTapped()
    }
}
