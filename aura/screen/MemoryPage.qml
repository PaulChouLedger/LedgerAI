// Memory: what she keeps of what the user told her of himself, to be looked at, forgotten thing by thing or
// all at once, and switched off. A page of the face (Face.qml), which the settings open; the face gives it
// what it shows and passes on what is done on it. The app keeps the things and says which there are
// (llm/told.py); nothing here keeps or forgets one.
//
// It is laid out as folders are, and as the time zone's page is: first the sections that have something,
// each with how many things; a tap on a section lists its things, the newest first, each his own words as
// she heard them, with the day under them, and nothing else: a thing he cannot have or does not do is
// listed as any other is ("A limit" stood after its day until 16 December; it was the code's word for it,
// and the user, asked, had it taken off). Over the sections is the switch: off, nothing new is kept, and
// what is kept is still used.
//
// Nothing is forgotten by one tap. A tap on a thing shows it alone (`thing`), whole, with the day and the
// control that forgets it; the list is then shown again with that row dimmed (`going`) until the app says
// what is kept now. "Forget everything", under the sections, opens a page that says what goes (`everything`)
// and whose one control does nothing unless it is held, as the reset's is.
//
// What a thing says is the user's own: it is shown as it is, never as markup, and nothing here prints it.
import QtQuick
import LiquidGlass
import AuraKit

