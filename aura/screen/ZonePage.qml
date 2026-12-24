// Time zone: where the board's clock is, chosen by region and then by place. A page of the face (Face.qml),
// which General opens and the first setup goes through; the face gives it what it shows and passes on
// what is done on it. The app keeps the zone and says which there are; nothing here sets one.
//
// It is a list, as the Wi-Fi page's is: first the regions, the one that has the board's zone marked, and
// UTC after them; a tap on a region lists its places by name, each with how far it is from UTC now, and the
// board's own marked. A list opens where the marked one is. A tap on a place asks the app for it (`zoning`,
// while the app has not answered: the list takes no tap), and the line under the page's name says what came
// of it. A bar at the list's right edge says how far down a long list is: the Americas have 144 places.
//
// A place can also be looked for by its name (the user, 16 December, asked what the long lists should have:
// "A typed search with the panel's keyboard"). Beside the control that goes back is one that brings the keys
// up in the list's place (`seek` is "typing"); the line over what is typed says how many places of every
// region have it, as it is typed, and the key that enters lists them (`seek` is "found"), to be tapped as a
// region's places are. The face finds them (face.py); nothing is looked for here.
//
// In the first setup (`setup`) the page begins with the zone the board has (`offered`), to be kept with one
// tap or changed: a board is in the zone of whoever flashed it. No time is shown with it, which a board
// that was in a box for a month does not know until a network sets its clock.
import QtQuick
import LiquidGlass
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property string zoneIs: ""               // the place of the zone the board is in, as it is written ("Chicago")
    property string zoneOffset: ""           // and how far that is from UTC now ("UTC−6"); "" if not known
    property string region: ""               // the region whose places are listed; "" while the regions are
    property string regionIs: ""             // and how it is written ("Americas")
    property var places: []                  // each its name, what it says, its detail, whether it opens and whether it is chosen
    property string seek: ""                 // a place is looked for by what it is called: "typing" while the keys are up, "found" while those found are listed
    property string sought: ""               // what was typed of the name, as the face took it
    property int found: 0                    // how many places have it
    property string foundSays: ""            // and what is said of that
    readonly property bool typing: seek === "typing"
    // What the list is filled for: a region, "" for the regions, or what was looked for.
    readonly property string lists: seek === "found" ? "found " + sought : region
    property string zoning: ""               // the place that is being set, as it is written
    property string why: ""                  // why the last one was not set
    property bool setup: false               // she is being set up for the first time
    property bool offered: false             // and the zone the board has is shown, to be kept or changed
    signal placeTapped(string name)
    signal seekTapped()                      // the control that looks for a place by name
    signal placeTyped(string text)           // what has been typed of it, at each key
    signal foundEntered()                    // the key that enters: list those that have it
    signal keepTapped()                      // in the setup: the zone the board has is the right one
    signal otherTapped()                     // and it is not
    signal backTapped()
    signal nextTapped()                      // in the setup, with no zone to offer: on, without one
    signal touched()                         // the list was moved: the page is in use
    // The zone the board is in, as a line: its place, and how far it is from UTC if that is known.
    readonly property string inForce: zoneIs === "" ? "Not set" : zoneOffset === "" ? zoneIs : zoneIs + "  ·  " + zoneOffset

    // The list begins where the marked row is, each time the page is opened and each time it lists something
    // else, for which it is emptied and filled anew. While it lists the same its rows are changed one by one,
    // so it stays where the finger left it.
    property string listed: "?"              // what the list was last filled for (`lists`)
    function settle() {
        let chosen = -1
        for (let i = 0; i < places.length; i++) {
            if (places[i].chosen)
                chosen = i
        }
        if (chosen > 0)
            list.positionViewAtIndex(chosen, ListView.Center)
        else
            list.positionViewAtBeginning()
    }
    onVisibleChanged: if (visible) settle()
    // The keys begin with what the face has of the name: nothing, or what was typed before its places were listed.
    onTypingChanged: {
        if (!typing)
            return
        keys.names = false
        keys.text = sought
        keys.signs = false
        keys.capital = false
        keys.names = true                    // a place's name: each word begins with a capital by itself
    }
    onPlacesChanged: {
        if (typing)
            return                           // the list is not shown, and is filled when it is
        if (listed !== lists)
            rows.clear()
        for (let i = 0; i < places.length; i++) {
            if (i < rows.count)
                rows.set(i, places[i])
            else
                rows.append(places[i])
        }
        if (rows.count > places.length)
            rows.remove(places.length, rows.count - places.length)
        if (listed !== lists) {
            listed = lists
            settle()
        }
    }
    ListModel { id: rows }

    Type {
        objectName: "head"
        anchors.horizontalCenter: parent.horizontalCenter; y: page.typing ? 140 : 190
        text: page.offered || page.region === "" || page.seek !== "" ? "Time zone" : page.regionIs; display: true; size: Look.head
    }

    // The keys a place's name is typed with, in the list's place.
    Item {
        anchors.fill: parent
        visible: !page.offered && page.typing
        Type {
            objectName: "finds"
            anchors.horizontalCenter: parent.horizontalCenter; y: 204
            width: Math.min(implicitWidth, 600); elide: Text.ElideRight
            text: page.foundSays; size: Look.note; color: Look.dim
            textFormat: Text.PlainText       // a place's name is the app's: shown as it is, not as markup
        }
        Rectangle {
            anchors.horizontalCenter: parent.horizontalCenter; y: 248
            width: 640; height: 72; radius: Look.medium
            color: Look.field; border.width: 2; border.color: Look.edge
            Item {
                anchors.fill: parent; anchors.leftMargin: 28; anchors.rightMargin: 28
                clip: true
                Row {
                    anchors.verticalCenter: parent.verticalCenter
                    x: Math.min((parent.width - width) / 2, parent.width - width)
                    spacing: 0
                    Type { objectName: "sought"; text: keys.text; size: Look.body; weight: Look.strong; textFormat: Text.PlainText }
                    Rectangle { anchors.verticalCenter: parent.verticalCenter; width: 3; height: 40; radius: 1.5; color: Look.ink }
                }
            }
        }
        Keyboard {
            id: keys
            objectName: "place keys"
            anchors.horizontalCenter: parent.horizontalCenter; y: 348
            enter: "Show"
            ready: page.found > 0
            onEntered: page.foundEntered()
            onTextChanged: {
                if (page.typing)
                    page.placeTyped(text)
            }
        }
        GlassButton {
            objectName: "back"
            anchors.horizontalCenter: parent.horizontalCenter; y: 828
            backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
            onTapped: page.backTapped()
        }
    }

    // The regions, a region's places, or the places that were found by name.
    Item {
        anchors.fill: parent
        visible: !page.offered && !page.typing
        // The control that looks for a place by name stands beside the one that goes back, or goes on.
        readonly property bool seeks: page.seek === ""
        Type {
            objectName: "standing"
            anchors.horizontalCenter: parent.horizontalCenter; y: 264
            width: Math.min(implicitWidth, 600); elide: Text.ElideRight
            text: page.zoning !== "" ? "Setting " + page.zoning : page.why !== "" ? page.why
                : page.seek === "found" ? page.foundSays : page.inForce
            size: Look.note; color: page.why !== "" && page.zoning === "" ? Look.warm : Look.dim
            textFormat: Text.PlainText       // a place's name is the app's: shown as it is, not as markup
        }
        GlassSurface {
            objectName: "places"
            anchors.horizontalCenter: parent.horizontalCenter; y: 320
            width: 720; height: 410; radius: Look.large
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            ListView {
                id: list
                objectName: "zones"       // not "list": the Wi-Fi page's is found by that name
                anchors.fill: parent; anchors.topMargin: 12; anchors.bottomMargin: 12
                clip: true
                boundsBehavior: Flickable.StopAtBounds
                model: rows
                onMovementStarted: page.touched()
                delegate: Item {
                    id: row
                    required property int index
                    required property string name
                    required property string says
                    required property string detail
                    required property bool opens
                    required property bool chosen
                    objectName: "place " + name
                    width: list.width; height: 80    // four and most of the fifth are seen: there are more
                    opacity: touch.pressed || page.zoning !== "" ? 0.5 : 1
                    Type {
                        x: 48; anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - x - (row.detail !== "" ? 260 : 100); elide: Text.ElideRight
                        text: row.says; size: Look.body; weight: Look.strong; textFormat: Text.PlainText
                    }
                    Type {
                        objectName: "offset"
                        visible: row.detail !== ""
                        anchors.right: parent.right; anchors.rightMargin: 100; anchors.verticalCenter: parent.verticalCenter
                        text: row.detail; size: Look.note; color: Look.dim; textFormat: Text.PlainText
                    }
                    Icon {
                        objectName: "mark"
                        visible: row.chosen || row.opens
                        anchors.right: parent.right; anchors.rightMargin: 48; anchors.verticalCenter: parent.verticalCenter
                        name: row.chosen ? "check" : "chevron-right"; size: 32
                        color: row.chosen ? Look.ink : Look.faint
                    }
                    Rectangle {
                        visible: row.index > 0
                        x: 48; width: parent.width - x - 48; height: 1; color: Look.line
                    }
                    TapHandler {
                        id: touch
                        enabled: page.zoning === ""
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                        onTapped: page.placeTapped(row.name)
                    }
                }
            }
            // How far down the list is, when there is more of it than is seen.
            Rectangle {
                objectName: "how far"
                visible: list.visibleArea.heightRatio < 1
                readonly property real room: parent.height - 2 * Look.large
                x: parent.width - 18; width: 6; radius: width / 2; color: Look.edge
                height: Math.max(36, room * list.visibleArea.heightRatio)
                y: Look.large + (room - height) * Math.min(1, list.visibleArea.yPosition / Math.max(0.001, 1 - list.visibleArea.heightRatio))
            }
        }
        GlassButton {
            objectName: "back"
            visible: !page.setup || page.region !== "" || page.zoneIs !== "" || page.seek !== ""
            x: (parent.width - width) / 2 - (parent.seeks ? 64 : 0); y: 768
            backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
            onTapped: page.backTapped()
        }
        GlassButton {
            objectName: "seek"
            visible: parent.seeks
            x: (parent.width - width) / 2 + (next.visible ? -64 : 64); y: 768
            backdrop: page.backdrop; icon: "search"; size: Look.control
            onTapped: page.seekTapped()
        }
        GlassButton {
            id: next
            objectName: "next"
            visible: page.setup && page.region === "" && page.zoneIs === "" && page.seek === ""
            x: (parent.width - width) / 2 + 64; y: 768
            backdrop: page.backdrop; icon: "chevron-right"; size: Look.control
            onTapped: page.nextTapped()
        }
    }

    // In the setup: the zone the board has, to be kept or changed.
    Item {
        anchors.fill: parent
        visible: page.offered
        Type {
            objectName: "asked"
            anchors.horizontalCenter: parent.horizontalCenter; y: 300
            text: "This Aura's clock is set for"; size: Look.note; color: Look.dim
        }
        Type {
            objectName: "offered"
            anchors.horizontalCenter: parent.horizontalCenter; y: 368
            width: Math.min(implicitWidth, 640); elide: Text.ElideRight
            text: page.zoneIs; size: Look.title; weight: Look.strong; textFormat: Text.PlainText
        }
        Type {
            objectName: "its offset"
            anchors.horizontalCenter: parent.horizontalCenter; y: 440
            text: page.zoneOffset; size: Look.note; color: Look.dim; textFormat: Text.PlainText
        }
        GlassRow {
            objectName: "keep"
            anchors.horizontalCenter: parent.horizontalCenter; y: 540
            width: 640; height: 100
            backdrop: page.backdrop; icon: "check"; label: "This is right"; lit: true
            onTapped: page.keepTapped()
        }
        GlassRow {
            objectName: "other"
            anchors.horizontalCenter: parent.horizontalCenter; y: 660
            width: 640; height: 100
            backdrop: page.backdrop; icon: "globe"; label: "Choose another"; opens: true
            onTapped: page.otherTapped()
        }
    }
}
