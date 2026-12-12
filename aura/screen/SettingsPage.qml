// The settings: how loud she speaks, the Wi-Fi, a report of something wrong, and shutting her down.
// A page of the face (Face.qml), which shows it in place of the clock and the conversation, gives it what
// it shows, and passes on what is done on it.
import QtQuick
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property int volume: 0                   // how loud the loudspeaker is set, 0 to 100
    property string network: ""              // the Wi-Fi network the device is on
    property bool looking: false             // which one is not known yet
    property bool radio: true                // the Wi-Fi is switched on
    property string update: ""               // the commit of a pack that is ready, or none
    signal volumeMoved(int level)
    signal wifiTapped()
    signal reportTapped()
    signal updateTapped()
    signal shutDownTapped()
    signal backTapped()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 184
        visible: page.update === ""
        text: "Settings"; size: Look.title; weight: Look.strong
    }
    GlassRow {
        objectName: "update"
        visible: page.update !== ""
        anchors.horizontalCenter: parent.horizontalCenter; y: 156
        width: 440; height: 88
        backdrop: page.backdrop; icon: "upload"; label: "Update"; detail: page.update
        onTapped: page.updateTapped()
    }
    Column {
        anchors.horizontalCenter: parent.horizontalCenter; y: 284; spacing: 12
        GlassSlider {
            objectName: "volume"
            backdrop: page.backdrop; icon: "volume-2"; level: page.volume
            onMoved: (level) => page.volumeMoved(level)
        }
        GlassRow {
            objectName: "wifi"
            backdrop: page.backdrop; icon: "wifi"; label: "Wi-Fi"; opens: true
            detail: !page.radio ? "Off" : page.network !== "" ? page.network : page.looking ? "" : "Not connected"
            onTapped: page.wifiTapped()
        }
        GlassRow {
            objectName: "report"
            backdrop: page.backdrop; icon: "mic"; label: "Report a problem"; opens: true
            onTapped: page.reportTapped()
        }
        GlassRow {
            objectName: "shutdown"
            backdrop: page.backdrop; icon: "power"; label: "Shut down"
            onTapped: page.shutDownTapped()
        }
    }
    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 828
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