Item {
    id: page
    width: 1080; height: 1080
    property Item backdrop                   // what its glass bends: the face's colour
    property bool keeping: true              // she keeps what she is told (the setting)
    property int told: 0                     // how many things are kept, in all
    property string folder: ""               // the section whose things are listed; "" while the sections are
    property string folderIs: ""             // and how it is written ("Health and food")
    property var things: []                  // each its name, what it says, its detail, and whether it opens and is going
    property string thing: ""                // the thing that is shown alone: its number, or none
    property string thingSays: ""            // his words, whole
    property string thingTold: ""            // the day he said them ("Told on 15 December 2026")
    property bool thingLimit: false          // it is a thing he cannot have or does not do: what forgetting it means says so
    property bool everything: false          // the page asks whether everything is to be forgotten
    property string says: ""                 // the line under the page's name
    property string why: ""                  // what came of the last thing asked when nothing did
    signal thingTapped(string name)          // a row: a section, or a thing
    signal keepTapped()                      // the switch
    signal forgetTapped()                    // under the thing that is shown alone
    signal allTapped()                       // "Forget everything", under the sections
    signal allHeld()                         // and the control of the page that asks, held to its end
    signal backTapped()
    signal touched()                         // the list was moved, or the control that is held was touched
    readonly property bool listing: thing === "" && !everything

    // The list begins at its top each time the page is opened and each time it lists something else, for
    // which it is emptied and filled anew. While it lists the same its rows are changed one by one, so it
    // stays where the finger left it.
    property string listed: "?"              // what the list was last filled for: a section, or "" for the sections
    onVisibleChanged: if (visible) list.positionViewAtBeginning()
    onThingsChanged: {
        if (listed !== folder)
            rows.clear()
        for (let i = 0; i < things.length; i++) {
            if (i < rows.count)
                rows.set(i, things[i])
            else
                rows.append(things[i])
        }
        if (rows.count > things.length)
            rows.remove(things.length, rows.count - things.length)
        if (listed !== folder) {
            listed = folder
            list.positionViewAtBeginning()
        }
    }
    ListModel { id: rows }

    Type {
        objectName: "head"
        anchors.horizontalCenter: parent.horizontalCenter; y: page.folder === "" || page.everything ? 176 : 190
        text: page.everything ? "Forget everything" : page.folder === "" ? "Memory" : page.folderIs
        display: true; size: Look.head
    }

    // The sections, or a section's things.
    Item {
        anchors.fill: parent
        visible: page.listing
        Type {
            objectName: "standing"
            anchors.horizontalCenter: parent.horizontalCenter; y: page.folder === "" ? 238 : 264
            width: Math.min(implicitWidth, 640); elide: Text.ElideRight
            text: page.why !== "" ? page.why : page.says
            size: Look.note; color: page.why !== "" ? Look.warm : Look.dim
        }
        GlassRow {
            objectName: "keep"
            visible: page.folder === ""
            anchors.horizontalCenter: parent.horizontalCenter; y: 296
            width: 640; height: 88
            backdrop: page.backdrop; icon: "brain"; label: "Remember new things"; switches: true; on: page.keeping
            onTapped: page.keepTapped()
        }
        Type {
            objectName: "nothing"
            visible: page.folder === "" && page.told === 0
            anchors.horizontalCenter: parent.horizontalCenter; y: 500
            width: 600; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; lineHeight: 1.15
            text: page.keeping ? "Tell Aura something about yourself, and it is listed here"
                               : "Switch it on, and what you tell Aura about yourself is listed here"
            size: Look.note; color: Look.dim
        }
        GlassSurface {
            objectName: "kept"
            visible: page.folder !== "" || page.told > 0
            anchors.horizontalCenter: parent.horizontalCenter; y: page.folder === "" ? 396 : 320
            width: 720; height: page.folder === "" ? 300 : 450; radius: Look.large
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            ListView {
                id: list
                objectName: "things"      // not "list": the Wi-Fi page's is found by that name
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
                    required property bool going
                    objectName: "thing " + name
                    width: list.width; height: row.opens ? 80 : 104     // most of a row more than fits is seen: there are more
                    opacity: row.going ? 0.4 : touch.pressed ? 0.5 : 1
                    // A section: its name, and how many things it has.
                    Type {
                        objectName: "section"
                        visible: row.opens
                        x: 48; anchors.verticalCenter: parent.verticalCenter
                        width: parent.width - x - 260; elide: Text.ElideRight
                        text: row.says; size: Look.body; weight: Look.strong; textFormat: Text.PlainText
                    }
                    Type {
                        objectName: "count"
                        visible: row.opens
                        anchors.right: parent.right; anchors.rightMargin: 100; anchors.verticalCenter: parent.verticalCenter
                        text: row.detail; size: Look.note; color: Look.dim; textFormat: Text.PlainText
                    }
                    // A thing: his words, as much of them as there is room for, and under them the day.
                    Type {
                        objectName: "said"
                        visible: !row.opens
                        x: 48; y: 16
                        width: parent.width - x - 100; elide: Text.ElideRight
                        text: row.says; size: Look.body; weight: Look.strong; textFormat: Text.PlainText
                    }
                    Type {
                        objectName: "day"
                        visible: !row.opens
                        x: 48; y: 58
                        width: parent.width - x - 100; elide: Text.ElideRight
                        text: row.detail
                        size: Look.note; color: Look.dim; textFormat: Text.PlainText
                    }
                    Icon {
                        anchors.right: parent.right; anchors.rightMargin: 48; anchors.verticalCenter: parent.verticalCenter
                        name: "chevron-right"; size: 32; color: Look.faint
                    }
                    Rectangle {
                        visible: row.index > 0
                        x: 48; width: parent.width - x - 48; height: 1; color: Look.line
                    }
                    TapHandler {
                        id: touch
                        enabled: !row.going
                        gesturePolicy: TapHandler.ReleaseWithinBounds
                        longPressThreshold: 0           // held as long as it likes, it is still a tap (Qt drops one held 0.8 s)
                        onTapped: page.thingTapped(row.name)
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
        // Under the sections, in words that say what a tap on it does: it asks first.
        GlassSurface {
            objectName: "all"
            visible: page.folder === "" && page.told > 0
            anchors.horizontalCenter: parent.horizontalCenter; y: 712
            width: 360; height: 64; radius: Look.medium
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            Type {
                anchors.centerIn: parent
                opacity: held.pressed ? 0.5 : 1
                text: "Forget everything"; size: Look.note; weight: Look.strong
            }
            TapHandler { id: held; gesturePolicy: TapHandler.ReleaseWithinBounds; longPressThreshold: 0; onTapped: page.allTapped() }
        }
    }

    // One thing alone: his words whole, the day, and the control that forgets it.
    Item {
        anchors.fill: parent
        visible: page.thing !== "" && !page.everything
        Type {
            objectName: "told on"
            anchors.horizontalCenter: parent.horizontalCenter; y: 264
            text: page.thingTold
            size: Look.note; color: Look.dim; textFormat: Text.PlainText
        }
        GlassSurface {
            objectName: "whole"
            anchors.horizontalCenter: parent.horizontalCenter; y: 320
            width: 720; height: 250; radius: Look.large
            backdrop: page.backdrop; dark: true; backdropColor: "black"
            Type {
                objectName: "words"
                anchors.centerIn: parent
                width: parent.width - 96; horizontalAlignment: Text.AlignHCenter
                wrapMode: Text.WordWrap; maximumLineCount: 5; elide: Text.ElideRight; lineHeight: 1.15
                text: page.thingSays; size: Look.body; textFormat: Text.PlainText
            }
        }
        GlassRow {
            objectName: "forget"
            anchors.horizontalCenter: parent.horizontalCenter; y: 594
            width: 640; height: 100
            backdrop: page.backdrop; icon: "trash"; label: "Forget this"
            onTapped: page.forgetTapped()
        }
        Type {
            objectName: "what comes of it"
            anchors.horizontalCenter: parent.horizontalCenter; y: 716
            text: page.thingLimit ? "Aura no longer keeps to it, and does not keep it again"
                                  : "Aura no longer uses it, and does not keep it again"
            size: Look.note; color: Look.dim
        }
    }

    // Everything: what goes, and a control that does nothing unless it is held.
    Item {
        anchors.fill: parent
        visible: page.everything
        Type {
            objectName: "what is lost"
            anchors.horizontalCenter: parent.horizontalCenter; y: 268
            width: 640; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; lineHeight: 1.15
            text: page.told === 1 ? "The one thing you have told Aura about yourself."
                                  : "All " + page.told + " things you have told Aura about yourself."
            size: Look.body
        }
        Type {
            objectName: "what stays"
            anchors.horizontalCenter: parent.horizontalCenter; y: 430
            width: 640; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; lineHeight: 1.15
            text: "It cannot be undone. Your documents, your name and the settings stay as they are."
            size: Look.note; color: Look.dim
        }
        HoldButton {
            objectName: "hold"
            anchors.horizontalCenter: parent.horizontalCenter; y: 600
            backdrop: page.backdrop; icon: "trash"; label: "Hold to forget"
            onHeld: page.allHeld()
            onTouched: page.touched()
        }
    }

    GlassButton {
        objectName: "back"
        anchors.horizontalCenter: parent.horizontalCenter; y: 808
        backdrop: page.backdrop; icon: "chevron-left"; size: Look.control
        onTapped: page.backTapped()
    }
}
