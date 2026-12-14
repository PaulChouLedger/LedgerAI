// The settings: four rows, each of which opens a page of its own. General (the puck's name, an update,
// a report of something wrong), the Wi-Fi, Security (whether she is locked when she starts, and what
// opens her) and shutting her down. A page of the face (Face.qml), which shows it in place of the clock
// and the conversation, gives it what it shows, and passes on what is done on it.
//
// Each row says how things stand on its page in a word or two. How loud she speaks is not here: it is the
// loudspeaker's control on the face.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string network: ""              // the Wi-Fi network the device is on
    property bool looking: false             // which one is not known yet
    property bool radio: true                // the Wi-Fi is switched on
    property string update: ""               // the commit of a pack that is ready, or none
    property bool lock: false                // she is locked when she starts
    signal generalTapped()
    signal wifiTapped()
    signal securityTapped()
    signal powerTapped()
    signal backTapped()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 176
        text: "Settings"; display: true; size: Look.head
    }
    Column {
        anchors.horizontalCenter: parent.horizontalCenter; y: 288; spacing: 10
        GlassRow {
            objectName: "general"
            backdrop: page.backdrop; icon: "sliders-horizontal"; label: "General"; opens: true
            width: 640; height: 100
            detail: page.update !== "" ? "Update ready" : ""
            onTapped: page.generalTapped()
        }
        GlassRow {
            objectName: "wifi"
            backdrop: page.backdrop; icon: "wifi"; label: "Wi-Fi"; opens: true
            width: 640; height: 100
            detail: !page.radio ? "Off" : page.network !== "" ? page.network : page.looking ? "" : "Not connected"
            onTapped: page.wifiTapped()
        }
        GlassRow {
            objectName: "security"
            backdrop: page.backdrop; icon: "shield-check"; label: "Security"; opens: true
            width: 640; height: 100
            detail: page.lock ? "Locked at start" : "Not locked"
            onTapped: page.securityTapped()
        }
        GlassRow {
            objectName: "power"
            backdrop: page.backdrop; icon: "power"; label: "Shut down"; opens: true
            width: 640; height: 100
            onTapped: page.powerTapped()
        }
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
