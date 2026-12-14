// Shutting her down, starting her again, or putting her to sleep. A page of the face (Face.qml), which the
// settings open; the face passes on what is tapped. Shutting down and starting again are counted down on
// the face, where a tap calls them off; asleep, the face is dark until she is spoken to or tapped. The last
// row opens the page that erases everything of the user's (ResetPage.qml), where it is asked for in earnest.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    signal sleepTapped()
    signal restartTapped()
    signal shutDownTapped()
    signal resetTapped()
    signal backTapped()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 176
        text: "Power"; display: true; size: Look.head
    }
    Column {
        anchors.horizontalCenter: parent.horizontalCenter; y: 288; spacing: 10
        GlassRow {
            objectName: "sleep"
            backdrop: page.backdrop; icon: "moon"; label: "Sleep"
            width: 640; height: 100
            onTapped: page.sleepTapped()
        }
        GlassRow {
            objectName: "restart"
            backdrop: page.backdrop; icon: "rotate-cw"; label: "Restart"
            width: 640; height: 100
            onTapped: page.restartTapped()
        }
        GlassRow {
            objectName: "shutdown"
            backdrop: page.backdrop; icon: "power"; label: "Shut down"
            width: 640; height: 100
            onTapped: page.shutDownTapped()
        }
        GlassRow {
            objectName: "reset"
            backdrop: page.backdrop; icon: "trash"; label: "Erase everything"; opens: true
            width: 640; height: 100
            onTapped: page.resetTapped()
        }
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
