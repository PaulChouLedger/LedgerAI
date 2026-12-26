// The settings: four rows, each of which opens a page of its own. General (the puck's name, an update,
// a report of something wrong), the Wi-Fi, Security (whether she is locked when she starts, and what
// opens her) and shutting her down. A page of the face (Face.qml), which shows it in place of the clock
// and the conversation, gives it what it shows, and passes on what is done on it.
//
// Each row says how things stand on its page in a word or two. How loud she speaks is not here: it is the
// loudspeaker's control on the face.
//
// A fifth row, Memory, opens the page of what she keeps of what the user told her of himself. It is there
// once the app has said what she keeps (`remembers`): an app that says nothing of it has four rows, as tall
// as they were. With it there are five, each a little lower, so that all of them stand where four did.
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
    property bool finish: false              // the last pack holds from the board's next start
    property string updateSays: ""           // how the update stands, as General's Update row says it
    property bool fetching: false            // a pack is being fetched or put in place
    property bool lock: false                // she is locked when she starts
    property bool remembers: false           // the app has said what she keeps of what she is told
    property bool keeping: true              // she keeps it (the setting)
    property int told: 0                     // how many things are kept
    readonly property real tall: remembers ? 88 : 100       // a row, and from one row's top to the next's
    readonly property real apart: tall + 10
    signal generalTapped()
    signal wifiTapped()
    signal securityTapped()
    signal memoryTapped()
    signal powerTapped()
    signal backTapped()

    Type {
        anchors.horizontalCenter: parent.horizontalCenter; y: 176
        text: "Settings"; display: true; size: Look.head
    }
    // Each row has its place in numbers: in a Column that grows, the glass would be moved without being told.
    Item {
        anchors.horizontalCenter: parent.horizontalCenter; y: 288; width: 640
        GlassRow {
            objectName: "general"
            backdrop: page.backdrop; icon: "sliders-horizontal"; label: "General"; opens: true
            width: 640; height: page.tall
            // Of the update, only while there is something to do or to wait for: ready, on its way, or to be finished.
            detail: page.fetching || page.update !== "" || page.finish ? page.updateSays : ""
            onTapped: page.generalTapped()
        }
        GlassRow {
            objectName: "wifi"
            backdrop: page.backdrop; icon: "wifi"; label: "Wi-Fi"; opens: true
            y: page.apart; width: 640; height: page.tall
            detail: !page.radio ? "Off" : page.network !== "" ? page.network : page.looking ? "" : "Not connected"
            onTapped: page.wifiTapped()
        }
        GlassRow {
            objectName: "security"
            backdrop: page.backdrop; icon: "shield-check"; label: "Security"; opens: true
            y: 2 * page.apart; width: 640; height: page.tall
            detail: page.lock ? "Locked at start" : "Not locked"
            onTapped: page.securityTapped()
        }
        GlassRow {
            objectName: "memory"
            visible: page.remembers
            backdrop: page.backdrop; icon: "brain"; label: "Memory"; opens: true
            y: 3 * page.apart; width: 640; height: page.tall
            detail: !page.keeping ? "Off" : page.told === 0 ? "Nothing yet" : page.told === 1 ? "1 thing" : page.told + " things"
            onTapped: page.memoryTapped()
        }
        GlassRow {
            objectName: "power"
            backdrop: page.backdrop; icon: "power"; label: "Shut down"; opens: true
            y: (page.remembers ? 4 : 3) * page.apart; width: 640; height: page.tall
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
