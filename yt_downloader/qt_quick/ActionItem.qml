import QtQuick

// Input shared by raised actions, interactive wells and the run-list trigger.
// Activate on the first press, so keyboard users can open and navigate a menu
// immediately. A held key must not also activate the newly focused menu row.
Item {
    id: action
    property bool interactive: true
    property string accessibilityLabel: ""
    property int activationKey: 0
    readonly property bool keyPressed: activationKey !== 0
    signal activated()

    activeFocusOnTab: interactive && enabled
    Accessible.role: interactive ? Accessible.Button : Accessible.NoRole
    Accessible.name: accessibilityLabel
    Accessible.focusable: interactive && enabled
    Accessible.focused: activeFocus
    Accessible.onPressAction: {
        if (interactive && enabled && visible) activated()
    }
    function pressKey(event) {
        if (!interactive || !enabled || !visible) {
            event.accepted = false
            return
        }
        event.accepted = true
        if (event.isAutoRepeat || keyPressed) return
        activationKey = event.key
        activated()
    }
    Keys.onReturnPressed: event => pressKey(event)
    Keys.onEnterPressed: event => pressKey(event)
    Keys.onSpacePressed: event => pressKey(event)
    Keys.onReleased: event => {
        if (event.key !== activationKey) return
        if (!event.isAutoRepeat) activationKey = 0
        event.accepted = true
    }
    onActiveFocusChanged: if (!activeFocus) activationKey = 0
    onInteractiveChanged: if (!interactive) activationKey = 0
    onVisibleChanged: if (!visible) activationKey = 0
}
