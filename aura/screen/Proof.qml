// What shows that it is her owner: the passcode, typed on a keypad, or the owner's voice. It says what is
// wanted (`title`) and, under it, what the app makes of it (`prompt`: what to say, or why what was said or
// typed was not taken). It is on the face while she is locked at her start, and on the Security page
// before anything there is changed and while a passcode or a voice is given her.
//
// The digits are the keypad's own and are never shown or kept here: `entered` passes them on once, and the
// keypad is emptied whenever something has come of them (`attempt` counts that) or something else is asked.
import QtQuick
import AuraKit

Item {
    id: proof
    width: 1080; height: 1080
    property string by: "voice"              // "voice" or "passcode"
    property string title: ""
    property string prompt: ""
    property bool refused: false             // the prompt says why not
    property int attempt: 0                  // how many times something has come of what was typed
    property real t: 0                       // seconds the face's movement has run
    signal entered(string code)
    signal touched()
    onAttemptChanged: pad.code = ""
    onTitleChanged: pad.code = ""
    onVisibleChanged: pad.code = ""

    Type {
        objectName: "proof title"
        anchors.horizontalCenter: parent.horizontalCenter; y: proof.by === "passcode" ? 150 : 250
        text: proof.title; display: true; size: Look.head
    }
    Type {
        objectName: "prompt"
        anchors.horizontalCenter: parent.horizontalCenter; y: proof.by === "passcode" ? 206 : 600
        width: 600; horizontalAlignment: Text.AlignHCenter; wrapMode: Text.WordWrap; maximumLineCount: 2; elide: Text.ElideRight
        text: proof.prompt; size: Look.note; color: proof.refused ? Look.warm : Look.dim
        textFormat: Text.PlainText
    }
    Keypad {
        id: pad
        objectName: "keypad"
        visible: proof.by === "passcode"
        anchors.horizontalCenter: parent.horizontalCenter; y: 268
        onEntered: (code) => proof.entered(code)
        onCodeChanged: proof.touched()
    }
    // The voice: lines that rise and fall while she listens for it.
    Icon {
        visible: proof.by === "voice"
        anchors.horizontalCenter: parent.horizontalCenter; y: 360
        name: "audio-lines"; size: 176
        opacity: 0.7 + 0.3 * Math.sin(proof.t * Math.PI)
    }
}
