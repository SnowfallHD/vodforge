import QtQuick

StoneButton {
    id: toggle
    objectName: "activityDetailsToggle"
    property bool technical: false
    signal detailRequested(bool value)
    label: technical ? "Hide log" : "Show log"
    accessibilityLabel: technical ? "Hide technical details" : "Show technical details"
    selected: technical
    flat: true
    size: "inline"
    sceneIcon: "file"
    Accessible.checkable: true
    Accessible.onToggleAction: Accessible.pressAction()
    Accessible.checked: technical
    onActivated: detailRequested(!technical)
    Keys.onUpPressed: detailRequested(false)
    Keys.onDownPressed: detailRequested(true)
}
