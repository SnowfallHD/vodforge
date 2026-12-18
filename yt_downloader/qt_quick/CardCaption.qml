import QtQuick

Text {
    id: caption
    required property bool hintsEnabled
    textFormat: Text.PlainText
    elide: Text.ElideRight
    HoverHandler {
        id: pointer
        enabled: caption.enabled && caption.truncated
    }
    // A quick pass across a row should never construct a popup.
    readonly property bool wantsHint: visible && hintsEnabled && pointer.hovered
    onWantsHintChanged: {
        if (wantsHint) dwell.restart()
        else {
            dwell.stop()
            hint.active = false
        }
    }
    Timer {
        id: dwell
        interval: 450
        onTriggered: hint.active = caption.wantsHint
    }
    Loader {
        id: hint
        objectName: "cardCaptionHint"
        active: false
        sourceComponent: LiquidToolTip {
            parent: caption
            visible: true
            delay: 0
            preferAbove: true
            text: caption.text
        }
    }
}
